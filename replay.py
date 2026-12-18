"""Intraday "time machine": what the intraday scanner showed at a chosen time, and what happened next.

For a day and a time (e.g. 09:20), each stock is scanned using only the 5-minute candles that had
finished by then (the 09:15 candle finishes at 09:20). Then the candles after that time show the
outcome of its trade plan:
  target  - price reached the target before the stop
  stop    - price hit the stop first (if one candle touches both, it counts as a stop: we can't
            know which came first inside a candle)
  open    - neither yet (today, market still running): profit/loss at the latest price
  closed  - neither all day: profit/loss at the day's close
Stocks with no trade plan (Neutral) just show how far price moved after that time.
"""
import os
import time
from datetime import date, datetime, timedelta

import pandas as pd

import scanner
from scanner import IST, _lock, _r, _raw_cache
from universe import UNIVERSES

BAR = pd.Timedelta(minutes=5)
FRESH = 90  # seconds: newer candles than this are used as they are
STALE_OK = 20 * 60  # older than FRESH but newer than this: used at once while fresh ones download in the background
_bg = set()  # universes downloading in the background
_results = {}  # (universe, day, time, candles' timestamp) -> replay result, so a time already seen is instant
MAX_RESULTS = 300
FIRST, LAST = (9, 20), (15, 30)  # earliest time with a finished candle; market close


def times():
    """Selectable times: 09:20 ... 15:30 every 5 minutes."""
    out, t = [], datetime(2000, 1, 1, *FIRST)
    while (t.hour, t.minute) <= LAST:
        out.append(t.strftime("%H:%M"))
        t += timedelta(minutes=5)
    return out


_frames = {}  # (universe, day) -> (download time, {ticker: IntradayFrame})


def _frames_for(universe, day, data, ts, upto):
    """Every stock's IntradayFrame for a day: worked out once, then each time of the day is a quick lookup.
    Frames from an earlier download still serve today's times up to that download (those candles had
    finished then, so they're the same); a later time today needs frames from newer candles."""
    with _lock:
        hit = _frames.get((universe, day))
    if hit and (day < upto.date() or upto <= pd.Timestamp(hit[0], unit="s", tz=IST)):
        return hit[1]
    frames = {}
    for t in [s + ".NS" for s in UNIVERSES[universe]["symbols"]] + [scanner.NIFTY]:
        df = data.get(t)
        if df is None or df.empty:
            continue
        try:
            F = scanner.IntradayFrame(df[df.index.date <= day])
        except Exception as e:
            print(f"[replay] {t} frame: {e}")
            continue
        if F.ok and F.today == day:
            frames[t] = F
    with _lock:
        if len(_frames) > 12:
            _frames.clear()
        _frames[(universe, day)] = (ts, frames)
    return frames


def _candles(universe, need_after=None):
    """(timestamp, candles) for the universe, reusing the last intraday scan's or replay's download.
    Fresh (< FRESH s): used as is. Up to STALE_OK old: used at once and refreshed in the background, so
    picking times doesn't wait for a download (slow on Groww: ~100 stocks under a rate limit), unless
    need_after (a time) is past the newest candle in it: then it waits for new candles."""
    key = ("intraday", universe)
    with _lock:
        hit = _raw_cache.get(key)
    if hit:
        age = time.time() - hit[0]
        newest = max((df.index[-1] for df in hit[1].values() if df is not None and len(df)), default=None)
        covers = need_after is None or (newest is not None and newest + BAR >= need_after)
        if age < FRESH and covers:
            return hit
        if age < STALE_OK and covers:
            if scanner.market_status()[0] == "open":
                _refresh_later(universe)
            return hit
    return _fetch(universe)


def _refresh_later(universe):
    with _lock:
        if universe in _bg:
            return
        _bg.add(universe)

    def run():
        import feeds
        try:
            with feeds.background():  # someone's request goes first
                _fetch(universe, quiet=True)
        except Exception as e:
            print("[replay] background download failed:", e)
        finally:
            with _lock:
                _bg.discard(universe)
    import threading
    threading.Thread(target=run, daemon=True).start()


