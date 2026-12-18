"""Index Intraday: scans the nearest-expiry index option strikes (CE and PE around ATM) on 5-min
candles and says which ones are a Strong Buy for an intraday option buyer.

Each contract gets 8 checks: the index trend (Magic score) plus the premium's own chart
(Supertrend, VWAP, EMA 9/21, MACD momentum, opening-range break, volume surge) and a sensible
delta. Strong Buy also needs the index to agree fully, a green premium Supertrend, a time
before 14:30, a premium that isn't stretched far above its Supertrend, and enough volume.

With Groww connected, premiums and candles are LIVE. Otherwise premiums are MODELLED with
Black-Scholes from the index candles (India VIX as IV), so they only echo the index.
These rules are not backtested on real option prices: check the premium in your broker.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pandas as pd

import feeds
import magic
from scanner import IST, _r, market_status

STRIKES_EACH_SIDE = 4  # ATM ± 4 strikes, CE and PE: 18 contracts
TTL = 45               # seconds a scan is reused
LAST_ENTRY = 14 * 60 + 30
FIRST_ENTRY = 9 * 60 + 30

CHECKS = [  # name, points
    ("Index trend", 25), ("Premium Supertrend", 15), ("Above VWAP", 15), ("EMA 9 > 21", 10),
    ("Momentum", 10), ("Opening-range break", 10), ("Volume surge", 10), ("Delta sweet spot", 5),
]
RANK = {"STRONG BUY": 0, "BUY": 1, "WATCH": 2, "AVOID": 3}

_cache, _locks, _guard = {}, {}, threading.Lock()


def _lock(key):
    with _guard:
        return _locks.setdefault(key, threading.Lock())


# --------------------------------------------------------------------------
# Option candles: live from the feed, else modelled from the index
# --------------------------------------------------------------------------

def _live_candles(feed, handle, days=4):
    try:
        df = feed.option_candles(handle, days=days)
        return df if df is not None and len(df) >= 6 else None
    except Exception as e:
        print("option candles failed:", handle, type(e).__name__, e)
        return None


def _model_candles(idx, K, kind, exp, iv):
    rows = []
    for t, r in idx.iterrows():
        T = magic.years_to_expiry(exp, t)
        p = lambda s: magic.bs(s, K, T, iv, kind)[0]
        hi, lo = (r["High"], r["Low"]) if kind == "CE" else (r["Low"], r["High"])
        rows.append((t, p(r["Open"]), p(hi), p(lo), p(r["Close"]), 0.0))
    return pd.DataFrame(rows, columns=["t", "Open", "High", "Low", "Close", "Volume"]).set_index("t")


# --------------------------------------------------------------------------
# One contract
# --------------------------------------------------------------------------

def _grade(odf, kind, K, delta, idx_score, ltp, live, now_min):
    mf, _, _ = magic.magic_frame(odf)
    days = sorted(set(mf.index.date))
    today = mf[mf.index.date == days[-1]]
    last = mf.iloc[-1]
    prev_close = float(mf[mf.index.date == days[-2]]["Close"].iloc[-1]) if len(days) > 1 else float(today["Open"].iloc[0])
    px = float(ltp if ltp else last["Close"])
    sign = 1 if kind == "CE" else -1
    has_vol = live and today["Volume"].sum() > 0

    res = {}  # name -> (ok: True/False/None for n/a, pts earned, text)
    s = idx_score * sign
    res["Index trend"] = (s >= magic.THRESHOLD, 25 if s >= magic.THRESHOLD else 10 if s > 0 else 0,
                          f"Index Magic score {idx_score:+.0f} " + ("agrees" if s >= magic.THRESHOLD else "leans this way" if s > 0 else "is against this side"))
    st_up = last["st_dir"] == 1
    res["Premium Supertrend"] = (bool(st_up), 15 if st_up else 0, f"{'Green' if st_up else 'Red'} · line ₹{last['st']:.2f}")
    if has_vol and pd.notna(last["vwap"]):
        ok = px > last["vwap"]
        res["Above VWAP"] = (bool(ok), 15 if ok else 0, f"Premium {'above' if ok else 'below'} VWAP ₹{last['vwap']:.2f}")
    else:
        res["Above VWAP"] = (None, 0, "Needs live volume")
    ok = last["ema9"] > last["ema21"]
    res["EMA 9 > 21"] = (bool(ok), 10 if ok else 0, f"EMA9 ₹{last['ema9']:.2f} vs EMA21 ₹{last['ema21']:.2f}")
    h = mf["macdh"]
    ok = h.iloc[-1] > 0 and h.iloc[-1] >= h.iloc[-2]
    res["Momentum"] = (bool(ok), 10 if ok else 0, f"MACD histogram {h.iloc[-1]:.2f}, {'rising' if h.iloc[-1] >= h.iloc[-2] else 'falling'}")
    if len(today) >= 4:
        orh = float(today["High"].iloc[:3].max())
        ok = px > orh
        res["Opening-range break"] = (bool(ok), 10 if ok else 0, f"Premium {'above' if ok else 'below'} the 9:15–9:30 high ₹{orh:.2f}")
    else:
        res["Opening-range break"] = (None, 0, "Opening range forms by 9:30")
    if has_vol and len(today) >= 6:
        recent, base = today["Volume"].iloc[-3:].mean(), today["Volume"].iloc[:-3].mean()
        rv = recent / base if base > 0 else 0
        ok = rv >= 1.5
        res["Volume surge"] = (bool(ok), 10 if ok else 0, f"Last 15 min volume {rv:.1f}× the day's average")
    else:
        res["Volume surge"] = (None, 0, "Needs live volume" if not has_vol else "Needs 30 min of trading")
    ok = 0.35 <= delta <= 0.65
    res["Delta sweet spot"] = (ok, 5 if ok else 0, f"Delta {delta:.2f} ({'moves well with the index' if ok else 'too far ' + ('in' if delta > 0.65 else 'out of') + ' the money'})")

    avail = sum(p for n, p in CHECKS if res[n][0] is not None)
    score = round(sum(res[n][1] for n, _ in CHECKS) / avail * 100) if avail else 0

    a = float(last["atr"]) or px * 0.05
    ext = (px - float(last["st"])) / a if st_up else 0.0
    vol_today = float(today["Volume"].sum()) if has_vol else None

    # stop: the premium's Supertrend line, kept between 12% and 30% below entry
    sl = float(last["st"]) if st_up and last["st"] < px else px * 0.75
    sl = min(max(sl, px * 0.70), px * 0.88)
    risk = px - sl
    return {
        "kind": kind, "strike": int(K), "ltp": _r(px), "chg": _r((px / prev_close - 1) * 100) if prev_close else None,
        "delta": _r(delta), "score": score, "st_up": bool(st_up), "ext": _r(ext, 1), "volume": vol_today,
        "spark": [_r(v) for v in today["Close"].values[-40:]],
        "checks": [{"name": n, "pts": p, "ok": res[n][0], "got": res[n][1], "text": res[n][2]} for n, p in CHECKS],
        "plan": {"entry": _r(px), "sl": _r(sl), "t1": _r(px + 1.5 * risk), "t2": _r(px + 2.5 * risk),
                 "sl_pct": _r((sl / px - 1) * 100, 0), "risk": _r(risk), "trail": _r(last["st"])},
        "_idx_full": s >= magic.THRESHOLD, "_now_min": now_min,
    }


def _verdict(r, thin):
    why = []
    if r["score"] >= 75 and r["_idx_full"] and r["st_up"]:
        t = r["_now_min"]
        if t < FIRST_ENTRY:
            why.append("wait for 9:30")
        if t >= LAST_ENTRY:
            why.append("after 14:30: too little time left")
        if r["ext"] > 3:
            why.append(f"stretched {r['ext']:.1f} ATR above its Supertrend: wait for a pullback")
        if thin:
            why.append("thin volume")
        if not why:
            return "STRONG BUY", []
        return "BUY", why
    if r["score"] >= 60 and r["checks"][0]["got"] > 0:
        return "BUY", why
    if r["score"] >= 40:
        return "WATCH", why
    return "AVOID", why


# --------------------------------------------------------------------------
# Time machine: what happened after the chosen time
# --------------------------------------------------------------------------

SQUARE_OFF = 15 * 60 + 15  # intraday option buys are closed by 15:15


def _cut(df, ts):
    """Rows whose 5-min candle had finished by ts (works for tz-aware or naive indexes)."""
    t = ts if df.index.tz is not None else ts.tz_localize(None)
    return df[df.index <= t - pd.Timedelta(minutes=5)]


def _after(df, ts):
    """The same day's candles from ts until the 15:15 square-off."""
    t = ts if df.index.tz is not None else ts.tz_localize(None)
    d = df[(df.index > t - pd.Timedelta(minutes=5)) & (df.index.date == t.date())]
    mins = d.index.hour * 60 + d.index.minute
    return d[mins < SQUARE_OFF]


