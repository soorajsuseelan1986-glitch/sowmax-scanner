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


def _load(name):
    with open(DATA / name, newline="", encoding="utf-8-sig") as f:
        return [r["Symbol"].strip() for r in csv.DictReader(f)
                if r.get("Symbol", "").strip() and r.get("Series", "EQ").strip() in ("EQ", "BE")]


NIFTY_50 = _load("nifty50.csv")
NIFTY_NEXT_50 = _load("niftynext50.csv")
NIFTY_500 = _load("nifty500.csv")

UNIVERSES = {
    "nifty50": {"name": "Nifty 50", "symbols": NIFTY_50},
    "next50": {"name": "Nifty Next 50", "symbols": NIFTY_NEXT_50},
    "nifty100": {"name": "Nifty 100", "symbols": NIFTY_50 + NIFTY_NEXT_50},
    "nifty500": {"name": "Nifty 500", "symbols": NIFTY_500},
}

INDEX_TICKERS = {"NIFTY 50": "^NSEI", "BANK NIFTY": "^NSEBANK", "NIFTY IT": "^CNXIT", "INDIA VIX": "^INDIAVIX"}
