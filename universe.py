"""Stock universes, read from NSE's official index files in data/.

To update after NSE changes an index (it reviews them every March and September), download the
fresh file and replace the one in data/:
  data/nifty50.csv      https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv
  data/niftynext50.csv  https://nsearchives.nseindia.com/content/indices/ind_niftynext50list.csv
  data/nifty500.csv     https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv
Symbols are NSE tickers (Yahoo adds '.NS'). Only shares are kept: REIT units (series RR) are skipped.
"""
import csv
from pathlib import Path

DATA = Path(__file__).parent / "data"


NAMES = {}  # symbol -> company name, for the chart search box


def _load(name):
    out = []
    with open(DATA / name, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sym = r.get("Symbol", "").strip()
            if sym and r.get("Series", "EQ").strip() in ("EQ", "BE"):
                out.append(sym)
                NAMES[sym] = r.get("Company Name", "").strip()
    return out


NIFTY_50 = _load("nifty50.csv")
NIFTY_NEXT_50 = _load("niftynext50.csv")
NIFTY_500 = _load("nifty500.csv")

UNIVERSES = {
    "nifty50": {"name": "Nifty 50", "symbols": NIFTY_50},
    "next50": {"name": "Nifty Next 50", "symbols": NIFTY_NEXT_50},
    "nifty100": {"name": "Nifty 100", "symbols": NIFTY_50 + NIFTY_NEXT_50},
    "nifty500": {"name": "Nifty 500", "symbols": NIFTY_500},
}

# Indices you can open in the Chart tab: name typed -> (data ticker, display name)
CHART_INDICES = {
    "NIFTY": ("^NSEI", "NIFTY 50"),
    "BANKNIFTY": ("^NSEBANK", "NIFTY BANK"),
    "SENSEX": ("^BSESN", "S&P BSE SENSEX"),
    "NIFTYIT": ("^CNXIT", "NIFTY IT"),
    "INDIAVIX": ("^INDIAVIX", "India VIX"),
}
CHART_ALIASES = {"NIFTY50": "NIFTY", "NIFTY 50": "NIFTY", "BANK NIFTY": "BANKNIFTY", "NIFTYBANK": "BANKNIFTY",
                 "NIFTY BANK": "BANKNIFTY", "NIFTY IT": "NIFTYIT", "VIX": "INDIAVIX", "INDIA VIX": "INDIAVIX"}


def chart_ticker(symbol):
    """Typed symbol -> (canonical symbol, data ticker). Stocks get Yahoo's '.NS' suffix."""
    s = " ".join(symbol.upper().split())
    s = CHART_ALIASES.get(s, s)
    if s in CHART_INDICES:
        return s, CHART_INDICES[s][0]
    return s.replace(" ", ""), s.replace(" ", "") + ".NS"


INDEX_TICKERS = {"NIFTY 50": "^NSEI", "BANK NIFTY": "^NSEBANK", "NIFTY IT": "^CNXIT", "INDIA VIX": "^INDIAVIX"}
