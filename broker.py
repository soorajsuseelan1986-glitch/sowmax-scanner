"""Alice Blue trading for the site, sent through a HOME ORDER AGENT.

SEBI (from 1 Apr 2026) wants API orders to come from a static IP registered with the broker. The site runs on
Render (shared addresses), so every Alice Blue trading call is queued here and carried out by home_agent.py on the
user's own computer (home static IP). The agent long-polls /api/agent/poll with AGENT_TOKEN, makes the call to
Alice Blue and posts the answer back.

Flow of a trade: Connect Alice Blue (same redirect sign-in as "Login with Alice Blue"; the session is kept in
memory only) -> Buy on a stock or option -> preview (instrument from Alice Blue's contract list, quantity, prices
rounded to the tick, margin check) -> confirm -> INTRADAY BUY (LIMIT or MARKET) -> when it fills, a stop-loss SELL
(SL order) at the plan's stop for the filled quantity. The target is shown; "Exit now" cancels the stop and sells
at market.

Safety: TRADING_ENABLED=1 is needed to send orders; each order is limited to MAX_ORDER_VALUE; orders only
09:15-15:15 IST on trading days; one-time preview tickets (no double orders); the agent only calls a fixed list of
Alice Blue endpoints and has its own value limit.
"""
import io
import json
import math
import os
import threading
import time
import uuid
from collections import deque
from datetime import date, datetime

import pandas as pd

import market_calendar
from scanner import IST

AB_BASE = "https://a3.aliceblueonline.com/open-api/od/v1"
CM_URL = "https://v2api.aliceblueonline.com/restpy/static/contract_master/V2/{}.csv"
AGENT_TOKEN = os.environ.get("AGENT_TOKEN", "").strip()
TRADING_ENABLED = os.environ.get("TRADING_ENABLED", "") == "1"
MAX_ORDER_VALUE = float(os.environ.get("MAX_ORDER_VALUE") or 50000)
OPEN_MIN, LAST_MIN = 9 * 60 + 15, 15 * 60 + 15  # new orders only in this window
TICKET_TTL = 180  # seconds a preview can be confirmed
LOG = os.path.join(os.path.dirname(__file__), "data", "orders.log")
OPTION_EXCH = {"NIFTY": "NFO", "BANKNIFTY": "NFO", "SENSEX": "BFO"}


class BrokerError(Exception):
    pass


def _now():
    return pd.Timestamp.now(tz=IST)


def _log(kind, **kw):
    line = {"t": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **kw}
    print("[broker]", json.dumps(line, default=str))
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as f:
            f.write(json.dumps(line, default=str) + "\n")
    except OSError:
        pass


# --------------------------------------------------------------------------
# Connection (Alice Blue session, in memory only)
# --------------------------------------------------------------------------

_conn = {"client": None, "session": None, "at": None}


def connect(client, user_session):
    _conn.update(client=str(client).upper(), session=user_session, at=_now())
    _log("connected", client=_conn["client"])


def disconnect():
    _conn.update(client=None, session=None, at=None)
    _log("disconnected")


def connected():
    return bool(_conn["session"])


# --------------------------------------------------------------------------
# Home agent channel
# --------------------------------------------------------------------------

_queue = deque()
_cv = threading.Condition()
_pending = {}
_agent = {"last": 0.0, "info": {}}
AGENT_PATHS = {  # the only Alice Blue calls the site asks for (the agent keeps its own copy of this list)
    ("POST", "/orders/placeorder"), ("POST", "/orders/cancel"), ("GET", "/orders/book"), ("POST", "/orders/history"),
    ("GET", "/positions"), ("GET", "/limits"), ("POST", "/orders/checkMargin"),
}


def agent_online():
    return time.time() - _agent["last"] < 45


def agent_poll(info, wait=20):
    """The agent waits here for the next job (long poll)."""
    _agent["last"], _agent["info"] = time.time(), info or {}
    with _cv:
        if not _queue:
            _cv.wait(wait)
        job = _queue.popleft() if _queue else None
    _agent["last"] = time.time()
    return job


