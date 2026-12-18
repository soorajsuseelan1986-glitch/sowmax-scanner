"""Options Strategy: picks a NIFTY option strategy from the market view, with strikes, premiums,
max profit / loss, breakevens, risk-reward and probability of profit, plus an optional Claude write-up.

The engine is rule-based (same inputs every time give the same trade). Claude only explains it.
The write-up runs only when ANTHROPIC_API_KEY is set (Render env var, never in code).

Market view = 60% daily trend (EMA 20/50, RSI, MACD, 5-day move) + 40% intraday Magic score.
Volatility = India VIX level and where it sits in its own 1-year range.

Premiums are LIVE from Groww when connected, else Black-Scholes estimates with India VIX as IV.
"""
import json
import math
import os
import threading
import time

from datetime import timedelta

import numpy as np
import pandas as pd

import feeds
import magic
import market_calendar
from scanner import IST, _download, _r, adx, atr, ema, macd, rsi

KEY = "NIFTY"
CFG = magic.INDICES[KEY]
AI_MODEL = os.environ.get("STRATEGY_AI_MODEL", "claude-opus-5-5")
AI_TTL = 15 * 60  # one write-up per trade idea per 15 minutes keeps the API cost small


# --------------------------------------------------------------------------
# Market view
# --------------------------------------------------------------------------

def _daily():
    def fetch():
        return _download([CFG["ticker"], magic.VIX], "1y", "1d")
    return magic._cached("strategy_daily", 900, fetch)


BAR = pd.Timedelta(minutes=5)


def _frames(at=None):
    """(daily, daily VIX, 5-min, 5-min VIX). With `at`, only what was known then: 5-min candles that had
    finished by `at`, and daily bars before that day plus one built from that day's candles so far."""
    daily, intra = _daily(), magic._data()
    d, vd = daily.get(CFG["ticker"]), daily.get(magic.VIX)
    df5, v5 = intra.get(CFG["ticker"]), intra.get(magic.VIX)
    if at is None or d is None or df5 is None:
        return d, vd, df5, v5
    df5 = df5[df5.index + BAR <= at]
    day = at.date()
    today = df5[df5.index.date == day]
    if not len(today):
        return None, None, None, None
    d = d[d.index.date < day]
    bar = pd.DataFrame({"Open": [today["Open"].iloc[0]], "High": [today["High"].max()], "Low": [today["Low"].min()],
                        "Close": [today["Close"].iloc[-1]], "Volume": [0.0]},
                       index=pd.DatetimeIndex([pd.Timestamp(day).tz_localize(d.index.tz) + pd.Timedelta(hours=5, minutes=30)]))
    d = pd.concat([d[["Open", "High", "Low", "Close", "Volume"]], bar])
    if vd is not None:
        vd = vd[vd.index.date < day]
        if v5 is not None:
            v_now = v5[(v5.index + BAR <= at) & (v5.index.date == day)]
            if len(v_now):
                vbar = pd.DataFrame({"Close": [float(v_now["Close"].iloc[-1])]}, index=bar.index)
                vd = pd.concat([vd[["Close"]], vbar])
    return d, vd, df5, v5


