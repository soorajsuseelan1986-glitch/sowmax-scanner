"""Scanner engine: data download, indicators, intraday + swing setups."""
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pandas as pd
import yfinance as yf

import feeds
import market_calendar
from universe import INDEX_TICKERS, UNIVERSES

IST = "Asia/Kolkata"

# --------------------------------------------------------------------------
# Indicators
# --------------------------------------------------------------------------

def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def macd(close, f=12, s=26, sig=9):
    line = ema(close, f) - ema(close, s)
    signal = ema(line, sig)
    return line, signal, line - signal


def adx(df, n=14):
    h, l = df["High"], df["Low"]
    up, dn = h.diff(), -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    a = atr(df, n)
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean().fillna(0), pdi, mdi


def supertrend(df, n=10, mult=3.0):
    a = atr(df, n).values
    hl2 = ((df["High"] + df["Low"]) / 2).values
    close = df["Close"].values
    ub, lb = hl2 + mult * a, hl2 - mult * a
    fub, flb = ub.copy(), lb.copy()
    st = np.zeros(len(df))
    dirn = np.ones(len(df))
    for i in range(1, len(df)):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or close[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or close[i - 1] < flb[i - 1]) else flb[i - 1]
        if dirn[i - 1] == 1:
            dirn[i] = -1 if close[i] < flb[i] else 1
        else:
            dirn[i] = 1 if close[i] > fub[i] else -1
        st[i] = flb[i] if dirn[i] == 1 else fub[i]
    st[0] = flb[0]
    return pd.Series(st, index=df.index), pd.Series(dirn, index=df.index)


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------

_yf_lock = threading.RLock()  # yf.download (bulk) is not thread-safe; run it one at a time
_scan_lock = threading.RLock()  # one scan computation at a time (charts don't wait for this)
# yf.download fetches one stock after another (~0.12 s each, about 60 s for Nifty 500), so we fetch
# each stock on its own in parallel instead. The semaphore caps requests to Yahoo across all callers.
YF_WORKERS = max(1, int(os.environ.get("YF_WORKERS", "24")))
_yf_slots = threading.BoundedSemaphore(YF_WORKERS)
_DAILY = {"1d", "5d", "1wk", "1mo", "3mo"}


# Each stock's candles are kept briefly and shared by every list and caller: Nifty 100 reuses the Nifty 50
# stocks just fetched, the time machine reuses the scan's, and two callers asking for the same stock at once
# share one download. Matters most on Groww (one call per stock under a rate limit), e.g. after a restart.
TICK_FRESH = {"1m": 30, "5m": 60, "15m": 120, "30m": 120, "60m": 300, "1d": 900, "1wk": 3600}
_tick_cache = {}  # (ticker, period, interval) -> (time, candles)
_tick_lock = threading.Lock()
_inflight = {}  # (ticker, period, interval) -> Event set when that download ends


def _download(tickers, period, interval, on_done=None, max_age=None):
    """{ticker: candles}. Reuses candles fetched in the last max_age seconds (default TICK_FRESH)."""
    age = TICK_FRESH.get(interval, 0) if max_age is None else max_age
    now = time.time()
    out, mine, others = {}, [], []
    with _tick_lock:
        for t in dict.fromkeys(tickers):
            k = (t, period, interval)
            hit = _tick_cache.get(k)
            if hit and now - hit[0] < age:
                out[t] = hit[1]
            elif k in _inflight:
                others.append((t, _inflight[k]))
            else:
                _inflight[k] = threading.Event()
                mine.append(t)
    for _ in out:
        if on_done:
            on_done()
    got = {}
    try:
        if mine:
            got = _download_fresh(mine, period, interval, on_done)
    finally:
        with _tick_lock:
            for t in mine:
                df = got.get(t)
                if df is not None and len(df):
                    _tick_cache[(t, period, interval)] = (time.time(), df)
                ev = _inflight.pop((t, period, interval), None)
                if ev:
                    ev.set()
            if len(_tick_cache) > 4000:  # drop the stale ones
                cut = time.time() - 3600
                for k in [k for k, v in _tick_cache.items() if v[0] < cut]:
                    del _tick_cache[k]
    out.update(got)
    missing = []
    for t, ev in others:  # someone else was already fetching these: wait for theirs
        ev.wait(180)
        with _tick_lock:
            hit = _tick_cache.get((t, period, interval))
        if hit:
            out[t] = hit[1]
            if on_done:
                on_done()
        else:
            missing.append(t)
    if missing:  # their download failed for these: try ourselves
        out.update(_download_fresh(missing, period, interval, on_done))
    return out


def _download_fresh(tickers, period, interval, on_done=None):
    feed = feeds.active()  # Groww when connected (thread-safe, rate-limited); Yahoo otherwise or if it fails
    if feed:
        try:
            data = feed.download(tickers, period, interval, on_done) if on_done else feed.download(tickers, period, interval)
            if data:
                return data
        except Exception as e:
            print(f"{feed.NAME} download failed, using Yahoo:", type(e).__name__, e)
    return _download_parallel(tickers, period, interval, on_done)


def _yf_one(t, period, interval):
    """One stock from Yahoo, shaped exactly like a column group of yf.download."""
    with _yf_slots:
        df = yf.Ticker(t).history(period=period, interval=interval, auto_adjust=False, actions=False)
    if df is None or df.empty or "Close" not in df:
        return None
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    if df.empty:
        return None
    idx = df.index
    if interval in _DAILY and idx.tz is not None:
        idx = idx.tz_localize(None)  # yf.download gives daily bars as plain dates; match it
    df.index = idx.tz_localize("UTC").tz_convert(IST) if idx.tz is None else idx.tz_convert(IST)
    return df


