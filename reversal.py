"""Swing reversal scan (daily candles): stocks that have moved too far, too fast and are ready to turn.

Bullish reversal = a stock that has fallen hard and shows signs of turning UP; bearish = the mirror
image after a strong run-up. A stock only qualifies once it is STRETCHED (oversold / overbought or
far from its 20-day high / low); then it scores one point per sign of a turn:

  1 Oversold / Overbought   RSI(14) at or past 35 / 65 in the last 5 days
  2 Stretched               closed outside the 2-sigma Bollinger band in the last 3 days, or 4+ ATR
                            away from the 20-day high / low
  3 At support / resistance the recent low (high) is within 1 ATR of the 200-day EMA, an older
                            60-day low (high) or the 52-week low (high)
  4 RSI divergence          price made a lower low (higher high) but RSI a higher low (lower high)
  5 Reversal candle         hammer, bullish engulfing or morning star (shooting star, bearish
                            engulfing, evening star) on one of the last 2 days
  6 Momentum turning        MACD histogram below 0 and rising 2 days, or Stochastic %K crossing %D
                            up from below 20 (mirror for bearish)
  7 Climax volume           a 1.8x-average volume day on the move in the last 3 days, or the reversal
                            candle on 1.3x volume
  8 Confirmed               today closed above yesterday's high (below yesterday's low)

Stage: Setting up (stretched, no turn yet) -> Turning (reversal candle or momentum turn) ->
Confirmed (8). Plan: ENTRY TRIGGER above today's high (below today's low for a sell), stop just
beyond the extreme of the last 5 days (kept within 1-3 ATR), target 2x the risk.

Signal: 5+ points = Strong Buy, 3-4 = Buy. Tops (the bearish mirror) are scored and explained but
never a Sell: in the 5-year backtest shorting them lost money, so they get a "Topping signs" tag.
"""
import numpy as np
import pandas as pd

from scanner import IST, _r, atr, ema, macd, rsi, session_fraction

MAX_SCORE = 8


def _signal(score):
    a = abs(score)
    if a >= 5:
        return "Strong Buy" if score > 0 else "Strong Sell"
    if a >= 3:
        return "Buy" if score > 0 else "Sell"
    return "Neutral"


def _candles(o, h, l, c, a, side):
    """Name of the reversal candle pattern on the last bar (side +1 bullish / -1 bearish), else None."""
    body, rng = abs(c[-1] - o[-1]), h[-1] - l[-1]
    if rng <= 0:
        return None
    up_wick, low_wick = h[-1] - max(o[-1], c[-1]), min(o[-1], c[-1]) - l[-1]
    pbody = abs(c[-2] - o[-2])
    if side > 0:
        if low_wick >= 2 * body and (c[-1] - l[-1]) / rng >= 0.6 and rng >= 0.8 * a:
            return "Hammer"
        if c[-2] < o[-2] and c[-1] > o[-1] and c[-1] >= o[-2] and o[-1] <= c[-2] and body > pbody:
            return "Bullish Engulfing"
        if (c[-3] < o[-3] and abs(c[-3] - o[-3]) >= 0.8 * a and pbody <= 0.4 * abs(c[-3] - o[-3])
                and c[-1] > o[-1] and c[-1] > (o[-3] + c[-3]) / 2):
            return "Morning Star"
    else:
        if up_wick >= 2 * body and (h[-1] - c[-1]) / rng >= 0.6 and rng >= 0.8 * a:
            return "Shooting Star"
        if c[-2] > o[-2] and c[-1] < o[-1] and c[-1] <= o[-2] and o[-1] >= c[-2] and body > pbody:
            return "Bearish Engulfing"
        if (c[-3] > o[-3] and abs(c[-3] - o[-3]) >= 0.8 * a and pbody <= 0.4 * abs(c[-3] - o[-3])
                and c[-1] < o[-1] and c[-1] < (o[-3] + c[-3]) / 2):
            return "Evening Star"
    return None