def _view(at=None):
    d, vd, df5, _ = _frames(at)
    if d is None or len(d) < 60 or df5 is None or len(df5) < 40:
        return None
    d = d.dropna(subset=["Close"])
    c = d["Close"]
    e20, e50 = ema(c, 20), ema(c, 50)
    r = rsi(c, 14)
    hist = macd(c)[2]
    a_dx = adx(d)[0]
    a14 = atr(d, 14)

    spot5 = float(df5["Close"].iloc[-1])
    checks = []

    def add(name, pts, ok, text):
        ok = None if ok is None else bool(ok)  # numpy bools are not `True`
        checks.append({"label": name, "pts": pts if ok is True else -pts if ok is False else 0, "detail": text})

    last_c = spot5
    add("Above 20-day EMA", 25, last_c > e20.iloc[-1] if abs(last_c / e20.iloc[-1] - 1) > 0.001 else None,
        f"Nifty {last_c:,.0f} vs EMA20 {e20.iloc[-1]:,.0f}")
    add("20 EMA above 50 EMA", 25, bool(e20.iloc[-1] > e50.iloc[-1]),
        f"EMA20 {e20.iloc[-1]:,.0f} vs EMA50 {e50.iloc[-1]:,.0f}")
    rv = float(r.iloc[-1])
    add("RSI", 20, True if rv > 55 else False if rv < 45 else None, f"RSI(14) {rv:.1f}")
    hv = float(hist.iloc[-1])
    add("MACD momentum", 15, hv > 0, f"Histogram {hv:.1f}")
    chg5 = (last_c / float(c.iloc[-6]) - 1) * 100 if len(c) > 6 else 0
    add("5-day move", 15, True if chg5 > 0.5 else False if chg5 < -0.5 else None, f"{chg5:+.2f}% in 5 sessions")
    daily_score = sum(x["pts"] for x in checks)

    mf, _, _ = magic.magic_frame(df5)
    magic_score = float(mf["magic"].iloc[-1])
    bias = round(0.6 * daily_score + 0.4 * magic_score)

    vix = float(vd["Close"].dropna().iloc[-1]) if vd is not None and len(vd) else 14.0
    if vd is not None and len(vd) > 100:
        hist_v = vd["Close"].dropna().values
        vix_pct = round(float((hist_v < vix).mean() * 100))
    else:
        vix_pct = 50
    iv_regime = "high" if vix_pct >= 65 or vix >= 18 else "low" if vix_pct <= 30 and vix < 14 else "normal"
    squeeze = float(atr(d, 10).iloc[-1] / atr(d, 50).iloc[-1]) if len(d) > 60 else 1.0

    return {
        "spot": spot5, "bias": bias, "daily_score": daily_score, "magic_score": round(magic_score),
        "checks": checks, "vix": vix, "vix_pct": vix_pct, "iv_regime": iv_regime,
        "adx": float(a_dx.iloc[-1]), "atr": float(a14.iloc[-1]),
        "squeeze": squeeze, "rsi": rv,
    }


def _label(bias):
    return ("Strongly bullish" if bias >= 45 else "Bullish" if bias >= 15 else
            "Strongly bearish" if bias <= -45 else "Bearish" if bias <= -15 else "Neutral / range")


def _choose(v):
    b, ivr = v["bias"], v["iv_regime"]
    if b >= 45:
        return "bull_put" if ivr == "high" else "bull_call"
    if b >= 15:
        return "bull_put"
    if b <= -45:
        return "bear_call" if ivr == "high" else "bear_put"
    if b <= -15:
        return "bear_call"
    if ivr == "low" and v["squeeze"] < 0.75:
        return "long_strangle"  # quiet market, cheap options, range tightening -> pay for a breakout
    return "iron_condor"


NAMES = {
    "bull_call": ("Bull Call Spread", "debit", "Buy a call near the money and sell a higher call. Profits if Nifty rises; loss is capped at what you pay."),
    "bull_put": ("Bull Put Spread", "credit", "Sell a put below the market and buy a lower put as a hedge. Profits if Nifty stays above the sold put; keeps the premium if nothing happens."),
    "bear_put": ("Bear Put Spread", "debit", "Buy a put near the money and sell a lower put. Profits if Nifty falls; loss is capped at what you pay."),
    "bear_call": ("Bear Call Spread", "credit", "Sell a call above the market and buy a higher call as a hedge. Profits if Nifty stays below the sold call."),
    "iron_condor": ("Iron Condor", "credit", "Sell an out-of-the-money call and put, each hedged with a further option. Profits if Nifty stays inside a range until expiry."),
    "long_strangle": ("Long Strangle", "debit", "Buy an out-of-the-money call and put. Profits from a big move either way; loss is capped at what you pay."),
}


# --------------------------------------------------------------------------
# Pricing
# --------------------------------------------------------------------------

