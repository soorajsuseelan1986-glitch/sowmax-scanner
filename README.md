# Sowmax Scanner

A web app that scans Nifty 50, Nifty Next 50, Nifty 100 or Nifty 500 stocks for **intraday**, **swing** and
**SMC (Smart Money Concepts)** setups, plus **Index Intraday**, which scans NIFTY / BANK NIFTY / SENSEX option
strikes and says which one is a **Strong buy**, an **About to explode** list of strong stocks pressing a breakout, a **Magic Indicator** that suggests one index option trade, and an
**Options Strategy** tab that builds a NIFTY spread / condor with risk-reward from the market view and lets you
**paper trade** it. The SMC tab can run on our own engine or on the open-source
[smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts) library from GitHub. Tabs: **Intraday · Swing · SMC · Index Intraday · Magic Indicator · Options Strategy**
(the chart viewer is still at `/?mode=chart`). The Intraday tab also shows a live 5-min **market chart** of the index.
The Intraday, Index Intraday and Options Strategy tabs each have a **Time machine**: replay the scan or the plan at
any time of day and see whether it hit its target or stop.
You can also **sign in with Alice Blue**, **connect your Alice Blue account**, and **buy** an intraday stock or an
index option straight from the scan. The site places the stop-loss after the buy fills. See
[Trading with Alice Blue](#trading-with-alice-blue-buy-button).

- **Live site:** https://sowmax-scanner.onrender.com (sign-in required)
- **Code:** https://github.com/soorajsuseelan1986-glitch/sowmax-scanner
- **Data:** Groww when connected, otherwise Yahoo Finance (delayed). See [Data sources](#data-sources).

For personal use: education and finding trade ideas, **not investment advice**.

---

## Run on your Mac
1. Create a file called `.env` in this folder (git ignores it, so it's never uploaded):
   ```bash
   APP_USERNAME=your-user-id
   APP_PASSWORD=your-password
   # optional live data, same keys as on Render:
   # GROWW_API_KEY=...
   # GROWW_TOTP_SECRET=...
   ```
2. Start it:
   ```bash
   ./run.sh   # creates .venv on first run, loads .env, starts the server, opens the browser
   ```
   Then open http://127.0.0.1:5000 and sign in.
3. To trade through Alice Blue, also start the home order agent: `./run_agent.sh`
   (see [Trading with Alice Blue](#trading-with-alice-blue-buy-button)).

## Deploy (Render)
The site runs on Render's free plan and is set up by [`render.yaml`](render.yaml).
**Every `git push` to `main` redeploys it automatically.**

- Server: `waitress` with one process and 8 threads. Keep it to **one process**: the caches and the
  Groww rate limiter live in memory.
- Free plan: the site sleeps after 15 minutes idle, so the first visit afterwards takes 30–60 s.
  To avoid this, ping `https://sowmax-scanner.onrender.com/login` every 10 min during market hours
  (free, e.g. cron-job.org, time zone Asia/Kolkata), or upgrade to Render **Starter** ($7/month, never sleeps,
  more memory).
- On start-up the server warms its caches in the background: Intraday Nifty 50, Intraday Nifty 100, the Magic
  summary and Swing Nifty 50. Anything you open meanwhile goes first (see "How Groww data is handled").
  Set `WARM_UP=0` to turn this off.
- **Faster Groww data:** the service is most likely in Render's default US region (Oregon), so each Groww call
  crosses to India and back. A service in Render's **Singapore** region should cut that a lot. A service's region
  can't be changed: create a new web service in Singapore from the same repo, copy the Environment settings across,
  and point your bookmarks at its address.

### Settings (Render → Environment)
| Variable | Needed | What it is |
|---|---|---|
| `APP_USERNAME` | ✅ | Site login user ID |
| `APP_PASSWORD` | ✅ | Site login password |
| `SECRET_KEY` | auto | Signs login cookies (Render generates it) |
| `PYTHON_VERSION` | auto | `3.11.9` (set in `render.yaml`) |
| `GROWW_API_KEY` | optional | Groww TOTP token |
| `GROWW_TOTP_SECRET` | optional | Groww TOTP secret |
| `HOLIDAYS` | optional | Extra NSE holidays, `YYYY-MM-DD` comma-separated (see Market holidays) |
| `MIN_STOP_PCT` | optional | Smallest intraday stop, % of price (default `0.6`; see Backtest) |
| `BACKTEST_COST_PCT` | optional | Round-trip costs taken off each backtest / time-machine trade, % (default `0.08`) |
| `ANTHROPIC_API_KEY` | optional | Turns on the AI write-up in the Options Strategy tab (key from console.anthropic.com; billed per use) |
| `STRATEGY_AI_MODEL` | optional | Claude model for that write-up (default `claude-opus-5-5`) |
| `AI_REVIEW_MODEL` | optional | Claude model for **Ask Claude** in the Intraday stock panel (default `claude-opus-5-6`) |
| `AI_REVIEW_EFFORT` | optional | How hard Claude thinks for Ask Claude: `low`, `medium` (default) or `high` |
| `AI_REVIEW_PER_MIN` / `AI_REVIEW_PER_DAY` | optional | Most Ask Claude checks a minute / a day (default 6 / 100), to cap spend |
| `YF_WORKERS` | optional | How many stocks are fetched from Yahoo at the same time (default `24`). Lower it (e.g. `8`) if Yahoo starts refusing requests |
| `GROWW_WORKERS` | optional | How many Groww calls run at the same time (default `12`; still about 8 a second). Lower it (e.g. `8`) if stocks show as failed on Groww |
| `WARM_UP` | optional | `0` turns off the cache warm-up after a restart (default `1`) |
| `ALICEBLUE_APP_CODE` | optional | Alice Blue app code: turns on **Login with Alice Blue** and **Connect Alice Blue** |
| `ALICEBLUE_API_SECRET` | optional | Alice Blue API secret (keep it secret) |
| `ALICEBLUE_ALLOWED_IDS` | optional | Alice Blue client IDs allowed in, comma-separated |
| `AGENT_TOKEN` | optional | Shared secret for the home order agent (24+ characters; same value in the Mac's `.env`) |
| `TRADING_ENABLED` | optional | `1` allows real Alice Blue orders (default off) |
| `MAX_ORDER_VALUE` | optional | Largest order value in ₹ (default `50000`) |

Never put these values in the code: the GitHub repo is public. After changing them, click **Save, rebuild, and deploy**.

## Login
- Every page and API call needs a sign-in. Without `APP_USERNAME` / `APP_PASSWORD`, nobody can sign in.
- A sign-in lasts 7 days per browser. **Sign out** is the arrow button in the top bar.
- One shared login. Broker data is licensed for your personal use, so don't give the login to others.
- **Lockout:** 5 wrong passwords from one address (or 30 from anywhere) within 15 minutes block new sign-ins for
  up to 15 minutes, even with the right password. Browsers already signed in keep working. Restarting the server clears it.
- The sign-in page shows a random trading quote (see [Quotes](#quotes)); it's the only file served before sign-in
  besides the page itself and its stylesheet.

### Login with Alice Blue
The sign-in page can also show **Login with Alice Blue**: it opens Alice Blue's own sign-in page
(`ant.aliceblueonline.com/?appcode=…`), you sign in there with your Alice Blue credentials, and Alice Blue sends you
back to the site signed in. The username / password form keeps working.

How it works: Alice Blue returns to `/auth/aliceblue/callback?authCode=…&userId=…`; the server confirms it by POSTing
`{"checkSum": SHA-256(userId + authCode + API secret)}` to Alice Blue's `vendor/getUserDetails`, and lets you in only
if the returned client ID is in `ALICEBLUE_ALLOWED_IDS`. The sign-in must finish within 10 minutes in the browser
that started it. The Alice Blue session is kept in the server's memory only (never on disk or in logs), so the site
can trade for you (next section); it's gone after a restart or a **Disconnect**. Failed tries count towards the same
lockout as wrong passwords.

**Setup (once):**
1. Sign in at https://a3.aliceblueonline.com/ → **My Apps** → **Create New App**.
2. Set the app's **Redirect URL** to `https://sowmax-scanner.onrender.com/auth/aliceblue/callback` and save.
   Copy the **App Code** and **API Secret** it shows.
3. On Render → **Environment**, add:
   - `ALICEBLUE_APP_CODE` = the App Code
   - `ALICEBLUE_API_SECRET` = the API Secret (keep it secret; never paste it in chats or commit it)
   - `ALICEBLUE_ALLOWED_IDS` = your Alice Blue client ID (comma-separate several, e.g. `AB1234,AB5678`)
4. Save, rebuild and deploy. The button appears only when all three are set.

| Problem | Fix |
|---|---|
| No Alice Blue button | One of the three settings above is missing on Render. |
| "Alice Blue sign-in failed: …" | The message is Alice Blue's (e.g. invalid auth code, API key expired). Check the App Code / API Secret, and that the Redirect URL matches exactly. |
| "This Alice Blue account isn't allowed" | Add that client ID to `ALICEBLUE_ALLOWED_IDS`. |
| "That Alice Blue sign-in expired" | Start again from the site's button (not a bookmark of Alice Blue's page), and finish within 10 minutes. |

### Trading with Alice Blue (Buy button)
The top bar shows **Connect Alice Blue** (or **Alice Blue · your client ID** once connected). Click it for the
Alice Blue panel: connection, the home order agent, trading on/off, funds, today's positions, and the orders placed
from this site with **Cancel** / **Exit now**.

**Buying:** a **Buy on Alice Blue** button appears on
- an **Intraday** stock's drawer (long setups only, live scan, not the time machine), and
- **Index Intraday** Strong buy / Buy strikes (live scan only).

It opens an order screen with the quantity (from your position-size settings, in whole lots for options, cut down to
fit the order limit), Limit or Market, the order value, stop-loss, target, loss if stopped, the margin Alice Blue
needs and your cash. **Place BUY order** asks once more, then sends a real **INTRADAY BUY**. When it fills, the site
places a **stop-loss SELL** (SL order: trigger at the plan's stop, limit 1% below for stocks / 3% for options) for the
filled quantity. The target is shown but not placed; book it yourself or use **Exit now** (cancels the stop, sells at
market). Alice Blue squares off intraday positions near the close as usual.

**Why a home order agent?** From 1 April 2026 SEBI requires API orders to come from a **static IP registered with the
broker**. Render's servers share IPs, so orders go out from your computer instead: `home_agent.py` runs on your Mac,
asks the site for work, and makes the Alice Blue call from your home static IP. It only makes the calls on its
allow-list (place / cancel / order book / positions / funds / margin), only INTRADAY, and refuses buys above its own
limit. Without the agent running, the site can't trade.

**Setup (once):**
1. Do the Alice Blue login setup above and connect.
2. Register your **home static IP** with Alice Blue (their API / My Apps page). `./run_agent.sh` prints your public IP
   when it starts; that's the one to register.
3. Make a long random token, e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.
4. On Render → **Environment**: `AGENT_TOKEN` = the token, `TRADING_ENABLED` = `1`, and optionally
   `MAX_ORDER_VALUE` (₹ per order, default 50000).
5. On your Mac, in this folder's `.env` (never committed): `SITE_URL=https://sowmax-scanner.onrender.com`,
   `AGENT_TOKEN=` the same token, and optionally `AGENT_MAX_ORDER_VALUE` (default 50000).
6. Each trading day: start `./run_agent.sh` (keep the window open), then click **Connect Alice Blue** on the site.
7. **Try it first with 1 share** of a cheap stock and check it in the Alice Blue app: the buy, then the stop-loss.

**Safety checks:** trading is off until `TRADING_ENABLED=1`; orders only 9:15–15:15 on market days; a per-order value
limit on the site and on the agent; each order screen works once and expires after 3 minutes; a Limit price must be
within 5% of the screen's price and above the stop; requests must come from the site's own pages. Every order is
logged in `data/orders.log` (site) and `data/agent.log` (agent), without the session token.

| Problem | Fix |
|---|---|
| No Connect button | Alice Blue login isn't set up (see above). |
| "The home order agent isn't running" | Start `./run_agent.sh` on your Mac; check `SITE_URL` and `AGENT_TOKEN` in `.env`. The agent stops on a wrong token. |
| Orders rejected for the IP | Register the IP `run_agent.sh` prints with Alice Blue. |
| "Alice Blue session expired" / not connected | Click **Connect Alice Blue** again. Sessions end daily and after a site restart or deploy. |
| Every call fails with 401 | Alice Blue's docs don't say how to send the session; the agent uses `Bearer <session>`. Try `AB_AUTH_FORMAT={session}` (no "Bearer") in the Mac's `.env`, then restart the agent. |
| "No answer from the home agent in time" | The order may still have gone through: check the Alice Blue order book before trying again. |

## "Scanning…" pop-up
When a scan (Intraday, Swing, SMC, or the time machine's first download) makes you wait more than a second, a
pop-up says **"Scanning is in progress"** with what's being scanned, a progress bar, the **time remaining**, the time
elapsed, the stock count, and **when the next auto-refresh happens** (or that auto-refresh is off). **Keep browsing**
hides it; the scan carries on.
- Time remaining comes from how long the last scan of the same tab and list took (the first time: about 0.04 s per
  stock + 2 s, so ~22 s for Nifty 500). The stock counter moves live (e.g. 120 / 500) with both Groww and Yahoo, and
  the estimate follows it.
- If another scan is already running (one at a time), it says **"Waiting for another scan to finish"** and names it.
  The backtest isn't in that queue: it runs in the background with its own progress in the backtest card.
- Progress as data: `/api/progress?mode=intraday&universe=nifty500`.
- **When the pop-up closes, the stocks appear.** If the scan failed, the page retries once by itself (after 3 s). If
  it still fails, the table says why (e.g. *"The scan didn't finish (HTTP 500)"*) instead of staying blank, and the
  bottom line reads *"Scan failed: … Press Scan now to try again."* If your login expired, it sends you to the login page.
- Each card (outlook, top picks, time machine, stats) is drawn on its own, so a problem in one card can't stop the
  stock table from showing; the bottom line then names the card that couldn't be drawn.
- Auto-refresh skips a turn while a scan is still running, so slow scans (e.g. Nifty 500) don't pile up.

## When the market is closed
Outside 9:15–15:30, at weekends and on holidays, the live tabs say so instead of looking live:
- A note under the tabs: e.g. **"Weekend. Showing the last session (Fri, 11 Dec, as at 15:30). Signals show how that
  session ended. They're not live trades until the market opens at 9:15."** (Intraday, SMC, Magic, Options Strategy; pre-open says
  "Pre-open".)
- The time machine's **● Live** button reads **● Last session · Fri, 11 Dec 15:30**; the Market outlook says
  **"at the close on Fri, 11 Dec · market closed"** instead of "now".
- Magic Indicator badges turn grey and read e.g. **"▲ BUY CALL · at close"**.
- Options Strategy uses the last close. Its estimated premiums stay the same until the market opens, because time to
  expiry counts trading sessions only. In its time machine the closed-market note is hidden (a past plan isn't live).
- Swing and Reversal are daily scans, so they work the same open or closed.

## Market holidays
NSE trading holidays are in [`market_calendar.py`](market_calendar.py) (from NSE circular NSE/FAOP/71777 for 2026).
On a holiday the top bar shows **Market holiday**, and without Groww, a Magic Indicator expiry that falls on a holiday
moves to the trading day before. **Each December, add next year's dates** when NSE publishes them; until then the
server log warns "no NSE holidays listed". You can also add dates without a code change by setting the
`HOLIDAYS` environment variable on Render, e.g. `HOLIDAYS=2027-01-26,2027-03-22`.

---

## Data sources
The app uses **Groww** when it's connected and falls back to **Yahoo Finance** if Groww isn't set up or fails
(expired login, outage). The chip in the top bar shows the state: **Groww live** or **Groww offline**.

| | Groww Trade API | Yahoo Finance |
|---|---|---|
| Cost | ₹499/month + GST | Free |
| Daily login | **Automatic** (TOTP) | None |
| Option premiums | **Live** | Modelled (Black-Scholes) |
| Nifty 50 scan | ~7 s | ~3–5 s |
| Nifty 100 scan, fresh download (Render) | ~27–29 s, all 100 stocks (was 49–83 s) | — |
| Nifty 500 scan | ~1 min (estimate) | ~10–15 s (was ~80 s) |
| Notes | History from 2020 | Delayed; may block cloud servers |

**Why Yahoo scans are fast:** Yahoo's bulk download fetches stocks one after another (about 0.12 s each, so a
minute for Nifty 500). The app instead fetches up to `YF_WORKERS` stocks at the same time (default 24). The candles
are exactly the same as before. Any stock that fails gets one more try with the old bulk download. Times above are
from a Mac; Render's free plan has a slower CPU, so the analysis part takes longer there. The first scan after the
server starts adds 2–3 s while it connects to Yahoo.

### Setting up Groww
1. Subscribe to the **paid** Groww Trade API. The free trial has no live or historical data.
2. Go to https://groww.in/trade-api/api-keys. In the dropdown next to "Generate API key", choose
   **Generate TOTP token** and give it a name.
3. The screen shows the values **only once**. Use the 📋 copy buttons (the token on screen is cut off):
   - **TOTP Token** (long, starts with `eyJ…`) → Render `GROWW_API_KEY`
   - **secret under the QR code** (about 32 letters A–Z and digits 2–7) → Render `GROWW_TOTP_SECRET`
4. Click **Save, rebuild, and deploy**. The top bar shows **Groww live**.
   To check from the browser, open `/api/feed` while signed in: it should say `"connected":true`.

Keep these keys out of chats, screenshots and code. If one leaks, delete it on the Groww API keys page and make a new one.
Ignore Groww's "static IP" note: that's only for placing orders, and this app only reads data.

### How Groww data is handled
- **Candles:** 5-minute and other intraday candles come from Groww's `/historical/candles`, which includes today's
  candles during market hours. Timestamps are Indian time (IST). Daily and weekly data come from Groww's older
  `/historical/candle/range` endpoint (years in one request); if that fails, the app falls back to the chunked one.
- **Cleaning:** Groww also sends **pre-open (09:00–09:15)** candles, often with an empty *open*, and flat
  **post-close** candles after 15:30. The app keeps only the regular 09:15–15:30 session and fills any missing
  open/high/low from the close, so charts and the opening-range checks aren't distorted.
- **Speed:** each candle call takes ~2 s from the Render server (US) to Groww (India), mostly waiting on the
  network. So up to **12 calls run at once** (`GROWW_WORKERS`), still at most about 8 a second (0.12 s apart), over
  one shared connection pool. A fresh Nifty 100 download takes about 27–29 s on Render (measured 18 Dec 2026, all
  100 stocks; it was 49–83 s with 8 at once). 16 at once was faster (~23 s) but Groww refused ~12% of calls.
- **Refused calls:** when Groww says it's busy (429/503) the call waits 1, 2, then 3 s and tries again; stocks that
  still fail get a second, gentler pass (4 at once) before the scan gives up on them.
- **Shared candles:** each stock's candles are kept briefly (60 s for 5-min, 15 min for daily) and shared by every
  list and screen: Nifty 100 only downloads the 50 stocks Nifty 50 didn't, the time machine reuses the scan's, and
  two requests for the same stock at once share one download. **Scan now** always fetches new candles; the Magic
  Indicator and the index strip keep their own short caches on fresh candles.
- **Your requests first:** background work (the warm-up after a restart, background refreshes, the backtest) waits
  whenever a request someone is waiting for needs a Groww call, so it never slows down what you opened.
- **After a restart** (a deploy, or Render waking the app up) the warm-up fills Intraday Nifty 50, then Intraday
  Nifty 100 (only 50 more stocks), the Magic Indicator and Swing Nifty 50. It downloads before it scans, so it never
  holds the one-scan-at-a-time lock while waiting for data.
- **Login:** a fresh access token is made automatically each day after 06:00 IST, and again whenever Groww rejects one.
- **Options:** contract list (expiries, strikes, lot sizes) from Groww's public instrument file, downloaded once a day;
  live premiums from Groww's option chain. **The chain can lag**: on 18 Dec after the close its own NIFTY price was
  25,728 (NIFTY closed at 25,808) and every LTP was that old (25800 CE at ₹93.05 while it traded at ₹120.35).
  So the chain's index price is checked against the live index: if it's more than 0.15% off, each strike is priced
  from **its own latest 5-min candle** instead (fetched by its exact contract, cached 30 s). This covers the Magic
  ladder and entry, the Options Strategy legs and paper-trade values. Index Intraday always prices from candles.
  To look at the raw chain: `/api/debug/chain/NIFTY?spot=25800` (login needed).

---

## Intraday scan (5-minute candles)
Each stock gets +1 (bullish) or −1 (bearish) on each of 6 checks:
VWAP · EMA 9/21 · Supertrend (10,3) · RSI(14) > 55 / < 45 · 15-min opening range break · previous-day high/low break.

Setups it tags: ORB Breakout/Breakdown, PDH/PDL break, Supertrend flip, EMA cross, Volume surge
(relative volume vs. the same time on previous days), Open = Low / Open = High, Gap up/down.
Stop = just beyond the Supertrend line (kept within 0.5–2.5 ATR), or 1.5 ATR if Supertrend points the other way,
and **never closer than 0.6% of the price** (`MIN_STOP_PCT`). Target = 2× risk (2R), or 1.5R for A+ setups (below). The 0.6% floor comes from the
backtest: tighter stops sit inside normal 5-minute noise and lost the most (−0.18R a trade with no floor vs −0.10R
with 0.6%, Nifty 50, 12 Nov – 10 Dec 2026).

### Market chart (Intraday tab)
A live **5-min index chart** sits above the stock table: **NIFTY 50**, **BANK NIFTY**, **NIFTY IT** or **SENSEX**
(your pick is remembered). It's the same chart as a stock's drawer (EMA 9/21, Supertrend, buy/sell arrows,
previous-day high/low/close lines, following your indicator choices) without the RSI/MACD pane, and it reloads
with the scan's auto-refresh. Indices have no volume, so there's no volume strip or VWAP. **−** hides it (also
remembered). In the time machine it shows the chosen day, with the price legend at the chosen time and without
the latest day's high/low lines.

### A+ setups (the signals worth trading)
Taking every intraday signal **lost money**: −0.12R a trade after costs (Nifty 100, 59 trading days, Sep – Dec 2026).
A signal is flagged **A+** (gold badge next to the stock, **A+ Setup** tag and filter chip, listed first) only when
all five hold:
1. **Strong signal**: 5 or more of the 6 checks agree.
2. **Nifty agrees**: Nifty 50 itself scores +4 or more on the same 6 checks for a buy (−4 or less for a sell). This
   is the filter that matters most; without it the edge is gone.
3. **Volume**: relative volume 1.5× or more.
4. **Time**: the signal is on a candle ending 10:00 – 13:00. Signals at 09:30 were the worst (−0.16R), and after
   13:30 there's too little time left to reach the target.
5. **Not chasing**: price is no more than 2 ATR (5-min) from VWAP in the trade's direction. Stretched moves reached
   the target less often and gave back more.

A+ trade plans use a **closer target: 1.5R** instead of 2R (same stop). 32% of A+ trades reach it, against 19% at 2R,
and the profit per trade is no lower.

A+ only: **+0.12R a trade** (52% win rate, 32% reach the target, about 10 trades a day across Nifty 100), positive
in both halves of the period and with each threshold nudged up or down. It is a modest edge on a short sample,
not a guarantee. Watch the **A+ setups only** line in the Backtest to see if it still holds.
The drawer shows the A+ checklist for each stock, with what's missing, and the plan's real risk-reward (1 : 1.5 for
A+). Rules and thresholds: `APLUS` in `scanner.py`.
- **How Nifty is scored:** the intraday scan also downloads Nifty 50's 5-min candles (`^NSEI`, Yahoo or Groww) and runs
  the same 6 checks on them, at the same candle as the stocks. The time machine and the backtest do the same at each
  past time, so A+ flags there are what you would have seen then.
- **Often there are none.** Outside 10:00 – 13:00, on a flat or mixed Nifty (score between −3 and +3), or when the
  movers have already run far from VWAP, the list has no A+ setups. That is the filter working: those are the
  conditions that lost money. A line above the table says which: "No A+ setups at 10:00: Nifty scores −3, and A+
  needs ±4 or stronger", or names the closest stocks and what they're missing. When there are some, it lists them,
  with a **Show only A+** button. A+ rows have a gold mark on the logo and a gold edge, so they stand out on phones.

### Signal since (Since column)
Each intraday stock shows **since when its current signal has held today**, e.g. **Strong Buy · since 09:45**:
the time (end of the 5-minute candle where it started), how long it has held, and what it was before
("was Buy", or "since open"). Signals that appeared in the last 3 candles are marked **new** in the brand colour.
Sort the column to see the freshest or the longest-running signals. Top-pick cards and the drawer show it too, and it
works in the time machine (since when, as at the chosen time).
How: the same 6 checks are worked out for every 5-minute candle of the day at once, then the app walks back from
the latest candle to where the signal last changed. Checked against re-running the full scan at every candle: same
time for all 50 Nifty stocks. A candle still forming shows the current time instead of its end.

### Position size (Qty column)
The **₹ button** above the table sets your **capital**, **risk per trade %** and **leverage** (kept in your browser;
default ₹1,00,000 · 1% · 1×). Every tab then shows a **Qty** column:
**Qty = capital × risk % ÷ (entry − stop)**, capped by what capital × leverage can buy (marked `*` when capped,
so you risk less than your setting). The stock's drawer shows the quantity, **₹ lost if stopped out**, **₹ made at
target** and capital used. Costs aren't included there.

### Ask Claude: take this trade? (Intraday stock panel)
Click a stock with a Buy or Sell signal, then **✦ Ask Claude: should I take this buy/sell?** in its panel. Claude
answers in 10–30 seconds:
- **✓ TAKE**, **⏳ WAIT** (a good stock, but something must change first) or **✕ SKIP**, with low / medium / high confidence.
- 2–4 reasons for and against, what to do (how to enter, what to wait for, or what would change its mind), and what to watch.

What Claude sees: the signal and its 6 checks, the A+ checklist, the trade plan, today's day summary and the last
2 hours of 5-minute candles for the stock **and** for Nifty, Nifty's score, the market outlook and the time now. It is
told what the backtest found (A+ setups made money, plain signals lost; 10:00–13:00 is best; chasing far from VWAP
hurts), so it is strict and WAIT or SKIP are common. It has no news. It's an opinion, not advice: you decide.

- Runs **only when you click**: nothing is sent to Claude on its own.
- Needs `ANTHROPIC_API_KEY` on Render (steps under Options Strategy → AI write-up). Without it the button is greyed out.
- About **5 US cents a check** with `claude-opus-5-6` at medium effort. The same signal's answer is reused for
  5 minutes, and checks are capped at 6 a minute and 100 a day (settings above).
- `claude-opus-5-6` needs the Anthropic organization's data retention left at the standard 30 days. If your
  organization uses zero data retention, set `AI_REVIEW_MODEL=claude-opus-5-5`.
- If Claude declines, a server-side fallback model answers. Not in the time machine.
- Data: `/api/ai/review` (POST `{symbol, universe}`).

### Market outlook (Intraday tab)
A card above the intraday results says whether the market is **likely to go UP, SIDEWAYS or DOWN**, with a
score from −100 to +100, a strength, and the reasons. It's a reading of the **current trend** from fixed rules
([`outlook.py`](outlook.py)), **not a forecast**:

| Input | Weight |
|---|---|
| NIFTY 5-min Magic score (Supertrend, EMA 9/21, MACD, ADX/DI, RSI) | 35% |
| Signal breadth: bullish vs bearish stocks in the scan | 25% |
| BANK NIFTY 5-min Magic score | 15% |
| Advance / decline: stocks up vs down on the day | 15% |
| India VIX today (rising = against, falling = for) | 10% |

Score ≥ +25 → **Up**, ≤ −25 → **Down**, otherwise **Sideways**; a weak NIFTY trend (ADX < 18) with a score under 45
also reads as Sideways. In the **time machine** the outlook is made with only the candles finished by the chosen time,
then checked against what NIFTY did next (more than ±0.2% = up/down): **✓ right** or **✗ wrong**, with the points moved.
Over the 12 checks we ran when it was built (09:20, 10:30 and 13:00 on 4 days) it matched 5 times (chance is about 4):
trends often continue, but reverse too.

### Time machine (intraday replay)
The intraday list changes through the day. The **Time machine** bar above the Intraday results shows it as it was
at any time, and what happened next:

- Pick a **day** (the last 4 trading days) and a **time** (09:20 to 15:30, every 5 minutes, or the quick buttons).
  The day and time boxes work straight from the live scan too.
- **During the live market** the day list starts with **Today**, and today only offers times that have already
  happened: the time box and quick buttons stop at the latest finished 5-minute candle (marked **· latest**), and
  grow as the day goes on. Pick e.g. 09:30 to see today's 09:30 list and how each plan has done **so far**; it
  updates with auto-refresh. The **● Live** button shows the time the live scan is **as at** (e.g. "Live · as at 10:42").
  Each stock is scanned using **only the 5-minute candles finished by then** (the 09:15 candle finishes at 09:20),
  so the list, signals, setups and trade plans are exactly what the scanner would have shown.
- The **Outcome** column follows each trade plan through the rest of that day: **Target hit** or **Stop hit**
  (with the time), **Open** (today, still running, P/L at the latest price) or **Closed** (neither all day, P/L at the
  close). If one candle touches both levels it counts as a stop, since the order inside a candle is unknown.
  Hover a result for the best and worst move along the way. Stocks without a plan show how far price moved.
- The summary shows trade plans, targets, stops, still open, the **win rate** (targets vs stops), the average result,
  and the average for Strong signals. Click a number to filter the table. **● Live** goes back to the live scan.
- **Top picks** (the top 4 buys and top 4 sells as ranked at that time) show their performance on each card:
  **Success** (target hit) / **Failure** (stop hit) / In profit / In loss, the **max rally** (for a buy) or **max fall**
  (for a sell) after that time in points and % with the time it peaked, and the **result** in points and %.
  Each row adds a tally: successes, failures and the net points for those 4 picks.
- Link: `/?mode=intraday&at=09:20&date=2026-12-10`. Data: `/api/replay?universe=nifty50&date=2026-12-10&time=09:20`.
- The summary also shows **Average R after costs** (1R = the amount risked; above 0 = the plans made money). With a
  1:2 target you only need to win more than 1 in 3, so this is a better score than the win rate.
- **A+ setups** are flagged as they were at the chosen time (Nifty scored at that time too), with their 1.5R targets.
  Tick the **A+ Setup** chip to see how only those trades went.
- Code: [`replay.py`](replay.py). Speed: it reuses the last intraday scan's (or replay's) candles. Up to 20 minutes
  old they're used at once while fresh ones download in the background, so picking times never waits for a download
  (slow on Groww, which limits requests a second), unless you pick a time later than the newest candle today.
  Every result is kept: a time you've already looked at comes back instantly, and past days are kept until midnight.
  Only the last 5 days of candles are scanned (Groww sends ~8), which halves the work on Render's small CPU.
  Each stock's whole day is worked out once (`IntradayFrame` in `scanner.py`: every indicator, check, relative volume
  and "since" for every 5-min candle), and each time you pick just reads the row for that time: ~0.05 s for 100
  stocks after the first pick of a day. The values only use candles up to their own, so a row is exactly what
  re-scanning with only those candles gives (checked: same result for 21,600 stock/day/time cases). The live
  scan and the backtest use the same code; the backtest got ~8× faster (Nifty 100, 60 days: ~70 s instead of ~9 min).

### Backtest (last month)
**📊 Backtest last month** in the Time machine bar replays the intraday scanner over about a month (~20 trading days)
and scores it like a trader would:
- Every day the scan runs at 09:30, 10:00 … 14:30 using **only candles finished by then**, with the 5 days of candles
  up to that day (like the live scan, so relative volume is against the same 4 earlier days). Each stock's **first
  signal of the day** is traded at that price with the scanner's stop and a 1:2 target (1:1.5 for A+ setups). If neither is hit, it's
  squared off at **15:15** (like a broker's intraday auto square-off). A candle touching both counts as a stop.
- Results are in **R** (1R = the amount risked), **after costs** (default 0.08% round trip for brokerage, taxes and
  slippage; change it in the card and press **Run again**).
- **A+ setups only** (gold line above the headline): the same scoring for just the first A+ signal per stock per day.
  This is the number to watch. Nifty 100, 59 days to 18 Dec 2026: 600 trades, 32% hit the target, 52% win rate,
  **+0.12R a trade**, profit factor 1.26, longest losing streak 12. A+ trades are marked in the latest trades list.
- Headline: trades, win rate (needs > 33% at 1:2), **average R per trade** (expectancy), total R, profit factor
  (> 1 = profit), average win / loss, longest losing streak, and the total in ₹ at your position size. A red/green
  banner says plainly whether the rules made or lost money, and a bar per day shows good and bad days.
- Tables: **minimum stop width** (the same trades with 0 / 0.4 / 0.6 / 0.8 / 1 / 1.2% stops; the current one is
  highlighted), **by signal**, **by time of entry**, **by side**, **by the scanner's own stop width**, **by setup tag**
  (best first), and the latest 40 trades.
- Lists up to 100 stocks (Nifty 500 uses its first 100). It runs **in the background**: the card shows its progress,
  and **scans never wait for it** (it pauses whenever a scan is running, so on Render's small CPU it can take a few
  minutes). The replayed signals are kept 30 minutes, so changing the costs % is instant.
- First result (Nifty 50, 12 Nov – 10 Dec 2026): **−0.10R a trade** after costs, so taking every signal lost money;
  sells did better than buys, and Gap Up / ORB Breakdown / PDH Breakout were the only tags above 0. A month is a
  small sample: check again as more days come in.
- Link: `/?mode=intraday&bt=1` opens it. Data: `/api/backtest?universe=nifty50&cost=0.08` (answers `202` with
  `{"state":"running","progress":{…}}` while it runs: call again every few seconds; `&force=1` replays afresh).
  Code: [`backtest.py`](backtest.py).

## Swing scan (daily candles)
6 checks: Price vs EMA 20 · EMA 20/50 · EMA 50/200 · MACD vs signal · RSI · ADX with +DI/−DI.

Setups: 20-day breakout (with volume), 20-day breakdown, pullback to EMA 20 in an uptrend,
MACD cross, golden/death cross, near 52-week high/low, RSI oversold bounce, NR7 squeeze, up/down trend.
Stop = 10-day swing low/high (limited to 1–3× ATR). Target = 2R.
While the market is open, today's daily candle is still forming: volume is compared with the same share of a normal
day's volume (20-day average, excluding today), and the footer notes that swing signals can change by the close.

**Signal:** score ≥ +4 → Strong Buy, ≥ +2 → Buy, ≤ −2 → Sell, ≤ −4 → Strong Sell.

### Swing → Reversal setups (daily candles)
The Swing tab has a switch: **📈 Trend setups** (the swing scan above) and **↩ Reversal setups**: stocks that fell
too far, too fast and are **starting to turn up**, with a **fundamental score** for each. Link: `/?mode=reversal`. Code: [`reversal.py`](reversal.py).

- A stock only qualifies once it is **stretched**: RSI(14) ≤ 35 in the last 5 days, or a close under the lower
  Bollinger band, or 4+ ATR below its 20-day high. Then it scores a point for each sign of a turn (8 in all):
  oversold · stretched · **at support** (200-day EMA, an older 60-day low or the 52-week low within 1 ATR) ·
  **bullish RSI divergence** · **reversal candle** (hammer, bullish engulfing, morning star) · **momentum turning**
  (MACD histogram rising below 0, or Stochastic crossing up from under 20) · **selling-climax volume** ·
  **confirmed** (closed above yesterday's high).
- **Strong Buy** = 5+ points, **Buy** = 3–4. **Stage**: *Setting up* (stretched, no turn yet) → *Turning*
  (reversal candle or momentum turn) → *Confirmed*.
- The plan is a **trigger**, not "buy now": **Buy above** today's high in the next 3 sessions (skip it if that
  doesn't happen), stop below the lowest low of the last 5 days (1–3 ATR), target 2× the risk. The drawer also
  shows the 20-day average as a first target. Qty uses the trigger price.
- **Buy setups only.** Tops (overbought stocks ready to fall) aren't scanned: in the backtest, shorting them lost
  money (see below).
- **Fundamentals column (0–100)**: a stock that fell hard is a better bet if the business is still healthy. Six parts:
  **profitable** (20: EPS > 0, margin ≥ 10% full) · **return on equity** (20: ≥ 18% full) · **debt** (15: debt/equity
  ≤ 0.3 full; banks and finance use return on assets) · **growth** (20: revenue and earnings vs a year ago) ·
  **cash flow** (15: operating and free cash flow positive; not for finance) · **valuation** (10: P/E ≤ 25 full).
  Grade: **Strong** ≥ 75 · **Good** ≥ 55 · **Weak** ≥ 35 · **Poor** below. Negative equity scores 0 for ROE and debt,
  and a profit margin over 40% outside finance counts as a likely one-off gain (half points).
  Hover the pill for the parts; the drawer shows each part with its numbers and a plain-English verdict.
  Each stock also gets a **"Strong / Good / Weak / Poor fundamentals"** tag, so you can filter with the chips, and
  Top picks with the same score put the better business first. The score is information only: it doesn't change the
  signal (there's no reliable history of past fundamentals to backtest it with).
- Fundamentals data: Yahoo Finance. A snapshot of all Nifty 500 stocks is in `data/fundamentals.json` (refresh it on
  your Mac with `python fundamentals.py`, about 2 minutes, then push). The server refreshes entries older than a week
  in the background when Yahoo answers, and keeps the snapshot if Yahoo blocks it. It can lag the latest results.
- Shares the daily candles with the Trend scan, so switching between the two is instant.
- **Backtest** (5 years, 100 Nifty stocks, entry on the trigger, 15-day hold, 0.25% costs a trade):

  | Version | Trades | Average |
  |---|---|---|
  | First draft (buy at next open, buys and sells) | 4,394 | −0.06R |
  | Shorting tops while above the 200-day EMA | 1,866 | −0.12R |
  | **Final rules (buy reversals, trigger entry)** | 1,856 of 2,770 signals triggered | **−0.01R** (about breakeven) |
  | Strong Buy only | 165 | +0.00R |

  Reversals are about breakeven on their own: use the list as a **watchlist** and add your own judgement
  (market direction, news, the chart). Picking bottoms is harder than following trends.

### Swing → About to explode (daily candles)
The third Swing sub-tab (**💥 About to explode**) looks for stocks **before** a multi-day burst, buy side only:
- **⏳ Ready** (watch it): in an uptrend (close > 50 EMA > 200 EMA, 50 EMA rising), **10%+ stronger than Nifty**
  over 3 months, and within **3% of its 20-day high**. *Buy above* = the 20-day high + 0.1 ATR.
- **💥 Breaking out** (the signal): it **closed above** the 20-day high on **1.5× its 50-day average volume**.
  **Buy** while Nifty is above its 50-day EMA; **Strong Buy** on 2.5× volume. With Nifty below its 50-day EMA it
  stays Neutral (shown, but those breakouts were weak).
- Plan: buy at the close (Ready: at the trigger), stop below the 10-day low kept within 0.8–2 ATR, target 2R,
  give it up to 20 sessions. Columns: stage, 3-month return vs Nifty, distance to the 20-day high, today's
  volume vs average (scaled for the time of day while the market is open), buy price, stop → target.
- Tags: **Coiled** (Bollinger width in the lowest 30% of 6 months in the last 5 days), **Leader** (beats Nifty by
  10%+), **Explosive volume**, **Near 52W high**. A stat tile and the note under the sub-tabs show the market check.
- Link: `/?mode=explode` (data: `/api/scan/explode?universe=nifty500`). Rules: [`explode.py`](explode.py).

**Why these rules (backtest, Nifty 500, Jan 2023 – Dec 2026, stocks trading ≥ ₹5 crore a day, 0.2% costs):**
"Explosion" = +10% within 10 sessions; the base rate on any day is 18.9%.

| Tested | Result |
|---|---|
| Squeeze alone (tight Bollinger bands / TTM squeeze / narrow 10-day range / volume dry-up), buying before the move | **Fewer** explosions than average: 8–16% vs 18.9%. Quiet stocks tend to stay quiet. |
| Breakouts that came after a squeeze vs other breakouts | No better: +0.14R vs +0.21R a trade |
| Close above the 20-day high on 1.5× volume, uptrend + stronger than Nifty | 3,297 trades, +0.19R, 27% ran +10% in 10 days, but fading: 2023 +0.44R, 2024 +0.13R, 2025 +0.03R, 2026 −0.03R |
| …and Nifty above its 50-day EMA (**the rule used**) | 2,513 trades, 49% win, **+0.23R**, positive every year (+0.42 / +0.14 / +0.09 / +0.07R) |
| …with 2.5× volume (**Strong Buy**) | 1,187 trades, 51% win, **+0.29R**, 31% ran +10% in 10 days |
| Same breakouts with Nifty below its 50-day EMA | +0.06R: skip |

So the squeeze is shown, not scored, and a "Ready" stock is a watchlist name, not a buy: the edge is in the
breakout day's volume. About half the trades still lose; the winners are bigger (2R).

## SMC scan (15-minute candles, Smart Money Concepts)
The **SMC** tab reads market structure the way SMC traders mark charts, with fixed rules in [`smc.py`](smc.py)
(so results are repeatable, and can differ a little from hand-drawn charts):

- **Swings:** a high/low that is the extreme of 3 bars on each side (only known 3 bars later, never used earlier).
- **BOS / CHoCH:** a candle *closes* beyond the last swing: BOS if it's with the trend, CHoCH if it flips it.
- **Order block (OB):** the last opposite candle before the move that broke structure. Valid until price closes through it.
- **Fair value gap (FVG):** a 3-candle gap of at least 0.1 ATR, open until price trades back through it.
- **Liquidity:** sweeps (a wick through an untouched swing that closes back inside, in the last 2 bars) and equal highs/lows.
- **Premium / discount:** where price sits in the range between the last swing highs and lows.

Each stock gets +1 / −1 on 7 checks: 15-min structure · daily structure (from the same candles) · fresh BOS/CHoCH
(last 20 bars) · discount (<40%) / premium (>60%) · retest of an order block (price left it, then came back) ·
inside an open FVG · liquidity sweep. Same signal scale as the other scans (≥ +5 Strong Buy, ≥ +2 Buy).
Stop = just beyond the nearest order block (or last swing), within 0.5–3 ATR. Target = 2R.

**On every chart** there is an **SMC** button: order blocks (solid boxes), FVGs (dashed boxes), BOS/CHoCH lines,
equal highs/lows (EQH/EQL) and the 50% equilibrium line. It's on by default in the SMC tab and off in the others.
Cache: 2 minutes (10 minutes for Nifty 500). A Nifty 500 SMC scan downloads 60 days of 15-min candles per stock.

### Second engine: smart-money-concepts (GitHub)
A switch under the SMC tab picks the engine: **⚙ Sowmax engine** (`smc.py`, above) or **★ smart-money-concepts**,
the open-source library [joshyattridge/smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts)
(MIT, `pip install smartmoneyconcepts`), wired in by [`smc_lib.py`](smc_lib.py). The choice is remembered;
`/?mode=smc&engine=lib` opens it directly (data: `/api/scan/smclib?universe=nifty50`; chart: `/api/chart/ITC?tf=15m&engine=lib`).
The library finds the swings (5 candles each side, highs and lows alternate), BOS / CHoCH (from the last four
swings, confirmed by a close), order blocks (lowest / highest candle before the break, used up by a wick through),
FVGs and liquidity (swing highs / lows within 0.3% of the chart's range, about 0.06% of price; the library's
default of 1% tagged ~45 of 50 stocks, so only pools whose last swing is in the last 52 candles, about two sessions,
count as equal highs / lows: ~11 and ~7 of 50). The same 7 checks, score, plan and chart layer
sit on top. Changes in `smc_lib.py`: the library's filler swings on the first and last candle are dropped (the last
candle isn't a confirmed swing); an FVG stays open until a close beyond its far side (the library closes it on the
first touch); each order block's break candle is worked out for the retest check. Both engines read the same candles.

How they compare (Nifty 50, 22 Dec 2026): the library reacts more slowly (median last break 23 candles old vs 6), so
on a bounce it can still read bearish; the two agree on 18 of 50 signals. Backtest, last 15 trading days, signals at
11:00 and 13:00, own stop and 2R target, closed by 15:15, after 0.08% costs:

| Engine | Trades | Win | Average | Strong signals only |
|---|---|---|---|---|
| Sowmax | 814 | 43% | −0.13R | 46 trades, 52% win, −0.05R |
| smart-money-concepts | 745 | 41% | −0.13R | 50 trades, 50% win, −0.02R |

Neither makes money as a same-day trade; only the Strong signals are near break-even. Settings: `LENGTH`,
`LIQ_RANGE`, `LIQ_RECENT` in `smc_lib.py`.

## Index Intraday (NIFTY option scanner)
The tab after SMC. It scans the **nearest-expiry option strikes** of NIFTY 50 (or BANK NIFTY / SENSEX): ATM ± 4
strikes, **CE and PE**, 18 contracts, on 5-min candles, and says which ones are a **Strong buy** for an intraday
option buyer. **Refresh** rescans (results are reused for 45 s); **Auto 60s** keeps it fresh.

Each contract gets 8 checks, scored out of 100 (a check that can't be judged leaves the total):

| Check | Points | Passes when |
|---|---|---|
| Index trend | 25 | The index's Magic score passes +40 for a CE / −40 for a PE (10 points if it only leans that way) |
| Premium Supertrend | 15 | The option premium's own Supertrend (10, 3) is green |
| Above VWAP | 15 | Premium above its VWAP (live data only) |
| EMA 9 > 21 | 10 | On the premium chart |
| Momentum | 10 | Premium MACD histogram above 0 and rising |
| Opening-range break | 10 | Premium above its 9:15–9:30 high |
| Volume surge | 10 | Last 15 min volume ≥ 1.5× the day's average (live data only) |
| Delta sweet spot | 5 | Delta 0.35–0.65 (ATM / slightly ITM) |

**Strong buy** = score 75+, the index trend agreeing fully, the premium's Supertrend green, time between **9:30 and
14:30**, the premium not more than 3 ATR above its Supertrend (not chasing) and not thin volume (under 20% of the
median strike). **Buy** = 60+ with the index leaning the same way; **Watch** = 40+; else **Avoid**.
A Strong-buy candidate that misses a timing/volume/stretch rule shows as Buy, with the reason.

The top card shows the best Strong buy with **Buy near / Stop-loss / Target 1 / Target 2**: the stop is the
premium's Supertrend kept 12–30% below entry, T1 = 1.5R, T2 = 2.5R, and risk / reward per lot. Tap any row for its
checklist. Filters: All / Calls / Puts / Buys only.

**Data:** with Groww connected (the deployed site), premiums and 5-min candles are **live** (one option-chain call per
side to find the contracts, plus one candle call per strike; each strike's price is its own latest candle). Without Groww, premiums are **modelled** with Black-Scholes from the index
(India VIX as volatility): the VWAP and volume checks are skipped and the premium only echoes the index.
These rules are **not backtested** on real option prices (Groww doesn't keep expired weekly contracts): check
the premium in your broker before you trade. Link straight to it: `/?mode=idxopt&index=BANKNIFTY`.

### Index Intraday time machine (backdated scans and results)
The **⏱ Time machine** bar on the tab scans the option strikes **as they stood at a past time** (any 5-min slot from
9:30 to 15:10, on the last ~20 trading days; today only up to now) and shows **whether each trade succeeded or failed**.
Quick buttons 09:30 … 14:00; **● Live** goes back to the live scan. Link: `/?mode=idxopt&date=2026-12-18&at=10:30`.

- The scan uses only candles **finished by** the chosen time (index, India VIX and each option), so it's what you'd
  have seen then: same checks, verdicts, Strong buy card and SL / T1 / T2.
- **Result** follows each plan on the rest of that day: book half at Target 1 and move the stop to entry, then the
  rest at Target 2, the break-even stop or the **15:15 close**. A candle touching both the stop and a target counts as
  the stop. Shown per strike (✓ Target 1 / ✓ Target 2 / ✗ Stop / Closed ±%) with ₹ per lot and R; tap a row for
  "What happened" (times, % on the premium, best move after entry).
- **Result summary**: Strong buys and all buys (Strong + Buy) that time: won / lost, targets / stops, total ₹ per lot
  and R. Strikes of one side move together, so treat it as one trade seen across strikes, not separate trades.
- **Real vs modelled:** days whose weekly contracts are still listed (from the last expiry onwards) use **real option
  candles** from Groww. Earlier days are marked **· modelled** in the day list: Groww drops expired contracts, so
  premiums come from Black-Scholes on the index candles (no VWAP / volume checks).
- Results are cached 10 minutes (1 minute for today). Data: `/api/idxopt?key=NIFTY&date=2026-12-18&time=10:30`.
- **Example (real Groww prices):** Wed 16 Dec at 11:00, NIFTY 25,774 (−0.64%), trend −74 → 6 put strikes were
  **Strong buy**. All 6 hit Target 1 (25650 PE and 25600 PE also Target 2): +₹17,178 per lot over the 6 strikes.
  The top pick, 25800 PE at ₹182.65 (SL ₹155.22, T1 ₹223.79), hit T1 at 12:15 for +₹2,699 per lot (+1.5R).
  On Thu 17 Dec at 10:30 the puts only rated **Watch**, and every one would have been stopped out by 10:40.
  A few days prove nothing: check many days and times before trusting the Strong buy rules.

## Chart viewer (any index or stock)
The **Chart** tab became **Index Intraday**; the chart viewer still works at **`/?mode=chart`** and from every
"open in a new tab" chart link. It has its own controls, so **Scan now** and **Auto** are hidden there.
1. Open `/?mode=chart`. It asks **"Which chart?"**: type `NIFTY`, `BANKNIFTY`, `SENSEX`, `NIFTYIT`, `INDIAVIX` or any
   Nifty 500 stock (suggestions appear as you type; `BANK NIFTY`, `NIFTY 50` and `VIX` also work). Quick buttons show
   the three indices and your last 6 charts.
2. The chart opens in a **new browser tab**, filling it: **clean candles only, no indicators**. Timeframes 1m to 1W,
   full screen with the button or **F**, the search button opens another chart in the same tab.
3. Click **Run SMC** (or press **S**): the SMC engine runs on that chart and timeframe and shows its output:
   - **on the chart:** order blocks, fair value gaps, BOS/CHoCH, equal highs/lows, the 50% level, and the stop-loss
     and target lines, with a legend underneath;
   - **in a panel beside the chart:** the signal and score, the trend on this timeframe and the higher one
     (daily for intraday charts, weekly for 1D, monthly for 1W), where price sits in its range, a trade plan
     (entry, stop beyond the nearest order block or swing, 2R target), all 7 checks with details, the key levels
     nearest to price, and the setups found.
   Click again to switch SMC off and get the clean chart back.
- The chart tab refreshes itself every minute (5 minutes on 1D/1W), re-runs SMC if it's on, and keeps your zoom.
- If pop-ups are blocked, the chart opens in the same tab instead.
- Direct link: `/?mode=chart&symbol=NIFTY&tf=15m&full=1` (add `&smc=1` to open with SMC on).
  SMC output as data: `/api/smc/NIFTY?tf=15m`.
- Index names and their data tickers are in `CHART_INDICES` in `universe.py`.

## Magic Indicator (index options)
The top-right button reads **Refresh** on this tab (it reloads the Magic data; there's no stock scan here).
Open the **Magic Indicator** tab, then click NIFTY, BANK NIFTY or SENSEX.

1. **Magic score (−100 to +100)** on 5-min index candles. Weights: Supertrend 35, EMA 9/21 25,
   MACD momentum 15, ADX/DI 15, RSI 10. VWAP (20) is used only when volume exists; index feeds have none.
   ≥ +40 → **BUY CALL**, ≤ −40 → **BUY PUT**, otherwise **WAIT**.
2. **Strike:** the nearest expiry, at the strike whose delta is closest to 0.55 (ATM or one step in the money).
3. **Buy / SL / T1 / T2:** the index stop comes from the Magic line (Supertrend), bounded to 0.15–0.5% of spot.
   T1 = 1.5R and T2 = 3R. Each index level is converted to a premium with Black-Scholes.
4. The Magic indicator also runs on the option-premium chart, with a trailing Magic line and BUY/EXIT markers.

**With Groww connected**, everything is live:
- the premium, expiry date (including holiday shifts) and lot size come from the broker
- each strike's implied volatility is worked out from its live price, and that drives SL and targets
- the option chart uses real candles

Labels show **live LTP** / **live premiums from Groww**.

**Premiums come from the contract itself, not only the option chain.** The Buy price is the picked strike's own
latest 5-min candle, so it always matches the option chart. Groww's option chain can lag (on 18 Dec after the close
it still priced NIFTY at 25,728 against a 25,808 close: 25800 CE showed ₹93.05 while it traded at ₹120.35). When the
chain's own index price is more than 0.15% from the live index, every strike in the ladder is priced from its own
candle too, and the ladder note says *"Groww's option chain is lagging: premiums from each contract's latest 5-min
candle"*.

**With Yahoo only**, premiums are *modelled* (Black-Scholes with India VIX as IV), and expiry and lot size
come from fixed rules in `magic.py` (`INDICES`). Holidays aren't handled. Type your broker's LTP into
**Your broker's LTP** to rescale Buy/SL/Targets.

## Options Strategy (NIFTY)
Open the **Options Strategy** tab. The engine reads the market, picks a NIFTY option strategy and works out the
strikes, risk and reward. Claude (AI) then explains the trade in plain English, and you can paper trade it (see
[Paper trades](#paper-trades)) or look back at an earlier time (see [Time machine](#time-machine-options-strategy)). The top-right button reads **Refresh**.

1. **Market score (−100 to +100)** = 60% daily trend + 40% intraday Magic score.
   - Daily trend: Nifty above its 20-day EMA (±25), 20 EMA above 50 EMA (±25), RSI above 55 / below 45 (±20),
     MACD histogram (±15), 5-day move beyond ±0.5% (±15).
   - Volatility: India VIX, and where it sits in its own 1-year range. **High** = 65th percentile or more, or VIX ≥ 18.
     **Low** = 30th percentile or less with VIX under 14.
2. **Strategy**

   | Market score | Strategy |
   |---|---|
   | +45 or more | Bull Call Spread (Bull Put Spread if VIX is high) |
   | +15 to +44 | Bull Put Spread |
   | −14 to +14 | Iron Condor (Long Strangle if VIX is low and the daily range is tightening, ATR10/ATR50 < 0.75) |
   | −15 to −44 | Bear Call Spread |
   | −45 or less | Bear Put Spread (Bear Call Spread if VIX is high) |

3. **Expiry:** the nearest NIFTY weekly. On expiry day it uses the next week's. Time to expiry counts **trading sessions**
   only (09:15–15:30), not calendar days, so estimated premiums don't shrink over nights, weekends or holidays.
   The page shows the sessions left, e.g. "3 days, 2 trading sessions left".
4. **Strikes** come from the expected move to expiry (spot × IV × √time). Several strike pairs are tried, then:
   - **Debit spreads** (you pay): the first one that pays at least 1.5× the risk.
   - **Credit spreads and the condor** (you receive): risk at most 3× the reward and at least a 60% chance of profit.
     Among those, the highest chance of profit wins.
5. **Numbers per lot:** credit or debit, max profit, max loss, max reward : max risk, chance of profit at expiry (from IV),
   and breakevens. A payoff chart shows P&L at expiry and today, with the expected range shaded.
   **Max reward : max risk** is best case vs worst case if held to expiry. The trade plan's **planned target : stop**
   is a different ratio: what you make at the target vs lose at the stop.
6. **Trade plan:**
   - Credit trades: book at 50% of the credit. Stop when the loss equals the credit, or on a close beyond the sold strike.
   - Debit trades: book at 70% of max profit (at most 1.5× the debit). Stop at half the debit.
   - Both: close by the day before expiry.

### Time machine (Options Strategy)
See what the plan was at an earlier time and how it would have turned out. At the top of the tab, pick a **day**
(the last 4 trading days) and a **time** (any 5-minute step, or the quick buttons 09:30 … 15:00). **● Live** goes back.
- **The plan** is built from only what was known then: 5-minute candles finished by that time, daily bars before that
  day plus one built from that day's candles so far, and India VIX at that time. Premiums are modelled
  (Black-Scholes), because past live option prices aren't stored. The card shows "⏱ Plan as at 09:30 on Thu, 10 Dec".
- **"If you took this at …"** follows the trade on every later 5-minute close, re-pricing each leg with India VIX at
  that candle. It ends at the first of:
  - **Target hit**
  - **Stop hit**
  - **Time exit**: 15:15 the day before expiry
  - **Still open**: the result so far
- It shows the P&L per lot (in profit or in loss), Nifty at that point, the best and worst P&L seen, and a P&L path
  with the target and stop lines.
- Paper trading and the AI explanation are for the live plan only.
- Link: `/?mode=options&date=2026-12-10&at=09:30` (data: `/api/strategy?date=2026-12-10&time=09:30`).

Example (10 Dec 09:30): strongly bullish → Bull Call Spread 26000/26300 CE, stop hit at 14:10 (−₹3,757 per lot).
On 9 Dec 11:00 the market was neutral → Iron Condor, target hit on 11 Dec 12:40 (+₹1,661 per lot).

### Paper trades
Practise a strategy without real money. Under the contracts, set **Lots** and press **📝 Paper trade this**. The trade
is saved with the premiums shown at that moment, the plan's target and stop, and the lot size.

The **Paper trades** card lists every trade with entry (credit or debit), current or exit value, P&L (₹ and % of the
maximum risk) and status. At the top: open trades, open P&L, booked P&L and win rate.
- **Updating:** open trades are re-priced each time the tab refreshes (`/api/strategy/value`). Live premiums come from
  Groww when connected and it's the nearest expiry; otherwise they're Black-Scholes estimates.
- **Auto-close** at the plan's **target** or **stop**. These are checked only when the page refreshes, so a fast move can
  close beyond the level (turn on **Auto** to keep checking).
- **At expiry** a trade settles at Nifty's closing level on expiry day (intrinsic value).
- **Close** books a trade at the latest prices. **✕** deletes it. **Clear closed** removes all closed trades.
- **Stored in this browser only** (localStorage, up to 50 open trades). They aren't on the server, so a Render restart
  can't wipe them, but they don't appear on your other devices and are lost if you clear the browser's site data.

**Premiums:** live from Groww when connected (each leg's IV is worked out from its live price). Otherwise they are
Black-Scholes estimates with India VIX as IV, so check live prices in your broker. Lot size is live from Groww, else 65.

**AI write-up (optional, off until a key is added):**
- Needs `ANTHROPIC_API_KEY` on Render. Without it, everything else still works and the box says how to turn it on.
- To get a key:
  1. Sign in at console.anthropic.com (separate from a claude.ai subscription).
  2. Add a little credit under **Settings → Billing**.
  3. Create a key under **Settings → API Keys** and copy it; it is shown only once.
  4. In Render → Environment, add `ANTHROPIC_API_KEY`, then **Save, rebuild, and deploy**.
  - Set a monthly cap under **Settings → Limits** if you like.
  - If the key ever leaks, delete it in the Console and replace it on Render.
- Claude only explains the engine's numbers; it doesn't pick the trade.
- One write-up per trade idea is cached for 15 minutes, so refreshing doesn't cost more.
- Uses `claude-opus-5-5` at low effort. If that model declines, a server-side fallback to another model writes it.
- Data: `/api/strategy` (GET) and `/api/strategy/ai` (POST).

---

## Links
- Swing mode, one stock: `/?mode=swing&stock=RELIANCE`
- Data-feed status: `/api/feed` (`"source":"groww"` and `"connected":true` = live)
- Index cards and market status only: `/api/header` (used by the chart viewer)
- Chart diagnostics: `/api/debug/chart/TITAN?tf=5m`. Shows candle count, order, duplicates, empty values and raw
  Groww sample rows (no keys). Use it when a chart looks wrong.
- Intraday time machine: `/?mode=intraday&at=09:20&date=2026-12-10` (leave out `date` for the latest day)
- Intraday backtest: `/?mode=intraday&bt=1` (data: `/api/backtest?universe=nifty50`)
- Live intraday scan data `/api/scan/intraday?universe=nifty50` includes `as_of` (time of the newest candle, e.g.
  `"10:42"`), `as_of_day` and `tm_days` (days the time machine can replay). Each intraday result has `since` (e.g. `"09:45"`),
  `since_bars` (5-min candles the signal has held) and `since_from` (the signal before it, or `null` if since the open)
- SMC tab: `/?mode=smc` (with the GitHub library as the engine: `/?mode=smc&engine=lib`; data: `/api/scan/smclib?universe=nifty50`)
- SMC chart layer from the library: `/api/chart/ITC?tf=15m&engine=lib`
- Swing reversal setups: `/?mode=reversal` (data: `/api/scan/reversal?universe=nifty50`)
- About to explode: `/?mode=explode` (data: `/api/scan/explode?universe=nifty500`)
- Chart (opens in its own tab): `/?mode=chart&symbol=NIFTY&tf=15m&full=1` (add `&smc=1` for SMC on)
- SMC engine output for a chart: `/api/smc/NIFTY?tf=15m`
- Symbols the chart viewer knows: `/api/symbols`
- Index Intraday (option scanner): `/?mode=idxopt&index=NIFTY` (data: `/api/idxopt?key=NIFTY`, add `&force=1` to skip the 45 s cache)
- Index Intraday time machine: `/?mode=idxopt&date=2026-12-16&at=11:00` (data: `/api/idxopt?key=NIFTY&date=2026-12-16&time=11:00`)
- Groww's raw option chain next to the contract list (login needed): `/api/debug/chain/NIFTY?spot=25800`. Compare its
  `underlying_ltp` with live NIFTY to see whether the chain is lagging.
- Magic Indicator: `/?mode=magic&index=NIFTY`
- Options Strategy: `/?mode=options` (data: `/api/strategy`; paper-trade prices: POST `/api/strategy/value`)
- Options Strategy time machine: `/?mode=options&date=2026-12-10&at=09:30` (data: `/api/strategy?date=2026-12-10&time=09:30`)
- Magic chart full-screen in its own tab: `/?mode=magic&index=NIFTY&full=1`
- Alice Blue sign-in / connect: `/login/aliceblue` (back to a page: `/login/aliceblue?next=/?mode=idxopt`)
- Trading status (connection, agent, trading on/off, orders): `/api/broker/status`; funds and positions: `/api/broker/account`

## Project files
| File | What it does |
|---|---|
| `app.py` | Flask server: routes, login and lockout, data-feed status, chart / SMC / symbol APIs, warm-up |
| `scanner.py` | Indicators, scan runner and caches, chart data, `smc_report()` for the chart viewer, `_download()` (all candle fetching) |
| `outlook.py` | Market outlook (likely up / sideways / down) for the Intraday tab and the time machine |
| `replay.py` | Intraday time machine: the scan at a chosen time, and each plan's outcome afterwards |
| `ai_review.py` | Ask Claude: sends one Intraday signal's facts to Claude and returns TAKE / WAIT / SKIP with reasons |
| `backtest.py` | Intraday backtest over the last month: trades in R after costs, tables by stop width, signal, time, side, tag |
| `explode.py` | Swing → About to explode: leaders near a 20-day high (Ready) and volume breakouts, with the Nifty market check |
| `reversal.py` | Swing reversal scan (buy setups only): stretched stocks showing signs of turning up, with a buy-above trigger |
| `fundamentals.py` | Fundamental score 0–100 (profit, ROE, debt, growth, cash flow, P/E) from Yahoo; `python fundamentals.py` rebuilds `data/fundamentals.json` |
| `smc_lib.py` | SMC tab's second engine: the smart-money-concepts library's output in `smc.py`'s shape |
| `smc.py` | Smart Money Concepts engine: structure, order blocks, FVGs, liquidity, key levels; works on any timeframe; SMC scan, chart layer and the chart viewer's SMC output |
| `optscan.py` | Index Intraday: grades the nearest-expiry CE/PE strikes around ATM for an intraday option buy |
| `magic.py` | Magic Indicator, strike selection, Black-Scholes, live option pricing |
| `strategy.py` | Options Strategy: market view, strategy choice, strikes, payoff, risk-reward, chance of profit; time machine (plan at a past time + what happened after); paper-trade pricing and expiry settlement; optional Claude write-up |
| `feeds.py` | Picks the active data feed (Groww, else Yahoo) |
| `groww_data.py` | Groww Trade API client |
| `broker.py` | Alice Blue trading: instrument lookup (contract master), order screen, order placing, automatic stop-loss after the fill, cancel / exit, order log |
| `home_agent.py` | Home order agent: runs on your Mac and makes the Alice Blue calls from your registered static IP (`./run_agent.sh` starts it) |
| `universe.py` | Loads the stock lists and company names from `data/`; index tickers; chart viewer index names (`CHART_INDICES`) |
| `data/*.csv` | NSE's official Nifty 50 / Next 50 / 500 member files |
| `data/fundamentals.json` | Fundamentals snapshot for the Nifty 500 (from Yahoo) |
| `market_calendar.py` | NSE trading holidays |
| `static/` | Frontend (`index.html`, `app.js`, `style.css`, `login.html`, `quotes.js`) |
| `render.yaml` | Render deployment settings |

## Customise
- Stock lists: the NSE files in `data/`. NSE changes index members every March and September: download the
  fresh files (links at the top of `universe.py`) and replace them. REIT units are skipped automatically.
- Rules and thresholds: `scanner.py` (`scan_intraday_one`, `scan_swing_one`), `smc.py` (`SWING`, `FVG_MIN_ATR`,
  `RECENT`, `scan_smc_one`), `smc_lib.py` for the library engine (`LENGTH` = swing size, default 5;
  `LIQ_RANGE` = how close highs / lows must be to count as equal, default 0.003 = 0.3% of the chart's range;
  `LIQ_RECENT` = how recent the pool's last swing must be, default 52 candles)
- Quotes: the list in `static/quotes.js` (see [Quotes](#quotes))
- Scan cache: intraday 60 s, swing 15 min, SMC 2 min for either engine (`CACHE_TTL` in `scanner.py`; the two SMC
  engines share one download of the candles); lists over 150 stocks
  (Nifty 500) are refreshed 5× less often (5 / 75 / 10 min) so they don't hog the server. **Scan now** skips the cache.
  After that, a page refresh shows the last result instantly and updates it in the background; the footer
  says "refreshing…" until the new result appears (up to 20 min old for intraday, 30 min for SMC and 6 h for swing;
  `MAX_STALE`).
- Chart cache: 30 s for intraday timeframes, 5 min for 1D/1W (`chart_data` in `scanner.py`).
  Charts never wait for a running scan.

## Look and theme
**Compact layout.** The heading, index cards and stat tiles are kept short, so the tables start higher up the page.
On a laptop (1440 px wide) the whole stock table fits without sideways scrolling: Stop → Target and Qty are visible,
and the Setups badges wrap three to a line.

**Scrolling the stock table.** On a laptop or desktop (mouse or trackpad) the table sits in its own box as tall as the
window. Its sideways scrollbar is always at the bottom of the screen, so you don't have to scroll to the last stock to
move right, and the column headings stay pinned while you scroll down. The **Stock** column stays pinned on the left
when you scroll right. On phones the page scrolls normally: swipe the table sideways anywhere.

**On phones** the page is about half as long as before:
- The heading shows just the title; the tagline and quote are hidden.
- The index cards (NIFTY 50, BANK NIFTY, NIFTY IT, India VIX) are one row you swipe sideways.
- Four stat tiles sit in one row. "Scanned" is hidden there, since the count shows above the table.
- **Top picks** are one swipeable row for long ideas and one for short ideas (a card and a peek of the next),
  instead of eight stacked cards.
- The setup filter chips and the time machine's quick times are single swipeable lines.
- The market outlook drops its footnote.

Every card fits the screen width: the stock drawer's checklist, trade plan and position box shrink to
fit (the position box becomes a 2 × 2 grid), and the index cards' mini charts sit below the price instead of over it.
On the Options Strategy tab the cards stack in one column, the contract table drops the IV column, and the payoff chart
uses fewer, larger price labels. Each paper trade becomes a small stacked card (label above each value) instead of a
wide table row. In the time machine the day and time pickers wrap onto their own lines, and the "If you took this"
card sits right under them, above the plan.

**Midnight Gold.** Dark mode (the default on dark-mode devices): deep navy with a gold → amber brand gradient and a
soft-blue third accent. Cards are slightly more solid with clearer borders, and the background glows are toned down
so they don't read as a stain. Light mode: warm ivory with darker gold, orange and green. Its grey small text is
darker (`--muted` `#646a82`, about 5 : 1 on ivory) so labels stay readable. On the Options Strategy payoff chart the
profit and loss areas are lighter. The sun/moon
button in the top bar switches between them, and the choice is remembered per browser.

- **Colours** are CSS variables at the top of [`static/style.css`](static/style.css): `:root` is light mode and
  `:root[data-theme="dark"]` is dark mode. The layout changes above are in the "UI refresh" block near the end of
  the file. `--brand-1`, `--brand-2` and `--brand-3` drive the gradients, glows and
  wave; `--on-brand` is the dark text used on gold buttons and tabs (white on gold is hard to read); `--up` / `--down`
  are gains and losses. The browser-tab icon and the logo have their colours written into `index.html` and
  `login.html`, so change those too if you change the brand colours.
- **Motion** (the "Motion" block at the end of `style.css`): drifting background glows, flowing gradients on the
  heading, logo, Scan now button and active tab, a market-line wave behind the heading, a light sweep under the top
  bar, sections gliding in on load (cards only on the first load, not on every refresh), and hover lift and sheen on
  cards. Only cheap properties (transform, opacity, background position) are animated.
- Motion is switched off for anyone whose device is set to **reduce motion**, and hidden in full-screen chart views.
- Chart indicator lines (EMA, Bollinger, RSI) keep their own colours; they're set in `static/app.js`
  (`OVERLAY_STYLE`, `IND`).

## Quotes
The home page shows a trading quote under the heading. It changes every 20 seconds, and clicking it shows the next
one. The sign-in page shows one random quote. Edit the list in [`static/quotes.js`](static/quotes.js): each entry is
`["quote", "who said it"]`. Only name a person when the quote is well documented as theirs; otherwise use
"Trading proverb".

## Troubleshooting
| Problem | Likely cause / fix |
|---|---|
| The page still looks like the old version after an update | The browser kept the old styles. Hard-refresh: **Cmd + Shift + R** (Mac) or **Ctrl + Shift + R** (Windows). On a phone, close the tab and open the site again. |
| Phone: only one Top pick, index card or filter chip shows per row | They're swipe rows: swipe sideways to see the rest (the edge of the next card peeks in). |
| The mouse wheel scrolls the stock list instead of the page | On a laptop or desktop the table has its own window-high box. With the pointer over it, the wheel scrolls the list; at the end of the list it carries on to the page. Move the pointer off the table (or onto the cards above it) to scroll the page. |
| Stop → Target or Qty is cut off in the stock table | On screens narrower than about 1440 px the table scrolls sideways inside its box. Use the scrollbar at the bottom of the box (always on screen), Shift + mouse wheel, or a two-finger sideways swipe on a trackpad. The Stock column stays in view. |
| "Login isn't set up yet" | `APP_USERNAME` / `APP_PASSWORD` missing on Render |
| Scans come back empty | Yahoo is blocking Render's servers. Connect Groww. |
| **Groww offline** | Hover over the chip for the error. Check the TOTP token and secret, and that the subscription is active. Groww logins are limited to 150 a day; after a failure the app waits 10 minutes before retrying. |
| `/api/feed` error "Non-base32 digit found" or "isn't a valid TOTP secret" | The wrong value is in `GROWW_TOTP_SECRET`. It must be the short secret, not the `eyJ…` token. |
| No stocks after the "Scanning…" pop-up closes | Read the line at the bottom of the page. **"Scan failed: HTTP 500"** is a server error: check the Render logs. **"HTTP 401"** means the login expired; the page now sends you to the login screen by itself. A failed scan is retried once automatically, and the table explains what went wrong instead of staying blank. Set `SECRET_KEY` on Render so a restart doesn't log you out. |
| Reversal: Fundamentals shows "—" | Yahoo has no fundamentals for that stock (often new listings). Run `python fundamentals.py` on your Mac to rebuild `data/fundamentals.json`, then push. |
| Reversal: fundamentals look out of date | Yahoo can lag quarterly results by a few weeks. The server refreshes entries older than a week in the background; if Yahoo blocks Render, rebuild the snapshot on your Mac (`python fundamentals.py`) and push. The drawer shows the "as of" date. |
| Intraday: Since shows "—" | Rare: the per-candle check disagreed with the scan's score, so no time is shown rather than a wrong one. It clears on the next refresh. |
| Intraday: a Since time is the current minute | That signal appeared on the candle still forming; the time moves to the candle's end once it finishes. |
| Intraday: Ask Claude button greyed out | Add `ANTHROPIC_API_KEY` in Render → Environment, then Save, rebuild and deploy. |
| Options Strategy: "AI write-up is off" | Add `ANTHROPIC_API_KEY` in Render → Environment, then Save, rebuild and deploy. |
| Options Strategy: "The ANTHROPIC_API_KEY was rejected" | The key is wrong or was revoked. Create a new one at console.anthropic.com and replace it on Render. |
| Options Strategy: premiums differ from my broker | Without Groww they are estimates (Black-Scholes with India VIX). Connect Groww for live premiums. |
| Options Strategy: premiums changed while the market was closed | Fixed: time to expiry now counts trading sessions only, so estimates stay put overnight and at weekends. Hard-refresh (Cmd + Shift + R) if you still see it. |
| Options time machine: "Not enough NIFTY candles for that day and time" | Pick one of the listed days (the last 4 trading days) and a time from 09:20 on. Weekends and holidays have no candles. |
| Index Intraday: "No Strong buy right now" all afternoon | By design: no new Strong buys after 14:30 (too little time for the premium to work) or before 9:30. The closest strike and why it missed are shown. |
| Index Intraday: the Data card says "Modelled" | Groww isn't connected (check `/api/feed`). Modelled premiums skip the VWAP and volume checks and only echo the index. |
| Index Intraday time machine: a day says "· modelled" | Groww drops weekly contracts once they expire, so days before the last expiry have no real option candles; premiums are Black-Scholes from the index candles. |
| Index Intraday time machine: "No NIFTY candles finished by …" | Pick a time from 9:30 on, on one of the listed days. Today only offers times that have passed. |
| Index Intraday time machine: slow the first time | A backdated scan fetches 5-min candles for 18 contracts (6–8 s on Render); the same day and time are then cached for 10 minutes. |
| Magic / Options Strategy: premium differs from the option chart or the broker | Groww's option chain can lag (seen ~80 NIFTY points behind after the close). The app now prices from each contract's own latest candle when the chain's index price is more than 0.15% off. Check the raw chain at `/api/debug/chain/NIFTY`. |
| Options time machine: premiums differ from what the broker showed then | Past premiums are modelled (Black-Scholes, India VIX at that time), not the real option prices. Treat the result as a guide. |
| Paper trades are missing | They're saved in the browser you used (phone and laptop keep separate lists). Clearing site data or private / incognito windows also remove them. |
| A paper trade closed well past its stop or target | Target and stop are checked only when the page refreshes. Keep the tab open with **Auto** on to check every 2 minutes. |
| Options Strategy: two different ratios | **Max reward : max risk** = best vs worst case if held to expiry. **Planned target : stop** = what you make at the target vs lose at the stop. Both are correct. |
| No **Buy on Alice Blue** button | It shows only when Alice Blue is set up on Render, on live scans (not the time machine), for Intraday long setups and Index Intraday Strong buy / Buy strikes. |
| Order screen: Place BUY order is greyed out | Read the red list on the screen: e.g. not connected, agent not running, trading off, after 15:15, or over the order limit. |
| Connected this morning but now "not connected" | The site restarted (deploy, or Render's free plan waking up). Click **Connect Alice Blue** again. |
| Other Alice Blue problems | See the table under [Trading with Alice Blue](#trading-with-alice-blue-buy-button). |
| SMC: the two engines disagree on a stock | Expected: they agreed on 18 of 50 in testing. The library waits for four alternating 5-candle swings, so it turns later (median last break ~23 candles old vs ~6). See [Second engine](#second-engine-smart-money-concepts-github). |
| SMC library: too many or too few "Equal Highs" / "Equal Lows" | Tune `LIQ_RANGE` (how close, default 0.003) and `LIQ_RECENT` (how recent, default 52 candles) in `smc_lib.py`. The library's own 1% default tagged ~45 of 50 stocks. |
| SMC library: the scan fails after a deploy | `smartmoneyconcepts` didn't install. Check the Render build log for `pip install -r requirements.txt`; the Sowmax engine keeps working meanwhile. |
| Render says the deploy succeeded, but the site hasn't changed | Render sometimes doesn't switch to the new build. In the Render dashboard click **Manual Deploy → Deploy latest commit** (or push an empty commit: `git commit --allow-empty -m Redeploy && git push`). To check which version is live, compare the size of `/style.css` with the file in the repo (only works when the update changed the CSS; `app.js` and the pages need a login). For other updates, check that the newest commit shows **Deployed** in Render's Events tab or on GitHub (repo page → Deployments). |
| Scans got slower, or many stocks show as failed (Yahoo) | Yahoo may be limiting how many requests come in at once. Set `YF_WORKERS=8` on Render (Environment) and redeploy. |
| Intraday shows no A+ setups | Normal much of the day: A+ needs 10:00 – 13:00, Nifty scoring ±4 or more the same way, 1.5× volume and price within 2 ATR of VWAP. Open a stock's drawer to see which A+ checks it misses. |
| Many stocks show as failed (Groww) | Groww is refusing calls. The app already retries them; if it keeps happening set `GROWW_WORKERS=8` on Render (Environment) and redeploy. |
| Scan now on Nifty 100 / 500 takes ~30 s or more (Groww) | Each stock is one Groww call of ~2 s from Render's US server. Normal screens don't wait for it (they show the last result and refresh in the background). For much faster calls, run the service in Render's Singapore region (see Deploy). |
| First page load is very slow | Render free plan waking up (30–60 s). See the ping / Starter tip under Deploy. |
| Time machine: "That time hasn't come yet today" | The chosen time is later than now. The table shows the scan with the candles so far; outcomes appear once later candles exist. |
| Time machine: a later time today isn't in the list | During market hours today only lists times that have passed (up to the latest finished 5-min candle). It grows by itself with auto-refresh, or press Scan now. |
| Time machine: an older day isn't in the list | Only the last 4 trading days are kept (the intraday data covers 5 days, and each replay needs the day before for previous-day high/low). |
| Scans slow while a backtest runs | Fixed: the backtest now runs in the background and pauses for scans. If scans are still slow, read the footer ("scanned in …s"): Nifty 50 should take a few seconds and Nifty 500 well under a minute (Yahoo stocks are now fetched in parallel). |
| Time machine is slow the first time on Nifty 500 | It downloads the 5-min candles for all 500 stocks once (about 10–15 s). After that, every time and day is instant. |
| chart viewer: the index cards stay as grey boxes | They load from `/api/header`; if the data feed is slow they fill in on the next try (open the chart viewer again). |
| chart viewer: nothing opens after entering a symbol | Chrome blocked the new tab. Click the pop-up icon at the right of the address bar and allow pop-ups for the site (or it opens in the same tab). |
| chart viewer: "No chart found for …" | The symbol isn't known: pick one from the suggestions (NSE symbol, e.g. `M&M`, `BAJAJ-AUTO`) or an index name (`NIFTY`, `BANKNIFTY`, `SENSEX`). |
| Run SMC: "Not enough candles on this timeframe" | The engine needs at least 120 candles. Switch to a shorter timeframe (e.g. 15m or 1D). |
| Chart is empty, or shows a red "Chart error" | Hard-refresh (Cmd + Shift + R). If it persists, open `/api/debug/chart/<SYMBOL>?tf=5m`: `bad_values` should be 0 and `sorted` true. |
| A stock is listed under "left out, data not updating" | Its latest candle is older than the other stocks', so it was left out rather than shown with old prices. Usually a renamed or suspended symbol: replace the files in `data/` with NSE's latest. |
| A stock is listed under "no data" | Its symbol may be outdated (e.g. after a rename): replace the files in `data/` with NSE's latest. |
