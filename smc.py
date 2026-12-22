"""Smart Money Concepts (SMC): market structure, order blocks, fair value gaps, liquidity.

All of it is worked out from candles with fixed rules, so it is repeatable (and can differ a little from
someone marking a chart by hand):

- Swing high / low: a bar whose high (low) is the highest (lowest) of SWING bars on each side.
  A swing is only known SWING bars after it forms, and the code never uses it earlier.
- BOS (break of structure): a candle CLOSES beyond the last swing high/low in the trend's direction.
  CHoCH (change of character): the first close beyond a swing against the current trend.
- Order block (OB): the last opposite-colour candle before the move that broke structure
  (for a bullish break, the last red candle between the swing low and the break). It stays valid until
  price closes through it.
- Fair value gap (FVG): a three-candle gap, e.g. bullish when this candle's low is above the high of
  the candle two bars back. Gaps smaller than 0.1 ATR are ignored. It is filled once price trades
  back through it.
- Liquidity sweep: a wick beyond a recent swing high/low that closes back inside the range (stops taken).
- Equal highs / lows: two recent swing highs (lows) within 0.1 ATR: resting liquidity.
- Premium / discount: where price sits in the current dealing range (last swing high to last swing low).
"""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

import sys

from scanner import _r, _signal, atr

_self = sys.modules[__name__]  # the engine used when none is given

SWING = 3          # bars on each side that make a swing point
FVG_MIN_ATR = 0.1  # ignore gaps smaller than this many ATRs
RECENT = 20        # a break/sweep in the last RECENT bars counts as "fresh"


def swings(df, n=SWING):
    """Lists of (index, price) for swing highs and lows: a bar whose high is the highest of the
    n bars on each side (and beats the n bars before it outright); lows the same way round."""
    h, l = df["High"].values, df["Low"].values
    if n < 1 or len(h) < 2 * n + 1:
        return [], []
    hw, lw = sliding_window_view(h, 2 * n + 1), sliding_window_view(l, 2 * n + 1)  # row k = bars k..k+2n
    hc, lc = h[n:len(h) - n], l[n:len(l) - n]
    is_hi = (hc == hw.max(axis=1)) & (hc > hw[:, :n].max(axis=1))
    is_lo = (lc == lw.min(axis=1)) & (lc < lw[:, :n].min(axis=1))
    return ([(int(i) + n, h[i + n]) for i in np.flatnonzero(is_hi)],
            [(int(i) + n, l[i + n]) for i in np.flatnonzero(is_lo)])