def agent_result(job_id, result):
    p = _pending.get(job_id)
    if p:
        p["res"] = result
        p["ev"].set()


def _ok(j):
    return isinstance(j, dict) and str(j.get("status") or j.get("stat") or "").lower() == "ok"


def _msg(j):
    if not isinstance(j, dict):
        return str(j)[:200]
    return j.get("message") or j.get("emsg") or j.get("error") or json.dumps(j)[:200]


def call(method, path, body=None, timeout=20):
    """One Alice Blue API call, made by the home agent. Returns the JSON reply (raises BrokerError)."""
    if (method, path) not in AGENT_PATHS:
        raise BrokerError(f"Not allowed: {method} {path}")
    if not connected():
        raise BrokerError("Connect your Alice Blue account first.")
    if not agent_online():
        raise BrokerError("The home order agent isn't running. Start home_agent.py on your computer.")
    jid = uuid.uuid4().hex
    job = {"id": jid, "method": method, "path": path, "body": body, "session": _conn["session"], "client": _conn["client"]}
    ev = threading.Event()
    _pending[jid] = {"ev": ev, "res": None}
    with _cv:
        _queue.append(job)
        _cv.notify_all()
    if not ev.wait(timeout):
        with _cv:
            taken = job not in _queue
            if not taken:
                _queue.remove(job)
        _pending.pop(jid, None)
        raise BrokerError("No answer from the home order agent." +
                          (" It may still have reached Alice Blue: check the order book before trying again." if taken else ""))
    res = _pending.pop(jid)["res"] or {}
    if res.get("error"):
        raise BrokerError(f"Home agent: {res['error']}")
    j = res.get("json")
    if res.get("http", 200) in (401, 403) or (isinstance(j, dict) and "session" in _msg(j).lower()):
        raise BrokerError(f"Alice Blue refused the session ({_msg(j)}). Click Connect Alice Blue again.")
    return j


# --------------------------------------------------------------------------
# Instruments (Alice Blue contract master, downloaded once a day)
# --------------------------------------------------------------------------

_cm, _cm_lock = {}, threading.Lock()


def _master(exch):
    import requests
    with _cm_lock:
        day = _now().date()
        hit = _cm.get(exch)
        if hit and hit[0] == day:
            return hit[1]
        r = requests.get(CM_URL.format(exch), timeout=60)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text), dtype=str)
        if exch == "NSE":
            df = df[df["Group Name"] == "EQ"][["Symbol", "Token", "Trading Symbol", "Lot Size", "Tick Size"]]
        else:
            df = df[["Symbol", "Token", "Option Type", "Strike Price", "Trading Symbol", "Expiry Date", "Lot Size", "Tick Size"]]
            df = df[df["Symbol"].isin(["NIFTY", "BANKNIFTY", "SENSEX"])]
        _cm[exch] = (day, df)
        return df


def instrument_stock(symbol):
    df = _master("NSE")
    row = df[df["Symbol"] == symbol.upper()]
    if not len(row):
        raise BrokerError(f"{symbol} isn't in Alice Blue's NSE equity list.")
    r = row.iloc[0]
    return {"exchange": "NSE", "token": str(r["Token"]), "symbol": r["Trading Symbol"], "name": symbol.upper(),
            "lot": int(float(r["Lot Size"] or 1)), "tick": float(r["Tick Size"] or 0.05)}


def instrument_option(key, kind, strike, expiry):
    exch = OPTION_EXCH[key]
    df = _master(exch)
    row = df[(df["Symbol"] == key) & (df["Option Type"] == kind) & (df["Expiry Date"] == expiry)
             & (pd.to_numeric(df["Strike Price"], errors="coerce") == float(strike))]
    if not len(row):
        raise BrokerError(f"{key} {strike} {kind} expiring {expiry} isn't in Alice Blue's {exch} list.")
    r = row.iloc[0]
    return {"exchange": exch, "token": str(r["Token"]), "symbol": r["Trading Symbol"],
            "name": f"{key} {int(float(strike))} {kind} {expiry}",
            "lot": int(float(r["Lot Size"] or 1)), "tick": float(r["Tick Size"] or 0.05)}