def _outcome(after, plan, lot):
    """Follow the plan on the candles after entry: book half at T1 (stop to entry), the rest at T2, the
    break-even stop or the 15:15 close. A candle that touches both stop and target counts as the stop."""
    e, sl, t1, t2 = plan["entry"], plan["sl"], plan["t1"], plan["t2"]
    if not len(after):
        return {"result": "none", "text": "After 15:15: no time left to trade that day", "pnl": None, "pnl_lot": None,
                "r": None, "win": None, "at": None, "best_pct": None, "pnl_pct": None}
    hi, lo = float(after["High"].max()), float(after["Low"].min())
    best = _r((hi / e - 1) * 100, 1)
    half, stop = False, sl
    for t, r in after.iterrows():
        tm = t.strftime("%H:%M")
        if not half:
            if r["Low"] <= sl:
                return _res("stop", f"Stop-loss hit at {tm}", sl - e, e, sl, lot, best, tm)
            if r["High"] >= t1:
                half, stop, t1_at = True, e, tm
                if r["High"] >= t2:
                    return _res("t2", f"Target 1 and Target 2 hit at {tm}", ((t1 - e) + (t2 - e)) / 2, e, sl, lot, best, tm)
        else:
            if r["Low"] <= stop:
                return _res("t1", f"Target 1 hit at {t1_at}, rest out at entry at {tm}", (t1 - e) / 2, e, sl, lot, best, tm)
            if r["High"] >= t2:
                return _res("t2", f"Target 1 at {t1_at}, Target 2 at {tm}", ((t1 - e) + (t2 - e)) / 2, e, sl, lot, best, tm)
    c, tm = float(after["Close"].iloc[-1]), (after.index[-1] + pd.Timedelta(minutes=5)).strftime("%H:%M")
    if half:
        return _res("t1", f"Target 1 hit at {t1_at}, rest closed at {tm} (₹{c:.2f})", ((t1 - e) + (c - e)) / 2, e, sl, lot, best, tm)
    return _res("close", f"Neither hit: closed at {tm} at ₹{c:.2f}", c - e, e, sl, lot, best, tm)