def _download_parallel(tickers, period, interval, on_done=None):
    tickers = list(dict.fromkeys(tickers))
    out = {}
    if not tickers:
        return out

    def job(t):
        try:
            return t, _yf_one(t, period, interval)
        except Exception:
            return t, None
        finally:
            if on_done:
                on_done()

    with ThreadPoolExecutor(min(YF_WORKERS, len(tickers))) as ex:
        for t, df in ex.map(job, tickers):
            if df is not None:
                out[t] = df
    missing = [t for t in tickers if t not in out]
    if missing:  # one more go for the ones that failed, the old (bulk) way
        try:
            with _yf_lock:
                out.update(_download_unlocked(missing, period, interval))
        except Exception as e:
            print("Yahoo retry failed:", type(e).__name__, e)
    return out


def data_source():
    return feeds.name()


def _download_unlocked(tickers, period, interval):
    raw = yf.download(tickers, period=period, interval=interval, group_by="ticker",
                      auto_adjust=False, progress=False, threads=True)
    out = {}
    for t in tickers:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        if df.empty:
            continue
        idx = df.index
        df.index = idx.tz_localize("UTC").tz_convert(IST) if idx.tz is None else idx.tz_convert(IST)
        out[t] = df
    return out


def market_status():
    now = pd.Timestamp.now(tz=IST)
    pre_t = now.replace(hour=9, minute=0, second=0, microsecond=0)
    open_t = now.replace(hour=9, minute=15, second=0, microsecond=0)
    close_t = now.replace(hour=15, minute=30, second=0, microsecond=0)
    if now.weekday() >= 5:
        return "closed", "Weekend"
    if market_calendar.is_holiday(now.date()):
        return "closed", "Market holiday"
    if now < pre_t:
        return "closed", "Market closed"
    if now < open_t:
        return "pre", "Pre-open"
    if now > close_t:
        return "closed", "Market closed"
    return "open", "Market open"


def session_fraction():
    """Share of today's 09:15-15:30 session that has passed (1.0 outside market hours)."""
    if market_status()[0] != "open":
        return 1.0
    now = pd.Timestamp.now(tz=IST)
    mins = (now - now.replace(hour=9, minute=15, second=0, microsecond=0)).total_seconds() / 60
    return min(1.0, max(mins / 375, 0.05))


def _r(x, d=2):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(float(x), d)


def _signal(score, max_score):
    pct = score / max_score
    if pct >= 0.6:
        return "Strong Buy"
    if pct >= 0.25:
        return "Buy"
    if pct <= -0.6:
        return "Strong Sell"
    if pct <= -0.25:
        return "Sell"
    return "Neutral"


# --------------------------------------------------------------------------
# Intraday scan (5-minute candles)
# --------------------------------------------------------------------------

# Smallest intraday stop, as % of price. Tighter stops sit inside normal 5-min noise and costs eat
# a big share of the risk; the backtest (time machine → Backtest) compares widths. Env: MIN_STOP_PCT.
MIN_STOP_PCT = float(os.environ.get("MIN_STOP_PCT", "0.6"))
REWARD_RISK = 2.0  # target = 2 × the risk


def intraday_plan(ltp, score, st, st_dir, a, min_stop=None):
    """Entry / stop / target for an intraday signal (None if no side)."""
    if not score:
        return None, None
    side = 1 if score > 0 else -1
    if st_dir == side:  # Supertrend on our side: stop just beyond it (0.5–2.5 ATR away)
        dist = min(max(abs(ltp - st), 0.5 * a), 2.5 * a)
    else:
        dist = 1.5 * a
    m = MIN_STOP_PCT if min_stop is None else min_stop
    dist = max(dist, ltp * m / 100)
    return ltp - side * dist, ltp + side * REWARD_RISK * dist


# A+ setup: the filters that turned the intraday signals from losing to winning in a 60-day backtest
# (Nifty 100, Sep–Dec 2026: every first signal -0.12R a trade; A+ only +0.12R, positive in both halves
# of the period and for small changes to each threshold). Strongest single filter: trade WITH Nifty.
# A+ trades use a closer 1.5R target: 32% reach it (vs 19% at 2R) for the same profit per trade.
NIFTY = "^NSEI"
APLUS = {"score": 5, "rvol": 1.5, "nifty": 4, "from": "10:00", "to": "13:00", "vwap_atr": 2.0, "rr": 1.5}
APLUS_TAG = "A+ Setup"
RVOL_DAYS = 4  # relative volume compares with this many previous days


def nifty_score(df):
    """Nifty 50's own score on the same six checks (-6..+6), or None without data."""
    if df is None or not len(df):
        return None
    r = scan_intraday_one("NIFTY", df)
    return r["score"] if r else None


def aplus_check(score, rvol, nifty, at, ext=None):
    """The A+ checklist for one signal: [{label, ok, detail}]. A+ = every item ok.
    ext: how far price has run from VWAP in its direction, in ATRs (5-min)."""
    side = 1 if score > 0 else -1 if score < 0 else 0
    a = APLUS
    items = [
        {"label": "Strong signal", "ok": abs(score) >= a["score"],
         "detail": f"{abs(score)} of 6 checks agree (need {a['score']}+)"},
        {"label": "Nifty agrees", "ok": bool(side) and nifty is not None and nifty * side >= a["nifty"],
         "detail": "no Nifty data" if nifty is None else
                   f"Nifty scores {nifty:+d} (need {'+' if side >= 0 else '−'}{a['nifty']} or {'more' if side >= 0 else 'less'})"},
        {"label": "Volume", "ok": rvol is not None and rvol >= a["rvol"],
         "detail": f"{rvol:.2f}× usual (need {a['rvol']}×+)" if rvol is not None else "no volume history"},
        {"label": "Time of day", "ok": at is not None and a["from"] <= at <= a["to"],
         "detail": f"{at} (A+ window {a['from']}–{a['to']}; 09:15–10:00 and after 13:00 lost money)"},
        {"label": "Not chasing", "ok": ext is not None and ext <= a["vwap_atr"],
         "detail": "no VWAP" if ext is None else
                   f"{ext:.1f} ATR from VWAP (need {a['vwap_atr']:g} or less; stretched moves hit the target less)"},
    ]
    for c in items:
        c["ok"] = bool(c["ok"])  # plain bool: numpy's doesn't go into JSON
    return items