def _fetch(universe, quiet=False):
    key = ("intraday", universe)
    tickers = [s + ".NS" for s in UNIVERSES[universe]["symbols"]] + [scanner.NIFTY]
    if quiet:  # background: no "scanning…" pop-up
        data = scanner._download(tickers, "5d", "5m")
    else:
        try:
            data = scanner.tracked_download(key, tickers, "5d", "5m")  # shows in the "scanning…" pop-up
        finally:
            with _lock:
                scanner._progress.pop(key, None)
    hit = (time.time(), data)
    with _lock:
        _raw_cache[key] = hit
    return hit


def _outcome(r, after, live_day):
    """Follow the trade plan through the candles after the chosen time."""
    entry = r["ltp"]
    out = {"status": None, "at": None, "exit": None, "pnl": None, "move": None, "best": None, "worst": None,
           "pts": None, "best_pts": None, "worst_pts": None, "move_pts": None, "best_at": None}
    if after is None or after.empty or not entry:
        return out
    last = float(after["Close"].iloc[-1])
    out["move"] = _r((last / entry - 1) * 100)
    out["move_pts"] = _r(last - entry)
    side = 1 if r["score"] > 0 else -1 if r["score"] < 0 else 0
    if not side or r["sl"] is None:
        return out
    sl, tgt = r["sl"], r["target"]
    hi, lo = after["High"].values, after["Low"].values
    # biggest move in the trade's favour (the "rally" for a buy, the fall for a sell) and against it, after the chosen time
    best_px = hi.max() if side > 0 else lo.min()
    worst_px = lo.min() if side > 0 else hi.max()
    out["best"] = _r((best_px / entry - 1) * 100 * side)
    out["worst"] = _r((worst_px / entry - 1) * 100 * side)
    out["best_pts"] = _r((best_px - entry) * side)
    out["worst_pts"] = _r((worst_px - entry) * side)
    k = int(hi.argmax() if side > 0 else lo.argmin())
    out["best_at"] = (after.index[k] + BAR).strftime("%H:%M")
    for t, h, l in zip(after.index, hi, lo):
        stop_hit = l <= sl if side > 0 else h >= sl
        tgt_hit = h >= tgt if side > 0 else l <= tgt
        if stop_hit:  # checked first: if a candle touches both, assume the worse case
            out.update(status="stop", at=(t + BAR).strftime("%H:%M"), exit=_r(sl))
            break
        if tgt_hit:
            out.update(status="target", at=(t + BAR).strftime("%H:%M"), exit=_r(tgt))
            break
    else:  # neither level touched: still running today, or closed at the day's last price
        out.update(status="open" if live_day else "closed", exit=_r(last))
    out["pnl"] = _r((out["exit"] / entry - 1) * 100 * side)
    out["pts"] = _r((out["exit"] - entry) * side)
    return out


