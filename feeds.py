"""Picks the live data feed: Groww when connected, else None (the app then uses Yahoo).

A feed module offers: configured(), connected(), download(tickers, period, interval),
option_chain(key, kind, strikes, now) and option_candles(handle). Add another broker by
writing a module with those functions and listing it in FEEDS.
"""
import threading
from contextlib import contextmanager

import groww_data

FEEDS = [groww_data]
_prio = threading.local()


def is_background():
    """True in a thread doing background work (warm-up, refreshes, backtest): it yields API slots to
    requests someone is waiting for."""
    return getattr(_prio, "low", False)


@contextmanager
def background(on=True):
    old = is_background()
    _prio.low = on
    try:
        yield
    finally:
        _prio.low = old


def active():
    for f in FEEDS:
        if f.configured() and f.connected():
            return f
    return None


def name():
    f = active()
    return f.NAME if f else "yahoo"
