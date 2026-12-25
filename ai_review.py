"""Ask Claude: should I take this intraday trade? (Intraday tab, stock drawer, on click only.)

The server gathers everything about the stock's live signal (the scanner's checks, A+ checklist and plan), the
market (Nifty's score, the outlook), the last two hours of 5-min candles and the time of day, and asks Claude for
a verdict: TAKE / WAIT / SKIP with reasons. Claude is told this scanner's own backtest results so it judges the
setup against what has actually worked. Needs ANTHROPIC_API_KEY (Render env var, never in code).

Cost control: runs only when the button is clicked; the same signal is answered from a 5-minute cache; at most
AI_REVIEW_PER_MIN calls a minute and AI_REVIEW_PER_DAY a day (server-wide).
"""
import json
import os
import threading
import time
from collections import deque
import pandas as pd

import scanner
from scanner import IST, NIFTY, _r

MODEL = os.environ.get("AI_REVIEW_MODEL", "claude-opus-5-6")
EFFORT = os.environ.get("AI_REVIEW_EFFORT", "medium")
PER_MIN = int(os.environ.get("AI_REVIEW_PER_MIN", "6"))
PER_DAY = int(os.environ.get("AI_REVIEW_PER_DAY", "100"))
TTL = 5 * 60

_lock = threading.Lock()
_cache = {}
_calls = deque()  # timestamps of real API calls (rate limits)

SYSTEM = (
    "You are a disciplined intraday risk manager for Indian (NSE) stocks, helping one retail trader decide whether "
    "to take a trade that a rules-based scanner has just flagged. Your job is to protect their capital first.\n\n"
    "What this scanner's own backtests show (Nifty 100, Sep-Dec 2026, after 0.08% costs):\n"
    "- Taking every intraday signal LOST money: about -0.12R a trade.\n"
    "- A+ setups made money: +0.12R a trade, 52% win rate, 32% reached the 1.5R target. A+ needs all of: 5 of 6 checks "
    "agree; Nifty 50 scores +4 or more for a buy (-4 or less for a sell) - the filter that matters most; relative "
    "volume 1.5x or more; signal on a candle ending 10:00-13:00; price no more than 2 ATR from VWAP in the trade's "
    "direction (not chasing).\n"
    "- Signals at 09:30 were the worst (-0.16R). After 13:30 there is little time to reach the target; positions are "
    "squared off at 15:15.\n"
    "- A trade against the market's direction (a buy while Nifty and breadth are falling, or the reverse) rarely works.\n\n"
    "Judge only from the JSON you are given; never invent prices, levels, news or probabilities. If something "
    "important is missing, say so. Verdicts: TAKE = the setup meets the conditions that have worked, enter on the "
    "plan now; WAIT = promising but one thing is missing - say exactly what to wait for (a level, a time, volume, "
    "Nifty turning); SKIP = the odds are poor. Most signals are not A+, so SKIP and WAIT should be common; say TAKE "
    "only when the evidence is good, and never just to please. Keep every item short and in plain, simple English "
    "(the reader's first language may not be English); amounts are in rupees. Give 2-4 reasons for and 2-4 against."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["TAKE", "WAIT", "SKIP"]},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "headline": {"type": "string", "description": "One sentence: the decision and the main reason."},
        "reasons_for": {"type": "array", "items": {"type": "string"}},
        "reasons_against": {"type": "array", "items": {"type": "string"}},
        "plan": {"type": "string", "description": "TAKE: how to enter, stop, target. WAIT: exactly what to wait for. SKIP: what would need to change."},
        "watch": {"type": "string", "description": "The one thing that would change this verdict."},
    },
    "required": ["verdict", "confidence", "headline", "reasons_for", "reasons_against", "plan", "watch"],
    "additionalProperties": False,
}


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _candles(df, n=24):
    """Today's last n 5-min candles, compact, plus the day so far."""
    if df is None or not len(df):
        return None, None
    today = df[df.index.date == df.index[-1].date()]
    rows = [{"t": i.strftime("%H:%M"), "o": _r(r.Open), "h": _r(r.High), "l": _r(r.Low), "c": _r(r.Close), "v": int(r.Volume)}
            for i, r in today.tail(n).iterrows()]
    day = {"open": _r(today["Open"].iloc[0]), "high": _r(today["High"].max()), "low": _r(today["Low"].min()),
           "last": _r(today["Close"].iloc[-1]), "candles_today": len(today)}
    prev = df[df.index.date < today.index[0].date()]
    if len(prev):
        pday = prev[prev.index.date == prev.index[-1].date()]
        day.update(prev_high=_r(pday["High"].max()), prev_low=_r(pday["Low"].min()), prev_close=_r(pday["Close"].iloc[-1]))
    return rows, day


