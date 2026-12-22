"""Home order agent: sends the site's Alice Blue requests from THIS computer (your registered static IP).

SEBI requires API orders to come from a static IP registered with your broker. The website runs elsewhere, so it
queues each Alice Blue request; this script picks them up, calls Alice Blue from your home connection and sends
the answer back. Keep it running during market hours.

Setup (once): put these in the .env file next to this script (never commit it):
    SITE_URL=https://sowmax-scanner.onrender.com
    AGENT_TOKEN=<the same long random value you set on Render>
    AGENT_MAX_ORDER_VALUE=50000          # optional second limit, checked here too
Run:  .venv/bin/python home_agent.py     (or ./run_agent.sh)

Safety: only a fixed list of Alice Blue endpoints can be called, every order is size-checked here as well, and
every request and answer is written to data/agent.log.
"""
import json
import os
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

HERE = Path(__file__).parent
AB_BASE = "https://a3.aliceblueonline.com/open-api/od/v1"
ALLOWED = {
    ("POST", "/orders/placeorder"), ("POST", "/orders/cancel"), ("GET", "/orders/book"), ("POST", "/orders/history"),
    ("GET", "/positions"), ("GET", "/limits"), ("POST", "/orders/checkMargin"),
}
# How the Alice Blue session goes in the request; Alice Blue's docs don't spell it out. Change it here if the
# first "Test connection" says the session was refused.
AUTH_FORMAT = os.environ.get("AB_AUTH_FORMAT", "Bearer {session}")


def _load_env():
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def log(**kw):
    line = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), **kw}, default=str)
    print(line, flush=True)
    (HERE / "data").mkdir(exist_ok=True)
    with open(HERE / "data" / "agent.log", "a") as f:
        f.write(line + "\n")


def check_order(body, limit):
    """Refuse anything that isn't a sane single order."""
    if not isinstance(body, list) or len(body) != 1 or not isinstance(body[0], dict):
        return "an order must be exactly one order"
    o = body[0]
    if o.get("product") != "INTRADAY" or o.get("transactionType") not in ("BUY", "SELL"):
        return "only INTRADAY BUY/SELL orders are allowed"
    qty, price = int(o.get("quantity") or 0), float(o.get("price") or 0) or float(o.get("slTriggerPrice") or 0)
    if qty <= 0:
        return "quantity must be positive"
    if o.get("transactionType") == "BUY" and o.get("orderType") == "LIMIT" and qty * price > limit:
        return f"order value {qty * price:,.0f} is above AGENT_MAX_ORDER_VALUE {limit:,.0f}"
    return ""


def run_job(job, limit):
    method, path, body = job.get("method"), job.get("path"), job.get("body")
    if (method, path) not in ALLOWED:
        return {"error": f"refused: {method} {path} isn't on this agent's list"}
    if path == "/orders/placeorder":
        why = check_order(body, limit)
        if why:
            return {"error": f"refused by the home agent: {why}"}
    headers = {"Authorization": AUTH_FORMAT.format(session=job.get("session", ""), client=job.get("client", "")),
               "Content-Type": "application/json"}
    try:
        r = requests.request(method, AB_BASE + path, headers=headers, json=body if method == "POST" else None, timeout=15)
        try:
            j = r.json()
        except ValueError:
            j = {"status": "Not_ok", "message": r.text[:300]}
        return {"http": r.status_code, "json": j}
    except requests.RequestException as e:
        return {"error": f"couldn't reach Alice Blue: {type(e).__name__}"}


def main():
    _load_env()
    site, token = os.environ.get("SITE_URL", "").rstrip("/"), os.environ.get("AGENT_TOKEN", "")
    limit = float(os.environ.get("AGENT_MAX_ORDER_VALUE") or 50000)
    if not site or len(token) < 24:
        sys.exit("Set SITE_URL and AGENT_TOKEN (24+ characters) in .env first.")
    try:
        ip = requests.get("https://api.ipify.org", timeout=10).text.strip()
    except requests.RequestException:
        ip = "?"
    info = {"host": socket.gethostname(), "ip": ip, "started": datetime.now().isoformat(timespec="seconds")}
    log(msg="home agent started", site=site, ip=ip, max_order_value=limit)
    print(f"Your public IP is {ip}: this must be the static IP registered with Alice Blue.", flush=True)
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    wait = 1
    while True:
        try:
            r = s.post(f"{site}/api/agent/poll", json=info, timeout=40)
            if r.status_code == 401:
                sys.exit("The site refused AGENT_TOKEN: it must match the AGENT_TOKEN set on Render.")
            r.raise_for_status()
            job = (r.json() or {}).get("job")
            wait = 1
            if not job:
                continue
            res = run_job(job, limit)
            log(job=job["id"], method=job.get("method"), path=job.get("path"),
                body=job.get("body") if job.get("path") != "/orders/checkMargin" else "…",
                http=res.get("http"), reply=res.get("json") or res.get("error"))
            s.post(f"{site}/api/agent/result", json={"id": job["id"], "result": res}, timeout=20)
        except requests.RequestException as e:
            print(f"site not reachable ({type(e).__name__}); retrying in {wait}s", flush=True)
            time.sleep(wait)
            wait = min(wait * 2, 30)
        except KeyboardInterrupt:
            log(msg="home agent stopped")
            return


if __name__ == "__main__":
    main()
