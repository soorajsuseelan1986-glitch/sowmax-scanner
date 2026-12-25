"""Sowmax Scanner — Flask server. Run:  .venv/bin/python app.py  then open http://127.0.0.1:5000"""
import hmac
import os
import secrets
import threading
import time
import warnings
from datetime import timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from flask import Flask, abort, jsonify, redirect, request, send_from_directory, session

warnings.filterwarnings("ignore")

import feeds  # noqa: E402
import groww_data  # noqa: E402
import magic  # noqa: E402
import scanner  # noqa: E402
import strategy  # noqa: E402
from scanner import chart_data, run_scan  # noqa: E402
from universe import UNIVERSES  # noqa: E402

from flask.json.provider import DefaultJSONProvider  # noqa: E402
import numpy as np  # noqa: E402


class _JSON(DefaultJSONProvider):
    """Turns numpy numbers/bools (easy to leak from pandas maths) into plain JSON instead of a server error."""
    sort_keys = False

    @staticmethod
    def default(o):
        if isinstance(o, np.bool_):
            return bool(o)
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            return None if np.isnan(o) else float(o)
        return DefaultJSONProvider.default(o)


app = Flask(__name__, static_folder="static", static_url_path="")
app.json = _JSON(app)

# ---- Login -------------------------------------------------------------------
# Credentials come from environment variables (set them in Render → Environment,
# or in a local .env file that run.sh loads). If they're not set, nobody can log in.
APP_USERNAME = os.environ.get("APP_USERNAME", "")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),  # HTTPS-only cookie on Render
)
PUBLIC_PATHS = {"/login", "/style.css", "/quotes.js",  # quotes also show on the sign-in page
                "/login/aliceblue", "/auth/aliceblue/callback",
                "/api/agent/poll", "/api/agent/result"}  # the home order agent uses AGENT_TOKEN, not a cookie

# ---- Sign in with Alice Blue (ANT API, redirect flow) ---------------------------
# The user is sent to Alice Blue, signs in there, and comes back to /auth/aliceblue/callback?authCode=..&userId=..
# The server confirms it with Alice Blue (checksum = SHA-256 of userId + authCode + API secret) and lets in only
# the client IDs listed in ALICEBLUE_ALLOWED_IDS. Sign-in only: the Alice Blue session token isn't kept.
ALICE_APP_CODE = os.environ.get("ALICEBLUE_APP_CODE", "").strip()
ALICE_API_SECRET = os.environ.get("ALICEBLUE_API_SECRET", "").strip()
ALICE_ALLOWED = {x.strip().upper() for x in os.environ.get("ALICEBLUE_ALLOWED_IDS", "").split(",") if x.strip()}
ALICE_LOGIN_URL = "https://ant.aliceblueonline.com/?appcode="
ALICE_USER_URL = "https://a3.aliceblueonline.com/open-api/od/v1/vendor/getUserDetails"


def alice_ready():
    return bool(ALICE_APP_CODE and ALICE_API_SECRET and ALICE_ALLOWED)
LOGIN_HTML = (Path(__file__).parent / "static" / "login.html").read_text()


# Lock out password guessing: 5 wrong tries from one address, or 30 from anywhere, within 15 minutes
# blocks new sign-ins (even with the right password) until the oldest failure is 15 minutes old.
# Kept in memory, which is fine for the single server process. Signed-in browsers are not affected.
FAIL_WINDOW, FAIL_PER_IP, FAIL_TOTAL = 15 * 60, 5, 30
_fails = {}  # ip -> [failure times]
_fails_lock = threading.Lock()


def _client_ip():
    fwd = request.headers.get("X-Forwarded-For", "") if os.environ.get("RENDER") else ""
    return fwd.split(",")[0].strip() or request.remote_addr or "?"