def _side_checks(side, f, live_frac):
    """Checks for one direction. Returns (checks, tags, stretched, stage_bits)."""
    c, h, l, o, v = (f[k].values for k in ("Close", "High", "Low", "Open", "Volume"))
    r, a = f["rsi"].values, f["atr"].values[-1]
    ltp = c[-1]
    checks, tags = [], []

    def chk(label, ok, detail):
        checks.append({"label": label, "v": side if ok else 0, "detail": detail})
        return ok

    if side > 0:
        rx = r[-5:].min()
        oversold = chk("Oversold", rx <= 35, f"lowest RSI(14) of the last 5 days {rx:.1f} (≤ 35 = oversold)")
        dist = (f["hh20"].values[-1] - l[-5:].min()) / a
        band = (c[-3:] <= f["bbl"].values[-3:]).any()
        stretched = chk("Stretched down", band or dist >= 4,
                        f"{dist:.1f} ATR below the 20-day high" + (" · closed under the lower Bollinger band" if band else ""))
        low5 = l[-5:].min()
        levels = {"200-day EMA": f["e200"].values[-1], "older 60-day low": f["sup"].values[-1], "52-week low": f["lo52"].values[-1]}
        near = [k for k, x in levels.items() if x == x and abs(low5 - x) <= a]
        at_level = chk("At support", bool(near), ("near the " + ", ".join(near)) if near else "no major support within 1 ATR of the recent low")
        # divergence: the last 10 days' low vs the lowest low 11-40 days ago
        i1 = len(l) - 10 + int(np.argmin(l[-10:]))
        i2 = len(l) - 40 + int(np.argmin(l[-40:-10]))
        div = l[i1] <= l[i2] * 1.01 and r[i1] > r[i2] + 3
        chk("RSI divergence", div, f"price low {l[i1]:.2f} vs {l[i2]:.2f}, RSI {r[i1]:.1f} vs {r[i2]:.1f}" + (" (bullish divergence)" if div else ""))
    else:
        rx = r[-5:].max()
        oversold = chk("Overbought", rx >= 65, f"highest RSI(14) of the last 5 days {rx:.1f} (≥ 65 = overbought)")
        dist = (h[-5:].max() - f["ll20"].values[-1]) / a
        band = (c[-3:] >= f["bbu"].values[-3:]).any()
        stretched = chk("Stretched up", band or dist >= 4,
                        f"{dist:.1f} ATR above the 20-day low" + (" · closed over the upper Bollinger band" if band else ""))
        high5 = h[-5:].max()
        levels = {"200-day EMA": f["e200"].values[-1], "older 60-day high": f["res"].values[-1], "52-week high": f["hi52"].values[-1]}
        near = [k for k, x in levels.items() if x == x and abs(high5 - x) <= a]
        at_level = chk("At resistance", bool(near), ("near the " + ", ".join(near)) if near else "no major resistance within 1 ATR of the recent high")
        i1 = len(h) - 10 + int(np.argmax(h[-10:]))
        i2 = len(h) - 40 + int(np.argmax(h[-40:-10]))
        div = h[i1] >= h[i2] * 0.99 and r[i1] < r[i2] - 3
        chk("RSI divergence", div, f"price high {h[i1]:.2f} vs {h[i2]:.2f}, RSI {r[i1]:.1f} vs {r[i2]:.1f}" + (" (bearish divergence)" if div else ""))

    # reversal candle today or yesterday
    pat = _candles(o, h, l, c, a, side) or _candles(o[:-1], h[:-1], l[:-1], c[:-1], a, side)
    candle = chk("Reversal candle", bool(pat), pat or "no hammer / engulfing / star pattern in the last 2 days")

    mh = f["macdh"].values
    k, d = f["stk"].values, f["std"].values
    if side > 0:
        macd_turn = mh[-1] < 0 and mh[-1] > mh[-2] > mh[-3]
        st_turn = any(k[-j] > d[-j] and k[-j - 1] <= d[-j - 1] and min(k[-j - 1], d[-j - 1]) < 20 for j in (1, 2, 3))
    else:
        macd_turn = mh[-1] > 0 and mh[-1] < mh[-2] < mh[-3]
        st_turn = any(k[-j] < d[-j] and k[-j - 1] >= d[-j - 1] and max(k[-j - 1], d[-j - 1]) > 80 for j in (1, 2, 3))
    turning = chk("Momentum turning", macd_turn or st_turn,
                  " · ".join(x for x, ok in (("MACD histogram turning", macd_turn), ("Stochastic cross", st_turn)) if ok)
                  or f"MACD hist {mh[-1]:.2f}, Stochastic {k[-1]:.0f}")

    vavg = f["vavg"].values
    vr = v[-3:] / (vavg[-3:] * np.array([1, 1, live_frac]))
    move_day = (c[-3:] < o[-3:]) if side > 0 else (c[-3:] > o[-3:])
    climax = bool((vr >= 1.8)[move_day].any()) or (candle and vr[-1] >= 1.3)
    chk("Climax volume", climax, f"volume {vr.max():.1f}× the 20-day average (best of the last 3 days)")

    confirmed = chk("Confirmed", c[-1] > h[-2] if side > 0 else c[-1] < l[-2],
                    f"close {c[-1]:.2f} vs yesterday's {'high' if side > 0 else 'low'} {h[-2] if side > 0 else l[-2]:.2f}")

    word = "Bullish" if side > 0 else "Bearish"
    if pat:
        tags.append(pat)
    if div:
        tags.append(f"{word} Divergence")
    if oversold:
        tags.append("RSI Oversold" if side > 0 else "RSI Overbought")
    if near:
        tags.append("At Support" if side > 0 else "At Resistance")
    if climax:
        tags.append("Selling Climax" if side > 0 else "Buying Climax")
    if macd_turn:
        tags.append("MACD Turning " + ("Up" if side > 0 else "Down"))
    if st_turn:
        tags.append("Stoch Cross " + ("Up" if side > 0 else "Down"))
    return checks, tags, (oversold or stretched), (candle, turning, confirmed), dist