def _expiry(now):
    exp = magic.next_expiry(CFG["expiry"], now)
    # On expiry day the options are almost all time-decay noise: use the following week.
    if exp == now.date():
        exp = magic.next_expiry(CFG["expiry"], now + pd.Timedelta(days=1))
    return exp


SESSION_MIN = 375  # 09:15-15:30


def _sessions_left(exp, now):
    """Trading sessions left until expiry close (today's counts by the fraction still to trade).
    Weekends, holidays and nights don't count, so premiums don't melt away while nothing trades."""
    today = now.date()
    if market_calendar.is_trading_day(today) and exp >= today:
        done = now.hour * 60 + now.minute - (9 * 60 + 15)
        left = min(max(SESSION_MIN - done, 0), SESSION_MIN) / SESSION_MIN
    else:
        left = 0.0
    d = today + timedelta(days=1)
    while d <= exp:
        if market_calendar.is_trading_day(d):
            left += 1
        d += timedelta(days=1)
    return max(left, 15 / SESSION_MIN)  # floor: 15 trading minutes


def _years(exp, now):
    return _sessions_left(exp, now) / 252  # IV is annualised over ~252 trading sessions


def _chains(spot, strikes, exp, now):
    """Live quotes {('CE'|'PE', strike): ltp} for the expiry, if Groww is connected and it is the nearest one."""
    feed = feeds.active()
    out, lot = {}, None
    if not feed:
        return out, lot
    for kind in ("CE", "PE"):
        try:
            ch = feed.option_chain(KEY, kind, strikes, now)
        except Exception as e:
            print("strategy option chain failed:", type(e).__name__, e)
            ch = None
        if not ch or ch["expiry"] != exp:
            continue
        lot = ch["lot"] or lot
        prices, _ = magic.chain_prices(ch, spot)  # a lagging chain is priced from each contract's candles
        for k, px in prices.items():
            out[(kind, float(k))] = px
    return out, lot


def _price(leg, spot, T, iv, live):
    q = live.get((leg["kind"], float(leg["strike"])))
    if q:
        leg_iv = magic.implied_vol(q, spot, leg["strike"], T, leg["kind"]) or iv
        return q, leg_iv, True
    return magic.bs(spot, leg["strike"], T, iv, leg["kind"])[0], iv, False


def _payoff(legs, S):
    """P&L per unit at expiry for an array of spot prices."""
    S = np.asarray(S, dtype=float)
    pnl = np.zeros_like(S)
    for l in legs:
        intrinsic = np.maximum(S - l["strike"], 0) if l["kind"] == "CE" else np.maximum(l["strike"] - S, 0)
        pnl += l["qty"] * (intrinsic - l["premium"])
    return pnl


def _value_now(legs, S, T):
    out = []
    for s in S:
        v = 0.0
        for l in legs:
            v += l["qty"] * (magic.bs(s, l["strike"], T, l["iv"], l["kind"])[0] - l["premium"])
        out.append(v)
    return np.array(out)


def _pop(legs, spot, T, iv):
    """Probability Nifty finishes where the trade makes money (lognormal, risk-neutral drift)."""
    sd = iv * math.sqrt(T)
    z = np.linspace(-5, 5, 2001)
    S = spot * np.exp((magic.RISK_FREE - iv * iv / 2) * T + sd * z)
    w = np.exp(-z * z / 2)
    w /= w.sum()
    return float(w[_payoff(legs, S) > 0].sum())


def _breakevens(S, pnl):
    out = []
    for i in range(1, len(S)):
        if (pnl[i - 1] < 0) != (pnl[i] < 0) and pnl[i] != pnl[i - 1]:
            out.append(S[i - 1] + (S[i] - S[i - 1]) * (-pnl[i - 1]) / (pnl[i] - pnl[i - 1]))
    return out


# --------------------------------------------------------------------------
# Strategy
# --------------------------------------------------------------------------