def _lockout_left(ip):
    """Seconds until this address may try again (0 = not locked)."""
    now = time.time()
    with _fails_lock:
        for k in list(_fails):
            _fails[k] = [t for t in _fails[k] if now - t < FAIL_WINDOW]
            if not _fails[k]:
                del _fails[k]
        mine = _fails.get(ip, [])
        everyone = sorted(t for ts in _fails.values() for t in ts)
        waits = []
        if len(mine) >= FAIL_PER_IP:
            waits.append(mine[-FAIL_PER_IP] + FAIL_WINDOW - now)
        if len(everyone) >= FAIL_TOTAL:
            waits.append(everyone[-FAIL_TOTAL] + FAIL_WINDOW - now)
        return max(waits, default=0)


def _note_failure(ip):
    with _fails_lock:
        _fails.setdefault(ip, []).append(time.time())


def _safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else "/"


@app.before_request
def require_login():
    if request.path in PUBLIC_PATHS or session.get("user"):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "login required"}), 401
    return redirect("/login?next=" + quote(request.full_path.rstrip("?")))


def _login_page(error="", status=200):
    if not (APP_USERNAME and APP_PASSWORD):
        error = "Login isn't set up yet. Set APP_USERNAME and APP_PASSWORD on the server."
    msg = f'<p class="err">{escape(error)}</p>' if error else ""
    nxt = escape(_safe_next(request.values.get("next")))
    broker = (f'<div class="or"><span>or</span></div><a class="ab-btn" href="/login/aliceblue?next={quote(_safe_next(request.values.get("next")))}">'
              '<span class="ab-logo">A</span>Login with Alice Blue</a>') if alice_ready() else ""
    return LOGIN_HTML.replace("{{error}}", msg).replace("{{next}}", nxt).replace("{{broker}}", broker), status


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return redirect("/") if session.get("user") else _login_page()
    ip = _client_ip()
    wait = _lockout_left(ip)
    if wait > 0:
        return _login_page(f"Too many failed sign-ins. Try again in {max(1, round(wait / 60))} minutes.", 429)
    user = request.form.get("username", "")
    pw = request.form.get("password", "")
    ok = (APP_USERNAME and APP_PASSWORD
          and hmac.compare_digest(user.encode(), APP_USERNAME.encode())
          and hmac.compare_digest(pw.encode(), APP_PASSWORD.encode()))
    if not ok:
        _note_failure(ip)
        time.sleep(1)  # slow down password guessing
        return _login_page("Wrong user ID or password.", 401)
    session.clear()
    session.permanent = True
    session["user"] = user
    return redirect(_safe_next(request.form.get("next")))


@app.get("/login/aliceblue")
def login_aliceblue():
    """Send the browser to Alice Blue's sign-in page."""
    if not alice_ready():
        return _login_page("Alice Blue sign-in isn't set up on the server yet.", 503)
    session["ab_next"] = _safe_next(request.args.get("next"))
    session["ab_started"] = time.time()  # the callback must follow within 10 minutes, in this browser
    return redirect(ALICE_LOGIN_URL + quote(ALICE_APP_CODE))


def _alice_user(user_id, auth_code):
    """Ask Alice Blue who signed in. Returns (response dict or None, error text)."""
    import hashlib
    import requests as rq
    last = "Alice Blue didn't confirm the sign-in."
    for uid in dict.fromkeys([user_id, user_id.upper()]):  # the docs don't say whether the ID is upper-cased
        check = hashlib.sha256((uid + auth_code + ALICE_API_SECRET).encode()).hexdigest()
        try:
            r = rq.post(ALICE_USER_URL, json={"checkSum": check}, timeout=15)
            j = r.json()
        except Exception as e:
            print("alice blue getUserDetails failed:", type(e).__name__, e)
            return None, "Couldn't reach Alice Blue. Try again in a minute."
        if str(j.get("stat", "")).lower() == "ok":
            return j, ""
        last = j.get("emsg") or last
        print("alice blue sign-in refused:", j.get("stat"), last)
    return None, last


