"""SMC from the open-source smart-money-concepts library (github.com/joshyattridge/smart-money-concepts, MIT).

The library finds swing highs/lows, BOS / CHoCH, order blocks, fair value gaps and liquidity (equal highs / lows).
This module turns its output into the same shape as smc.analyse(), so the SMC tab's checks, trade plan and chart
work with either engine. Differences from the Sowmax engine, all from the library:

- Swings: a high (low) that is the highest (lowest) of `length` candles on each side; two swing highs in a row
  keep only the higher one (lows the same way), so highs and lows alternate.
- BOS / CHoCH come from the last four alternating swings (higher lows + higher highs = bullish BOS, etc.) and count
  once a candle closes beyond the level.
- Order block: when a close breaks the last swing high, the candle with the lowest low between that swing and the
  break (bearish the other way round). It is used up once a wick goes through it.
- FVG: a three-candle gap whose middle candle moves in the gap's direction. The library marks it "mitigated" the
  first time price touches it; here a gap stays open until a candle closes beyond its far side, so "price inside a
  gap" can still be checked.
- Liquidity: two or more swing highs (lows) within LIQ_RANGE of the chart's range. Swept when price trades through.
  The library's own default (1%) marked equal highs / lows on ~45 of 50 stocks; here it's 0.3%, and a pool only
  counts as equal highs / lows if its last swing is in the last LIQ_RECENT candles.

The library marks the first and last candle of the frame as swing points (to close its swing list). Those two are
dropped before BOS / order blocks / liquidity are worked out: the last candle isn't a confirmed swing.
"""
import os

import numpy as np
import pandas as pd

os.environ.setdefault("SMC_CREDIT", "0")  # the library prints a banner on import otherwise
from smartmoneyconcepts import smc as _lib  # noqa: E402

from scanner import atr  # noqa: E402

LENGTH = 5          # candles on each side of a swing (the library's swing_length)
LIQ_RANGE = 0.003   # equal highs / lows: within 0.3% of the frame's high-low range (~0.06% of price on 60 days of 15-min)
LIQ_RECENT = 52     # ...and only pools whose last swing is in the last 52 candles (~2 sessions on 15-min)


def _ohlc(df):
    o = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    o.columns = ["open", "high", "low", "close", "volume"]
    o["volume"] = o["volume"].fillna(0)
    return o.reset_index(drop=True)