def _res(result, text, pnl, e, sl, lot, best, tm):
    return {"result": result, "text": text, "at": tm, "pnl": _r(pnl), "pnl_pct": _r(pnl / e * 100, 1),
            "r": _r(pnl / (e - sl), 2) if e > sl else None, "pnl_lot": _r(pnl * lot, 0),
            "win": pnl > 0, "best_pct": best}


def _tally(rows, verdicts):
    picked = [r for r in rows if r["verdict"] in verdicts and r.get("outcome") and r["outcome"]["pnl"] is not None]
    if not picked:
        return {"n": 0}
    wins = sum(r["outcome"]["win"] for r in picked)
    return {"n": len(picked), "wins": wins, "losses": len(picked) - wins,
            "targets": sum(r["outcome"]["result"] in ("t1", "t2") for r in picked),
            "stops": sum(r["outcome"]["result"] == "stop" for r in picked),
            "r": _r(sum(r["outcome"]["r"] or 0 for r in picked), 2),
            "pnl_lot": _r(sum(r["outcome"]["pnl_lot"] for r in picked), 0)}


# --------------------------------------------------------------------------
# The scan (live, or as at a past time)
# --------------------------------------------------------------------------

_oc = {}  # (handle, days) -> (time, candles): option candles shared by time-machine scans


def _tm_data():
    def fetch():
        from scanner import _download
        tickers = [v["ticker"] for v in magic.INDICES.values()] + [magic.VIX]
        raw = _download(tickers, "1mo", "5m", max_age=300)
        return {t: (magic.clean_index(df) if t != magic.VIX else df) for t, df in raw.items()}
    return magic._cached("tm_data", 300, fetch)


def _tm_candles(feed, handle, days, ttl):
    hit = _oc.get((handle, days))
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    df = _live_candles(feed, handle, days)
    if df is not None:
        _oc[(handle, days)] = (time.time(), df)
    return df