class IntradayFrame:
    """Every intraday number for every 5-min candle of the LAST day in some candles, worked out once.

    All of it is causal (a candle's values only use candles up to it), so the row for a candle is exactly
    what scanning only the candles up to it would give. The time machine and the backtest read any time of
    the day from one frame instead of re-scanning the stock for every time."""

    def __init__(self, df):
        self.ok = False
        if len(df) < 2:
            return
        dates = np.asarray(df.index.date)
        days = sorted(set(dates))
        if len(days) < 2:
            return
        wdays = days[-(RVOL_DAYS + 1):]  # Groww sends ~8 days: use the last 5, like Yahoo and the backtest
        inw = dates >= wdays[0]
        offset = int((~inw).sum())  # candles before the window (only for the 30-candle minimum)
        w = df[inw]
        wd = dates[inw]
        close = w["Close"]
        e9, e21 = ema(close, 9).values, ema(close, 21).values
        rs, a = rsi(close).values, atr(w).values
        st, sd = supertrend(w, 10, 3)
        st, sd = st.values, sd.values
        e = e9 - e21
        idx = np.arange(len(w))
        e0 = e[np.maximum(idx - 5, 0)]  # EMA gap 5 candles back (or the first candle)
        sd_ser = pd.Series(sd)
        flip = (sd_ser.rolling(6, min_periods=1).max() != sd_ser.rolling(6, min_periods=1).min()).values

        today, prev = wdays[-1], wdays[-2]
        tm, pm = wd == today, wd == prev
        t = w[tm]
        o, h, l, c, v = (t[k].values.astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
        n = np.arange(1, len(t) + 1)  # candles so far today
        tp = (h + l + c) / 3
        cv = np.cumsum(v)
        with np.errstate(divide="ignore", invalid="ignore"):
            vw = np.cumsum(tp * v) / np.where(cv == 0, np.nan, cv)
        vw = np.where(np.isnan(vw), tp, vw)
        k3 = min(3, len(t))
        orh = np.concatenate([np.maximum.accumulate(h[:k3]), np.full(len(t) - k3, h[:k3].max())])
        orl = np.concatenate([np.minimum.accumulate(l[:k3]), np.full(len(t) - k3, l[:k3].min())])
        pdf = w[pm]
        pdh, pdl, pdc = pdf["High"].max(), pdf["Low"].min(), pdf["Close"].iloc[-1]
        # relative volume: today's volume so far vs the average of the RVOL_DAYS days before, up to the same
        # candle count. Fixed at 4 whatever the feed sends (Yahoo "5d" = 5 trading days, Groww ~8): the A+
        # rules were tested against 4, and more days let one heavy day hide a real surge.
        prior = []
        for d in wdays[:-1][-RVOL_DAYS:]:
            pc = np.cumsum(w["Volume"].values[wd == d].astype(float))
            prior.append(pc[np.minimum(n, len(pc)) - 1])
        if prior:
            P = np.array(prior)
            Pm = np.where(P > 0, P, np.nan)
            cnt = (P > 0).sum(axis=0)
            with np.errstate(invalid="ignore", divide="ignore"):
                rvol = np.where(cnt > 0, cv / np.nanmean(np.where(cnt > 0, Pm, 1.0), axis=0), np.nan)
        else:
            rvol = np.full(len(t), np.nan)

        ti = np.where(tm)[0]  # today's rows inside the window
        sg = lambda bull, bear: np.where(bull, 1, np.where(bear, -1, 0))
        self.v = {  # per check: +1 / -1 / 0
            "VWAP": sg(c > vw, c < vw), "EMA 9/21": sg(e9[ti] > e21[ti], e9[ti] < e21[ti]),
            "Supertrend": sg(sd[ti] == 1, sd[ti] == -1), "RSI": sg(rs[ti] > 55, rs[ti] < 45),
            "Opening range": sg(c > orh, c < orl), "Prev day H/L": sg(c > pdh, c < pdl)}
        self.score = sum(self.v.values())
        self.sig = [_signal(x, 6) for x in self.score]
        run = np.zeros(len(t), dtype=int)  # first candle of the current signal's run
        for i in range(1, len(t)):
            run[i] = run[i - 1] if self.sig[i] == self.sig[i - 1] else i
        self.run = run
        self.index = t.index
        self.pos = offset + ti + 1  # candles up to here, counting the ones before the window
        self.o, self.h, self.l, self.c = o, h, l, c
        self.dhigh, self.dlow = np.maximum.accumulate(h), np.minimum.accumulate(l)
        self.vw, self.orh, self.orl, self.n, self.rvol = vw, orh, orl, n, rvol
        self.e9, self.e21, self.rsi, self.atr, self.st, self.sd = e9[ti], e21[ti], rs[ti], a[ti], st[ti], sd[ti]
        self.e0, self.e, self.flip = e0[ti], e[ti], flip[ti]
        self.pdh, self.pdl, self.pdc = pdh, pdl, pdc
        self.today = today
        self.ok = len(t) > 0

    def row_for(self, cutoff):
        """Row of the last candle finished by cutoff (a Timestamp), or None if none today yet."""
        k = int(np.searchsorted(self.index + pd.Timedelta(minutes=5), cutoff, side="right")) - 1
        return k if k >= 0 else None


def intraday_at(sym, F, i, min_stop=None, nifty=None):
    """The intraday scan result for candle i of an IntradayFrame (what scan_intraday_one gives for the
    candles up to it). nifty: Nifty's score at the same candle, for the A+ check."""
    if F is None or not F.ok or i is None or F.pos[i] < 30:
        return None
    ltp, vwap = float(F.c[i]), float(F.vw[i])
    e9, e21, r, a, st, sd = float(F.e9[i]), float(F.e21[i]), float(F.rsi[i]), float(F.atr[i]), float(F.st[i]), float(F.sd[i])
    orh, orl, pdh, pdl, pdc = float(F.orh[i]), float(F.orl[i]), float(F.pdh), float(F.pdl), float(F.pdc)
    n = int(F.n[i])
    rvol = None if np.isnan(F.rvol[i]) else float(F.rvol[i])
    day_open, day_high, day_low = float(F.o[0]), float(F.dhigh[i]), float(F.dlow[i])
    details = {
        "VWAP": f"LTP {'above' if ltp > vwap else 'below'} VWAP {vwap:.2f}",
        "EMA 9/21": f"EMA9 {e9:.2f} vs EMA21 {e21:.2f}",
        "Supertrend": f"{'Green' if sd == 1 else 'Red'} @ {st:.2f}",
        "RSI": f"RSI(14) {r:.1f}",
        "Opening range": f"15-min range {orl:.2f} – {orh:.2f}",
        "Prev day H/L": f"PDH {pdh:.2f} / PDL {pdl:.2f}",
    }
    checks = [{"label": k, "v": int(F.v[k][i]), "detail": details[k]} for k in details]
    score = int(F.score[i])
    max_score = len(checks)

    tags = []
    if ltp > orh and n > 3:
        tags.append("ORB Breakout")
    if ltp < orl and n > 3:
        tags.append("ORB Breakdown")
    if ltp > pdh:
        tags.append("PDH Breakout")
    if ltp < pdl:
        tags.append("PDL Breakdown")
    if F.flip[i]:
        tags.append("Supertrend Flip " + ("↑" if sd == 1 else "↓"))
    if F.e0[i] < 0 and F.e[i] > 0:
        tags.append("EMA Bull Cross")
    if F.e0[i] > 0 and F.e[i] < 0:
        tags.append("EMA Bear Cross")
    if rvol and rvol >= 1.5:
        tags.append("Volume Surge")
    if abs(day_open - day_low) / ltp < 0.001 and ltp > day_open:
        tags.append("Open = Low")
    if abs(day_open - day_high) / ltp < 0.001 and ltp < day_open:
        tags.append("Open = High")
    gap = (day_open - pdc) / pdc * 100
    if gap > 1:
        tags.append("Gap Up")
    if gap < -1:
        tags.append("Gap Down")

    sl, tgt = intraday_plan(ltp, score, st, sd, a, min_stop)
    now = pd.Timestamp.now(tz=IST)
    k = int(F.run[i])  # when did the current signal start today?
    since = min(F.index[k] + pd.Timedelta(minutes=5), now).strftime("%H:%M")  # a candle still forming: "now"
    since_bars, before = i - k + 1, (F.sig[k - 1] if k > 0 else None)

    at = min(F.index[i] + pd.Timedelta(minutes=5), now).strftime("%H:%M")  # end of the candle
    side = 1 if score > 0 else -1
    ext = (ltp - vwap) * side / a if a else None
    aplus = aplus_check(score, rvol, nifty, at, ext) if score else []
    is_aplus = bool(aplus) and all(c["ok"] for c in aplus)
    rr = REWARD_RISK
    if is_aplus:
        tags.insert(0, APLUS_TAG)
        rr = APLUS["rr"]
        tgt = ltp + side * rr * abs(ltp - sl)  # closer target for A+: hit far more often

    return {
        "aplus": is_aplus, "aplus_checks": aplus, "rr": rr,
        "symbol": sym, "ltp": _r(ltp), "chg": _r((ltp - pdc) / pdc * 100),
        "open": _r(day_open), "high": _r(day_high), "low": _r(day_low), "prev_close": _r(pdc),
        "vwap": _r(vwap), "rsi": _r(r, 1), "rvol": _r(rvol),
        "score": score, "max_score": max_score, "signal": _signal(score, max_score),
        "tags": tags, "checks": checks,
        "entry": _r(ltp) if sl else None, "sl": _r(sl), "target": _r(tgt),
        "trend": "Up" if sd == 1 else "Down",
        "since": since, "since_bars": since_bars, "since_from": before,  # current signal held since this candle
    }


def scan_intraday_one(sym, df, min_stop=None, nifty=None):
    """Intraday scan of one stock at its latest candle. nifty: Nifty's score then (nifty_score), for A+."""
    if len(df) < 30:
        return None
    F = IntradayFrame(df)
    return intraday_at(sym, F, len(F.index) - 1, min_stop, nifty) if F.ok else None


# --------------------------------------------------------------------------
# Swing scan (daily candles)
# --------------------------------------------------------------------------

def scan_swing_one(sym, df):
    if len(df) < 60:
        return None
    df = df.copy()
    c = df["Close"]
    df["e20"], df["e50"], df["e200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    df["rsi"] = rsi(c)
    df["atr"] = atr(df)
    df["macd"], df["macds"], df["macdh"] = macd(c)
    df["adx"], df["pdi"], df["mdi"] = adx(df)
    df["vavg"] = df["Volume"].rolling(20).mean().shift()  # the 20 days before this candle
    df["hh20"] = df["High"].rolling(20).max().shift()
    df["ll20"] = df["Low"].rolling(20).min().shift()

    last, prev = df.iloc[-1], df.iloc[-2]
    ltp = last["Close"]
    hi52 = df["High"].iloc[-252:].max()
    lo52 = df["Low"].iloc[-252:].min()
    # today's candle is still forming during market hours: compare its volume with the same share of a normal day
    live_day = df.index[-1].date() == pd.Timestamp.now(tz=IST).date()
    frac = session_fraction() if live_day else 1.0
    vol_ratio = last["Volume"] / (last["vavg"] * frac) if last["vavg"] else None
    chg_1w = (ltp / c.iloc[-6] - 1) * 100 if len(c) > 6 else None
    chg_1m = (ltp / c.iloc[-22] - 1) * 100 if len(c) > 22 else None

    checks = []

    def chk(label, bull, bear, detail):
        checks.append({"label": label, "v": 1 if bull else (-1 if bear else 0), "detail": detail})

    chk("Price vs EMA 20", ltp > last["e20"], ltp < last["e20"], f"EMA20 {last['e20']:.2f}")
    chk("EMA 20/50", last["e20"] > last["e50"], last["e20"] < last["e50"],
        f"EMA20 {last['e20']:.2f} vs EMA50 {last['e50']:.2f}")
    chk("EMA 50/200", last["e50"] > last["e200"], last["e50"] < last["e200"],
        f"EMA50 {last['e50']:.2f} vs EMA200 {last['e200']:.2f}")
    chk("MACD", last["macd"] > last["macds"], last["macd"] < last["macds"],
        f"MACD {last['macd']:.2f} / Signal {last['macds']:.2f}")
    chk("RSI", 50 < last["rsi"] < 75, last["rsi"] < 45, f"RSI(14) {last['rsi']:.1f}")
    chk("ADX / DI", last["adx"] > 20 and last["pdi"] > last["mdi"], last["adx"] > 20 and last["mdi"] > last["pdi"],
        f"ADX {last['adx']:.1f}, +DI {last['pdi']:.1f}, −DI {last['mdi']:.1f}")

    score = sum(x["v"] for x in checks)
    max_score = len(checks)

    tags = []
    uptrend = ltp > last["e50"] > last["e200"]
    downtrend = ltp < last["e50"] < last["e200"]
    if ltp > last["hh20"] and vol_ratio and vol_ratio > 1.3:
        tags.append("20D Breakout + Vol")
    elif ltp > last["hh20"]:
        tags.append("20D Breakout")
    if ltp < last["ll20"]:
        tags.append("20D Breakdown")
    recent_low = df["Low"].iloc[-3:].min()
    if uptrend and recent_low <= last["e20"] * 1.015 and ltp > last["e20"] and 40 <= last["rsi"] <= 60:
        tags.append("Pullback to EMA20")
    hist = df["macdh"].iloc[-4:]
    if hist.iloc[0] < 0 < hist.iloc[-1]:
        tags.append("MACD Bull Cross")
    if hist.iloc[0] > 0 > hist.iloc[-1]:
        tags.append("MACD Bear Cross")
    gx = (df["e50"] - df["e200"]).iloc[-10:]
    if gx.iloc[0] < 0 < gx.iloc[-1]:
        tags.append("Golden Cross")
    if gx.iloc[0] > 0 > gx.iloc[-1]:
        tags.append("Death Cross")
    if ltp >= hi52 * 0.97:
        tags.append("Near 52W High")
    if ltp <= lo52 * 1.03:
        tags.append("Near 52W Low")
    if prev["rsi"] < 30 <= last["rsi"]:
        tags.append("RSI Oversold Bounce")
    if last["rsi"] > 75:
        tags.append("Overbought")
    rng = (df["High"] - df["Low"]).iloc[-7:]
    if rng.iloc[-1] == rng.min():
        tags.append("NR7 (Squeeze)")
    if uptrend:
        tags.append("Uptrend")
    if downtrend:
        tags.append("Downtrend")

    a = last["atr"]
    if score > 0:
        swing_low = df["Low"].iloc[-10:].min()
        sl = max(min(swing_low, ltp - a), ltp - 3 * a)
        tgt = ltp + 2 * (ltp - sl)
    elif score < 0:
        swing_high = df["High"].iloc[-10:].max()
        sl = min(max(swing_high, ltp + a), ltp + 3 * a)
        tgt = ltp - 2 * (sl - ltp)
    else:
        sl = tgt = None

    return {
        "symbol": sym, "ltp": _r(ltp), "chg": _r((ltp / prev["Close"] - 1) * 100),
        "chg_1w": _r(chg_1w), "chg_1m": _r(chg_1m),
        "rsi": _r(last["rsi"], 1), "adx": _r(last["adx"], 1), "rvol": _r(vol_ratio),
        "hi52": _r(hi52), "lo52": _r(lo52), "from_hi52": _r((ltp / hi52 - 1) * 100),
        "score": score, "max_score": max_score, "signal": _signal(score, max_score),
        "tags": tags, "checks": checks,
        "entry": _r(ltp) if sl else None, "sl": _r(sl), "target": _r(tgt),
        "trend": "Up" if uptrend else ("Down" if downtrend else "Sideways"),
    }


def scan_smc_one(sym, df):
    import smc  # imported here: smc uses helpers from this module
    return smc.scan_smc_one(sym, df)


def scan_explode_one(sym, df, market=None):
    import explode  # imported here: explode uses helpers from this module
    return explode.scan_explode_one(sym, df, market)


def scan_smclib_one(sym, df):
    """SMC tab with the open-source smart-money-concepts library as the engine (smc_lib.py)."""
    import smc
    import smc_lib
    return smc.scan_smc_one(sym, df, engine=smc_lib)


def scan_reversal_one(sym, df):
    import reversal  # imported here: reversal uses helpers from this module
    return reversal.scan_reversal_one(sym, df)


# --------------------------------------------------------------------------
# Cached scan runner
# --------------------------------------------------------------------------

_cache = {}
_lock = threading.Lock()
CACHE_TTL = {"intraday": 60, "swing": 900, "smc": 120, "smclib": 120, "reversal": 900, "explode": 900}
MAX_STALE = {"intraday": 20 * 60, "swing": 6 * 3600, "smc": 30 * 60, "smclib": 30 * 60, "reversal": 6 * 3600, "explode": 6 * 3600}  # older than this -> make the user wait for fresh data
BIG_UNIVERSE, BIG_TTL_FACTOR = 150, 5  # e.g. Nifty 500: refresh 5x less often so it doesn't hog the server
_refreshing = set()
_raw_cache = {}  # (mode, universe) -> (time, {ticker: candles}) from the last scan
CONFIG = {"intraday": ("5d", "5m", scan_intraday_one), "swing": ("2y", "1d", scan_swing_one),
          "smc": ("60d", "15m", scan_smc_one), "smclib": ("60d", "15m", scan_smclib_one),
          "reversal": ("2y", "1d", scan_reversal_one), "explode": ("2y", "1d", scan_explode_one)}
# same candles: reuse the other scan's download (Swing / Reversal: daily; the two SMC engines: 15-min)
SHARE_DATA = {"reversal": "swing", "swing": "reversal", "smc": "smclib", "smclib": "smc", "explode": "swing"}


# Scan progress for the "scanning…" pop-up: key -> {state, since, done, total, expected, phase}
_progress = {}
_last_elapsed = {}  # key -> seconds the last scan took, for the time-remaining estimate
SEC_PER_STOCK = {"intraday": 0.04, "swing": 0.04, "smc": 0.05, "smclib": 0.08, "reversal": 0.04, "explode": 0.04, "backtest": 1.0}  # first-scan guess; real times replace it


def _expected(mode, universe):
    key = (mode, universe)
    n = len(UNIVERSES[universe]["symbols"])
    if mode == "backtest":
        n = min(n, 100)
    return _last_elapsed.get(key) or round(2 + n * SEC_PER_STOCK.get(mode, 0.18), 1)


def progress(mode, universe):
    """What the pop-up shows while a scan of (mode, universe) is being computed."""
    key = (mode, universe)
    with _lock:
        p = dict(_progress.get(key) or {})
        busy = [f"{m} · {UNIVERSES[u]['name']}" for (m, u), q in _progress.items() if q.get("state") == "running" and (m, u) != key]
    if not p:
        return {"state": "idle"}
    now = time.time()
    p["elapsed"] = round(now - p["since"], 1)
    if p["state"] == "running":
        by_time = p["expected"] - (now - p["started"])
        if p.get("done") and p.get("phase") in ("download", "backtest"):  # live count: extrapolate
            rate = (now - p["started"]) / p["done"]
            by_count = rate * (p["total"] - p["done"]) + 1.5
            p["remaining"] = round(max(0, min(by_count, max(by_time, by_count * 0.5))), 0)
        else:
            p["remaining"] = round(max(0, by_time), 0)
    else:
        p["remaining"] = None
        p["busy_with"] = busy
    return p


def tracked_download(key, tickers, period, interval, max_age=None):
    """_download that reports progress under key = (mode, universe) for the pop-up."""
    mode, universe = key
    t0 = time.time()
    with _lock:
        prev = _progress.get(key) or {}
        _progress[key] = {"state": "running", "since": prev.get("since", t0), "started": t0, "done": 0,
                          "total": len(tickers), "expected": _expected(mode, universe), "phase": "download"}

    def tick():
        with _lock:
            if key in _progress:
                _progress[key]["done"] += 1

    data = _download(tickers, period, interval, on_done=tick, max_age=max_age)
    with _lock:
        if key in _progress:
            _progress[key].update(phase="analyse", done=len(tickers))
    return data


def prefetch(mode, universe):
    """Download a scan's candles into the shared cache without taking the scan lock."""
    period, interval, _ = CONFIG[mode]
    tickers = [s + ".NS" for s in UNIVERSES[universe]["symbols"]] + ([NIFTY] if mode in ("intraday", "explode") else [])
    _download(tickers, period, interval)


def run_scan(mode, universe="nifty50", force=False):
    key = (mode, universe)
    with _lock:
        hit = _cache.get(key)
        if hit and not force:
            age = time.time() - hit["ts"]
            big = len(UNIVERSES[universe]["symbols"]) > BIG_UNIVERSE
            if age < CACHE_TTL[mode] * (BIG_TTL_FACTOR if big else 1):
                return hit["data"]
            if age < MAX_STALE[mode]:  # answer instantly with the last result, refresh in the background
                if key not in _refreshing:
                    _refreshing.add(key)
                    threading.Thread(target=_bg_refresh, args=(mode, universe, key), daemon=True).start()
                return {**hit["data"], "stale": True}

    with _lock:
        if _progress.get(key, {}).get("state") != "running":
            _progress[key] = {"state": "waiting", "since": time.time(), "done": 0,
                              "total": len(UNIVERSES[universe]["symbols"]), "expected": _expected(mode, universe)}
    try:
        with _scan_lock:  # one scan at a time; a request that waited gets the fresh cached result
            with _lock:
                hit = _cache.get(key)
                if hit and time.time() - hit["ts"] < 5:
                    return hit["data"]
            return _compute_scan(mode, universe, key, fresh=force)
    finally:
        with _lock:
            _progress.pop(key, None)


def _bg_refresh(mode, universe, key):
    try:
        _bg_compute(mode, universe, key)
    finally:
        with _lock:
            _progress.pop(key, None)


def _bg_compute(mode, universe, key):
    try:
        with feeds.background(), _scan_lock:
            _compute_scan(mode, universe, key)
    except Exception as e:
        print(f"background {mode} refresh failed:", e)
    finally:
        with _lock:
            _refreshing.discard(key)


def _compute_scan(mode, universe, key, fresh=False):
    period, interval, fn = CONFIG[mode]
    symbols = UNIVERSES[universe]["symbols"]
    tickers = [s + ".NS" for s in symbols]
    if mode in ("intraday", "explode"):
        tickers.append(NIFTY)  # intraday: the A+ check (does the market agree?); explode: market trend + relative strength
    t0 = time.time()
    with _lock:
        other = _raw_cache.get((SHARE_DATA.get(mode), universe))
    if other and time.time() - other[0] < CACHE_TTL[mode]:
        data = other[1]  # Swing and Reversal read the same daily candles: no second download
        if mode == "explode" and NIFTY not in data:  # the shared swing candles don't include Nifty
            data = {**data, NIFTY: _download([NIFTY], period, interval).get(NIFTY)}
    else:
        data = tracked_download(key, tickers, period, interval, max_age=5 if fresh else None)  # Scan now: new candles
    with _lock:
        _raw_cache[key] = (time.time(), data)  # the intraday "time machine" reuses these candles
    # A symbol whose last candle is older than everyone else's has stopped updating (renamed,
    # suspended, bad feed). Leave it out rather than show old prices as if they were current.
    # stocks only: an index (Nifty, added for intraday / explode) can be a day ahead of the stocks' daily candles
    latest = max((df.index[-1].date() for t, df in data.items() if t != NIFTY and df is not None and len(df)), default=None)
    results, failed, outdated = [], [], []
    extra = {}
    if mode == "intraday":
        try:
            extra["nifty"] = nifty_score(data.get(NIFTY))
        except Exception as e:  # no A+ flags then, but the scan still works
            print("nifty score failed:", e)
    if mode == "explode":
        import explode
        extra["market"] = explode.market(data.get(NIFTY))
    for s, t in zip(symbols, tickers):
        df = data.get(t)
        if df is not None and len(df) and df.index[-1].date() < latest:
            outdated.append(f"{s} (last {df.index[-1].strftime('%d %b')})")
            continue
        try:
            r = fn(s, df, **extra) if df is not None else None
        except Exception as e:  # keep the scan alive if one symbol misbehaves
            print(f"[{mode}] {s}: {e}")
            r = None
        (results.append(r) if r else failed.append(s))

    if mode == "reversal":  # how healthy is the business behind the fall?
        try:
            import fundamentals
            for r in results:
                r["fund"] = fundamentals.score(r["symbol"])
                if r["fund"]:
                    r["tags"].append(f"{r['fund']['grade']} fundamentals")
            fundamentals.refresh_later([r["symbol"] for r in results])
        except Exception as e:  # the scan must not fail because of the fundamentals
            print("fundamentals failed:", e)

    status, label = market_status()
    look = None
    if mode == "intraday":
        try:
            import outlook
            look = outlook.compute(results)
        except Exception as e:  # the scan must not fail because of the outlook
            print("outlook failed:", e)
    payload = {
        "outlook": look,
        "mode": mode, "universe": universe, "universe_name": UNIVERSES[universe]["name"],
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "elapsed": round(time.time() - t0, 1), "source": data_source(),
        "market": {"status": status, "label": label},
        "indices": get_indices(),
        "results": results, "failed": failed, "outdated": outdated,
        "market_filter": {k: v for k, v in extra["market"].items() if k != "close"} if mode == "explode" else None,
        "nifty_score": extra.get("nifty"), "aplus_rules": APLUS if mode == "intraday" else None,
        # swing signals use today's unfinished daily candle while the market is open
        "provisional": mode in ("swing", "reversal", "explode") and status == "open",
        "ai_review": mode == "intraday" and bool(os.environ.get("ANTHROPIC_API_KEY")),  # Ask Claude button in the drawer
    }
    if mode == "intraday":
        payload.update(_tm_info(data))
    with _lock:
        _cache[key] = {"ts": time.time(), "data": payload}
        _last_elapsed[key] = round(time.time() - t0, 1)
    return payload


def _tm_info(data):
    """For the time machine bar on the live scan: the candle time the scan is 'as at', and the days it can replay."""
    frames = [df for df in data.values() if df is not None and len(df)]
    if not frames:
        return {}
    now = pd.Timestamp.now(tz=IST)
    last = max(df.index[-1] for df in frames) + pd.Timedelta(minutes=5)  # end of the newest candle
    days = sorted({d for df in frames for d in df.index.date})
    return {"as_of": min(last, now).strftime("%H:%M"), "as_of_day": min(last, now).date().isoformat(),
            "tm_days": [d.isoformat() for d in days[1:]]}  # the first day only serves as "yesterday"


_idx_cache = {"ts": 0, "data": []}


def get_indices():
    if time.time() - _idx_cache["ts"] < 60:
        return _idx_cache["data"]
    out = []
    try:
        data = _download(list(INDEX_TICKERS.values()), "5d", "5m", max_age=10)  # own 60 s cache above
        for name, t in INDEX_TICKERS.items():
            df = data.get(t)
            if df is None or df.empty:
                continue
            dates = df.index.date
            days = sorted(set(dates))
            if len(days) < 2:
                continue
            today = df[dates == days[-1]]["Close"]
            prev = df[dates == days[-2]]["Close"].iloc[-1]
            l = today.iloc[-1]
            step = max(1, len(today) // 60)
            out.append({"name": name, "ltp": _r(l), "chg": _r((l / prev - 1) * 100), "pts": _r(l - prev),
                        "prev": _r(prev), "spark": [_r(v) for v in today.values[::step]] + [_r(l)]})
    except Exception as e:
        print("index fetch failed:", e)
    if out:
        _idx_cache.update(ts=time.time(), data=out)
    return out


# timeframe -> (yahoo interval, period, label, intraday?)
TIMEFRAMES = {
    "1m": ("1m", "5d", "1 min", True),
    "5m": ("5m", "1mo", "5 min", True),
    "15m": ("15m", "60d", "15 min", True),
    "30m": ("30m", "60d", "30 min", True),
    "1h": ("60m", "1y", "1 hour", True),
    "1d": ("1d", "5y", "Daily", False),
    "1wk": ("1wk", "10y", "Weekly", False),
}


def _series(ts, s, d=2, gaps=False):
    if gaps:  # whitespace points break the line instead of bridging across NaNs
        return [{"time": t, "value": _r(v, d)} if _r(v, d) is not None else {"time": t} for t, v in zip(ts, s.values)]
    return [{"time": t, "value": _r(v, d)} for t, v in zip(ts, s.values) if _r(v, d) is not None]


_chart_cache = {}
_chart_lock = threading.Lock()


def chart_data(symbol, tf="1d", engine=None):
    """Chart payload, cached briefly (30 s intraday, 5 min daily/weekly) so reopening a chart is instant.
    engine="lib": the SMC layer comes from the smart-money-concepts library instead of smc.py."""
    from universe import chart_ticker
    if tf not in TIMEFRAMES:
        tf = "1d"
    symbol = chart_ticker(symbol)[0]
    engine = "lib" if engine == "lib" else None
    key, ttl = (symbol, tf, engine), (30 if TIMEFRAMES[tf][3] else 300)
    with _chart_lock:
        hit = _chart_cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    data = _chart_data(symbol, tf, engine)
    if data:
        with _chart_lock:
            if len(_chart_cache) > 300:  # keep memory bounded
                _chart_cache.clear()
            _chart_cache[key] = (time.time(), data)
    return data


_df_cache = {}  # (symbol, tf) -> (time, candles) so the SMC report reuses the chart's download


def _chart_frame(symbol, tf, max_age=30):
    from universe import chart_ticker
    interval, period, _, _ = TIMEFRAMES[tf]
    symbol, t = chart_ticker(symbol)
    hit = _df_cache.get((symbol, tf))
    if hit and time.time() - hit[0] < max_age:
        return symbol, hit[1]
    df = _download([t], period, interval, max_age=max_age).get(t)
    if df is not None and not df.empty:
        if len(_df_cache) > 100:
            _df_cache.clear()
        _df_cache[(symbol, tf)] = (time.time(), df)
    return symbol, df


def smc_report(symbol, tf="15m"):
    """Run the SMC engine on one chart (Chart tab's SMC button)."""
    import smc
    if tf not in TIMEFRAMES:
        tf = "15m"
    symbol, df = _chart_frame(symbol, tf)
    if df is None or df.empty:
        return None
    r = smc.scan_smc_one(symbol, df, tf)
    if r:
        r.update(tf=tf, tf_label=TIMEFRAMES[tf][2], bars=len(df),
                 updated=datetime.now().astimezone().isoformat(timespec="seconds"))
    return r


def _chart_data(symbol, tf, engine=None):
    interval, period, label, intraday = TIMEFRAMES[tf]
    symbol, df = _chart_frame(symbol, tf, max_age=5)
    if df is None or df.empty:
        return None
    ts = [int(i.timestamp()) + 19800 for i in df.index]  # shift so the chart axis shows IST wall-clock time
    c = df["Close"]
    candles = [{"time": t_, "open": _r(o), "high": _r(h), "low": _r(l), "close": _r(cl)}
               for t_, o, h, l, cl in zip(ts, df["Open"], df["High"], df["Low"], c)]
    vol = [{"time": t_, "value": float(v), "up": bool(cl >= o)}
           for t_, v, o, cl in zip(ts, df["Volume"], df["Open"], c)]

    overlays = {}
    if intraday:
        overlays["EMA 9"] = _series(ts, ema(c, 9))
        overlays["EMA 21"] = _series(ts, ema(c, 21))
        g = pd.Series(df.index.date, index=df.index)
        tp = (df["High"] + df["Low"] + c) / 3
        if tf != "1h":
            overlays["VWAP"] = _series(ts, (tp * df["Volume"]).groupby(g).cumsum() /
                                       df["Volume"].groupby(g).cumsum().replace(0, np.nan))
    else:
        overlays["EMA 20"] = _series(ts, ema(c, 20))
        overlays["EMA 50"] = _series(ts, ema(c, 50))
        overlays["EMA 200"] = _series(ts, ema(c, 200))
    st, sd = supertrend(df, 10, 3)
    overlays["Supertrend"] = [{"time": t_, "value": _r(v), "up": bool(dd == 1)}
                              for t_, v, dd in zip(ts[10:], st.values[10:], sd.values[10:])]
    mid = c.rolling(20).mean()
    sd20 = c.rolling(20).std()
    overlays["BB upper"] = _series(ts, mid + 2 * sd20)
    overlays["BB mid"] = _series(ts, mid)
    overlays["BB lower"] = _series(ts, mid - 2 * sd20)

    m, ms, mh = macd(c)
    osc = {
        "rsi": _series(ts, rsi(c), 1),
        "macd": _series(ts, m), "macd_signal": _series(ts, ms),
        "macd_hist": [{"time": t_, "value": _r(v)} for t_, v in zip(ts, mh.values) if _r(v) is not None],
    }

    # Supertrend flips as buy/sell markers
    markers = []
    dirs = sd.values
    for i in range(1, len(dirs)):
        if dirs[i] != dirs[i - 1]:
            markers.append({"time": ts[i], "side": "buy" if dirs[i] == 1 else "sell", "price": _r(c.iloc[i])})

    levels = {}
    if intraday:
        dates = sorted(set(df.index.date))
        if len(dates) >= 2:
            pdf = df[df.index.date == dates[-2]]
            levels = {"PDH": _r(pdf["High"].max()), "PDL": _r(pdf["Low"].min()), "PDC": _r(pdf["Close"].iloc[-1])}
    else:
        last = df.iloc[-260:] if tf == "1d" else df.iloc[-52:]
        levels = {"52W H": _r(last["High"].max()), "52W L": _r(last["Low"].min())}

    import smc
    try:
        if engine == "lib":
            import smc_lib
            smc_layer = smc.chart_overlay(df, ts, engine=smc_lib)
        else:
            smc_layer = smc.chart_overlay(df, ts)
    except Exception as e:  # never lose the chart because of the SMC layer
        print(f"smc overlay {symbol} {tf}: {e}")
        smc_layer = None

    return {"symbol": symbol, "tf": tf, "label": label, "intraday": intraday,
            "candles": candles, "volume": vol, "overlays": overlays, "osc": osc,
            "markers": markers[-30:], "levels": levels, "smc": smc_layer}
