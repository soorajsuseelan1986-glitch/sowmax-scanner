"""About to explode (daily candles, buy side only): strong stocks pressing against a breakout level, and the
day they break out on heavy volume.

Built from a 4-year backtest of Nifty 500 (2023-2026, stocks trading >= ₹5 crore a day, 0.2% costs), see README:
- Squeezes alone (tight Bollinger bands, TTM squeeze, narrow ranges, volume dry-up) came BEFORE FEWER +10% moves
  than average (10-16% vs 19%), and breakouts after a squeeze did no better than other breakouts. So a squeeze is
  shown as information ("Coiled"), not scored.
- What held up: a close above the 20-day high on 1.5x+ average volume, in a stock that is in an uptrend and stronger
  than Nifty over 3 months, while Nifty itself is above its 50-day EMA. +0.23R a trade on average (2R target,
  stop below the 10-day low within 0.8-2 ATR, up to 20 sessions), positive in every year; 2.5x volume: +0.29R,
  31% ran +10% within 10 sessions. The same breakouts with Nifty below its 50-day EMA: +0.06R.

Checks (+1 each, max 6):
  1 Uptrend          close > 50 EMA > 200 EMA and the 50 EMA rising over 10 sessions
  2 Relative strength 3-month return beats Nifty's by more than 10%
  3 At the level     within 3% of the 20-day high (or through it)
  4 Breakout         closed above the previous 20-day high
  5 Volume           breakout day volume >= 1.5x the 50-day average
  6 Market           Nifty above its 50-day EMA

Stage: Ready (1-3 true, not broken out yet: "about to explode", buy above the 20-day high) -> Breaking out (4-5 true
with 1-2). Signal: Breaking out with the market OK = Buy, and Strong Buy on 2.5x volume; everything else Neutral.
"""
import numpy as np
import pandas as pd

from scanner import IST, _r, atr, ema, session_fraction

MAX_SCORE = 6
NEAR = 0.97        # "at the level": within 3% of the 20-day high
VOL_BO = 1.5       # breakout volume, x the 50-day average
VOL_BIG = 2.5      # explosive volume
RS_MIN = 0.10      # beats Nifty by 10% over 63 sessions
SQUEEZE = 0.30     # Bollinger width in the lowest 30% of 6 months (shown, not scored)


def market(nifty_df):
    """Nifty's daily trend for the market check, plus its closes for relative strength."""
    if nifty_df is None or len(nifty_df) < 80:
        return {"ok": None, "close": None}
    c = nifty_df["Close"]
    e50 = ema(c, 50)
    return {"ok": bool(c.iloc[-1] > e50.iloc[-1]), "nifty": _r(c.iloc[-1]), "ema50": _r(e50.iloc[-1]),
            "gap": _r((c.iloc[-1] / e50.iloc[-1] - 1) * 100), "close": c}


