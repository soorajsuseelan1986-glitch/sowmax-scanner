"""Fundamental score (0-100) for a stock: is the business behind a falling price still healthy?

Used by Swing -> Reversal setups: a stock that has fallen hard is a better reversal candidate if the
company is profitable, earns well on its capital, isn't drowning in debt, is still growing and turns
profit into cash. Six parts (points):

  Profitable       20  positive earnings (EPS); margin >= 10% full, >= 5% most, > 0 some
  Return on equity 20  >= 18% full, >= 12% most, >= 8% some
  Debt             15  debt/equity <= 0.3 full, <= 0.8, <= 1.5 (banks/finance: return on assets instead)
  Growth           20  revenue and earnings growth vs a year ago (latest quarter), 10 each
  Cash flow        15  operating cash flow > 0, free cash flow > 0 (not used for banks/finance)
  Valuation        10  P/E <= 25 full, <= 40, <= 60 (loss-making: 0)

Missing numbers are left out and the score is scaled to what is known (needs at least 50 of the 100
points' worth of data). Grade: Strong >= 75, Good >= 55, Weak >= 35, Poor below.
Negative equity scores 0 for return on equity and debt; a missing ROE counts as 0; a profit margin
over 40% outside finance is treated as a likely one-off gain (half points).

Data: Yahoo Finance (via yfinance). A snapshot for the Nifty 500 lives in data/fundamentals.json
(refresh it with `python fundamentals.py`), so the score works even if Yahoo blocks the server; the
app refreshes entries older than a week in the background when Yahoo answers.
"""
import json
import threading
import time
from pathlib import Path

FILE = Path(__file__).with_name("data") / "fundamentals.json"
FIELDS = ["sector", "industry", "marketCap", "trailingPE", "forwardPE", "priceToBook", "returnOnEquity",
          "returnOnAssets", "debtToEquity", "profitMargins", "revenueGrowth", "earningsGrowth",
          "earningsQuarterlyGrowth", "freeCashflow", "operatingCashflow", "trailingEps"]
MAX_AGE = 7 * 86400  # fundamentals change with quarterly results: a week old is fine
FINANCIAL = ("Financial Services",)

_lock = threading.Lock()
_data = {}  # symbol -> {"ts": fetched-at, **FIELDS}
_queue, _busy = [], [False]
_tried = {}  # symbol -> last failed attempt: don't ask Yahoo again for a day


def _load():
    try:
        _data.update(json.loads(FILE.read_text()))
    except Exception as e:
        print("[fundamentals] no snapshot:", e)


_load()


def fetch(sym):
    """Latest numbers from Yahoo (about 0.5 s). Raises if Yahoo doesn't answer."""
    import yfinance as yf
    info = yf.Ticker(sym + ".NS").info or {}
    if not info.get("marketCap") and not info.get("trailingEps"):
        raise ValueError("no fundamentals")
    return {"ts": int(time.time()), **{k: info.get(k) for k in FIELDS}}


def _worker():
    while True:
        with _lock:
            if not _queue:
                _busy[0] = False
                return
            sym = _queue.pop(0)
        try:
            d = fetch(sym)
            with _lock:
                _data[sym] = d
        except Exception as e:
            _tried[sym] = time.time()
            print(f"[fundamentals] {sym}: {type(e).__name__} {e}")
        time.sleep(0.5)  # gentle on Yahoo


def refresh_later(symbols):
    """Queue stale / missing symbols for a background refresh (never blocks a scan)."""
    now = time.time()
    with _lock:
        stale = [s for s in symbols if now - (_data.get(s) or {}).get("ts", 0) > MAX_AGE and s not in _queue
                 and now - _tried.get(s, 0) > 86400]
        _queue.extend(stale[:60])
        start = bool(_queue) and not _busy[0]
        if start:
            _busy[0] = True
    if start:
        threading.Thread(target=_worker, daemon=True).start()


def _pts(v, steps):
    """Points for the first threshold v reaches: steps = [(min, points), ...] from best down."""
    for lo, p in steps:
        if v >= lo:
            return p
    return 0