def _tick(price, tick, how="near"):
    n = price / tick
    n = math.floor(n + 1e-9) if how == "down" else math.ceil(n - 1e-9) if how == "up" else round(n)
    return round(n * tick, 2)


# --------------------------------------------------------------------------
# Preview -> place -> watch
# --------------------------------------------------------------------------

_tickets, _orders, _olock = {}, {}, threading.Lock()


def _window_ok(now=None):
    now = now or _now()
    m = now.hour * 60 + now.minute
    if not market_calendar.is_trading_day(now.date()):
        return "The market is closed today."
    if m < OPEN_MIN:
        return "Orders open at 9:15."
    if m >= LAST_MIN:
        return "No new intraday orders after 15:15."
    return ""


def status():
    return {"connected": connected(), "client": _conn["client"],
            "connected_at": _conn["at"].strftime("%d %b %H:%M") if _conn["at"] is not None else None,
            "agent": agent_online(), "agent_info": _agent["info"], "agent_seen": int(time.time() - _agent["last"]) if _agent["last"] else None,
            "trading": TRADING_ENABLED, "max_value": MAX_ORDER_VALUE, "window": _window_ok() or "open",
            "token_set": bool(AGENT_TOKEN)}


def preview(req):
    kind = req.get("kind")
    if kind == "stock":
        ins = instrument_stock(str(req.get("symbol", "")))
    elif kind == "option":
        key = str(req.get("key", "")).upper()
        if key not in OPTION_EXCH:
            raise BrokerError("Unknown index.")
        ins = instrument_option(key, str(req.get("type", "")).upper(), float(req["strike"]), str(req.get("expiry", "")))
    else:
        raise BrokerError("Unknown order kind.")
    entry, stop = float(req["entry"]), float(req["stop"])
    target = float(req.get("target") or 0) or None
    if not (0 < stop < entry):
        raise BrokerError("The stop-loss must be below the buy price.")
    lot = ins["lot"]
    qty = int(req.get("qty") or 0)
    qty = max(lot, qty - qty % lot)
    price = _tick(entry, ins["tick"])
    trig = _tick(stop, ins["tick"], "down")
    sl_limit = _tick(max(trig * (0.97 if kind == "option" else 0.99), ins["tick"]), ins["tick"], "down")
    notes = []
    if qty * price > MAX_ORDER_VALUE and lot * price <= MAX_ORDER_VALUE:
        fit = int(MAX_ORDER_VALUE // (price * lot)) * lot
        notes.append(f"Quantity cut from {qty} to {fit} to stay under the ₹{MAX_ORDER_VALUE:,.0f} order limit.")
        qty = fit
    value = round(qty * price, 2)
    out = {"instrument": ins, "kind": kind, "qty": qty, "lot": lot, "price": price, "stop": trig, "sl_limit": sl_limit,
           "target": _tick(target, ins["tick"]) if target else None, "value": value,
           "risk": round(qty * (price - trig), 2), "reward": round(qty * (target - price), 2) if target else None,
           "margin": None, "problems": [], "notes": notes, "max_value": MAX_ORDER_VALUE, "label": req.get("label") or ins["name"]}
    if value > MAX_ORDER_VALUE:
        out["problems"].append(f"Order value ₹{value:,.0f} is above the limit of ₹{MAX_ORDER_VALUE:,.0f} (MAX_ORDER_VALUE).")
    w = _window_ok()
    if w:
        out["problems"].append(w)
    if not TRADING_ENABLED:
        out["problems"].append("Trading is switched off on the server (TRADING_ENABLED isn't 1).")
    if not connected():
        out["problems"].append("Alice Blue isn't connected.")
    elif not agent_online():
        out["problems"].append("The home order agent isn't running.")
    else:
        try:
            j = call("POST", "/orders/checkMargin", {
                "exchange": ins["exchange"], "instrumentId": ins["token"], "transactionType": "BUY", "quantity": qty,
                "product": "INTRADAY", "orderComplexity": "REGULAR", "orderType": "LIMIT", "price": price,
                "validity": "DAY", "slTriggerPrice": 0.0})
            res = (j or {}).get("result")
            res = res[0] if isinstance(res, list) and res else res if isinstance(res, dict) else j
            out["margin"] = {k: res.get(k) for k in ("totalCashAvailable", "currentOrderMargin", "fundShort", "rmsValidationCheck")
                             if isinstance(res, dict)} if _ok(j) or isinstance(res, dict) else None
            if not out["margin"]:
                out["margin_note"] = _msg(j)
        except BrokerError as e:
            out["margin_note"] = str(e)
    tid = uuid.uuid4().hex
    with _olock:
        now = time.time()
        for k in [k for k, v in _tickets.items() if now - v["t"] > TICKET_TTL]:
            _tickets.pop(k, None)
        _tickets[tid] = {"t": now, "ticket": out}
    out["ticket_id"] = tid
    out["can_place"] = not out["problems"]
    out["can_place_base"] = not [p for p in out["problems"] if "MAX_ORDER_VALUE" not in p]
    return out


def _order_body(ins, side, qty, order_type, price=0.0, trigger=0.0):
    return [{"exchange": ins["exchange"], "instrumentId": ins["token"], "transactionType": side, "quantity": int(qty),
             "orderComplexity": "REGULAR", "product": "INTRADAY", "orderType": order_type, "validity": "DAY",
             "price": float(price), "slTriggerPrice": float(trigger), "slLegPrice": 0.0, "targetLegPrice": 0.0,
             "disclosedQuantity": 0, "marketProtectionPercent": "", "deviceId": "sowmax", "trailingSlAmount": "",
             "orderTag": "sowmax"}]


def _order_id(j):
    res = (j or {}).get("result") if isinstance(j, dict) else None
    if isinstance(res, list) and res:
        return res[0].get("brokerOrderId")
    if isinstance(res, dict):
        return res.get("brokerOrderId")
    return None


def place(ticket_id, qty, order_type, price):
    with _olock:
        t = _tickets.pop(ticket_id, None)  # one-time: a second click can't place a second order
    if not t or time.time() - t["t"] > TICKET_TTL:
        raise BrokerError("This order screen expired. Open Buy again to get fresh prices.")
    tk = t["ticket"]
    ins = tk["instrument"]
    if not TRADING_ENABLED:
        raise BrokerError("Trading is switched off on the server (TRADING_ENABLED isn't 1).")
    w = _window_ok()
    if w:
        raise BrokerError(w)
    qty = int(qty)
    if qty <= 0 or qty % ins["lot"]:
        raise BrokerError(f"Quantity must be a multiple of the lot size ({ins['lot']}).")
    order_type = "MARKET" if order_type == "MARKET" else "LIMIT"
    price = _tick(float(price), ins["tick"]) if order_type == "LIMIT" else 0.0
    ref = price or tk["price"]
    if order_type == "LIMIT" and abs(price / tk["price"] - 1) > 0.05:
        raise BrokerError(f"Price ₹{price} is more than 5% away from ₹{tk['price']}: check it and open Buy again.")
    if ref <= tk["stop"]:
        raise BrokerError("The buy price is at or below the stop-loss.")
    value = qty * ref
    if value > MAX_ORDER_VALUE:
        raise BrokerError(f"Order value ₹{value:,.0f} is above the limit of ₹{MAX_ORDER_VALUE:,.0f}.")
    j = call("POST", "/orders/placeorder", _order_body(ins, "BUY", qty, order_type, price))
    oid = _order_id(j)
    if not _ok(j) or not oid:
        _log("order_refused", ins=ins["symbol"], qty=qty, reply=j)
        raise BrokerError(f"Alice Blue refused the order: {_msg(j)}")
    rec = {"id": oid, "ins": ins, "label": tk["label"], "qty": qty, "order_type": order_type, "price": price,
           "stop": tk["stop"], "sl_limit": tk["sl_limit"], "target": tk["target"], "state": "OPEN", "filled": 0,
           "avg": None, "reason": "", "sl_id": None, "sl_state": None, "placed": _now().strftime("%H:%M:%S"),
           "events": [f"{_now().strftime('%H:%M:%S')} BUY {qty} {ins['symbol']} {order_type}{f' @ ₹{price}' if price else ''} → order {oid}"]}
    with _olock:
        _orders[oid] = rec
    _log("order_placed", id=oid, ins=ins["symbol"], qty=qty, type=order_type, price=price, stop=tk["stop"])
    _ensure_watcher()
    return _public(rec)


def _public(rec):
    return {k: v for k, v in rec.items() if k != "ins"} | {"symbol": rec["ins"]["symbol"], "exchange": rec["ins"]["exchange"]}


def orders():
    with _olock:
        return [_public(r) for r in sorted(_orders.values(), key=lambda r: r["placed"], reverse=True)]


def _book():
    j = call("GET", "/orders/book")
    res = (j or {}).get("result") if isinstance(j, dict) else None
    return {str(o.get("brokerOrderId")): o for o in (res or []) if isinstance(o, dict)}


def _st(o):
    return str((o or {}).get("orderStatus") or "").upper()


def _place_stop(rec, qty):
    ins = rec["ins"]
    j = call("POST", "/orders/placeorder", _order_body(ins, "SELL", qty, "SL", rec["sl_limit"], rec["stop"]))
    sid = _order_id(j)
    t = _now().strftime("%H:%M:%S")
    if _ok(j) and sid:
        rec["sl_id"], rec["sl_state"] = sid, "OPEN"
        rec["events"].append(f"{t} stop-loss SELL {qty} trigger ₹{rec['stop']} (limit ₹{rec['sl_limit']}) → order {sid}")
        _log("stop_placed", id=rec["id"], sl=sid, qty=qty, trigger=rec["stop"])
    else:
        rec["sl_state"] = "FAILED"
        rec["events"].append(f"{t} ⚠ stop-loss order refused: {_msg(j)}. PLACE IT YOURSELF in Alice Blue.")
        _log("stop_refused", id=rec["id"], reply=j)


_watch = {"thread": None}


def _ensure_watcher():
    if _watch["thread"] and _watch["thread"].is_alive():
        return
    th = threading.Thread(target=_watch_loop, daemon=True)
    _watch["thread"] = th
    th.start()


def _watch_loop():
    """Follow the site's orders: when a BUY fills, place its stop-loss; track the stop's state."""
    while True:
        with _olock:
            live = [r for r in _orders.values() if r["state"] in ("OPEN", "PARTIAL") or r["sl_state"] == "OPEN"]
        if not live:
            return
        try:
            book = _book()
        except BrokerError as e:
            for r in live:
                if not r["events"] or "can't check" not in r["events"][-1]:
                    r["events"].append(f"{_now().strftime('%H:%M:%S')} can't check the order: {e}")
            time.sleep(10)
            continue
        for r in live:
            o = book.get(str(r["id"]))
            if o and r["state"] in ("OPEN", "PARTIAL"):
                st, filled = _st(o), int(float(o.get("filledQuantity") or 0))
                r["filled"], r["avg"] = filled, o.get("averageTradedPrice")
                if st in ("COMPLETE", "COMPLETED", "FILLED", "EXECUTED"):
                    r["state"] = "FILLED"
                    r["events"].append(f"{_now().strftime('%H:%M:%S')} filled {filled} @ ₹{r['avg']}")
                    _place_stop(r, filled or r["qty"])
                elif st in ("REJECTED", "CANCELLED", "CANCELED"):
                    r["state"], r["reason"] = st, o.get("rejectionReason") or ""
                    r["events"].append(f"{_now().strftime('%H:%M:%S')} {st.lower()}{': ' + r['reason'] if r['reason'] else ''}")
                    if filled:
                        _place_stop(r, filled)
                elif filled and filled < r["qty"]:
                    r["state"] = "PARTIAL"
            if r["sl_state"] == "OPEN" and r["sl_id"]:
                s = book.get(str(r["sl_id"]))
                st = _st(s)
                if st in ("COMPLETE", "COMPLETED", "FILLED", "EXECUTED"):
                    r["sl_state"] = "HIT"
                    r["events"].append(f"{_now().strftime('%H:%M:%S')} stop-loss filled @ ₹{s.get('averageTradedPrice')}")
                elif st in ("REJECTED", "CANCELLED", "CANCELED"):
                    r["sl_state"] = st
                    r["events"].append(f"{_now().strftime('%H:%M:%S')} ⚠ stop-loss {st.lower()}: {s.get('rejectionReason') or ''}")
        time.sleep(3)


def cancel(order_id):
    with _olock:
        rec = _orders.get(str(order_id))
    if not rec:
        raise BrokerError("Not an order placed from this site.")
    j = call("POST", "/orders/cancel", {"brokerOrderId": rec["id"]})
    if not _ok(j):
        raise BrokerError(f"Alice Blue didn't cancel it: {_msg(j)}")
    rec["events"].append(f"{_now().strftime('%H:%M:%S')} cancel requested")
    _log("cancel", id=rec["id"])
    return _public(rec)


def exit_now(order_id):
    """Cancel the stop-loss and sell the filled quantity at market."""
    with _olock:
        rec = _orders.get(str(order_id))
    if not rec:
        raise BrokerError("Not an order placed from this site.")
    qty = rec["filled"] or (rec["qty"] if rec["state"] == "FILLED" else 0)
    if not qty:
        raise BrokerError("Nothing filled yet: use Cancel instead.")
    if rec["sl_state"] == "HIT":
        raise BrokerError("The stop-loss already sold this position.")
    if rec["sl_id"] and rec["sl_state"] == "OPEN":
        j = call("POST", "/orders/cancel", {"brokerOrderId": rec["sl_id"]})
        if not _ok(j):
            raise BrokerError(f"Couldn't cancel the stop-loss first ({_msg(j)}), so nothing was sold.")
        rec["sl_state"] = "CANCELLED"
    j = call("POST", "/orders/placeorder", _order_body(rec["ins"], "SELL", qty, "MARKET"))
    xid = _order_id(j)
    t = _now().strftime("%H:%M:%S")
    if not _ok(j) or not xid:
        rec["events"].append(f"{t} ⚠ exit refused: {_msg(j)}. The stop-loss was cancelled: SELL IT YOURSELF in Alice Blue.")
        _log("exit_refused", id=rec["id"], reply=j)
        raise BrokerError(f"Alice Blue refused the exit: {_msg(j)}. The stop-loss was cancelled: sell it yourself in Alice Blue.")
    rec["state"] = "EXITED"
    rec["events"].append(f"{t} exit: SELL {qty} at market → order {xid}")
    _log("exit", id=rec["id"], exit_id=xid, qty=qty)
    return _public(rec)


def account():
    """Funds and positions (both through the agent)."""
    out = {}
    for name, path in (("limits", "/limits"), ("positions", "/positions")):
        try:
            j = call("GET", path)
            out[name] = (j or {}).get("result") if isinstance(j, dict) and "result" in j else j
        except BrokerError as e:
            out[name + "_error"] = str(e)
    return out