def replay(universe="nifty50", day=None, at="09:20"):
    t0 = time.time()
    ts, data = _candles(universe)
    # trading days in the data that have a previous day (the scan needs yesterday's high/low/close)
    all_days = sorted({d for df in data.values() if df is not None and len(df) for d in df.index.date})
    days = all_days[1:]
    if not days:
        return None
    day = date.fromisoformat(day) if day else days[-1]
    if day not in days:
        day = days[-1]
    if at not in times():
        at = "09:20"
    hh, mm = map(int, at.split(":"))
    cutoff = pd.Timestamp(datetime(day.year, day.month, day.day, hh, mm), tz=IST)
    now = pd.Timestamp.now(tz=IST)
    live_day = day == now.date() and scanner.market_status()[0] == "open"
    future = cutoff > now
    if day == now.date():  # today: the candles must reach the chosen time (or now)
        ts, data = _candles(universe, need_after=min(cutoff, now))
    # Past days never change, so their results are kept whatever the download; today's only for the same candles.
    rkey = (universe, now.date(), day, at, ts if day == now.date() else None)  # today's date: the day list changes overnight
    with _lock:
        done = _results.get(rkey)
    if done:
        status, label = scanner.market_status()
        return {**done, "updated": datetime.now().astimezone().isoformat(timespec="seconds"), "elapsed": round(time.time() - t0, 2),
                "market": {"status": status, "label": label}, "indices": scanner.get_indices(),
                "replay": {**done["replay"], "live_day": live_day, "future": future}}

    frames = _frames_for(universe, day, data, ts, min(cutoff, now))
    try:  # Nifty's score at the same time, for the A+ check
        nfr = frames.get(scanner.NIFTY)
        nr = scanner.intraday_at("NIFTY", nfr, nfr.row_for(cutoff)) if nfr else None
        nifty = nr["score"] if nr else None
    except Exception as e:
        print("[replay] nifty score failed:", e)
        nifty = None
    results, failed = [], []
    for sym in UNIVERSES[universe]["symbols"]:
        df = data.get(sym + ".NS")
        F = frames.get(sym + ".NS")
        if df is None or df.empty:
            failed.append(sym)
            continue
        if F is None:
            continue  # no candles on that day
        try:  # the scan as it was at that time: the row of the last candle finished by then
            r = scanner.intraday_at(sym, F, F.row_for(cutoff), nifty=nifty)
        except Exception as e:
            print(f"[replay] {sym}: {e}")
            r = None
        if not r:
            continue  # no candle of that day yet at that time
        after = df[(df.index + BAR > cutoff) & (df.index.date == day)]
        r["outcome"] = _outcome(r, after, live_day)
        results.append(r)

    with_plan = [r for r in results if r["outcome"]["status"]]  # stocks that had a trade plan and later candles
    hits = sum(r["outcome"]["status"] == "target" for r in results)
    stops = sum(r["outcome"]["status"] == "stop" for r in results)
    pnls = [r["outcome"]["pnl"] for r in with_plan if r["outcome"]["pnl"] is not None]
    strong = [r for r in results if r["signal"].startswith("Strong") and r["outcome"]["pnl"] is not None]
    # average R per trade after costs (1R = entry-to-stop risk): above 0 means the plans made money
    cost = float(os.environ.get("BACKTEST_COST_PCT", "0.08"))
    rs = [((r["outcome"]["exit"] - r["ltp"]) * (1 if r["score"] > 0 else -1) - r["ltp"] * cost / 100) / abs(r["ltp"] - r["sl"])
          for r in with_plan if r["outcome"]["exit"] is not None and r["sl"] is not None and r["ltp"] != r["sl"]]
    summary = {
        "exp_r": _r(sum(rs) / len(rs)) if rs else None, "cost_pct": cost,
        "signals": len(with_plan), "target": hits, "stop": stops,
        "open": len(with_plan) - hits - stops,
        "win_rate": _r(hits / (hits + stops) * 100, 0) if hits + stops else None,
        "avg_pnl": _r(sum(pnls) / len(pnls)) if pnls else None,
        "strong": len(strong),
        "strong_avg_pnl": _r(sum(r["outcome"]["pnl"] for r in strong) / len(strong)) if strong else None,
    }
    status, label = scanner.market_status()
    try:
        import outlook
        look = outlook.compute(results, day, cutoff)
    except Exception as e:
        print("replay outlook failed:", e)
        look = None
    result = {
        "outlook": look,
        "mode": "intraday", "universe": universe, "universe_name": UNIVERSES[universe]["name"],
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "elapsed": round(time.time() - t0, 1), "source": scanner.data_source(),
        "market": {"status": status, "label": label}, "indices": scanner.get_indices(),
        "results": results, "failed": failed, "outdated": [],
        "nifty_score": nifty, "aplus_rules": scanner.APLUS,
        "replay": {"date": day.isoformat(), "time": at, "days": [d.isoformat() for d in days], "times": times(),
                   "live_day": live_day, "future": future, "summary": summary},
    }
    with _lock:
        if len(_results) >= MAX_RESULTS:
            _results.clear()
        _results[rkey] = result
    return result