def analyse(df, n=SWING):
    """Full SMC picture of a candle frame. Returns a dict (see the keys at the end)."""
    o, h, l, c = (df[k].values for k in ("Open", "High", "Low", "Close"))
    a = atr(df).values
    sh, sl = swings(df, n)
    sh_at = {i + n: (i, p) for i, p in sh}  # bar where each swing becomes known -> swing
    sl_at = {i + n: (i, p) for i, p in sl}

    trend = 0                 # +1 bullish structure, -1 bearish, 0 unknown
    last_hi = last_lo = None  # latest confirmed, not yet broken swing (index, price)
    known_hi = known_lo = None  # latest confirmed swings (broken or not) for OB search / dealing range
    events, obs, live = [], [], []  # live: order blocks not yet closed through
    for i in range(len(df)):
        if live:  # an OB is used up once price closes through it
            still = []
            for ob in live:
                if (ob["dir"] == 1 and c[i] < ob["bottom"]) or (ob["dir"] == -1 and c[i] > ob["top"]):
                    ob["end"] = i
                else:
                    still.append(ob)
            live = still
        if i in sh_at:
            last_hi = known_hi = sh_at[i]
        if i in sl_at:
            last_lo = known_lo = sl_at[i]
        if last_hi and c[i] > last_hi[1]:
            kind = "BOS" if trend == 1 else "CHoCH"
            events.append({"i": i, "from": last_hi[0], "level": last_hi[1], "kind": kind, "dir": 1})
            start = known_lo[0] if known_lo and known_lo[0] < i else max(0, i - 10)
            reds = [j for j in range(start, i) if c[j] < o[j]]
            j = reds[-1] if reds else (start + int(np.argmin(l[start:i])) if i > start else i)
            obs.append({"i": j, "dir": 1, "top": h[j], "bottom": l[j], "made": i, "end": None})
            live.append(obs[-1])
            trend, last_hi = 1, None
        elif last_lo and c[i] < last_lo[1]:
            kind = "BOS" if trend == -1 else "CHoCH"
            events.append({"i": i, "from": last_lo[0], "level": last_lo[1], "kind": kind, "dir": -1})
            start = known_hi[0] if known_hi and known_hi[0] < i else max(0, i - 10)
            greens = [j for j in range(start, i) if c[j] > o[j]]
            j = greens[-1] if greens else (start + int(np.argmax(h[start:i])) if i > start else i)
            obs.append({"i": j, "dir": -1, "top": h[j], "bottom": l[j], "made": i, "end": None})
            live.append(obs[-1])
            trend, last_lo = -1, None

    fvgs = []
    for i in range(2, len(df)):
        if l[i] > h[i - 2] and l[i] - h[i - 2] >= FVG_MIN_ATR * a[i]:
            fvgs.append({"i": i - 1, "dir": 1, "top": l[i], "bottom": h[i - 2], "end": None})
        elif h[i] < l[i - 2] and l[i - 2] - h[i] >= FVG_MIN_ATR * a[i]:
            fvgs.append({"i": i - 1, "dir": -1, "top": l[i - 2], "bottom": h[i], "end": None})
    for g in fvgs:  # filled once price trades back through the whole gap
        after = l[g["i"] + 2:] <= g["bottom"] if g["dir"] == 1 else h[g["i"] + 2:] >= g["top"]
        hit = np.flatnonzero(after)
        if hit.size:
            g["end"] = g["i"] + 2 + int(hit[0])

    # liquidity sweeps in the last few bars: wick through a swing, close back inside
    last = len(df) - 1
    sweeps = []
    for k in range(max(0, last - 1), last + 1):
        # only swings that were still untouched until bar k: that is where the resting stops are
        for i, p in reversed(sh):
            if i + 2 * n <= k and k - i < 60 and h[k] > p and c[k] < p and h[i + 1:k].max() <= p:
                sweeps.append({"i": k, "dir": -1, "level": p})  # buy-side liquidity taken: bearish
                break
        for i, p in reversed(sl):
            if i + 2 * n <= k and k - i < 60 and l[k] < p and c[k] > p and l[i + 1:k].min() >= p:
                sweeps.append({"i": k, "dir": 1, "level": p})   # sell-side liquidity taken: bullish
                break

    tol = 0.1 * a[-1]
    known_sh = [s for s in sh if s[0] + n <= last][-4:]
    known_sl = [s for s in sl if s[0] + n <= last][-4:]
    eqh = next(((x, y) for x, y in zip(known_sh, known_sh[1:]) if abs(x[1] - y[1]) <= tol and max(x[1], y[1]) > c[-1]), None)
    eql = next(((x, y) for x, y in zip(known_sl, known_sl[1:]) if abs(x[1] - y[1]) <= tol and min(x[1], y[1]) < c[-1]), None)

    rng_hi = max(p for _, p in known_sh[-2:]) if known_sh else h.max()
    rng_lo = min(p for _, p in known_sl[-2:]) if known_sl else l.min()
    rng_hi, rng_lo = max(rng_hi, c[-1]), min(rng_lo, c[-1])
    pd_pos = (c[-1] - rng_lo) / (rng_hi - rng_lo) if rng_hi > rng_lo else 0.5

    return {"trend": trend, "events": events, "obs": obs, "fvgs": fvgs, "sweeps": sweeps,
            "eqh": eqh, "eql": eql, "range": (rng_lo, rng_hi), "pd": pd_pos,
            "swing_highs": known_sh, "swing_lows": known_sl, "atr": a[-1]}