@app.get("/auth/aliceblue/callback")
def aliceblue_callback():
    ip = _client_ip()
    wait = _lockout_left(ip)
    if wait > 0:
        return _login_page(f"Too many failed sign-ins. Try again in {max(1, round(wait / 60))} minutes.", 429)
    if not alice_ready():
        return _login_page("Alice Blue sign-in isn't set up on the server yet.", 503)
    user_id = (request.args.get("userId") or "").strip()
    auth_code = (request.args.get("authCode") or "").strip()
    started = session.get("ab_started") or 0
    if not (user_id and auth_code):
        return _login_page("Alice Blue didn't send a sign-in code back. Please try again.", 400)
    if time.time() - started > 600:  # only finish a sign-in this browser started, and recently
        return _login_page("That Alice Blue sign-in expired. Click Login with Alice Blue again.", 400)
    info, err = _alice_user(user_id, auth_code)
    if not info:
        _note_failure(ip)
        return _login_page(f"Alice Blue sign-in failed: {err}", 401)
    client = str(info.get("clientId") or user_id).upper()
    if client not in ALICE_ALLOWED and user_id.upper() not in ALICE_ALLOWED:
        _note_failure(ip)
        print("alice blue sign-in by a client ID that isn't allowed:", client)
        return _login_page("This Alice Blue account isn't allowed to use this site.", 403)
    nxt = session.get("ab_next") or "/"
    was = session.get("user")
    session.clear()
    session.permanent = True
    session["user"] = was or f"aliceblue:{client}"
    import broker
    if info.get("userSession"):
        broker.connect(client, info["userSession"])  # kept in server memory only, for trading via the home agent
    print("signed in with Alice Blue:", client)
    return redirect(_safe_next(nxt))


# ---- Trading through Alice Blue (orders go out via the home order agent) ------------

def _agent_auth():
    import broker
    got = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    return bool(broker.AGENT_TOKEN) and len(broker.AGENT_TOKEN) >= 24 and hmac.compare_digest(got.encode(), broker.AGENT_TOKEN.encode())


@app.post("/api/agent/poll")
def agent_poll():
    import broker
    if not _agent_auth():
        return jsonify({"error": "bad agent token"}), 401
    return jsonify({"job": broker.agent_poll(request.get_json(silent=True) or {})})


@app.post("/api/agent/result")
def agent_result():
    import broker
    if not _agent_auth():
        return jsonify({"error": "bad agent token"}), 401
    d = request.get_json(silent=True) or {}
    broker.agent_result(str(d.get("id", "")), d.get("result") or {})
    return jsonify({"ok": True})


def _same_site():
    """Order calls must come from this site's own page (blocks cross-site form posts)."""
    # Compare the host only: behind Render's proxy the app sees http:// while the browser's Origin is https://.
    from urllib.parse import urlsplit
    origin = request.headers.get("Origin")
    return request.headers.get("X-Sowmax") == "1" and (not origin or urlsplit(origin).netloc.lower() == request.host.lower())


def _broker_call(fn):
    import broker
    if not _same_site():
        return jsonify({"error": "Refused: not from this site."}), 403
    try:
        return jsonify(fn(broker, request.get_json(silent=True) or {}))
    except broker.BrokerError as e:
        return jsonify({"error": str(e)}), 400
    except (KeyError, ValueError, TypeError) as e:
        return jsonify({"error": f"Bad request: {e}"}), 400
    except Exception as e:
        print("broker failed:", type(e).__name__, e)
        return jsonify({"error": f"Something went wrong: {type(e).__name__}. Check Alice Blue before retrying."}), 500


@app.post("/api/ai/review")
def ai_review_route():
    """Intraday drawer: ask Claude whether to take this stock's trade (on click only)."""
    if not _same_site():
        abort(403)
    import ai_review
    body = request.get_json(silent=True) or {}
    universe = body.get("universe", "nifty50")
    if universe not in UNIVERSES:
        abort(400, "unknown universe")
    out = ai_review.review(str(body.get("symbol", ""))[:30], universe)
    return jsonify(out), (200 if "verdict" in out else 400)