def _legs(kind_name, spot, em, step):
    """Candidate leg sets (strikes only). Several widths are tried; the best risk-reward is kept."""
    rnd = lambda x: round(x / step) * step
    atm = rnd(spot)
    cands = []
    if kind_name in ("bull_call", "bear_put"):
        k = "CE" if kind_name == "bull_call" else "PE"
        sign = 1 if k == "CE" else -1
        for n in range(2, 9):
            cands.append([{"kind": k, "strike": atm, "qty": 1}, {"kind": k, "strike": atm + sign * n * step, "qty": -1}])
    elif kind_name in ("bull_put", "bear_call"):
        k = "PE" if kind_name == "bull_put" else "CE"
        sign = -1 if k == "PE" else 1
        for off in (0.3, 0.4, 0.5, 0.6):
            short = rnd(spot + sign * max(off * em, step))
            for n in (2, 3, 4, 5, 6):
                cands.append([{"kind": k, "strike": short, "qty": -1},
                              {"kind": k, "strike": short + sign * n * step, "qty": 1}])
    elif kind_name == "iron_condor":
        for off in (0.5, 0.65, 0.8, 1.0):
            sc, sp = rnd(spot + max(off * em, 2 * step)), rnd(spot - max(off * em, 2 * step))
            for n in (2, 3, 4, 5, 6):
                    cands.append([{"kind": "PE", "strike": sp - n * step, "qty": 1}, {"kind": "PE", "strike": sp, "qty": -1},
                              {"kind": "CE", "strike": sc, "qty": -1}, {"kind": "CE", "strike": sc + n * step, "qty": 1}])
    else:  # long strangle
        off = max(rnd(0.3 * em), step)
        cands.append([{"kind": "PE", "strike": atm - off, "qty": 1}, {"kind": "CE", "strike": atm + off, "qty": 1}])
    return cands


def _evaluate(legs, spot, T, iv, live, lot, em):
    legs = [dict(l) for l in legs]
    any_live = False
    for l in legs:
        p, l_iv, is_live = _price(l, spot, T, iv, live)
        l["premium"], l["iv"], l["live"] = p, l_iv, is_live
        any_live |= is_live
    strikes = [l["strike"] for l in legs]
    lo = min(min(strikes), spot) - 1.6 * em
    hi = max(max(strikes), spot) + 1.6 * em
    S = np.linspace(lo, hi, 600)
    pnl = _payoff(legs, S)
    net = -sum(l["qty"] * l["premium"] for l in legs)  # >0 credit received, <0 debit paid
    unlimited = any(l["kind"] == "CE" and l["qty"] > 0 for l in legs) and \
        sum(l["qty"] for l in legs if l["kind"] == "CE") > 0
    max_profit = float(pnl.max())
    max_loss = float(-pnl.min())
    pop = _pop(legs, spot, T, iv)
    return {
        "legs": legs, "net": net, "S": S, "pnl": pnl, "max_profit": max_profit, "max_loss": max_loss,
        "unlimited": unlimited, "pop": pop, "rr": max_profit / max_loss if max_loss > 0 else None,
        "breakevens": _breakevens(S, pnl), "live": any_live,
    }


def _pick(kind_name, cands, spot, T, iv, live, lot, em):
    evs = [_evaluate(c, spot, T, iv, live, lot, em) for c in cands]
    evs = [e for e in evs if e["max_loss"] > 0]
    if not evs:
        return None
    if kind_name in ("bull_call", "bear_put"):
        # debit spread: first width paying at least 1.5x the risk; else the best ratio
        ok = [e for e in evs if e["rr"] and e["rr"] >= 1.5]
        return ok[0] if ok else max(evs, key=lambda e: e["rr"] or 0)
    if kind_name in ("bull_put", "bear_call", "iron_condor"):
        # credit: risk at most 3x the reward AND at least a 60% chance of profit; among those the
        # highest chance of profit (ties -> better reward:risk). Else the best reward:risk available.
        ok = [e for e in evs if e["rr"] and e["rr"] >= 0.33 and e["pop"] >= 0.6]
        if ok:
            return max(ok, key=lambda e: (round(e["pop"], 2), e["rr"]))
        return max(evs, key=lambda e: e["rr"] or 0)
    return evs[0]