def daily_bias(df, rule="1D"):
    """Higher-timeframe structure: resample the candles (to days by default) and read the trend."""
    d = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
    if len(d) < 12:
        return 0
    return analyse(d, n=2)["trend"]


def _ago(i, last):
    return f"{last - i} bars ago" if last - i else "this bar"


# chart timeframe -> (label, higher timeframe used for the bias check)
HTF = {"1m": ("1 min", "1D", "Daily"), "5m": ("5 min", "1D", "Daily"), "15m": ("15m", "1D", "Daily"),
       "30m": ("30 min", "1D", "Daily"), "1h": ("1 hour", "1D", "Daily"),
       "1d": ("Daily", "W-FRI", "Weekly"), "1wk": ("Weekly", "ME", "Monthly")}


def scan_smc_one(sym, df, tf="15m", engine=None):
    """SMC scan (15-minute candles in the SMC tab; any timeframe for the Chart tab), same result shape as the other scans.
    engine: None = this module's rules; smc_lib = the open-source smart-money-concepts library."""
    if df is None or len(df) < 120:
        return None
    tf_label, htf_rule, htf_name = HTF.get(tf, HTF["15m"])
    s = (engine or _self).analyse(df)
    c = df["Close"].values
    last = len(df) - 1
    ltp = c[-1]
    days = sorted(set(df.index.date))
    prev_close = df[df.index.date == days[-2]]["Close"].iloc[-1] if len(days) > 1 else df["Open"].iloc[0]

    # nearest live order block on each side of price
    active_obs = [ob for ob in s["obs"] if ob["end"] is None]
    bull_ob = max((ob for ob in active_obs if ob["dir"] == 1 and ob["bottom"] <= ltp), key=lambda ob: ob["top"], default=None)
    bear_ob = min((ob for ob in active_obs if ob["dir"] == -1 and ob["top"] >= ltp), key=lambda ob: ob["bottom"], default=None)
    lo3, hi3 = df["Low"].values[-3:].min(), df["High"].values[-3:].max()
    # "testing" = price came back into the block in the last 3 bars, after the block was confirmed
    # a real retest: price left the block first (a full bar beyond it), then came back, within ~8 sessions
    L, H = df["Low"].values, df["High"].values

    def retest(ob):
        if not ob or last - ob["made"] > 200 or last - 3 < ob["made"]:
            return False
        between = slice(ob["made"], last - 2)
        if ob["dir"] == 1:
            return L[between].max() > ob["top"] and lo3 <= ob["top"]
        return H[between].min() < ob["bottom"] and hi3 >= ob["bottom"]

    in_bull_ob, in_bear_ob = retest(bull_ob), retest(bear_ob)
    open_fvgs = [g for g in s["fvgs"] if g["end"] is None and last - g["i"] < 200]
    in_bull_fvg = any(g["dir"] == 1 and g["bottom"] <= ltp <= g["top"] for g in open_fvgs)
    in_bear_fvg = any(g["dir"] == -1 and g["bottom"] <= ltp <= g["top"] for g in open_fvgs)
    ev = s["events"][-1] if s["events"] else None
    fresh = ev and last - ev["i"] <= RECENT
    sweep = s["sweeps"][-1] if s["sweeps"] else None
    htf = (engine or _self).daily_bias(df, htf_rule)
    pdp = s["pd"]

    checks = []

    def chk(label, v, detail):
        checks.append({"label": label, "v": v, "detail": detail})

    word = {1: "Bullish", -1: "Bearish", 0: "Unclear"}
    chk(f"Structure ({tf_label})", s["trend"], f"{word[s['trend']]} · last {ev['kind']} {'↑' if ev['dir'] == 1 else '↓'} @ {ev['level']:.2f}, {_ago(ev['i'], last)}" if ev else "No break yet")
    chk(f"{htf_name} structure", htf, f"{word[htf]} on {htf_name.lower()} candles")
    chk("Fresh break", ev["dir"] if fresh else 0,
        f"{ev['kind']} {'↑' if ev['dir'] == 1 else '↓'} {_ago(ev['i'], last)}" if fresh else f"None in the last {RECENT} bars")
    chk("Premium / Discount", 1 if pdp < 0.4 else -1 if pdp > 0.6 else 0,
        f"{pdp * 100:.0f}% of range {s['range'][0]:.2f} – {s['range'][1]:.2f} ({'discount' if pdp < 0.5 else 'premium'})")
    chk("Order block", 1 if in_bull_ob and not in_bear_ob else -1 if in_bear_ob and not in_bull_ob else 0,
        f"Testing bullish OB {bull_ob['bottom']:.2f} – {bull_ob['top']:.2f}" if in_bull_ob else
        f"Testing bearish OB {bear_ob['bottom']:.2f} – {bear_ob['top']:.2f}" if in_bear_ob else "Not at an order block")
    chk("Fair value gap", 1 if in_bull_fvg and not in_bear_fvg else -1 if in_bear_fvg and not in_bull_fvg else 0,
        "Inside a bullish FVG" if in_bull_fvg else "Inside a bearish FVG" if in_bear_fvg else "Not inside an open FVG")
    chk("Liquidity sweep", sweep["dir"] if sweep else 0,
        (f"Sell-side swept below {sweep['level']:.2f}" if sweep["dir"] == 1 else f"Buy-side swept above {sweep['level']:.2f}") if sweep else "No sweep in the last 2 bars")

    score = sum(x["v"] for x in checks)
    max_score = len(checks)

    tags = []
    if fresh:
        tags.append(f"{ev['kind']} {'↑' if ev['dir'] == 1 else '↓'}")
    if in_bull_ob:
        tags.append("At Bullish OB")
    if in_bear_ob:
        tags.append("At Bearish OB")
    if in_bull_fvg:
        tags.append("In Bullish FVG")
    if in_bear_fvg:
        tags.append("In Bearish FVG")
    if sweep:
        tags.append("Sell-side Sweep ↑" if sweep["dir"] == 1 else "Buy-side Sweep ↓")
    if s["eqh"]:
        tags.append("Equal Highs")
    if s["eql"]:
        tags.append("Equal Lows")
    if pdp < 0.4:
        tags.append("Discount")
    elif pdp > 0.6:
        tags.append("Premium")

    # Plan: stop beyond the order block (or the last swing), kept within 0.5-3 ATR; target 2R.
    a = s["atr"]
    if score > 0:
        base = bull_ob["bottom"] if bull_ob else (s["swing_lows"][-1][1] if s["swing_lows"] else ltp - 1.5 * a)
        sl = min(max(base - 0.1 * a, ltp - 3 * a), ltp - 0.5 * a)
        tgt = ltp + 2 * (ltp - sl)
    elif score < 0:
        base = bear_ob["top"] if bear_ob else (s["swing_highs"][-1][1] if s["swing_highs"] else ltp + 1.5 * a)
        sl = max(min(base + 0.1 * a, ltp + 3 * a), ltp + 0.5 * a)
        tgt = ltp - 2 * (sl - ltp)
    else:
        sl = tgt = None
    ob = bull_ob if score >= 0 else bear_ob

    return {
        "symbol": sym, "ltp": _r(ltp), "chg": _r((ltp / prev_close - 1) * 100),
        "bias": word[s["trend"]], "htf": word[htf], "pd": _r(pdp * 100, 0),
        "last_event": f"{ev['kind']} {'↑' if ev['dir'] == 1 else '↓'}" if ev else None,
        "event_ago": last - ev["i"] if ev else None,
        "ob": {"bottom": _r(ob["bottom"]), "top": _r(ob["top"]), "dir": ob["dir"]} if ob else None,
        "score": score, "max_score": max_score, "signal": _signal(score, max_score),
        "tags": tags, "checks": checks,
        "entry": _r(ltp) if sl else None, "sl": _r(sl), "target": _r(tgt),
        "trend": word[s["trend"]],
        "htf_name": htf_name,
        # for the Chart tab's SMC panel: where things are relative to price
        "levels": _key_levels(s, ltp), "range": {"low": _r(s["range"][0]), "high": _r(s["range"][1])},
        "side": "Long" if score > 0 else "Short" if score < 0 else None,
    }