@app.get("/api/broker/status")
def broker_status():
    import broker
    return jsonify({**broker.status(), "orders": broker.orders(), "alice_login": alice_ready()})


@app.get("/api/broker/account")
def broker_account():
    import broker
    return jsonify(broker.account())


@app.post("/api/broker/preview")
def broker_preview():
    return _broker_call(lambda b, d: b.preview(d))


@app.post("/api/broker/order")
def broker_order():
    return _broker_call(lambda b, d: b.place(d["ticket_id"], d["qty"], d.get("order_type", "LIMIT"), d.get("price", 0)))


@app.post("/api/broker/cancel")
def broker_cancel():
    return _broker_call(lambda b, d: b.cancel(d["id"]))


@app.post("/api/broker/exit")
def broker_exit():
    return _broker_call(lambda b, d: b.exit_now(d["id"]))


@app.post("/api/broker/disconnect")
def broker_disconnect():
    return _broker_call(lambda b, d: (b.disconnect(), {"ok": True})[1])


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect("/login")


@app.get("/api/feed")
def feed_status():
    g = groww_data.status()  # check the login first, then report the active feed
    return jsonify({"source": feeds.name(), "groww": g})


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/symbols")
def symbols():
    """Everything the Chart tab can open: indices first, then Nifty 500 stocks with company names."""
    from universe import CHART_INDICES, NAMES
    idx = [{"s": k, "n": name, "index": True} for k, (_, name) in CHART_INDICES.items()]
    return jsonify(idx + [{"s": s, "n": n} for s, n in sorted(NAMES.items())])


@app.get("/api/universes")
def universes():
    return jsonify({k: v["name"] for k, v in UNIVERSES.items()})


@app.get("/api/scan/<mode>")
def scan(mode):
    if mode not in ("intraday", "swing", "smc", "smclib", "reversal", "explode"):
        abort(404)
    universe = request.args.get("universe", "nifty50")
    if universe not in UNIVERSES:
        abort(400, "unknown universe")
    return jsonify(run_scan(mode, universe, force=request.args.get("force") == "1"))


@app.get("/api/progress")
def scan_progress():
    """Progress of a scan being computed, for the "scanning…" pop-up."""
    mode, universe = request.args.get("mode", "intraday"), request.args.get("universe", "nifty50")
    if mode not in ("intraday", "swing", "smc", "smclib", "reversal", "explode", "backtest") or universe not in UNIVERSES:
        abort(400)
    return jsonify(scanner.progress(mode, universe))


@app.get("/api/replay")
def replay_scan():
    """Intraday time machine: the intraday scan as it was at ?date=YYYY-MM-DD&time=HH:MM, with outcomes."""
    import replay
    universe = request.args.get("universe", "nifty50")
    if universe not in UNIVERSES:
        abort(400, "unknown universe")
    try:
        d = replay.replay(universe, request.args.get("date"), request.args.get("time", "09:20"))
    except ValueError:
        abort(400, "bad date or time")
    if not d:
        abort(503)
    return jsonify(d)


@app.get("/api/backtest")
def backtest_run():
    """Intraday backtest over about a month: ?universe=nifty50&cost=0.08 (round-trip cost %, optional)."""
    import backtest
    universe = request.args.get("universe", "nifty50")
    if universe not in UNIVERSES:
        abort(400, "unknown universe")
    try:
        cost = float(request.args["cost"]) if request.args.get("cost") else None
    except ValueError:
        abort(400, "bad cost")
    state, d = backtest.status(universe, cost, force=request.args.get("force") == "1")
    if state == "running":  # runs in the background; the page checks back every few seconds
        return jsonify({"state": "running", "progress": scanner.progress("backtest", universe)}), 202
    if state == "error" or not d or not d.get("overall"):
        return jsonify({"error": d if state == "error" else "Not enough intraday data to backtest yet. Try again in a minute."}), 503
    return jsonify(d)


