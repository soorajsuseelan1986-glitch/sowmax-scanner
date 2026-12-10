"""Market outlook for the Intraday tab: is the market likely to go up, sideways or down?

A rule-based reading of the current intraday trend (not a forecast), scored from -100 to +100:
  NIFTY 5-min Magic score (Supertrend, EMA 9/21, MACD, ADX/DI, RSI)   35%
  Breadth of signals: bullish vs bearish stocks in the scan            25%
  BANK NIFTY 5-min Magic score                                         15%
  Advance / decline: stocks up vs down on the day                      15%
  India VIX today: rising fear counts against, falling fear for        10%
Score >= +25 -> Up, <= -25 -> Down, otherwise Sideways. A weak NIFTY trend (ADX < 18) with a
score under 45 either way also reads as Sideways.

In the time machine the same reading is made with only the candles finished by the chosen time, and then
checked against NIFTY's actual move afterwards (more than +/-0.2% = up/down, otherwise sideways).
"""
import pandas as pd

from scanner import IST, _r

WEIGHTS = {"nifty": 35, "breadth": 25, "bank": 15, "adv_dec": 15, "vix": 10}
UP_AT, DOWN_AT = 25, -25
MOVE = 0.2  # % move after the chosen time that counts as up / down


def _clip(x, lo=-100, hi=100):
    return max(lo, min(hi, x))


def _day_frames(day=None, cutoff=None):
    """NIFTY, BANK NIFTY and VIX 5-min candles, cut to what was known at `cutoff` (or all, live)."""
    import magic
    data = magic._data()
    out = {}
    for key, t in (("nifty", "^NSEI"), ("bank", "^NSEBANK"), ("vix", magic.VIX)):
        df = data.get(t)
        if df is None or df.empty:
            continue
        if day is not None:
            df = df[df.index.date <= day]
        if cutoff is not None:
            df = df[df.index + pd.Timedelta(minutes=5) <= cutoff]
        out[key] = df
    return out, data


def _index_score(df):
    """(magic score -100..100, adx) of an index's 5-min candles."""
    import magic
    if df is None or len(df) < 40:
        return None, None
    mf, _, _ = magic.magic_frame(df)
    return float(mf["magic"].iloc[-1]), float(mf["adx"].iloc[-1])


def _day_change(df):
    if df is None or df.empty:
        return None
    days = sorted(set(df.index.date))
    if len(days) < 2:
        return None
    prev = df[df.index.date == days[-2]]["Close"].iloc[-1]
    return (df["Close"].iloc[-1] / prev - 1) * 100


def compute(results, day=None, cutoff=None):
    """Outlook from scan results (+ index candles). With day/cutoff: as at that time, checked afterwards."""
    frames, full = _day_frames(day, cutoff)
    nifty, n_adx = _index_score(frames.get("nifty"))
    bank, _ = _index_score(frames.get("bank"))
    bull = sum(r["score"] > 0 and r["signal"] != "Neutral" for r in results)
    bear = sum(r["score"] < 0 and r["signal"] != "Neutral" for r in results)
    adv = sum((r.get("chg") or 0) > 0 for r in results)
    dec = sum((r.get("chg") or 0) < 0 for r in results)
    vix_chg = _day_change(frames.get("vix"))
    n_chg = _day_change(frames.get("nifty"))

    parts = {
        "nifty": nifty,
        "bank": bank,
        "breadth": (bull - bear) / (bull + bear) * 100 if bull + bear else 0.0,
        "adv_dec": (adv - dec) / (adv + dec) * 100 if adv + dec else 0.0,
        "vix": _clip(-vix_chg * 20) if vix_chg is not None else None,
    }
    used = {k: v for k, v in parts.items() if v is not None}
    if not used:
        return None
    wsum = sum(WEIGHTS[k] for k in used)
    score = sum(_clip(v) * WEIGHTS[k] for k, v in used.items()) / wsum

    if score >= UP_AT:
        view = "Up"
    elif score <= DOWN_AT:
        view = "Down"
    else:
        view = "Sideways"
    weak_trend = bool(n_adx is not None and n_adx < 18 and abs(score) < 45)  # plain bool: numpy bools break JSON
    if weak_trend:
        view = "Sideways"
    strength = abs(score) if view != "Sideways" else 100 - abs(score) * 2

    def lean(v):
        return "up" if v > 10 else "down" if v < -10 else "flat"

    reasons = []
    if nifty is not None:
        reasons.append({"k": "NIFTY trend (5 min)", "v": _r(nifty, 0), "lean": lean(nifty),
                        "detail": f"Magic score {nifty:+.0f}" + (f", ADX {n_adx:.0f}" + (" (weak trend)" if n_adx < 18 else "") if n_adx is not None else "")})
    if bank is not None:
        reasons.append({"k": "BANK NIFTY trend (5 min)", "v": _r(bank, 0), "lean": lean(bank), "detail": f"Magic score {bank:+.0f}"})
    reasons.append({"k": "Signal breadth", "v": _r(parts["breadth"], 0), "lean": lean(parts["breadth"]),
                    "detail": f"{bull} bullish vs {bear} bearish stocks"})
    reasons.append({"k": "Advance / decline", "v": _r(parts["adv_dec"], 0), "lean": lean(parts["adv_dec"]),
                    "detail": f"{adv} up vs {dec} down on the day"})
    if vix_chg is not None:
        reasons.append({"k": "India VIX", "v": _r(parts["vix"], 0), "lean": lean(parts["vix"]),
                        "detail": f"{vix_chg:+.1f}% today ({'fear rising' if vix_chg > 0 else 'fear easing'})"})

    out = {"view": view, "score": _r(score, 0), "strength": _r(_clip(strength, 0, 100), 0),
           "nifty_chg": _r(n_chg), "nifty": _r(frames["nifty"]["Close"].iloc[-1]) if "nifty" in frames and len(frames["nifty"]) else None,
           "weak_trend": weak_trend, "reasons": reasons, "check": None}

    # time machine: did NIFTY actually go that way after the chosen time?
    if cutoff is not None and "nifty" in frames and len(frames["nifty"]):
        allnifty = full.get("^NSEI")
        after = allnifty[(allnifty.index.date == day) & (allnifty.index + pd.Timedelta(minutes=5) > cutoff)] if allnifty is not None else None
        if after is not None and len(after):
            start = float(frames["nifty"]["Close"].iloc[-1])
            end = float(after["Close"].iloc[-1])
            move = (end / start - 1) * 100
            actual = "Up" if move > MOVE else "Down" if move < -MOVE else "Sideways"
            out["check"] = {"actual": actual, "move": _r(move), "pts": _r(end - start), "correct": actual == view,
                            "high_pts": _r(float(after["High"].max()) - start), "low_pts": _r(float(after["Low"].min()) - start),
                            "until": (after.index[-1] + pd.Timedelta(minutes=5)).strftime("%H:%M")}
    return out