def score(sym):
    """{"score", "grade", "items": [...], "asof", ...} or None if there is too little data."""
    with _lock:
        d = _data.get(sym)
    if not d:
        return None
    fin = d.get("sector") in FINANCIAL
    items = []  # (label, points, max, detail)

    def add(label, pts, mx, detail):
        items.append({"label": label, "pts": pts, "max": mx, "detail": detail})

    eps, pm = d.get("trailingEps"), d.get("profitMargins")
    neg_equity = (d.get("priceToBook") or 0) < 0  # book value below zero: losses have eaten the equity
    if eps is not None or pm is not None:
        detail = " · ".join(x for x in (f"EPS ₹{eps:.2f}" if eps is not None else "",
                                        f"profit margin {pm * 100:.1f}%" if pm is not None else "") if x)
        if (eps is not None and eps <= 0) or (pm is not None and pm <= 0):
            pts = 0
        elif pm is not None and pm > 0.4 and not fin:
            pts, detail = 10, detail + " (unusually high: likely a one-off gain)"
        else:
            pts = _pts((pm if pm is not None else 0.1) * 100, [(10, 20), (5, 14), (0, 8)])
        add("Profitable", pts, 20, detail)
    roe = d.get("returnOnEquity")
    if neg_equity:
        add("Return on equity", 0, 20, "negative equity (book value below zero)")
    elif roe is not None:
        add("Return on equity", _pts(roe * 100, [(18, 20), (12, 14), (8, 8)]), 20, f"ROE {roe * 100:.1f}% (18%+ is strong)")
    else:
        add("Return on equity", 0, 20, "not reported")
    if fin:
        roa = d.get("returnOnAssets")
        if roa is not None:
            add("Return on assets (finance)", _pts(roa * 100, [(1.5, 15), (1.0, 10), (0.5, 5)]), 15, f"ROA {roa * 100:.2f}% (1.5%+ is strong for a lender)")
    else:
        de = d.get("debtToEquity")
        if neg_equity:
            add("Debt", 0, 15, "debt larger than equity (negative equity)")
        elif de is not None:
            add("Debt", _pts(-de / 100, [(-0.3, 15), (-0.8, 10), (-1.5, 5)]), 15, f"debt/equity {de / 100:.2f} (under 0.3 is low)")
    rg, eg = d.get("revenueGrowth"), d.get("earningsGrowth", d.get("earningsQuarterlyGrowth"))
    if eg is None:
        eg = d.get("earningsQuarterlyGrowth")
    if rg is not None or eg is not None:
        g = (_pts(rg * 100, [(10, 10), (0, 5)]) if rg is not None else 0) + (_pts(eg * 100, [(10, 10), (0, 5)]) if eg is not None else 0)
        mx = (10 if rg is not None else 0) + (10 if eg is not None else 0)
        add("Growth", g, mx, " · ".join(x for x in (f"revenue {rg * 100:+.0f}%" if rg is not None else "",
                                                     f"earnings {eg * 100:+.0f}%" if eg is not None else "") if x) + " vs a year ago")
    if not fin:
        ocf, fcf = d.get("operatingCashflow"), d.get("freeCashflow")
        if ocf is not None or fcf is not None:
            c = (8 if (ocf or 0) > 0 else 0) + (7 if (fcf or 0) > 0 else 0)
            mx = (8 if ocf is not None else 0) + (7 if fcf is not None else 0)
            add("Cash flow", c, mx, " · ".join(x for x in (
                ("operating cash flow positive" if ocf > 0 else "operating cash flow negative") if ocf is not None else "",
                ("free cash flow positive" if fcf > 0 else "free cash flow negative") if fcf is not None else "") if x))
    pe = d.get("trailingPE") or d.get("forwardPE")
    if pe is not None or (eps is not None and eps <= 0):
        add("Valuation", _pts(-pe, [(-25, 10), (-40, 6), (-60, 3)]) if pe and pe > 0 else 0, 10,
            f"P/E {pe:.1f} (under 25 is reasonable)" if pe and pe > 0 else "loss-making: no P/E")

    got, mx = sum(i["pts"] for i in items), sum(i["max"] for i in items)
    if mx < 50:
        return None
    s = round(got / mx * 100)
    grade = "Strong" if s >= 75 else "Good" if s >= 55 else "Weak" if s >= 35 else "Poor"
    return {"score": s, "grade": grade, "items": items, "sector": d.get("sector"), "industry": d.get("industry"),
            "asof": time.strftime("%d %b %Y", time.localtime(d.get("ts", 0)))}


def build_snapshot(symbols, workers=4):
    """Fetch everything and write data/fundamentals.json (run locally: `python fundamentals.py`)."""
    from concurrent.futures import ThreadPoolExecutor
    out, bad = dict(_data), []

    def one(s):
        try:
            return s, fetch(s)
        except Exception as e:
            return s, e

    with ThreadPoolExecutor(workers) as ex:
        for i, (s, d) in enumerate(ex.map(one, symbols), 1):
            if isinstance(d, dict):
                out[s] = d
            else:
                bad.append(s)
            if i % 50 == 0:
                print(f"{i}/{len(symbols)}")
    FILE.write_text(json.dumps(out, separators=(",", ":"), sort_keys=True))
    print(f"saved {len(out)} stocks to {FILE}; failed: {len(bad)} {bad[:20]}")


if __name__ == "__main__":
    from universe import UNIVERSES
    syms = sorted({s for u in UNIVERSES.values() for s in u["symbols"]})
    build_snapshot(syms)