def days_available(key="NIFTY"):
    """Days the time machine can show, newest first, with whether real option candles exist for them."""
    cfg = magic.INDICES[key]
    idx = _tm_data().get(cfg["ticker"])
    if idx is None or not len(idx):
        return []
    feed = feeds.active()
    listed = set()
    if feed and hasattr(feed, "expiries"):
        try:
            listed = set(feed.expiries(key))
        except Exception as e:
            print("expiries failed:", type(e).__name__, e)
    out = []
    for d in sorted(set(idx.index.date), reverse=True)[:-1]:
        exp = magic.next_expiry(cfg["expiry"], pd.Timestamp(datetime(d.year, d.month, d.day, 9, 30), tz=IST))
        out.append({"date": d.isoformat(), "live": exp in listed, "expiry": exp.isoformat()})
    return out


def _scan(key, at=None):
    cfg = magic.INDICES[key]
    data = magic._data() if at is None else _tm_data()
    idx_all = data.get(cfg["ticker"])
    vix_df = data.get(magic.VIX)
    if idx_all is None or len(idx_all) < 40:
        return None
    idx = idx_all if at is None else _cut(idx_all, at)
    if at is not None and (not len(idx) or idx.index[-1].date() != at.date()):
        return {"error": f"No {cfg['name']} candles finished by {at.strftime('%H:%M')} on {at.strftime('%d %b')}."}
    if vix_df is not None and at is not None:
        vix_df = _cut(vix_df, at)
    vix = float(vix_df["Close"].iloc[-1]) if vix_df is not None and len(vix_df) else 14.0
    iv = vix / 100 * cfg["iv_mult"]

    imf, _, _ = magic.magic_frame(idx)
    ilast = imf.iloc[-1]
    spot, idx_score = float(ilast["Close"]), float(ilast["magic"])
    days = sorted(set(imf.index.date))
    iprev = float(imf[imf.index.date == days[-2]]["Close"].iloc[-1]) if len(days) > 1 else float(imf["Open"].iloc[0])
    as_of = imf.index[-1]
    now_min = as_of.hour * 60 + as_of.minute + 5  # the last candle has closed 5 min after its start

    now = pd.Timestamp.now(tz=IST) if at is None else at
    step = cfg["step"]
    atm = round(spot / step) * step
    strikes = [atm + k * step for k in range(-STRIKES_EACH_SIDE, STRIKES_EACH_SIDE + 1)]

    feed = feeds.active()
    found, lot = {}, None  # kind -> {strike: {"symbol", "handle", ...}}
    if at is None and feed:
        exp = None
        for kind in ("CE", "PE"):
            try:
                ch = feed.option_chain(key, kind, strikes, now)
            except Exception as e:
                print(f"option chain {key} {kind} failed:", type(e).__name__, e)
                ch = None
            if ch:
                found[kind], exp, lot = ch["rows"], ch["expiry"], ch["lot"] or lot
        exp = exp or magic.next_expiry(cfg["expiry"], now)
    else:
        exp = magic.next_expiry(cfg["expiry"], now)
        if feed and hasattr(feed, "contracts"):
            for kind in ("CE", "PE"):
                try:
                    found[kind], l2 = feed.contracts(key, kind, strikes, exp)
                    lot = l2 or lot
                except Exception as e:
                    print(f"contracts {key} {kind} failed:", type(e).__name__, e)
    lot = lot or cfg["lot"]
    T = magic.years_to_expiry(exp, now)
    # index candles the model prices from: from the day before through the end of the chosen day
    day_end = idx_all[idx_all.index.date <= as_of.date()]
    view = day_end[day_end.index.date >= days[-2]] if len(days) > 1 else day_end
    back = max(4, (pd.Timestamp.now(tz=IST).date() - as_of.date()).days + 4)
    ttl = 60 if as_of.date() == pd.Timestamp.now(tz=IST).date() else 1800

    jobs = [(kind, K, (found.get(kind) or {}).get(float(K))) for kind in ("CE", "PE") for K in strikes]

    def one(job):
        kind, K, q = job
        # Price each contract from its OWN candles (fetched by its exact handle): the option chain's LTPs can lag.
        full = None
        if q:
            full = _live_candles(feed, q["handle"]) if at is None else _tm_candles(feed, q["handle"], min(back, 30), ttl)
        odf = full if (full is None or at is None) else _cut(full, at)
        if odf is not None and (len(odf) < 6 or odf.index[-1].date() != as_of.date()):
            odf = full = None  # no trading in this contract by then -> model
        src = "live" if odf is not None else "model"
        px = float(odf["Close"].iloc[-1]) if odf is not None else None
        k_iv = (px and magic.implied_vol(px, spot, K, T, kind)) or iv
        delta = abs(magic.bs(spot, K, T, k_iv, kind)[1])
        if odf is None:
            full = _model_candles(view, K, kind, exp, k_iv)
            odf = full if at is None else _cut(full, at)
        try:
            r = _grade(odf, kind, K, delta, idx_score, px, src == "live", now_min)
        except Exception as e:
            print(f"grade {key} {K} {kind} failed:", type(e).__name__, e)
            return None
        if at is not None:
            r["outcome"] = _outcome(_after(full, at), r["plan"], lot)
        r["source"] = src
        r["chain_ltp"] = q.get("ltp") if q else None  # kept for checking the chain against the candles
        r["symbol"] = q["symbol"] if q else f"{key} {exp.strftime('%d %b').upper()} {int(K)} {kind}"
        r["atm"] = K == atm
        r["moneyness"] = "ATM" if K == atm else ("ITM" if (K < spot) == (kind == "CE") else "OTM")
        return r

    with ThreadPoolExecutor(max_workers=8) as ex:
        rows = [r for r in ex.map(one, jobs) if r]
    if not rows:
        return None

    vols = [r["volume"] for r in rows if r["volume"]]
    med = float(np.median(vols)) if vols else 0
    for r in rows:
        thin = r["volume"] is not None and med > 0 and r["volume"] < 0.2 * med
        r["verdict"], r["why"] = _verdict(r, thin)
        r["thin"] = thin
        r["plan"]["risk_lot"] = _r(r["plan"]["risk"] * lot, 0)
        r["plan"]["reward_lot"] = _r((r["plan"]["t1"] - r["plan"]["entry"]) * lot, 0)
        r.pop("_idx_full"); r.pop("_now_min")
    rows.sort(key=lambda r: (RANK[r["verdict"]], -r["score"], abs(r["strike"] - atm)))

    n_live = sum(r["source"] == "live" for r in rows)
    bias = "CALL" if idx_score >= magic.THRESHOLD else "PUT" if idx_score <= -magic.THRESHOLD else "WAIT"
    out = {
        "key": key, "name": cfg["name"], "exchange": cfg["exchange"],
        "spot": _r(spot), "chg": _r((spot / iprev - 1) * 100), "pts": _r(spot - iprev),
        "score": round(idx_score), "bias": bias, "threshold": magic.THRESHOLD, "vix": _r(vix),
        "expiry": exp.isoformat(), "days_to_expiry": (exp - now.date()).days, "lot": lot, "atm": int(atm),
        "source": "live" if n_live else "model", "live_rows": n_live, "feed": feed.NAME if (feed and n_live) else None,
        "as_of": as_of.strftime("%H:%M"), "as_of_day": as_of.date().isoformat(),
        "window": {"first": "09:30", "last": "14:30"},
        "rows": rows, "strong": sum(r["verdict"] == "STRONG BUY" for r in rows),
        "checks": [{"name": n, "pts": p} for n, p in CHECKS],
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if at is not None:
        out["tm"] = {"date": at.date().isoformat(), "time": at.strftime("%H:%M"),
                     "strong": _tally(rows, ("STRONG BUY",)), "buys": _tally(rows, ("STRONG BUY", "BUY"))}
    return out


def scan(key="NIFTY", force=False, day=None, hhmm=None):
    """Live scan, or with day="YYYY-MM-DD" and hhmm="HH:MM" the scan as it stood then plus what happened after."""
    key = key.upper()
    if key not in magic.INDICES:
        raise KeyError(key)
    at = None
    if day and hhmm:
        at = pd.Timestamp(f"{day} {hhmm}", tz=IST)
        if at > pd.Timestamp.now(tz=IST):
            return {"error": "That time hasn't happened yet."}
    ck = (key, day, hhmm) if at is not None else key
    ttl = TTL if at is None else (60 if at.date() == pd.Timestamp.now(tz=IST).date() else 600)
    hit = _cache.get(ck)
    if hit and not force and time.time() - hit[0] < ttl:
        return hit[1]
    with _lock(ck):  # one scan at a time per view; others wait and reuse it
        hit = _cache.get(ck)
        if hit and time.time() - hit[0] < (5 if force else ttl):
            return hit[1]
        out = _scan(key, at)
        if out and not out.get("error"):
            _cache[ck] = (time.time(), out)
        return out


def market():
    status, label = market_status()
    return {"status": status, "label": label}
