"""Intraday backtest: how the intraday scanner's trade plans really did over the last month.

For every trading day in about a month of 5-minute candles, the scan is replayed every 30 minutes
from 09:30 to 14:30 using only the candles finished by then (no peeking ahead). A stock's trade
is its FIRST signal of the day (later repeats of the same stock that day are ignored, as a trader
would already be in it). Each trade then runs until:
  target  - price reached the target before the stop
  stop    - price hit the stop first (a candle touching both counts as a stop: the worse case)
  closed  - neither: squared off at 15:15, like a broker's intraday auto square-off

Results are in R: 1R = the money risked (entry to stop). +2R = target hit, -1R = stopped out.
Costs (brokerage, STT, charges, slippage; default 0.08% of the trade value round trip) are taken
off every trade. Expectancy = average R per trade after costs: above 0 means the rules made money.
"""
import os
import time
from collections import defaultdict
from datetime import datetime

import pandas as pd

import scanner
from scanner import IST, _lock, _r
from universe import UNIVERSES

BAR = pd.Timedelta(minutes=5)
SLOTS = ["09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00", "13:30", "14:00", "14:30"]
SQUARE_OFF = (15, 15)  # trades still open are closed at the 15:15 price
COST_PCT = float(os.environ.get("BACKTEST_COST_PCT", "0.08"))
STOP_WIDTHS = [0, 0.4, 0.6, 0.8, 1.0, 1.2]  # minimum stop % compared in the "stop width" table
MAX_STOCKS = 100  # bigger lists would take minutes; the result for Nifty 100 is a fair sample
CACHE_TTL = 30 * 60

_cache = {}  # (universe, cost) -> (time, result)
_raw = {}  # universe -> (time, {ticker: candles})
_cands = {}  # universe -> (time, candidates, days): the slow part, so a new cost % is instant
_jobs = {}  # universe -> {"running": bool, "error": str|None}


def _scan_running():
    """True while a live scan is being computed: the backtest then steps aside."""
    return any(k[0] != "backtest" and v.get("state") == "running" for k, v in list(scanner._progress.items()))


def _candles(universe):
    key = ("backtest", universe)
    with _lock:
        hit = _raw.get(universe)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    tickers = [s + ".NS" for s in UNIVERSES[universe]["symbols"][:MAX_STOCKS]] + [scanner.NIFTY]
    data = scanner.tracked_download(key, tickers, "1mo", "5m")
    with _lock:
        _raw[universe] = (time.time(), data)
    return data


def _walk(side, entry, dist, hi, lo, close, times, rr=None):
    """Run one trade through the candles after entry. Returns (status, exit price, exit time)."""
    sl, tgt = entry - side * dist, entry + side * (rr or scanner.REWARD_RISK) * dist
    for t, h, l in zip(times, hi, lo):
        if (l <= sl) if side > 0 else (h >= sl):
            return "stop", sl, t
        if (h >= tgt) if side > 0 else (l <= tgt):
            return "target", tgt, t
    return "closed", close[-1], times[-1]


def _r_multiple(side, entry, dist, exit_px, cost):
    """Profit in R after costs (cost is % of trade value, round trip)."""
    return ((exit_px - entry) * side - entry * cost / 100) / dist