def _exit_plan(kind_name, ev, lot, spot, em):
    side, net = NAMES[kind_name][1], ev["net"]
    shorts = [l for l in ev["legs"] if l["qty"] < 0]
    if side == "credit":
        credit = net
        tp = credit * 0.5
        sl = credit * 1.0
        idx = ", ".join(f"Nifty {'above' if l['kind'] == 'CE' else 'below'} {int(l['strike'])}" for l in shorts)
        return {
            "target": f"Book at 50% of the credit: buy back for about ₹{credit - tp:.1f} (profit ₹{tp * lot:,.0f}/lot)",
            "stop": f"Exit if the position loses ₹{sl * lot:,.0f}/lot (spread worth ₹{credit + sl:.1f}) or on a close at {idx}",
            "time": "Exit by 15:00 on the day before expiry if still open",
            "target_lot": _r(tp * lot), "stop_lot": _r(sl * lot),
        }
    debit = -net
    tp = min(ev["max_profit"] * 0.7, debit * 1.5) if not ev["unlimited"] else debit * 1.0
    sl = debit * 0.5
    return {
        "target": f"Book when the position is worth about ₹{debit + tp:.1f} (profit ₹{tp * lot:,.0f}/lot)",
        "stop": f"Exit if it falls to ₹{debit - sl:.1f} (loss ₹{sl * lot:,.0f}/lot, half the premium)",
        "time": "Exit by the day before expiry; do not hold bought options into the last day",
        "target_lot": _r(tp * lot), "stop_lot": _r(sl * lot),
    }