def _key_levels(s, ltp, keep=8):
    """Live order blocks, open FVGs, equal highs/lows and the 50% level, nearest to price first."""
    out = []
    for ob in s["obs"]:
        if ob["end"] is None:
            out.append({"kind": f"{'Bullish' if ob['dir'] == 1 else 'Bearish'} OB", "dir": ob["dir"], "top": ob["top"], "bottom": ob["bottom"]})
    for g in s["fvgs"]:
        if g["end"] is None:
            out.append({"kind": f"{'Bullish' if g['dir'] == 1 else 'Bearish'} FVG", "dir": g["dir"], "top": g["top"], "bottom": g["bottom"]})
    if s["eqh"]:
        p = max(x for _, x in s["eqh"]); out.append({"kind": "Equal highs (buy-side liquidity)", "dir": -1, "top": p, "bottom": p})
    if s["eql"]:
        p = min(x for _, x in s["eql"]); out.append({"kind": "Equal lows (sell-side liquidity)", "dir": 1, "top": p, "bottom": p})
    lo, hi = s["range"]
    out.append({"kind": "Equilibrium (50% of range)", "dir": 0, "top": (lo + hi) / 2, "bottom": (lo + hi) / 2})

    def dist(z):
        return 0.0 if z["bottom"] <= ltp <= z["top"] else min(abs(ltp - z["top"]), abs(ltp - z["bottom"])) / ltp * 100
    out.sort(key=dist)
    return [{"kind": z["kind"], "dir": z["dir"], "top": _r(z["top"]), "bottom": _r(z["bottom"]),
             "where": "at price" if dist(z) == 0 else ("above" if z["bottom"] > ltp else "below"),
             "dist": _r(dist(z))} for z in out[:keep]]