@app.get("/api/debug/chart/<path:symbol>")
def chart_debug(symbol):
    """What the server got for a chart: counts, ordering, gaps, sample rows (no secrets)."""
    import groww_data
    symbol, tf = symbol.upper(), request.args.get("tf", "5m")
    scanner._chart_cache.pop((symbol, tf), None)
    d = chart_data(symbol, tf)
    if not d:
        return jsonify({"symbol": symbol, "tf": tf, "source": feeds.name(), "error": "no data"})
    cs = d["candles"]
    times = [c["time"] for c in cs]
    bad = [c for c in cs if any(not isinstance(c[k], (int, float)) for k in ("open", "high", "low", "close"))]
    return jsonify({
        "symbol": symbol, "tf": tf, "source": feeds.name(), "candles": len(cs),
        "sorted": times == sorted(times), "duplicates": len(times) - len(set(times)), "bad_values": len(bad),
        "first": cs[:2], "last": cs[-3:], "bad_sample": bad[:3],
        "groww_raw": groww_data._last_raw.get("NSE-" + symbol),
    })


@app.get("/api/debug/chain/<key>")
def chain_debug(key):
    """Groww's raw option chain around ATM next to the instrument file's contracts, to check the strike mapping."""
    import groww_data
    import pandas as pd
    key = key.upper()
    if key not in magic.INDICES or not groww_data.connected():
        abort(404)
    exch, und = groww_data.UNDERLYING[key]
    spot = float(request.args.get("spot", 0)) or None
    df = groww_data._options_table()
    df = df[(df["exchange"] == exch) & (df["underlying_symbol"] == und)]
    today = pd.Timestamp.now(tz=scanner.IST).date()
    exp = sorted(e for e in df["expiry_date"].unique() if e >= today)[0]
    raw = groww_data._get(f"/option-chain/exchange/{exch}/underlying/{und}", {"expiry_date": exp.isoformat()})
    strikes = raw.get("strikes") or {}
    keys = sorted(strikes, key=lambda k: float(k))
    if spot:
        keys = sorted(keys, key=lambda k: abs(float(k) - spot))[:6]
    sample = {k: strikes[k] for k in sorted(keys, key=float)[:6]}
    inst = df[(df["expiry_date"] == exp) & df["strike_price"].isin([float(k) for k in sample])]
    return jsonify({"expiry": exp.isoformat(), "top_keys": [k for k in raw if k != "strikes"],
                    "underlying_ltp": raw.get("underlying_ltp"), "n_strikes": len(strikes), "sample": sample,
                    "instruments": inst[["trading_symbol", "groww_symbol", "instrument_type", "strike_price"]]
                    .sort_values(["strike_price", "instrument_type"]).to_dict("records")})


@app.get("/api/chart/<path:symbol>")
def chart(symbol):
    tf = request.args.get("tf") or ("5m" if request.args.get("mode") == "intraday" else "1d")
    data = chart_data(symbol.upper(), tf, request.args.get("engine"))
    if not data:
        abort(404)
    return jsonify(data)


@app.get("/api/smc/<path:symbol>")
def smc_chart(symbol):
    """SMC engine output for one chart: signal, checks, key levels and a trade plan."""
    r = scanner.smc_report(symbol, request.args.get("tf", "15m"))
    if not r:
        abort(404)
    return jsonify(r)


@app.get("/api/header")
def header():
    """Index cards and market status only (the Chart tab has no scan to bring them)."""
    from scanner import get_indices, market_status
    status, label = market_status()
    return jsonify({"bar": get_indices(), "market": {"status": status, "label": label}})


@app.get("/api/magic")
def magic_summary():
    from scanner import get_indices, market_status
    status, label = market_status()
    return jsonify({"indices": magic.summary(), "bar": get_indices(), "market": {"status": status, "label": label}})


@app.get("/api/magic/<key>")
def magic_detail(key):
    key = key.upper()
    if key not in magic.INDICES:
        abort(404)
    data = magic.detail(key)
    if not data:
        abort(503)
    return jsonify(data)