def scan_explode_one(sym, df, market=None):
    if df is None or len(df) < 210:   # ~10 months: enough for the 200 EMA (newer listings are skipped)
        return None
    m = market or {}
    live = df.index[-1].date() == pd.Timestamp.now(tz=IST).date()
    frac = max(0.05, session_fraction()) if live else 1.0   # today's volume so far, scaled to a full day
    o, h, l, c, v = (df[k].values for k in ("Open", "High", "Low", "Close", "Volume"))
    C = df["Close"]
    a = atr(df).values
    e50, e200 = ema(C, 50).values, ema(C, 200).values
    ltp, A = c[-1], a[-1]
    if not A or A != A:
        return None
    hh20 = h[-21:-1].max()               # 20-day high before today: the breakout level
    ll10 = l[-10:].min()
    v50 = np.nanmean(v[-51:-1])
    rvol = v[-1] / (v50 * frac) if v50 else None
    mid, sd = C.rolling(20).mean(), C.rolling(20).std()
    rank = (4 * sd / mid).rolling(126).rank(pct=True)
    coiled = bool((rank.iloc[-6:-1] <= SQUEEZE).any())
    width = _r(rank.iloc[-2] * 100, 0) if rank.iloc[-2] == rank.iloc[-2] else None

    rs = None
    nc = m.get("close")
    if nc is not None:
        n = nc.reindex(df.index).ffill().values
        if len(n) > 64 and n[-64] and n[-1]:
            rs = (c[-1] / c[-64]) / (n[-1] / n[-64]) - 1

    up = ltp > e50[-1] > e200[-1] and e50[-1] > e50[-11]
    strong = rs is not None and rs > RS_MIN
    near = ltp >= NEAR * hh20
    broke = ltp > hh20
    vol_ok = rvol is not None and rvol >= VOL_BO
    big = rvol is not None and rvol >= VOL_BIG
    mk = m.get("ok")

    checks = []

    def chk(label, ok, detail):
        checks.append({"label": label, "v": 1 if ok else 0, "detail": detail})

    chk("Uptrend", up, f"Close {ltp:.2f} vs 50 EMA {e50[-1]:.2f} / 200 EMA {e200[-1]:.2f}"
        f"{'' if e50[-1] > e50[-11] else ' · 50 EMA not rising'}")
    chk("Stronger than Nifty", strong, f"3 months: {rs * 100:+.1f}% vs Nifty" if rs is not None else "No Nifty data")
    chk("At the breakout level", near or broke, f"{(ltp / hh20 - 1) * 100:+.1f}% from the 20-day high {hh20:.2f}")
    chk("Breakout", broke, f"Closed above {hh20:.2f}" if broke else f"Needs a close above {hh20:.2f}")
    chk("Breakout volume", broke and vol_ok, f"{rvol:.1f}x the 50-day average{' (so far today, scaled)' if live else ''}"
        if rvol is not None else "No volume data")
    chk("Market", bool(mk), f"Nifty {m.get('nifty')} is {'above' if mk else 'below'} its 50-day EMA {m.get('ema50')}"
        if mk is not None else "No Nifty data")
    score = sum(x["v"] for x in checks)

    stage = None
    if up and strong and broke and vol_ok:
        stage = "Breaking out"
    elif up and strong and near and not broke:
        stage = "Ready"
    signal = "Neutral"
    if stage == "Breaking out" and mk:
        signal = "Strong Buy" if big else "Buy"

    tags = []
    if stage:
        tags.append(stage)
    if big and broke:
        tags.append("Explosive volume")
    if coiled:
        tags.append("Coiled")
    if strong:
        tags.append("Leader")
    if ltp >= 0.97 * h[-252:].max():
        tags.append("Near 52W high")

    # Plan. Breaking out: buy now (close), stop below the 10-day low within 0.8-2 ATR, target 2R.
    # Ready: the same plan from the trigger just above the 20-day high.
    entry = sl = tgt = None
    if stage:
        entry = ltp if stage == "Breaking out" else hh20 + 0.1 * A
        stop = max(ll10 - 0.1 * A, entry - 2 * A)
        sl = min(stop, entry - 0.8 * A)
        tgt = entry + 2 * (entry - sl)

    return {
        "symbol": sym, "ltp": _r(ltp), "chg": _r((ltp / c[-2] - 1) * 100),
        "chg_1w": _r((ltp / c[-6] - 1) * 100), "chg_1m": _r((ltp / c[-22] - 1) * 100),
        "score": score, "max_score": MAX_SCORE, "signal": signal, "stage": stage,
        "tags": tags, "checks": checks,
        "rs": _r(rs * 100, 1) if rs is not None else None,
        "rvol": _r(rvol) if rvol is not None else None,
        "to_level": _r((hh20 / ltp - 1) * 100), "level": _r(hh20),
        "width": width, "coiled": coiled,
        "entry": _r(entry), "sl": _r(sl), "target": _r(tgt), "trigger": stage == "Ready",
        "trend": "Up" if up else "Down" if ltp < e200[-1] else "Sideways",
    }