def chart_overlay(df, ts, keep=4, engine=None):
    """What to draw on a chart: structure breaks, live order blocks and open FVGs, liquidity, swings."""
    if len(df) < 30:
        return None
    s = (engine or _self).analyse(df)
    last = len(df) - 1

    def zone(z, kind):
        end = z["end"] if z["end"] is not None else last
        return {"kind": kind, "dir": z["dir"], "top": _r(z["top"]), "bottom": _r(z["bottom"]),
                "from": ts[z["i"]], "to": ts[end], "live": z["end"] is None}

    obs = [zone(o, "OB") for o in s["obs"] if o["end"] is None][-keep:]
    fvgs = [zone(g, "FVG") for g in s["fvgs"] if g["end"] is None][-keep:]
    breaks = [{"kind": e["kind"], "dir": e["dir"], "level": _r(e["level"]), "from": ts[e["from"]], "to": ts[e["i"]]}
              for e in s["events"][-8:]]
    liq = []
    if s["eqh"]:
        liq.append({"label": "EQH", "price": _r(max(p for _, p in s["eqh"]))})
    if s["eql"]:
        liq.append({"label": "EQL", "price": _r(min(p for _, p in s["eql"]))})
    swings_ = [{"time": ts[i], "side": "high", "price": _r(p)} for i, p in s["swing_highs"][-6:]] + \
              [{"time": ts[i], "side": "low", "price": _r(p)} for i, p in s["swing_lows"][-6:]]
    lo, hi = s["range"]
    return {"zones": obs + fvgs, "breaks": breaks, "liquidity": liq, "swings": swings_,
            "range": {"low": _r(lo), "high": _r(hi), "eq": _r((lo + hi) / 2)},
            "trend": s["trend"]}