def analyse(df, n=LENGTH):
    """Same keys as smc.analyse(): trend, events, obs, fvgs, sweeps, eqh, eql, range, pd, swing_highs, swing_lows, atr."""
    o = _ohlc(df)
    h, l, c = o["high"].values, o["low"].values, o["close"].values
    last = len(o) - 1
    a = atr(df).values

    shl = _lib.swing_highs_lows(o, swing_length=n)
    shl.loc[[0, last], ["HighLow", "Level"]] = np.nan  # the library's fillers, not real swings: keep them out of every step
    hl = shl["HighLow"].values
    sh = [(int(i), float(h[i])) for i in np.flatnonzero(hl == 1)]
    sl = [(int(i), float(l[i])) for i in np.flatnonzero(hl == -1)]

    # structure breaks, in the order they happened (the candle that closed through)
    bc = _lib.bos_choch(o, shl, close_break=True)
    events = []
    for i in np.flatnonzero(bc["BOS"].notna().values | bc["CHOCH"].notna().values):
        brk = bc["BrokenIndex"].iat[i]
        if np.isnan(brk):
            continue
        is_bos = not np.isnan(bc["BOS"].iat[i])
        d = int(bc["BOS"].iat[i] if is_bos else bc["CHOCH"].iat[i])
        lvl = float(bc["Level"].iat[i])
        # the swing the level came from: latest swing of that side at that price before the pattern
        src = [j for j, p in (sh if d == 1 else sl) if j <= i and abs(p - lvl) < 1e-6 * max(1.0, abs(lvl))]
        events.append({"i": int(brk), "from": src[-1] if src else int(i), "level": lvl,
                       "kind": "BOS" if is_bos else "CHoCH", "dir": d})
    events.sort(key=lambda e: e["i"])
    trend = events[-1]["dir"] if events else 0

    # order blocks; "made" = the candle that closed through the swing and created the block
    ob = _lib.ob(o, shl, close_mitigation=False)
    obs = []
    sh_idx = np.array([j for j, _ in sh] or [-1])
    sl_idx = np.array([j for j, _ in sl] or [-1])
    for i in np.flatnonzero(ob["OB"].notna().values):
        d = int(ob["OB"].iat[i])
        idx = sh_idx if d == 1 else sl_idx
        prior = idx[idx <= i]
        made = None
        if prior.size and prior[-1] >= 0:
            s = int(prior[-1])
            beyond = c[i + 1:] > h[s] if d == 1 else c[i + 1:] < l[s]
            if beyond.any():
                made = i + 1 + int(np.argmax(beyond))
        if made is None:
            made = min(i + 1, last)
        mit = ob["MitigatedIndex"].iat[i]
        end = int(mit) if mit and not np.isnan(mit) and mit > 0 else None
        obs.append({"i": int(i), "dir": d, "top": float(ob["Top"].iat[i]), "bottom": float(ob["Bottom"].iat[i]),
                    "made": int(made), "end": end, "volume_pct": float(ob["Percentage"].iat[i])})

    # fair value gaps: open until a close beyond the far side
    fv = _lib.fvg(o)
    fvgs = []
    for i in np.flatnonzero(fv["FVG"].notna().values):
        d, top, bot = int(fv["FVG"].iat[i]), float(fv["Top"].iat[i]), float(fv["Bottom"].iat[i])
        after = c[i + 2:] < bot if d == 1 else c[i + 2:] > top
        end = i + 2 + int(np.argmax(after)) if after.any() else None
        tap = fv["MitigatedIndex"].iat[i]
        fvgs.append({"i": int(i), "dir": d, "top": top, "bottom": bot, "end": end,
                     "tapped": int(tap) if tap and not np.isnan(tap) and tap > 0 else None})

    # liquidity pools (equal highs / lows) and sweeps of them in the last two candles
    lq = _lib.liquidity(o, shl, range_percent=LIQ_RANGE)
    pools = []
    for i in np.flatnonzero(lq["Liquidity"].notna().values):
        sw = lq["Swept"].iat[i]
        pools.append({"i": int(i), "end": int(lq["End"].iat[i]), "dir": int(lq["Liquidity"].iat[i]),
                      "level": float(lq["Level"].iat[i]), "swept": int(sw) if sw and not np.isnan(sw) and sw > 0 else None})
    sweeps = []
    for p in pools:
        k = p["swept"]
        if k is not None and k >= last - 1:
            if p["dir"] == 1 and c[k] < p["level"]:
                sweeps.append({"i": k, "dir": -1, "level": p["level"]})  # buy-side taken, closed back below
            elif p["dir"] == -1 and c[k] > p["level"]:
                sweeps.append({"i": k, "dir": 1, "level": p["level"]})   # sell-side taken, closed back above
    sweeps.sort(key=lambda s: s["i"])

    fresh = [p for p in pools if p["swept"] is None and last - p["end"] <= LIQ_RECENT]
    live_hi = [p for p in fresh if p["dir"] == 1 and p["level"] > c[-1]]
    live_lo = [p for p in fresh if p["dir"] == -1 and p["level"] < c[-1]]
    eqh = min(live_hi, key=lambda p: p["level"], default=None)
    eql = max(live_lo, key=lambda p: p["level"], default=None)

    known_sh, known_sl = sh[-4:], sl[-4:]
    rng_hi = max(p for _, p in known_sh[-2:]) if known_sh else h.max()
    rng_lo = min(p for _, p in known_sl[-2:]) if known_sl else l.min()
    rng_hi, rng_lo = max(rng_hi, c[-1]), min(rng_lo, c[-1])
    pd_pos = (c[-1] - rng_lo) / (rng_hi - rng_lo) if rng_hi > rng_lo else 0.5

    return {"trend": trend, "events": events, "obs": obs, "fvgs": fvgs, "sweeps": sweeps,
            "eqh": ((eqh["i"], eqh["level"]), (eqh["end"], eqh["level"])) if eqh else None,
            "eql": ((eql["i"], eql["level"]), (eql["end"], eql["level"])) if eql else None,
            "range": (rng_lo, rng_hi), "pd": pd_pos,
            "swing_highs": known_sh, "swing_lows": known_sl, "atr": a[-1]}


def daily_bias(df, rule="1D"):
    """Higher-timeframe structure with the library (2-candle swings on the resampled candles)."""
    d = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
    if len(d) < 12:
        return 0
    return analyse(d, n=2)["trend"]