def _facts(symbol, universe):
    d = scanner.run_scan("intraday", universe)
    r = next((x for x in d["results"] if x["symbol"] == symbol), None)
    if not r:
        return None, None
    raw = scanner._raw_cache.get(("intraday", universe))
    data = raw[1] if raw else {}
    rows, day = _candles(data.get(symbol + ".NS"))
    nrows, nday = _candles(data.get(NIFTY), n=12)
    side = "BUY (long)" if r["score"] > 0 else "SELL (short)" if r["score"] < 0 else "none"
    facts = {
        "time_now_ist": pd.Timestamp.now(tz=IST).strftime("%a %d %b %Y %H:%M"),
        "market": d.get("market"), "scan_as_of_candle": d.get("as_of"),
        "stock": symbol, "side": side,
        "signal": {k: r.get(k) for k in ("signal", "score", "max_score", "since", "since_bars", "since_from", "tags",
                                         "ltp", "chg", "vwap", "rsi", "rvol", "trend", "aplus")},
        "checks": r.get("checks"), "aplus_checklist": r.get("aplus_checks"),
        "plan": {"entry": r.get("entry"), "stop": r.get("sl"), "target": r.get("target"), "risk_reward": r.get("rr")},
        "stock_today": day, "stock_last_5min_candles": rows,
        "nifty_score_on_the_same_6_checks": d.get("nifty_score"),
        "market_outlook": d.get("outlook"), "nifty_today": nday, "nifty_last_5min_candles": nrows,
    }
    key = (symbol, universe, r.get("signal"), r.get("since"), d.get("as_of"))
    return facts, key


def _rate_ok():
    now = time.time()
    with _lock:
        while _calls and now - _calls[0] > 86400:
            _calls.popleft()
        if sum(1 for t in _calls if now - t < 60) >= PER_MIN:
            return "Too many Claude checks this minute. Try again in a moment."
        if len(_calls) >= PER_DAY:
            return f"Daily limit of {PER_DAY} Claude checks reached (AI_REVIEW_PER_DAY)."
        _calls.append(now)
    return None


def review(symbol, universe="nifty50"):
    """{"verdict": ..., ...} or {"error": ...}."""
    if not available():
        return {"error": "Claude analysis is off: add ANTHROPIC_API_KEY in the Render environment to turn it on."}
    symbol = (symbol or "").upper()
    facts, key = _facts(symbol, universe)
    if not facts:
        return {"error": f"{symbol} isn't in the latest intraday scan. Refresh and try again."}
    if facts["side"] == "none":
        return {"error": "No signal on this stock right now (Neutral), so there's no trade to judge."}
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < TTL:
            return {**hit[1], "cached": True}
    busy = _rate_ok()
    if busy:
        return {"error": busy}
    try:
        import anthropic
    except ImportError:
        return {"error": "The anthropic package is not installed."}
    client = anthropic.Anthropic(timeout=90.0, max_retries=1)
    req = dict(model=MODEL, max_tokens=16000, system=SYSTEM,
               messages=[{"role": "user", "content": "Should I take this intraday trade?\n" +
                          json.dumps(facts, ensure_ascii=False, default=str)}])
    fmt = {"format": {"type": "json_schema", "schema": SCHEMA}}
    try:
        try:
            # structured verdict; server-side fallback to another model if the main one declines
            resp = client.messages.create(**req, extra_body={"output_config": {"effort": EFFORT, **fmt}, "fallbacks": "default"},
                                          extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"})
        except anthropic.BadRequestError as e:  # a model / account without those options: schema only
            print("ai review: retrying without extras:", getattr(e, "message", e))
            resp = client.messages.create(**req, extra_body={"output_config": fmt})
    except anthropic.AuthenticationError:
        return {"error": "The ANTHROPIC_API_KEY was rejected. Check it in the Render environment."}
    except anthropic.PermissionDeniedError:
        return {"error": "The API key isn't allowed to use this model (check the Anthropic Console)."}
    except anthropic.RateLimitError:
        return {"error": "Claude is busy or your Anthropic credit/limit is used up. Check the Console, then try again."}
    except anthropic.APITimeoutError:
        return {"error": "Claude took too long. Try again."}
    except anthropic.APIConnectionError:
        return {"error": "Could not reach Claude."}
    except anthropic.APIStatusError as e:
        print("ai review error:", e.status_code, getattr(e, "message", e))
        return {"error": f"Claude service error ({e.status_code})."}
    if resp.stop_reason == "refusal":
        return {"error": "Claude declined to judge this one."}
    if resp.stop_reason != "end_turn":  # max_tokens, schema_enforcement_failed, ...
        return {"error": f"Claude's answer was incomplete ({resp.stop_reason}). Try again."}
    text = next((b.text for b in reversed(resp.content) if getattr(b, "type", "") == "text"), "")
    try:
        out = json.loads(text)
    except ValueError:
        return {"error": "Claude's answer couldn't be read. Try again."}
    if out.get("verdict") not in ("TAKE", "WAIT", "SKIP"):
        return {"error": "Claude's answer couldn't be read. Try again."}
    u = getattr(resp, "usage", None)
    # rough cost at Opus 5.x prices ($4 / $20 per million tokens in / out); other models differ
    out.update(model=resp.model, at=facts["time_now_ist"][-5:], side=facts["side"],
               cost_usd=round(((u.input_tokens or 0) * 4 + (u.output_tokens or 0) * 20) / 1e6, 4)
               if u and str(resp.model).startswith("claude-opus-5") else None)
    with _lock:
        _cache[key] = (time.time(), out)
        if len(_cache) > 300:
            _cache.clear()
    return out