def _stats(trades):
    if not trades:
        return None
    rs = [t["R"] for t in trades]
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    n = len(rs)
    streak = worst = 0
    for x in rs:
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    return {
        "n": n,
        "win_rate": _r(len(wins) / n * 100, 0),
        "target": sum(t["status"] == "target" for t in trades),
        "stop": sum(t["status"] == "stop" for t in trades),
        "closed": sum(t["status"] == "closed" for t in trades),
        "exp": _r(sum(rs) / n),  # expectancy: average R per trade after costs
        "total": _r(sum(rs), 1),
        "avg_win": _r(sum(wins) / len(wins)) if wins else None,
        "avg_loss": _r(sum(losses) / len(losses)) if losses else None,
        "pf": _r(sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None,  # profit factor
        "avg_pct": _r(sum(t["pct"] for t in trades) / n),  # average % per trade after costs
        "max_losing_streak": worst,
    }


def _first_per_day(cands, keep):
    """First candidate per stock per day that passes keep() (they are in time order)."""
    seen, out = set(), []
    for c in cands:
        k = (c["sym"], c["day"])
        if k in seen or not keep(c):
            continue
        seen.add(k)
        out.append(c)
    return out


def _bucket(slot):
    return ("09:30" if slot < "10:00" else "10:00 – 11:00" if slot <= "11:00" else
            "11:30 – 13:00" if slot <= "13:00" else "13:30 – 14:30")


def _width(pct):
    return "under 0.4%" if pct < 0.4 else "0.4 – 0.6%" if pct < 0.6 else "0.6 – 0.8%" if pct < 0.8 else "0.8% or more"


def candidates(universe):
    """Every signal the scanner gave at each 30-min slot of each day, with the candles that followed."""
    data = _candles(universe)
    syms = UNIVERSES[universe]["symbols"][:MAX_STOCKS]
    key = ("backtest", universe)
    with _lock:
        if key in scanner._progress:
            scanner._progress[key].update(phase="backtest", done=0, total=len(syms), started=time.time())
    out, days_seen = [], set()
    nf, nifty = data.get(scanner.NIFTY), {}  # (day, slot) -> Nifty's score then, for the A+ check

    def nifty_at(day, slot, cutoff):
        if (day, slot) not in nifty:
            try:
                seen = nf[(nf.index.date <= day) & (nf.index + BAR <= cutoff)] if nf is not None else None
                nifty[(day, slot)] = scanner.nifty_score(seen) if seen is not None and len(seen) and seen.index[-1].date() == day else None
            except Exception:
                nifty[(day, slot)] = None
        return nifty[(day, slot)]

    for i, sym in enumerate(syms):
        df = data.get(sym + ".NS")
        if df is not None and len(df):
            dates = sorted(set(df.index.date))
            for j, day in enumerate(dates[1:], 1):  # needs the previous day for PDH / PDL
                win = df[(df.index.date >= dates[max(0, j - 4)]) & (df.index.date <= day)]  # 5 days, like the live scan: rel volume vs the 4 days before
                today = win[win.index.date == day]
                sq = pd.Timestamp(datetime(day.year, day.month, day.day, *SQUARE_OFF), tz=IST)
                # Live scans come first: pause while one runs, and always let other threads in.
                # (Render's small CPU would otherwise be busy with the backtest for minutes.)
                while _scan_running():
                    time.sleep(0.2)
                time.sleep(0.002)
                try:  # the whole day worked out once; each slot is then a lookup (same result as re-scanning)
                    F = scanner.IntradayFrame(win)
                except Exception as e:
                    print(f"[backtest] {sym} {day}: {e}")
                    continue
                if not F.ok or F.today != day:
                    continue
                for slot in SLOTS:
                    hh, mm = map(int, slot.split(":"))
                    cutoff = pd.Timestamp(datetime(day.year, day.month, day.day, hh, mm), tz=IST)
                    row = F.row_for(cutoff)
                    if row is None:
                        continue
                    after = today[(today.index + BAR > cutoff) & (today.index + BAR <= sq)]
                    if after.empty:
                        continue
                    try:
                        r = scanner.intraday_at(sym, F, row, min_stop=0, nifty=nifty_at(day, slot, cutoff))  # raw stop; widths are applied later
                    except Exception as e:
                        print(f"[backtest] {sym} {day} {slot}: {e}")
                        continue
                    if not r or not r["score"] or r["sl"] is None:
                        continue
                    days_seen.add(day)
                    out.append({
                        "sym": sym, "day": day, "slot": slot, "signal": r["signal"], "tags": r["tags"], "aplus": r["aplus"], "rr": r["rr"],
                        "side": 1 if r["score"] > 0 else -1, "entry": r["ltp"], "raw": abs(r["ltp"] - r["sl"]),
                        "hi": after["High"].values, "lo": after["Low"].values, "close": after["Close"].values,
                        "times": [(t + BAR).strftime("%H:%M") for t in after.index],
                    })
        with _lock:
            if key in scanner._progress:
                scanner._progress[key]["done"] = i + 1
    out.sort(key=lambda c: (c["day"], c["slot"]))
    return out, sorted(days_seen)


def _trades(cands, min_stop, cost):
    """Turn candidates into finished trades using a given minimum stop width."""
    out = []
    for c in cands:
        dist = max(c["raw"], c["entry"] * min_stop / 100)
        status, px, at = _walk(c["side"], c["entry"], dist, c["hi"], c["lo"], c["close"], c["times"], c["rr"])
        R = _r_multiple(c["side"], c["entry"], dist, px, cost)
        out.append({**c, "status": status, "exit": px, "at": at, "R": R, "risk_pct": dist / c["entry"] * 100,
                    "pct": ((px - c["entry"]) * c["side"] / c["entry"] - cost / 100) * 100})
    return out


def _job(universe):
    import feeds
    key = ("backtest", universe)
    t0 = time.time()
    try:
        with feeds.background():  # scans and charts someone opens get the data feed first
            cands, days = candidates(universe)
        with _lock:
            _cands[universe] = (time.time(), cands, days)
        scanner._last_elapsed[key] = round(time.time() - t0, 1)  # for the time estimate next time
        _jobs[universe] = {"running": False, "error": None if cands else "Not enough intraday data to backtest yet."}
    except Exception as e:
        print(f"[backtest] {universe} failed:", type(e).__name__, e)
        _jobs[universe] = {"running": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        with _lock:
            scanner._progress.pop(key, None)


def status(universe="nifty50", cost=None, force=False):
    """("done", result) | ("running", None) | ("error", message). Starts the backtest in the
    background if needed, so scans never wait for it and the page just checks back."""
    cost = COST_PCT if cost is None else max(0.0, min(float(cost), 1.0))
    ck = (universe, round(cost, 3))
    key = ("backtest", universe)
    with _lock:
        hit = _cache.get(ck)
        cand = _cands.get(universe)
        job = _jobs.get(universe) or {}
        if job.get("running"):
            return "running", None
        if force:
            _cache.pop(ck, None)
            hit = cand = None
            _cands.pop(universe, None)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return "done", hit[1]
    if cand and time.time() - cand[0] < CACHE_TTL:
        return "done", run(universe, cost)
    if job.get("error") and not force:
        _jobs.pop(universe, None)
        return "error", job["error"]
    with _lock:
        if (_jobs.get(universe) or {}).get("running"):
            return "running", None
        _jobs[universe] = {"running": True, "error": None}
        n = min(len(UNIVERSES[universe]["symbols"]), MAX_STOCKS)
        scanner._progress[key] = {"state": "running", "since": time.time(), "started": time.time(), "done": 0,
                                  "phase": "download", "total": n, "expected": scanner._expected("backtest", universe)}
    import threading
    threading.Thread(target=_job, args=(universe,), daemon=True).start()
    return "running", None


def run(universe="nifty50", cost=None):
    """Build the report from the cached candidates (fast)."""
    cost = COST_PCT if cost is None else max(0.0, min(float(cost), 1.0))
    ck = (universe, round(cost, 3))
    with _lock:
        cand = _cands.get(universe)
    if not cand or not cand[1]:
        return None
    cands, days = cand[1], cand[2]
    t0 = time.time()
    cur = scanner.MIN_STOP_PCT
    first = _first_per_day(cands, lambda c: True)  # what you'd trade taking every first signal
    trades = _trades(first, cur, cost)

    def group(name, rows):
        return [{"name": k, **s} for k, s in ((k, _stats(v)) for k, v in rows) if s]

    def by(f, order):
        return [(k, [t for t in trades if f(t) == k]) for k in order]
    # per signal type: the first signal OF THAT TYPE per stock per day (so Strong isn't hidden behind an earlier Buy)
    sig_rows = [(s, _trades(_first_per_day(cands, lambda c, s=s: c["signal"] == s), cur, cost))
                for s in ("Strong Buy", "Buy", "Sell", "Strong Sell")]
    tag_names = sorted({t for c in cands for t in c["tags"]})
    tag_rows = [(tg, _trades(_first_per_day(cands, lambda c, tg=tg: tg in c["tags"]), cur, cost)) for tg in tag_names]
    tag_rows = [(k, v) for k, v in tag_rows if len(v) >= 10]  # too few trades says nothing
    widths = [{"min_stop": w, "current": w == cur, **(_stats(_trades(first, w, cost)) or {})} for w in
              sorted(set(STOP_WIDTHS + [cur]))]
    daily = [{"day": d.isoformat(), **_stats([t for t in trades if t["day"] == d])} for d in days
             if any(t["day"] == d for t in trades)]
    recent = sorted(trades, key=lambda t: (t["day"], t["slot"]), reverse=True)[:40]

    result = {
        "universe": universe, "universe_name": UNIVERSES[universe]["name"],
        "stocks": min(len(UNIVERSES[universe]["symbols"]), MAX_STOCKS),
        "capped": len(UNIVERSES[universe]["symbols"]) > MAX_STOCKS,
        "days": len(days), "from": days[0].isoformat() if days else None, "to": days[-1].isoformat() if days else None,
        "slots": SLOTS, "square_off": "%02d:%02d" % SQUARE_OFF, "cost_pct": cost, "min_stop": cur,
        "reward_risk": scanner.REWARD_RISK,
        "overall": _stats(trades),
        # only A+ setups: the first A+ signal per stock per day (see scanner.APLUS)
        "aplus": _stats(_trades(_first_per_day(cands, lambda c: c["aplus"]), cur, cost)),
        "aplus_rules": scanner.APLUS,
        "by_signal": [{"name": k, **s} for k, s in ((k, _stats(v)) for k, v in sig_rows) if s],
        "by_side": group("side", by(lambda t: "Long (buy)" if t["side"] > 0 else "Short (sell)", ["Long (buy)", "Short (sell)"])),
        # per time window: the first signal per stock per day INSIDE that window (if you only traded then)
        "by_time": [{"name": b, **s} for b, s in ((b, _stats(_trades(_first_per_day(
            cands, lambda c, b=b: _bucket(c["slot"]) == b), cur, cost)))
            for b in ("09:30", "10:00 – 11:00", "11:30 – 13:00", "13:30 – 14:30")) if s],
        "by_width": group("width", by(lambda t: _width(t["raw"] / t["entry"] * 100),  # the scanner's own stop width
                                ["under 0.4%", "0.4 – 0.6%", "0.6 – 0.8%", "0.8% or more"])),
        "by_tag": sorted([{"name": k, **_stats(v)} for k, v in tag_rows], key=lambda x: -x["exp"]),
        "stop_widths": widths,
        "daily": daily,
        "recent": [{"symbol": t["sym"], "day": t["day"].isoformat(), "time": t["slot"], "signal": t["signal"],
                    "entry": _r(t["entry"]), "exit": _r(t["exit"]), "status": t["status"], "at": t["at"],
                    "risk_pct": _r(t["risk_pct"]), "R": _r(t["R"]), "aplus": t["aplus"]} for t in recent],
        "elapsed": scanner._last_elapsed.get(("backtest", universe), round(time.time() - t0, 1)),
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with _lock:
        _cache[ck] = (time.time(), result)
    return result