def build(at=None):
    v = _view(at)
    if not v:
        return None
    now = at if at is not None else pd.Timestamp.now(tz=IST)
    spot = v["spot"]
    step = CFG["step"]
    exp = _expiry(now)
    T = _years(exp, now)  # trading time, not calendar time
    iv = v["vix"] / 100 * CFG["iv_mult"]
    em = spot * iv * math.sqrt(T)  # one standard deviation move to expiry

    kind_name = _choose(v)
    cands = _legs(kind_name, spot, em, step)
    strikes = sorted({l["strike"] for c in cands for l in c})
    live, live_lot = _chains(spot, strikes, exp, now) if at is None else ({}, None)  # past: modelled
    lot = live_lot or CFG["lot"]
    ev = _pick(kind_name, cands, spot, T, iv, live, lot, em)
    if not ev:
        return None

    name, side, how = NAMES[kind_name]
    plan = _exit_plan(kind_name, ev, lot, spot, em)
    step_chart = max(1, len(ev["S"]) // 150)
    S_chart = ev["S"][::step_chart]
    today_pnl = _value_now(ev["legs"], S_chart, T)  # value today, for the second payoff line
    dte = (exp - now.date()).days
    reason = (f"Market view {_label(v['bias'])} (score {v['bias']:+d}); India VIX {v['vix']:.1f} is "
              f"{v['iv_regime']} ({v['vix_pct']}th percentile of the last year).")

    legs_out = []
    for l in ev["legs"]:
        legs_out.append({
            "action": "BUY" if l["qty"] > 0 else "SELL", "kind": l["kind"], "strike": int(l["strike"]),
            "premium": _r(l["premium"]), "iv": _r(l["iv"] * 100, 1), "live": l["live"],
            "symbol": f"NIFTY {exp.strftime('%d %b').upper()} {int(l['strike'])} {l['kind']}",
        })

    return {
        "key": KEY, "name": CFG["name"], "spot": _r(spot), "expiry": exp.isoformat(), "days_to_expiry": dte,
        "sessions_left": round(_sessions_left(exp, now), 2),
        "lot": lot, "source": "live" if ev["live"] else "model", "feed": feeds.name(),
        "view": {"bias": v["bias"], "label": _label(v["bias"]), "daily": v["daily_score"], "magic": v["magic_score"],
                 "checks": v["checks"], "vix": _r(v["vix"]), "vix_pct": v["vix_pct"], "iv_regime": v["iv_regime"],
                 "expected_move": _r(em), "range": [_r(spot - em), _r(spot + em)], "squeeze": _r(v["squeeze"]),
                 "rsi": _r(v["rsi"], 1)},
        "strategy": {"id": kind_name, "name": name, "side": side, "how": how, "reason": reason},
        "legs": legs_out,
        "numbers": {
            "net": _r(ev["net"]), "net_lot": _r(ev["net"] * lot),
            "max_profit": None if ev["unlimited"] else _r(ev["max_profit"]),
            "max_profit_lot": None if ev["unlimited"] else _r(ev["max_profit"] * lot),
            "max_loss": _r(ev["max_loss"]), "max_loss_lot": _r(ev["max_loss"] * lot),
            "rr": _r(ev["rr"]) if ev["rr"] and not ev["unlimited"] else None,
            "pop": round(ev["pop"] * 100), "breakevens": [_r(b) for b in ev["breakevens"]],
            "capital_lot": _r(ev["max_loss"] * lot) if side == "debit" else None,
        },
        "exit": plan,
        "payoff": {
            "S": [_r(s) for s in S_chart], "expiry": [_r(p * lot) for p in ev["pnl"][::step_chart]],
            "today": [_r(p * lot) for p in today_pnl], "spot": _r(spot),
            "range": [_r(spot - em), _r(spot + em)],
        },
        "updated": now.isoformat(timespec="seconds"),
        "_ev": ev, "_iv": iv,
    }


_lock = threading.Lock()


def _public(s):
    return {k: v for k, v in s.items() if not k.startswith("_")} if s else s


def get():
    with _lock:
        return _public(magic._cached("strategy", 60, build))


def replay_days():
    """Days the time machine can show (those in the 5-min data), newest first."""
    df5 = magic._data().get(CFG["ticker"])
    if df5 is None or not len(df5):
        return []
    days = sorted(set(df5.index.date), reverse=True)
    return [d.isoformat() for d in days[:-1]]  # the oldest day has too few earlier candles to score


def _simulate(s, at):
    """Follow the plan from `at` on later 5-min closes: target, stop, time exit (15:15 the day before expiry),
    or still open now. Premiums are re-modelled each candle (Black-Scholes, India VIX at that candle)."""
    intra = magic._data()
    df5, v5 = intra.get(CFG["ticker"]), intra.get(magic.VIX)
    ev, lot = s["_ev"], s["lot"]
    exp = pd.Timestamp(s["expiry"]).date()
    day_before = market_calendar.prev_trading_day(exp - timedelta(days=1))
    target, stop = s["exit"]["target_lot"], s["exit"]["stop_lot"]
    after = df5[df5.index + BAR > at]
    vix = (v5["Close"].reindex(after.index, method="ffill") if v5 is not None else pd.Series(index=after.index, dtype=float))
    path, out = [], None
    best, worst = 0.0, 0.0
    for t, row in after.iterrows():
        t_end = t + BAR
        spot = float(row["Close"])
        iv = (float(vix.loc[t]) if pd.notna(vix.loc[t]) else s["_iv"] * 100) / 100 * CFG["iv_mult"]
        T = _years(exp, t_end)
        unit = sum(l["qty"] * (magic.bs(spot, l["strike"], T, iv, l["kind"])[0] - l["premium"]) for l in ev["legs"])
        pl = unit * lot
        best, worst = max(best, pl), min(worst, pl)
        path.append({"t": t_end.strftime("%d %b %H:%M"), "ts": int(t_end.timestamp()), "pnl": _r(pl), "spot": _r(spot)})
        if pl >= target:
            out = ("target", "Target hit", t_end, pl, spot)
        elif pl <= -stop:
            out = ("stop", "Stop hit", t_end, pl, spot)
        elif t_end.date() >= day_before and t_end.hour * 60 + t_end.minute >= 15 * 60 + 15:
            out = ("time", "Time exit (day before expiry)", t_end, pl, spot)
        if out:
            break
    if not path:
        return {"state": "none", "label": "No candles after this time yet: the result starts at the next market open",
                "pnl_lot": 0, "path": []}
    if not out:
        last = path[-1]
        out = ("open", "Still open", pd.Timestamp(after.index[-1] + BAR), last["pnl"], last["spot"])
    state, label, t_end, pl, spot = out
    step = max(1, len(path) // 120)
    slim = path[::step]
    if slim[-1] is not path[-1]:
        slim.append(path[-1])
    return {
        "state": state, "label": label, "time": t_end.strftime("%a %d %b %H:%M"), "pnl_lot": _r(pl),
        "spot": _r(spot), "best_lot": _r(best), "worst_lot": _r(worst), "candles": len(path),
        "path": slim, "target_lot": target, "stop_lot": stop,
    }


def replay(day, hhmm):
    """The plan as the engine would have made it at `day` `hhmm` (IST), and what happened after."""
    from datetime import date as _date
    day = _date.fromisoformat(day)
    hh, mm = (int(x) for x in hhmm.split(":"))
    at = pd.Timestamp(day.year, day.month, day.day, hh, mm, tz=IST)
    now = pd.Timestamp.now(tz=IST)
    if at > now:
        return {"error": "That time hasn't come yet."}
    key = f"strategy_tm_{day}_{hhmm}"
    with _lock:
        s = magic._cached(key, 60, lambda: build(at))
    if not s:
        return {"error": "Not enough NIFTY candles for that day and time (holiday, weekend, before 09:20, or older than the last 4 trading days)."}
    out = _public(s)
    out["replay"] = {"date": day.isoformat(), "time": hhmm}
    out["outcome"] = _simulate(s, at)
    return out


# --------------------------------------------------------------------------
# Claude write-up (optional)
# --------------------------------------------------------------------------

_ai_cache = {}
_ai_lock = threading.Lock()

SYSTEM = (
    "You are an experienced NSE index options trader explaining one trade plan to a retail trader in India. "
    "Use only the numbers in the JSON you are given; never invent prices, strikes or probabilities. "
    "Write in plain, simple English (the reader's first language may not be English). Amounts are in rupees (₹). "
    "Reply with exactly four short paragraphs, each starting with its label: "
    "'Why this trade:', 'How to enter:', 'When to exit:', 'Main risk:'. "
    "No headings, no bullet lists, no markdown, under 220 words in total. "
    "End the last paragraph with one sentence reminding that this is not investment advice."
)


def ai_available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _ai_key(s):
    legs = ",".join(f"{l['action']}{l['strike']}{l['kind']}" for l in s["legs"])
    return f"{s['expiry']}|{s['strategy']['id']}|{legs}"


def write_up(s):
    """Plain-English explanation from Claude. Returns {"text": ...} or {"error": ...}."""
    if not ai_available():
        return {"error": "AI write-up is off: add ANTHROPIC_API_KEY in the Render environment to turn it on."}
    key = _ai_key(s)
    with _ai_lock:
        hit = _ai_cache.get(key)
        if hit and time.time() - hit[0] < AI_TTL:
            return hit[1]
    facts = {k: s[k] for k in ("spot", "expiry", "days_to_expiry", "lot", "source", "view", "strategy", "legs",
                                "numbers", "exit")}
    try:
        import anthropic
    except ImportError:
        return {"error": "The anthropic package is not installed."}
    client = anthropic.Anthropic(timeout=60.0, max_retries=1)
    req = dict(
        model=AI_MODEL,
        max_tokens=4000,
        system=SYSTEM,
        messages=[{"role": "user", "content": "Explain this NIFTY options trade plan:\n" +
                   json.dumps(facts, ensure_ascii=False, default=str)}],
    )
    try:
        try:
            # low effort: a short explanation of numbers we already worked out; server-side fallback
            # to another model if the main one declines
            resp = client.messages.create(
                **req,
                extra_body={"output_config": {"effort": "low"}, "fallbacks": "default"},
                extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
            )
        except anthropic.BadRequestError as e:  # a model / account without those options: plain request
            print("strategy AI: retrying without extras:", getattr(e, "message", e))
            resp = client.messages.create(**req)
    except anthropic.AuthenticationError:
        return {"error": "The ANTHROPIC_API_KEY was rejected. Check it in the Render environment."}
    except anthropic.RateLimitError:
        return {"error": "The AI service is busy. Try again in a minute."}
    except anthropic.APITimeoutError:
        return {"error": "The AI write-up took too long. Try again."}
    except anthropic.APIConnectionError:
        return {"error": "Could not reach the AI service."}
    except anthropic.APIStatusError as e:
        print("strategy AI error:", e.status_code, getattr(e, "message", e))
        return {"error": f"AI service error ({e.status_code})."}
    if resp.stop_reason == "refusal":
        return {"error": "The AI declined to write this one."}
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    if not text:
        return {"error": "The AI returned no text."}
    out = {"text": text, "model": resp.model}
    with _ai_lock:
        _ai_cache[key] = (time.time(), out)
    return out


# --------------------------------------------------------------------------
# Paper trades: current value of saved positions (the trades themselves live in the browser)
# --------------------------------------------------------------------------

MAX_PAPER = 50


def _parse_trade(t):
    """Validate one trade from the browser. Returns (id, expiry date, legs) or raises ValueError."""
    from datetime import date
    tid = str(t.get("id", ""))[:40]
    exp = date.fromisoformat(str(t.get("expiry", ""))[:10])
    raw = t.get("legs") or []
    if not tid or not 1 <= len(raw) <= 4:
        raise ValueError("bad trade")
    legs = []
    for l in raw:
        kind, action = str(l.get("kind")), str(l.get("action"))
        strike = float(l.get("strike"))
        if kind not in ("CE", "PE") or action not in ("BUY", "SELL") or not 1000 <= strike <= 200000:
            raise ValueError("bad leg")
        legs.append({"kind": kind, "strike": strike, "qty": 1 if action == "BUY" else -1})
    return tid, exp, legs


def _close_on(day):
    """NIFTY's closing level on a past day (5-min data first, then daily)."""
    df5 = magic._data().get(CFG["ticker"])
    if df5 is not None and len(df5):
        sub = df5[df5.index.date == day]
        if len(sub):
            return float(sub["Close"].iloc[-1])
    d = _daily().get(CFG["ticker"])
    if d is not None and len(d):
        sub = d[d.index.date == day]
        if len(sub):
            return float(sub["Close"].iloc[-1])
    return None


def value_trades(trades):
    """{"spot", "as_of", "trades": {id: {"legs": [premium...], "live": bool, "settled": bool}}}."""
    intra = magic._data()
    df5 = intra.get(CFG["ticker"])
    vd = intra.get(magic.VIX)
    if df5 is None or not len(df5):
        return None
    spot = float(df5["Close"].iloc[-1])
    vix = float(vd["Close"].iloc[-1]) if vd is not None and len(vd) else 14.0
    iv = vix / 100 * CFG["iv_mult"]
    now = pd.Timestamp.now(tz=IST)
    after_close = now.hour * 60 + now.minute > 15 * 60 + 30
    out, chains = {}, {}
    for t in trades[:MAX_PAPER]:
        try:
            tid, exp, legs = _parse_trade(t)
        except (ValueError, TypeError):
            continue
        if exp < now.date() or (exp == now.date() and after_close):
            settle = _close_on(exp)
            if settle is None:
                continue
            prem = [max(settle - l["strike"], 0) if l["kind"] == "CE" else max(l["strike"] - settle, 0) for l in legs]
            out[tid] = {"legs": [_r(p) for p in prem], "live": False, "settled": True, "settle": _r(settle)}
            continue
        if exp not in chains:
            chains[exp] = _chains(spot, sorted({l["strike"] for l in legs}), exp, now)[0] if feeds.active() else {}
        live = chains[exp]
        T = _years(exp, now)
        prem, any_live = [], False
        for l in legs:
            p, _, is_live = _price(l, spot, T, iv, live)
            prem.append(_r(p))
            any_live |= is_live
        out[tid] = {"legs": prem, "live": any_live, "settled": False}
    return {"spot": _r(spot), "as_of": df5.index[-1].strftime("%d %b %H:%M"), "trades": out}