def frame(df):
    """Indicator columns the reversal checks need (computed once; also used by the backtest)."""
    f = df.copy()
    c = f["Close"]
    f["rsi"], f["atr"], f["e200"] = rsi(c), atr(f), ema(c, 200)
    f["e20"] = ema(c, 20)
    _, _, f["macdh"] = macd(c)
    mid, sd = c.rolling(20).mean(), c.rolling(20).std()
    f["bbl"], f["bbu"] = mid - 2 * sd, mid + 2 * sd
    lo14, hi14 = f["Low"].rolling(14).min(), f["High"].rolling(14).max()
    f["stk"] = ((c - lo14) / (hi14 - lo14).replace(0, np.nan) * 100).fillna(50)
    f["std"] = f["stk"].rolling(3).mean()
    f["vavg"] = f["Volume"].rolling(20).mean().shift()
    f["hh20"], f["ll20"] = f["High"].rolling(20).max(), f["Low"].rolling(20).min()
    f["sup"] = f["Low"].shift(10).rolling(60).min()  # an older low: support the stock can bounce from
    f["res"] = f["High"].shift(10).rolling(60).max()
    f["lo52"], f["hi52"] = f["Low"].rolling(252, min_periods=120).min(), f["High"].rolling(252, min_periods=120).max()
    return f


def evaluate(sym, f, live_frac=1.0):
    """Reversal result for the last row of an indicator frame."""
    if len(f) < 120 or f["atr"].iloc[-1] != f["atr"].iloc[-1] or not f["atr"].iloc[-1]:
        return None
    c = f["Close"].values
    ltp, a = c[-1], f["atr"].values[-1]
    res = {}
    for side in (1, -1):
        checks, tags, ok, bits, dist = _side_checks(side, f, live_frac)
        res[side] = (sum(abs(x["v"]) for x in checks) if ok else 0, checks, tags, bits, dist)  # not stretched -> 0
    # Buy reversals are the signal. Sell reversals (tops) lost money in the 5-year backtest even in
    # downtrends (-0.06 to -0.15R a trade), so a top is information only: a "Topping signs" tag, never a Sell.
    side = 1 if res[1][0] >= 3 or res[1][0] >= res[-1][0] else -1
    score, checks, tags, (candle, turning, confirmed), dist = res[side]
    signed = score if side > 0 else 0
    if side < 0 and score >= 3:
        tags = ["Topping signs"] + tags
    sig = _signal(signed)
    stage = None
    if sig != "Neutral":
        stage = "Confirmed" if confirmed and (candle or turning) else "Turning" if candle or turning else "Setting up"
        tags = [f"{stage}"] + tags

    # Entry is a TRIGGER, not "buy now": above today's high (below today's low for a sell), good for
    # the next 3 sessions. In the backtest this beat entering at the next open (-0.03R vs -0.06R a trade).
    entry = sl = tgt = None
    if sig != "Neutral":
        if side > 0:
            entry = f["High"].values[-1]
            ext = f["Low"].values[-5:].min() - 0.25 * a
            dist_sl = min(max(entry - ext, a), 3 * a)
        else:
            entry = f["Low"].values[-1]
            ext = f["High"].values[-5:].max() + 0.25 * a
            dist_sl = min(max(ext - entry, a), 3 * a)
        sl, tgt = entry - side * dist_sl, entry + side * 2 * dist_sl
    prev = c[-2]
    return {
        "symbol": sym, "ltp": _r(ltp), "chg": _r((ltp / prev - 1) * 100),
        "chg_1w": _r((ltp / c[-6] - 1) * 100) if len(c) > 6 else None,
        "chg_1m": _r((ltp / c[-22] - 1) * 100) if len(c) > 22 else None,
        "rsi": _r(f["rsi"].values[-1], 1), "stretch": _r(dist, 1),
        "rvol": _r(f["Volume"].values[-1] / (f["vavg"].values[-1] * live_frac)) if f["vavg"].values[-1] else None,
        "score": signed, "max_score": MAX_SCORE, "signal": sig, "stage": stage,
        "side": "Bullish" if side > 0 else "Bearish",
        "tags": tags, "checks": checks,
        "entry": _r(entry), "sl": _r(sl), "target": _r(tgt), "trigger": entry is not None,
        "mean": _r(f["e20"].values[-1]),  # where a reversal usually heads first: back to the 20-day average
        "trend": "Down" if f["Close"].values[-1] < f["e200"].values[-1] else "Up",
    }


def scan_reversal_one(sym, df):
    if df is None or len(df) < 120:
        return None
    live_day = df.index[-1].date() == pd.Timestamp.now(tz=IST).date()
    return evaluate(sym, frame(df), max(0.05, session_fraction()) if live_day else 1.0)