@app.get("/api/idxopt")
def idxopt_scan():
    """Index Intraday: nearest-expiry CE/PE strikes around ATM, graded for an intraday option buy."""
    import optscan
    from scanner import get_indices
    key = request.args.get("key", "NIFTY").upper()
    if key not in magic.INDICES:
        abort(404)
    import re
    day, at = request.args.get("date", ""), request.args.get("time", "")
    if (day or at) and not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at)):
        return jsonify({"error": "Use date=YYYY-MM-DD and time=HH:MM."}), 400
    try:
        data = optscan.scan(key, force=request.args.get("force") == "1", day=day or None, hhmm=at or None)
        days = optscan.days_available(key)
    except Exception as e:
        print("idxopt failed:", type(e).__name__, e)
        data, days = None, []
    extra = {"tm_days": days, "bar": get_indices(), "market": optscan.market()}
    if data and data.get("error"):
        return jsonify({**data, **extra}), 404
    if not data:
        return jsonify({"error": f"{key} data isn't available right now. Try again in a minute.", **extra}), 503
    return jsonify({**data, **extra})


@app.get("/api/strategy")
def strategy_view():
    """NIFTY option strategy picked from the market view, with strikes, risk-reward and payoff."""
    from scanner import get_indices, market_status
    import re
    status, label = market_status()
    day, at = request.args.get("date", ""), request.args.get("time", "")
    try:
        if day or at:  # time machine: the plan at a past time and what happened after
            if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at)):
                return jsonify({"error": "Use date=YYYY-MM-DD and time=HH:MM."}), 400
            data = strategy.replay(day, at)
            if data and data.get("error"):
                return jsonify({**data, "tm_days": strategy.replay_days()}), 404
        else:
            data = strategy.get()
    except Exception as e:
        print("strategy failed:", type(e).__name__, e)
        data = None
    if not data:
        return jsonify({"error": "NIFTY data isn't available right now. Try again in a minute."}), 503
    return jsonify({**data, "ai": strategy.ai_available(), "tm_days": strategy.replay_days(), "bar": get_indices(),
                    "market": {"status": status, "label": label}})


@app.post("/api/strategy/ai")
def strategy_ai():
    """Claude's plain-English write-up of the current strategy (cached 15 min per trade idea)."""
    data = strategy.get()
    if not data:
        return jsonify({"error": "NIFTY data isn't available right now."}), 503
    return jsonify(strategy.write_up(data))

@app.post("/api/strategy/value")
def strategy_value():
    """Current value of paper trades sent by the browser (the trades are stored there, not on the server)."""
    body = request.get_json(silent=True) or {}
    trades = body.get("trades")
    if not isinstance(trades, list):
        return jsonify({"error": "send {\"trades\": [...]}"}), 400
    try:
        data = strategy.value_trades([t for t in trades if isinstance(t, dict)])
    except Exception as e:
        print("paper value failed:", type(e).__name__, e)
        data = None
    if not data:
        return jsonify({"error": "NIFTY data isn't available right now."}), 503
    return jsonify(data)


def _warm_up():
    """Fill the caches right after the server starts, so the first page load doesn't wait for it.
    Runs as background work: anything someone opens meanwhile gets the data feed first. Each scan's
    candles are fetched before the scan starts, so the warm-up never holds the one-scan-at-a-time lock
    while downloading. Nifty 100 only needs the 50 stocks Nifty 50 didn't fetch."""
    steps = (("intraday", "nifty50"), ("intraday", "nifty100"), "magic", ("swing", "nifty50"))
    with feeds.background():
        for step in steps:
            try:
                if step == "magic":
                    magic.summary()
                    continue
                scanner.prefetch(*step)
                run_scan(*step)
            except Exception as e:
                print("warm-up step failed:", step, e)


if os.environ.get("WARM_UP", "1") == "1":
    threading.Thread(target=_warm_up, daemon=True).start()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
