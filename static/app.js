// If the login session expires, any API call returns 401: send the user back to the sign-in page.
{
  const _fetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const r = await _fetch(...args);
    if (r.status === 401) location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
    return r;
  };
}

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
const state = {
  mode: "intraday", universe: "nifty50", data: null, replay: null, oc: "all",
  q: "", sig: "all", tags: new Set(), sort: { key: "score", dir: -1 },
  timer: null, chart: null, deepDone: false,
};

const BULL_TAGS = /Breakout|Breaking out|Explosive volume|Leader|Bull|↑|Golden|Surge|Open = Low|Gap Up|52W High|Pullback|Bounce|Uptrend|Discount/;
const BEAR_TAGS = /Breakdown|Bear|↓|Death|Open = High|Gap Down|52W Low|Downtrend|Overbought|Premium/;

const fmt = (v, d = 2) => (v == null ? "—" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }));
const pct = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
const sigCls = { "Strong Buy": "sb", Buy: "b", Neutral: "n", Sell: "s", "Strong Sell": "ss" };
const tagCls = (t) => (t === "A+ Setup" ? "ap" : /^(Strong|Good) fundamentals/.test(t) ? "bu" : /^(Weak|Poor) fundamentals/.test(t) ? "be" : BULL_TAGS.test(t) ? "bu" : BEAR_TAGS.test(t) ? "be" : "");
const hue = (s) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const initials = (s) => s.replace(/[^A-Z&]/g, "").slice(0, 2);
const avatar = (s, extra = "") => `<span class="avatar ${extra}" style="--h:${hue(s)}">${initials(s)}</span>`;
const chgPill = (v) => `<span class="chg ${cls(v)}">${pct(v)}</span>`;
const ICONS = {
  grid: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z" fill="currentColor"/></svg>',
  up: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M4 17l6-6 4 4 7-8M15 7h6v6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  down: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M4 7l6 6 4-4 7 8M15 17h6v-6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  star: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.4l-5.9 3.1 1.2-6.5L2.5 9.4l6.6-.9z" fill="currentColor"/></svg>',
};

// ---------- columns ----------
function symCell(x) {
  const sub = state.mode === "intraday"
    ? (x.rvol != null ? `Vol ${x.rvol.toFixed(1)}× avg` : "")
    : state.mode === "smc" ? `${x.bias} structure`
    : state.mode === "reversal" ? (x.stage ? `Reversal · ${x.stage.toLowerCase()}` : `${x.trend} trend`)
    : `${x.trend} trend`;
  const ap = x.aplus ? ` title="A+ setup: passes all 5 A+ checks (open the stock to see them)"` : "";
  return `<div class="symcell"${ap}>${avatar(x.symbol, x.aplus ? "ap" : "")}<div><b>${x.symbol}</b><small>${x.aplus ? `<span class="ap-sub">A+ setup</span> · ` : ""}${sub}</small></div></div>`;
}
function rsiCell(x) {
  if (x.rsi == null) return "—";
  const c = x.rsi >= 70 ? "var(--down)" : x.rsi >= 55 ? "var(--up)" : x.rsi <= 30 ? "var(--up)" : x.rsi <= 45 ? "var(--down)" : "var(--muted)";
  return `<span class="rsi"><span class="rsi-bar"><i style="width:${x.rsi}%;background:${c}"></i></span>${x.rsi.toFixed(1)}</span>`;
}
const planCell = (x) => (x.sl == null ? `<span class="muted">—</span>`
  : `<span class="down">${fmt(x.sl)}</span> <span class="muted">→</span> <span class="up">${fmt(x.target)}</span>`);

const COLS = {
  intraday: [
    { k: "symbol", t: "Stock", r: symCell },
    { k: "ltp", t: "LTP", n: 1, r: (x) => fmt(x.ltp) },
    { k: "chg", t: "Change", n: 1, r: (x) => chgPill(x.chg) },
    { k: "score", t: "Signal", r: signalCell },
    { k: "since", t: "Since", v: (x) => x.since || null, r: sinceCell },
    { k: "tags", t: "Setups", r: tagsCell, cls: "tagcell", nosort: 1 },
    { k: "vwapd", t: "vs VWAP", n: 1, v: (x) => (x.vwap ? (x.ltp / x.vwap - 1) * 100 : null), r: (x) => { const d = x.vwap ? (x.ltp / x.vwap - 1) * 100 : null; return `<span class="${cls(d)}">${pct(d)}</span>`; } },
    { k: "rsi", t: "RSI", n: 1, r: rsiCell },
    { k: "rvol", t: "Rel Vol", n: 1, r: (x) => (x.rvol == null ? "—" : `<span class="${x.rvol >= 1.5 ? "up" : ""}">${x.rvol.toFixed(2)}×</span>`) },
    { k: "sl", t: "Stop → Target", n: 1, r: planCell, cls: "plancell" },
  ],
  swing: [
    { k: "symbol", t: "Stock", r: symCell },
    { k: "ltp", t: "Close", n: 1, r: (x) => fmt(x.ltp) },
    { k: "chg", t: "1D", n: 1, r: (x) => chgPill(x.chg) },
    { k: "chg_1w", t: "1W", n: 1, r: (x) => `<span class="${cls(x.chg_1w)}">${pct(x.chg_1w)}</span>` },
    { k: "chg_1m", t: "1M", n: 1, r: (x) => `<span class="${cls(x.chg_1m)}">${pct(x.chg_1m)}</span>` },
    { k: "score", t: "Signal", r: signalCell },
    { k: "tags", t: "Setups", r: tagsCell, cls: "tagcell", nosort: 1 },
    { k: "rsi", t: "RSI", n: 1, r: rsiCell },
    { k: "adx", t: "ADX", n: 1, r: (x) => `<span class="${x.adx > 25 ? "" : "muted"}">${fmt(x.adx, 1)}</span>` },
    { k: "from_hi52", t: "From 52WH", n: 1, r: (x) => pct(x.from_hi52) },
    { k: "sl", t: "Stop → Target", n: 1, r: planCell, cls: "plancell" },
  ],
};

// Swing → Reversal setups: stocks stretched too far that show signs of turning up
const STAGE_RANK = { Confirmed: 3, Turning: 2, "Setting up": 1 };
const stageCell = (x) => (x.stage ? `<span class="stage st-${x.stage.split(" ")[0].toLowerCase()}">${x.stage}</span>` : `<span class="muted">—</span>`);
// Fundamental score 0-100 (fundamentals.py): is the business behind the fall still healthy?
const FUND_CLS = { Strong: "f-strong", Good: "f-good", Weak: "f-weak", Poor: "f-poor" };
const fundCell = (x) => (x.fund
  ? `<span class="fund-pill ${FUND_CLS[x.fund.grade]}" title="${x.fund.items.map((i) => `${i.label}: ${i.pts}/${i.max} (${i.detail})`).join("\n")}"><b>${x.fund.score}</b> ${x.fund.grade}</span>`
  : `<span class="muted" title="No fundamentals data for this stock">—</span>`);
COLS.reversal = [
  { k: "symbol", t: "Stock", r: symCell },
  { k: "ltp", t: "Close", n: 1, r: (x) => fmt(x.ltp) },
  { k: "chg", t: "1D", n: 1, r: (x) => chgPill(x.chg) },
  { k: "chg_1m", t: "1M", n: 1, r: (x) => `<span class="${cls(x.chg_1m)}">${pct(x.chg_1m)}</span>` },
  { k: "score", t: "Signal", r: signalCell },
  { k: "stage", t: "Stage", v: (x) => STAGE_RANK[x.stage] || 0, r: stageCell },
  { k: "fund", t: "Fundamentals", n: 1, v: (x) => (x.fund ? x.fund.score : null), r: fundCell },
  { k: "tags", t: "Setups", r: tagsCell, cls: "tagcell", nosort: 1 },
  { k: "rsi", t: "RSI", n: 1, r: rsiCell },
  { k: "stretch", t: "Stretch", n: 1, r: (x) => (x.stretch == null ? "—" : `<span title="How far it moved from its 20-day high/low, in ATRs">${fmt(x.stretch, 1)} ATR</span>`) },
  { k: "entry", t: "Buy above", n: 1, r: (x) => (x.entry == null ? `<span class="muted">—</span>` : `<b>${fmt(x.entry)}</b>`) },
  { k: "sl", t: "Stop → Target", n: 1, r: planCell, cls: "plancell" },
];

// Swing → About to explode: leaders pressing a 20-day high (Ready), and the day they break it on volume
const EX_RANK = { "Breaking out": 2, Ready: 1 };
const exStage = (x) => (x.stage ? `<span class="stage st-${x.stage === "Ready" ? "ready" : "breaking"}">${x.stage === "Ready" ? "⏳ Ready" : "💥 Breaking out"}</span>` : `<span class="muted">—</span>`);
COLS.explode = [
  { k: "symbol", t: "Stock", r: symCell },
  { k: "ltp", t: "Close", n: 1, r: (x) => fmt(x.ltp) },
  { k: "chg", t: "1D", n: 1, r: (x) => chgPill(x.chg) },
  { k: "stage", t: "Stage", v: (x) => (EX_RANK[x.stage] || 0) * 10 + x.score, r: exStage },
  { k: "score", t: "Signal", v: (x) => (EX_RANK[x.stage] || 0) * 10 + x.score + (x.signal === "Strong Buy" ? 5 : x.signal === "Buy" ? 3 : 0), r: signalCell },  // mostly Neutral here: sort by stage
  { k: "tags", t: "Setups", r: tagsCell, cls: "tagcell", nosort: 1 },
  { k: "rs", t: "vs Nifty 3M", n: 1, r: (x) => (x.rs == null ? "—" : `<span class="${x.rs > 10 ? "up" : x.rs < 0 ? "down" : "muted"}" title="3-month return minus Nifty's">${x.rs > 0 ? "+" : ""}${fmt(x.rs, 1)}%</span>`) },
  { k: "to_level", t: "To 20D high", n: 1, v: (x) => -x.to_level, r: (x) => (x.to_level <= 0 ? `<span class="up" title="Above the 20-day high ${fmt(x.level)}">broken</span>` : `<span class="${x.to_level <= 3 ? "" : "muted"}" title="20-day high ${fmt(x.level)}">${fmt(x.to_level, 1)}%</span>`) },
  { k: "rvol", t: "Volume", n: 1, r: (x) => (x.rvol == null ? "—" : `<span class="${x.rvol >= 2.5 ? "up strong" : x.rvol >= 1.5 ? "up" : "muted"}" title="Today's volume vs the 50-day average">${x.rvol.toFixed(2)}×</span>`) },
  { k: "entry", t: "Buy", n: 1, r: (x) => (x.entry == null ? `<span class="muted">—</span>` : x.stage === "Ready" ? `<span title="Buy only if it closes above this on 1.5× volume">above <b>${fmt(x.entry)}</b></span>` : `<b>${fmt(x.entry)}</b>`) },
  { k: "sl", t: "Stop → Target", n: 1, r: planCell, cls: "plancell" },
];

const biasCls = (b) => (b === "Bullish" ? "up" : b === "Bearish" ? "down" : "muted");
COLS.smc = [
  { k: "symbol", t: "Stock", r: symCell },
  { k: "ltp", t: "LTP", n: 1, r: (x) => fmt(x.ltp) },
  { k: "chg", t: "Change", n: 1, r: (x) => chgPill(x.chg) },
  { k: "score", t: "Signal", r: signalCell },
  { k: "tags", t: "Setups", r: tagsCell, cls: "tagcell", nosort: 1 },
  { k: "bias", t: "15m / Daily", r: (x) => `<span class="${biasCls(x.bias)}">${x.bias}</span> <span class="muted">/</span> <span class="${biasCls(x.htf)}">${x.htf}</span>` },
  { k: "event_ago", t: "Last break", n: 1, r: (x) => (x.last_event ? `<span class="${x.last_event.includes("↑") ? "up" : "down"}">${x.last_event}</span> <small class="muted">${x.event_ago} bars</small>` : "—") },
  { k: "pd", t: "Range %", n: 1, r: (x) => (x.pd == null ? "—" : `<span class="${x.pd < 40 ? "up" : x.pd > 60 ? "down" : "muted"}" title="0% = bottom of the range (discount), 100% = top (premium)">${x.pd}%</span>`) },
  { k: "sl", t: "Stop → Target", n: 1, r: planCell, cls: "plancell" },
];

function signalCell(x) {
  const bars = x.checks.map((c) => `<i class="${c.v > 0 ? "u" : c.v < 0 ? "d" : ""}"></i>`).join("");
  return `<span class="sig"><span class="pill ${sigCls[x.signal]}">${x.signal}</span><span class="meter" title="Score ${x.score}/${x.max_score}">${bars}</span></span>`;
}
// Intraday: since when the current signal has held today (e.g. Strong Buy since 09:45)
function sinceCell(x) {
  if (!x.since) return `<span class="muted">—</span>`;
  const mins = x.since_bars * 5;
  const dur = mins >= 60 ? `${Math.floor(mins / 60)}h ${String(mins % 60).padStart(2, "0")}m` : `${mins}m`;
  const fresh = x.since_bars <= 3 && x.signal !== "Neutral";
  return `<span class="since ${fresh ? "fresh" : ""}" title="${x.signal} since the ${x.since} candle (${dur})${x.since_from ? `; before that: ${x.since_from}` : "; held since the open"}">
    <b>${x.since}</b><small>${fresh ? "new · " : ""}${dur}${x.since_from ? ` · was ${x.since_from}` : " · since open"}</small></span>`;
}
function tagsCell(x) {
  return `<div class="tags">${x.tags.map((t) => `<span class="tag ${tagCls(t)}">${t}</span>`).join("")}</div>`;
}

// ---------- "scanning…" pop-up ----------
// Shown when a scan makes you wait more than a second: what's scanning, progress, time left, next auto-refresh.
const sm = { timer: null, poll: null, hidden: false, t0: 0, key: null };
// SMC tab engine: "sowmax" (smc.py) or "lib" (github.com/joshyattridge/smart-money-concepts via smc_lib.py)
let smcEngine = (() => { try { return localStorage.getItem("smcEngine") === "lib" ? "lib" : "sowmax"; } catch { return "sowmax"; } })();
const smcLib = () => state.mode === "smc" && smcEngine === "lib";
const scanMode = () => (smcLib() ? "smclib" : state.mode);
const SMC_NOTE = {
  sowmax: "Our own rules: 3-candle swings, BOS / CHoCH on a close beyond the last swing, order block = last opposite candle before the break.",
  lib: `Open-source <a href="https://github.com/joshyattridge/smart-money-concepts" target="_blank" rel="noopener">smart-money-concepts</a> library (MIT): 5-candle swings, BOS / CHoCH from the last four swings, order block = lowest / highest candle before the break, liquidity = equal highs / lows. Same checks and plan on top.`,
};
function renderSmcSub() {
  $$("#smcSub [data-e]").forEach((x) => x.classList.toggle("on", x.dataset.e === smcEngine));
  $("#smcSubNote").innerHTML = SMC_NOTE[smcEngine];
}
const MODE_TXT = { intraday: "Intraday", swing: "Swing", smc: "SMC", reversal: "Swing reversal", explode: "About to explode", backtest: "Backtest" };
const dur = (s) => (s >= 60 ? `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, "0")}s` : `${Math.round(s)}s`);

function nextRefreshText() {
  if (!$("#auto").checked || !state.autoSec) return "Auto-refresh is off. Turn on <b>Auto</b> to keep the results fresh by themselves.";
  const period = state.autoSec * 1000, n = Math.ceil((Date.now() - state.autoStart) / period) || 1;
  const at = new Date(state.autoStart + n * period);
  return `Next auto-refresh at <b>${at.toLocaleTimeString("en-IN", { hour12: false })}</b> (every ${dur(state.autoSec)})`;
}

function scanModalStart(mode, label) {
  scanModalStop();
  sm.hidden = false; sm.t0 = Date.now(); sm.key = { mode, universe: state.universe };
  $("#smTitle").textContent = "Scanning is in progress";
  $("#smSub").textContent = `${label} · ${$("#universe").selectedOptions[0] ? $("#universe").selectedOptions[0].textContent : state.universe}. Please wait…`;
  $("#smFill").style.width = "3%";
  $("#smLeft").textContent = "estimating…"; $("#smEl").textContent = "0s"; $("#smCount").textContent = "—";
  $("#smNext").innerHTML = nextRefreshText();
  sm.timer = setTimeout(() => {          // only if it takes longer than a second
    if (sm.hidden) return;
    $("#scanModal").hidden = false;
    scanModalPoll();
    sm.poll = setInterval(scanModalPoll, 1000);
  }, 1000);
}

async function scanModalPoll() {
  if (!sm.key) return;
  $("#smEl").textContent = dur((Date.now() - sm.t0) / 1000);
  $("#smNext").innerHTML = nextRefreshText();
  let p;
  try { p = await (await fetch(`/api/progress?mode=${sm.key.mode}&universe=${sm.key.universe}`)).json(); } catch { return; }
  if (!sm.key || $("#scanModal").hidden) return;
  if (p.state === "waiting") {
    $("#smTitle").textContent = "Waiting for another scan to finish";
    $("#smSub").textContent = p.busy_with && p.busy_with.length ? `The server is busy with: ${p.busy_with.join(", ")}. Yours starts right after.` : "Your scan starts in a moment…";
    $("#smLeft").textContent = "queued"; $("#smCount").textContent = `0 / ${p.total}`;
    return;
  }
  if (p.state !== "running") return;
  $("#smTitle").textContent = "Scanning is in progress";
  const frac = p.phase === "analyse" ? 0.96 : p.done ? p.done / p.total * 0.9 : Math.min(0.9, (p.elapsed / Math.max(p.expected, 1)) * 0.9);
  $("#smFill").style.width = `${Math.max(3, frac * 100)}%`;
  $("#smLeft").textContent = p.phase === "analyse" ? "finishing…" : p.remaining > 0 ? `about ${dur(p.remaining)}` : "almost done…";
  $("#smCount").textContent = p.done ? `${p.done} / ${p.total}` : `${p.total} stocks`;
  $("#smSub").textContent = p.phase === "backtest" ? "Replaying every day, every half hour…"
    : p.phase === "analyse" ? "Data downloaded. Working out signals…" : `Downloading candles${p.done ? "" : " (estimated from the last scan's time)"}…`;
}

function scanModalStop() {
  clearTimeout(sm.timer); clearInterval(sm.poll);
  sm.timer = sm.poll = null; sm.key = null;
  $("#scanModal").hidden = true;
}

// ---------- data ----------
let staleTimer = null, stalePolls = 0;
const FEED_TXT = { groww: "Groww" };

let loadSeq = 0, loadBusy = false;

async function load(force = false, quiet = false, retry = 0) {
  if (state.mode === "magic") return loadMagic();
  if (state.mode === "options") return loadStrategy(force);
  if (state.mode === "chart") return loadChartTab(force);
  if (state.mode === "idxopt") return loadIdxOpt(force);
  clearTimeout(staleTimer);
  if (!quiet) stalePolls = 0;
  const btn = $("#refresh");
  const my = quiet ? loadSeq : ++loadSeq;  // only the newest visible load controls the pop-up and the button
  if (!quiet) {
    loadBusy = true;
    btn.disabled = true;
    btn.querySelector("span").textContent = "Scanning…";
    $("#loading").hidden = false;
    const rpl = state.mode === "intraday" && state.replay;
    scanModalStart(scanMode(), rpl ? `Time machine ${rpl.time}` : `${MODE_TXT[state.mode]} scan`);
  }
  const want = { mode: state.mode, universe: state.universe, replay: !!(state.mode === "intraday" && state.replay) };
  try {
    const rp = want.replay && state.replay;
    const r = await fetch(rp
      ? `/api/replay?universe=${state.universe}&time=${rp.time}${rp.date ? `&date=${rp.date}` : ""}`
      : `/api/scan/${scanMode()}?universe=${state.universe}${force ? "&force=1" : ""}`);
    if (r.status === 401) {  // signed out (e.g. the login expired): go and log in again
      location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
      return;
    }
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const d = await r.json();
    if (!d || !Array.isArray(d.results)) throw new Error(d && d.error ? d.error : "the server sent no results");
    if (d.mode !== scanMode() || d.universe !== state.universe || !!d.replay !== !!(state.mode === "intraday" && state.replay)) return; // changed mid-request
    if (d.replay) state.replay = { date: d.replay.date, time: d.replay.time };
    state.data = d;
    renderAll();
    // Server answered with the previous result and is refreshing in the background: fetch again shortly.
    if (d.stale && stalePolls++ < 12) staleTimer = setTimeout(() => load(false, true), 4000);
    const deep = new URLSearchParams(location.search).get("stock");
    if (deep && !state.deepDone) { state.deepDone = true; openDrawer(deep.toUpperCase()); }
  } catch (e) {
    console.error("scan failed", e);
    const same = want.mode === state.mode && want.universe === state.universe;
    // The server can drop a long request (restart, proxy timeout): try again once by itself.
    if (same && retry < 1 && my === loadSeq) {
      $("#foot").textContent = `Scan interrupted (${e.message}). Trying again…`;
      setTimeout(() => load(false, quiet, retry + 1), 3000);
      return;
    }
    if (!quiet && same) {
      $("#foot").textContent = `Scan failed: ${e.message}. Press Scan now to try again.`;
      const shown = state.data && state.data.mode === scanMode() && state.data.universe === state.universe;
      if (!shown) showEmpty(`The scan didn't finish (${e.message}). Press <b>Scan now</b> to try again.`);
    }
  } finally {
    if (!quiet && my === loadSeq) {
      loadBusy = false;
      btn.disabled = false;
      btn.querySelector("span").textContent = ["magic", "options"].includes(state.mode) ? "Refresh" : "Scan now";
      $("#loading").hidden = true;
      scanModalStop();
    }
  }
}

function showEmpty(html) {
  $("#tbody").innerHTML = "";
  $("#emptyMsg").innerHTML = html;
  $("#empty").hidden = false;
}

// Each part is drawn on its own, so a problem in one card can never leave the stock table empty.
function safe(name, fn) {
  try { fn(); } catch (e) { console.error(`render ${name} failed`, e); state.renderErr = name; }
}

// "Market closed" note for the live tabs: what the page is showing when nothing is trading.
function renderClosedNote() {
  const m = state.market, box = $("#closedNote");
  const d = state.mode === "idxopt" ? io.data : state.data;
  const live = ["intraday", "smc", "magic", "options", "idxopt"].includes(state.mode) && !(state.mode === "intraday" && state.replay)
    && !(state.mode === "options" && os_.tm) && !(state.mode === "idxopt" && io.tm);
  if (!m || m.status === "open" || !live) { box.hidden = true; return; }
  const day = d && d.as_of_day ? DAY_FMT(d.as_of_day) : "the last trading day";
  const what = m.status === "pre" ? "Pre-open (9:00–9:15)" : m.label;
  box.innerHTML = `<b>${what}.</b> Showing the last session (${day}${d && d.as_of && state.mode === "intraday" ? `, as at ${d.as_of}` : ""}). Signals show how that session ended. They're not live trades until the market opens at 9:15.`;
  box.hidden = false;
}

function renderSwingNote() {
  const el = $("#swingNote");
  if (!el) return;
  if (state.mode !== "explode") {
    el.textContent = "Trend setups follow the trend. Reversal setups find stocks that fell too far, too fast and are starting to turn up. About to explode finds leaders pressing against a breakout.";
    return;
  }
  const mf = state.data && state.data.mode === "explode" ? state.data.market_filter : null;
  el.innerHTML = `<b>Ready</b> = an uptrending stock, 10%+ stronger than Nifty over 3 months, within 3% of its 20-day high: watch it. <b>Breaking out</b> = it closed above that high on 1.5× volume: the signal (Strong Buy on 2.5×).`
    + (mf && mf.ok != null ? ` <span class="${mf.ok ? "up" : "down"}">Market: Nifty ${fmt(mf.nifty)} is ${mf.ok ? "above" : "below"} its 50-day average (${mf.gap > 0 ? "+" : ""}${fmt(mf.gap, 1)}%)${mf.ok ? "" : ": breakouts are weak now, so no Buy signals"}.</span>` : "");
}

function renderAll() {
  const d = state.data;
  state.renderErr = null;
  safe("chips", () => renderChips(d.results));  // first: drops filters that no longer match anything
  safe("A+ note", () => renderApNote(d));
  safe("index chart", () => drawIx());
  safe("table", renderTable);
  safe("header", () => renderHeader(d));
  safe("stats", () => renderStats(d.results));
  safe("picks", () => renderPicks(d.results));
  safe("time machine", () => renderTm(d));
  safe("outlook", () => renderOutlook(d));
  safe("closed note", renderClosedNote);
  safe("swing note", renderSwingNote);
  const t = new Date(d.updated);
  $("#foot").textContent = (d.replay ? `Time machine: ${DAY_FMT(d.replay.date)} at ${d.replay.time} · ` : "") +
    `${d.universe_name} · ${d.results.length} stocks scanned in ${d.elapsed}s · updated ${t.toLocaleTimeString("en-IN")}` +
    (d.failed && d.failed.length ? ` · no data: ${d.failed.join(", ")}` : "") +
    (d.outdated && d.outdated.length ? ` · left out, data not updating: ${d.outdated.join(", ")}` : "") +
    (d.provisional ? " · market open: swing signals use today's unfinished candle and can change by the close" : "") +
    (d.stale ? " · refreshing…" : "") +
    (state.renderErr ? ` · the ${state.renderErr} card couldn't be drawn` : "");
  setDataNote(d.source);
}

function setDataNote(source) {
  $("#dataNote").textContent = source === "groww"
    ? "Live market data from Groww."
    : "Data from Yahoo Finance and may be delayed.";
}

function spark(pts, prev, up) {
  if (!pts || pts.length < 2) return "";
  const all = prev != null ? [...pts, prev] : pts;
  const lo = Math.min(...all), hi = Math.max(...all), W = 200, H = 44, pad = 4;
  const y = (v) => H - pad - ((v - lo) / (hi - lo || 1)) * (H - pad * 2);
  const line = pts.map((v, i) => `${((i / (pts.length - 1)) * W).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const col = up ? "var(--up)" : "var(--down)";
  const id = "sg" + Math.random().toString(36).slice(2, 7);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".28"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>
    ${prev != null ? `<line x1="0" x2="${W}" y1="${y(prev)}" y2="${y(prev)}" stroke="var(--muted)" stroke-dasharray="2 3" stroke-width="1" opacity=".5" vector-effect="non-scaling-stroke"/>` : ""}
    <polygon points="0,${H} ${line} ${W},${H}" fill="url(#${id})"/>
    <polyline points="${line}" fill="none" stroke="${col}" stroke-width="1.8" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
}

function renderHeader(d) {
  if (d.market) state.market = d.market;
  if (d.indices.length) {
    $("#indices").innerHTML = d.indices.map((i) =>
      `<div class="idx"><div class="nm">${i.name}</div><div class="v">${fmt(i.ltp)}</div>
       <div class="c ${cls(i.chg)}">${i.pts > 0 ? "+" : ""}${fmt(i.pts)} (${pct(i.chg)})</div>${spark(i.spark, i.prev, i.chg >= 0)}</div>`).join("");
  }
  const m = $("#mkt");
  m.className = `mkt ${d.market.status}`;
  m.querySelector("span").textContent = d.market.label;
}

function renderStats(rs) {
  const count = (f) => rs.filter(f).length;
  const bull = count((x) => x.signal.includes("Buy")), bear = count((x) => x.signal.includes("Sell"));
  const adv = count((x) => x.chg > 0), dec = count((x) => x.chg < 0);
  const mf = state.mode === "explode" && state.data ? state.data.market_filter : null;
  const items = state.mode === "explode" ? [
    ["Scanned", rs.length, "", ICONS.grid, ""],
    ["Breaking out", count((x) => x.stage === "Breaking out"), "up", ICONS.up, "u"],
    ["Ready", count((x) => x.stage === "Ready"), "", ICONS.star, "u"],
    ["Strong Buy", count((x) => x.signal === "Strong Buy"), "up", ICONS.star, "u"],
    ["Market", mf && mf.ok != null ? (mf.ok ? "OK" : "Weak") : "—", mf && mf.ok ? "up" : "down", mf && mf.ok ? ICONS.up : ICONS.down, mf && mf.ok ? "u" : "d"],
  ] : [
    ["Scanned", rs.length, "", ICONS.grid, ""],
    ["Bullish", bull, "up", ICONS.up, "u"],
    ["Bearish", bear, "down", ICONS.down, "d"],
    ["Strong Buy", count((x) => x.signal === "Strong Buy"), "up", ICONS.star, "u"],
    ["Strong Sell", count((x) => x.signal === "Strong Sell"), "down", ICONS.star, "d"],
  ];
  const ratio = adv + dec ? adv / (adv + dec) : 0.5;
  const mood = ratio >= 0.65 ? ["Bullish", "up"] : ratio >= 0.55 ? ["Mildly bullish", "up"] : ratio > 0.45 ? ["Mixed", "muted"] : ratio > 0.35 ? ["Mildly bearish", "down"] : ["Bearish", "down"];
  $("#stats").innerHTML = items.map(([k, v, c, ic, icc]) =>
    `<div class="stat"><div class="k"><span class="ic ${icc}">${ic}</span>${k}</div><div class="v ${c}">${v}</div></div>`).join("") +
    `<div class="stat sentiment"><div class="k">Market breadth</div>
      <div class="v"><span class="up">${adv}</span><span class="muted" style="font-size:16px">/</span><span class="down">${dec}</span><span class="lab ${mood[1]}">${mood[0]}</span></div>
      <div class="gauge"><div style="width:${ratio * 100}%"></div></div>
      <div class="gauge-l"><span class="up">${Math.round(ratio * 100)}% advancing</span><span class="down">${Math.round((1 - ratio) * 100)}% declining</span></div></div>`;
}

function rank(a, b) {
  const m = (x) => (state.mode === "intraday" ? Math.abs(x.chg) + (x.rvol || 0)
    : state.mode === "smc" ? -(x.event_ago == null ? 999 : x.event_ago)  // fresher structure break first
    : state.mode === "reversal" ? (x.fund ? x.fund.score / 25 : 0) + (STAGE_RANK[x.stage] || 0) + (x.stretch || 0) / 10
    : state.mode === "explode" ? (EX_RANK[x.stage] || 0) * 10 + x.score + (x.rvol || 0) + (x.rs || 0) / 20
    : Math.abs(x.chg_1w || 0) + (x.adx || 0) / 10);
  return Math.abs(b.score) - Math.abs(a.score) || b.tags.length - a.tags.length || m(b) - m(a);
}
function renderPicks(rs) {
  const bulls = (state.mode === "explode" ? rs.filter((x) => x.stage) : rs.filter((x) => x.signal.includes("Buy"))).sort(rank).slice(0, 4);
  const bears = rs.filter((x) => x.signal.includes("Sell")).sort(rank).slice(0, 4);
  $("#picksWrap").hidden = !bulls.length && !bears.length;
  const card = (x, side) => {
    const p = Math.round((Math.abs(x.score) / x.max_score) * 100);
    return `<button class="pick ${side}" data-s="${x.symbol}">
      <div class="pick-top">
        <div class="pick-id">${avatar(x.symbol)}<div><b>${x.symbol}</b><small class="${side === "bull" ? "up" : "down"}">${state.mode === "explode" && x.stage ? (x.stage === "Ready" ? `Ready · buy above ${fmt(x.entry)}` : `Breaking out · ${x.signal}`) : x.signal}${x.since ? ` · since ${x.since}` : ""}</small></div></div>
        <div class="ring" style="--p:${p};--col:var(--${side === "bull" ? "up" : "down"})"><span>${x.score > 0 ? "+" : ""}${x.score}</span></div>
      </div>
      <div class="pick-px"><span class="num">₹${fmt(x.ltp)}</span>${x.outcome ? `<small class="muted">at ${state.data.replay.time}</small>` : chgPill(x.chg)}</div>
      ${x.outcome && x.outcome.status ? pickOutcome(x) : `<div class="tags">${(state.mode === "reversal" && x.fund ? [`${x.fund.grade} fundamentals`, ...x.tags.filter((t) => !t.endsWith(" fundamentals"))] : x.tags).slice(0, 3).map((t) => `<span class="tag ${tagCls(t)}">${t}</span>`).join("") || `<span class="muted" style="font-size:12px">${state.mode === "reversal" ? "Reversal setup" : "Trend-following signal"}</span>`}</div>`}
    </button>`;
  };
  // Time machine: how each side's top picks did after the chosen time
  const tally = (xs) => {
    const done = xs.filter((x) => x.outcome && x.outcome.status);
    if (!done.length) return "";
    const win = done.filter((x) => x.outcome.status === "target").length, loss = done.filter((x) => x.outcome.status === "stop").length;
    const net = done.reduce((a, x) => a + (x.outcome.pts || 0), 0), netPct = done.reduce((a, x) => a + (x.outcome.pnl || 0), 0) / done.length;
    return `<span class="pk-tally"><b class="up">✓ ${win}</b> <b class="down">✕ ${loss}</b>${done.length - win - loss ? ` <b class="muted">• ${done.length - win - loss}</b>` : ""}
      · net <b class="${cls(net)}">${net > 0 ? "+" : ""}${fmt(net)} pts</b> <small class="${cls(netPct)}">(avg ${pct(netPct)})</small></span>`;
  };
  $("#picks").innerHTML =
    (bulls.length ? `<div class="picks-row-label up">▲ Long ideas ${tally(bulls)}</div><div class="picks-row">${bulls.map((x) => card(x, "bull")).join("")}</div>` : "") +
    (bears.length ? `<div class="picks-row-label down">▼ Short ideas ${tally(bears)}</div><div class="picks-row">${bears.map((x) => card(x, "bear")).join("")}</div>` : "");
  $("#picksWrap .sec-head .muted").textContent = state.data.replay
    ? `Top 4 buys and sells as the scanner ranked them at ${state.data.replay.time}, and how they did afterwards`
    : "Highest-scoring stocks, ranked by signal strength and momentum";
}

// A top pick's result in time-machine mode: success/failure, best move after the chosen time, final result
function pickOutcome(x) {
  const o = x.outcome, buy = x.score > 0;
  const verdict = o.status === "target" ? ["Success", "up", `Target hit ${o.at}`]
    : o.status === "stop" ? ["Failure", "down", `Stop hit ${o.at}`]
    : o.pts > 0 ? ["In profit", "up", o.status === "open" ? "Still open" : "No hit, closed"]
    : ["In loss", "down", o.status === "open" ? "Still open" : "No hit, closed"];
  const sign = (v) => (v > 0 ? "+" : "");
  return `<div class="pk-out">
    <div class="pk-verdict ${verdict[1]}"><b>${verdict[0]}</b><span>${verdict[2]}</span></div>
    <div class="pk-row"><span>Max ${buy ? "rally" : "fall"}</span><b class="up">${sign(o.best_pts)}${fmt(o.best_pts)} pts</b><small>${pct(o.best)} · ${o.best_at}</small></div>
    <div class="pk-row"><span>Result</span><b class="${cls(o.pts)}">${sign(o.pts)}${fmt(o.pts)} pts</b><small class="${cls(o.pnl)}">${pct(o.pnl)}</small></div>
  </div>`;
}

// Intraday: how many A+ setups there are now, or why there are none (so an empty list doesn't look broken)
function renderApNote(d) {
  const el = $("#apNote"), ru = d.aplus_rules;
  if (state.mode !== "intraday" || !ru) { el.hidden = true; return; }
  const at = d.replay ? d.replay.time : d.as_of, nf = d.nifty_score;
  const ap = d.results.filter((x) => x.aplus);
  let html;
  if (ap.length) {
    const on = state.tags.has("A+ Setup");
    html = `<span class="aplus">A+</span><span><b>${ap.length} A+ setup${ap.length > 1 ? "s" : ""}</b>${at ? ` at ${at}` : ""}: ${ap.slice(0, 5).map((x) => `<b>${x.symbol}</b> <span class="${x.score > 0 ? "up" : "down"}">${x.score > 0 ? "buy" : "sell"}</span>`).join(", ")}${ap.length > 5 ? " …" : ""}</span>
      <button class="chip ${on ? "on" : ""}" id="apOnly">${on ? "Show all" : "Show only A+"}</button>`;
  } else {
    const nifty = nf == null ? null : `Nifty scores ${nf > 0 ? "+" : ""}${nf}`;
    let why;
    if (at && at < ru.from) why = `A+ setups start at ${ru.from} (earlier signals lost the most money)`;
    else if (at && at > ru.to) why = `the A+ window closed at ${ru.to} (later signals have too little time to reach the target)`;
    else if (nf == null) why = "no Nifty data, so the market check can't pass";
    else if (Math.abs(nf) < ru.nifty) why = `${nifty}, and A+ needs ±${ru.nifty} or stronger (a mixed market lost money)`;
    else {
      const best = d.results.filter((x) => x.aplus_checks && x.aplus_checks.length)
        .map((x) => ({ x, miss: x.aplus_checks.filter((c) => !c.ok) })).sort((a, b) => a.miss.length - b.miss.length).slice(0, 3);
      why = `${nifty}, but no stock passes all 5 checks` + (best.length ? `. Closest: ${best.map((b) => `<b>${b.x.symbol}</b> (needs ${b.miss.map((c) => c.label.toLowerCase()).join(", ")})`).join(", ")}` : "");
    }
    html = `<span class="aplus off">A+</span><span><b>No A+ setups${at ? ` at ${at}` : ""}</b>: ${why}.</span>`;
  }
  el.innerHTML = html;
  el.hidden = false;
  const b = $("#apOnly");
  if (b) b.addEventListener("click", () => {
    state.tags.has("A+ Setup") ? state.tags.delete("A+ Setup") : state.tags.add("A+ Setup");
    renderAll();
  });
}

// ---------- Intraday: live 5-min index chart above the stock table ----------
// Same chart as the drawer (your indicator choices, without the lower RSI/MACD pane). It reloads with the scan's
// auto-refresh when the data is over a minute old. In the time machine it shows that day.
const IX = (() => {
  let sym = "NIFTY", open = true;
  try { sym = localStorage.getItem("ixSym") || sym; open = localStorage.getItem("ixOpen") !== "0"; } catch {}
  return { sym, open, chart: null, drawn: null, busy: false };
})();
const ixDayRange = (date) => {  // candle times are IST written as UTC seconds
  const [y, m, d] = date.split("-").map(Number);
  return [Date.UTC(y, m - 1, d, 9, 15) / 1000, Date.UTC(y, m - 1, d, 15, 30) / 1000];
};
async function drawIx(force = false) {
  const box = $("#ixChart");
  box.hidden = state.mode !== "intraday";
  if (box.hidden) return;
  $$("#ixPick button").forEach((b) => b.classList.toggle("on", b.dataset.s === IX.sym));
  $("#ixToggle").textContent = IX.open ? "−" : "+";
  $("#ixToggle").setAttribute("aria-label", IX.open ? "Hide the index chart" : "Show the index chart");
  $("#ixBody").hidden = !IX.open;
  if (!IX.open) { if (IX.chart) { IX.chart.remove(); IX.chart = null; IX.drawn = null; } return; }
  const rp = state.data && state.data.replay;
  $("#ixSub").textContent = rp ? `5-min · ${DAY_FMT(rp.date)} (time machine at ${rp.time})` : "5-min · live";
  const key = `${IX.sym}|5m`, el = $("#ixEl");
  let d = chartCache.get(key);
  const fresh = d && Date.now() - d._t < 60e3;
  const want = `${IX.sym}|${rp ? rp.date + " " + rp.time : "live"}|${document.documentElement.dataset.theme}`;
  if (!force && fresh && IX.chart && IX.drawn === want) return;
  if (!fresh) {
    if (IX.busy) return;
    IX.busy = true;
    if (!IX.chart) el.innerHTML = `<div class="loading"><div class="spinner"></div><span>Loading ${IX.sym} 5-min chart…</span></div>`;
    try {
      const r = await fetch(`/api/chart/${encodeURIComponent(IX.sym)}?tf=5m`);
      if (!r.ok) throw new Error();
      d = await r.json();
      d._t = Date.now();
      chartCache.set(key, d);
    } catch {
      if (!IX.chart) el.innerHTML = `<div class="empty">${IX.sym} chart unavailable right now</div>`;
      return;
    } finally { IX.busy = false; }
    if (state.mode !== "intraday" || !IX.open || key !== `${IX.sym}|5m`) return;  // moved on meanwhile
  }
  if (IX.chart) { IX.chart.remove(); IX.chart = null; }
  el.innerHTML = "";
  try {
    let at = null;
    if (rp) {  // the last candle finished by the chosen time (candle times are their start, IST as UTC)
      const [y, m, dd] = rp.date.split("-").map(Number), [hh, mm] = rp.time.split(":").map(Number);
      at = Date.UTC(y, m - 1, dd, hh, mm) / 1000 - 300;
    }
    IX.chart = buildChart(el, d, null, { ohlc: $("#ixOhlc"), osc: "off", levels: !rp, at });
    if (rp) {  // time machine: show that day
      const [a, b] = ixDayRange(rp.date);
      if (d.candles.some((c) => c.time >= a && c.time <= b)) IX.chart.timeScale().setVisibleRange({ from: a, to: b });
    }
    IX.drawn = want;
  } catch (e) {
    el.innerHTML = `<div class="empty">Chart error: ${(e && e.message) || e}</div>`;
  }
}

function renderChips(rs) {
  const counts = {};
  rs.forEach((x) => x.tags.forEach((t) => (counts[t] = (counts[t] || 0) + 1)));
  [...state.tags].forEach((t) => { if (!counts[t]) state.tags.delete(t); });
  const sorted = Object.entries(counts).sort((a, b) => (b[0] === "A+ Setup") - (a[0] === "A+ Setup") || b[1] - a[1]);
  $("#tagChips").innerHTML = sorted.map(([t, n]) =>
    `<button class="chip ${tagCls(t)} ${state.tags.has(t) ? "on" : ""}" data-t="${t}">${t}<b>${n}</b></button>`).join("");
}

// ---------- intraday time machine ----------
// state.replay = { date, time } shows the intraday scan as it was then (only candles finished by that time),
// plus what happened afterwards to each trade plan.
const OUT_TXT = { target: "Target hit", stop: "Stop hit", open: "Open", closed: "Closed" };
const outVal = (x) => (x.outcome ? (x.outcome.pnl ?? x.outcome.move) : null);
function outcomeCell(x) {
  const o = x.outcome;
  if (!o) return "—";
  if (!o.status) return o.move == null ? `<span class="muted">No candles after</span>` : `<span class="muted">No plan · moved</span> <span class="${cls(o.move)}">${pct(o.move)}</span>`;
  const icon = { target: "✓", stop: "✕", open: "•", closed: "■" }[o.status];
  return `<span class="oc ${o.status}" title="Best ${pct(o.best)} / worst ${pct(o.worst)} along the way">${icon} ${OUT_TXT[o.status]}${o.at ? ` <small>${o.at}</small>` : ""}</span>
    <span class="${cls(o.pnl)} oc-p">${pct(o.pnl)}</span>`;
}
const OUTCOME_COL = { k: "outcome", t: "Outcome", n: 1, v: outVal, r: outcomeCell, cls: "occell" };

// ---------- position size ----------
// Quantity so that hitting the stop loses only "risk %" of your capital, capped by what the capital
// (× leverage) can buy. Settings are kept in this browser.
const SIZE_DEF = { cap: 100000, risk: 1, lev: 1 };
const size = (() => { try { return { ...SIZE_DEF, ...JSON.parse(localStorage.getItem("posSize")) }; } catch { return { ...SIZE_DEF }; } })();
function sizeOf(x) {
  if (x.entry == null || x.sl == null || x.entry === x.sl) return null;
  const per = Math.abs(x.entry - x.sl);
  const byRisk = Math.floor((size.cap * size.risk) / 100 / per), byCash = Math.floor((size.cap * size.lev) / x.entry);
  const q = Math.max(0, Math.min(byRisk, byCash));
  return { q, capped: byCash < byRisk, risk: q * per, reward: q * Math.abs(x.target - x.entry), need: q * x.entry };
}
const rupees = (v) => "₹" + Math.round(v).toLocaleString("en-IN");
const QTY_COL = {
  k: "qty", t: "Qty", n: 1, v: (x) => (sizeOf(x) || {}).q,
  r: (x) => { const z = sizeOf(x); return z ? `<span title="Risk ${rupees(z.risk)} · needs ${rupees(z.need)}${z.capped ? " (limited by capital)" : ""}">${z.q.toLocaleString("en-IN")}${z.capped ? "*" : ""}</span>` : "—"; },
};
function sizeLabel() {
  $("#sizeBtn").innerHTML = `<b>${rupees(size.cap)}</b> · risk ${size.risk}%${size.lev > 1 ? ` · ${size.lev}×` : ""}`;
}
function bindSize() {
  const pop = $("#sizePop");
  sizeLabel();
  $("#sizeBtn").addEventListener("click", (e) => {
    e.stopPropagation();
    pop.hidden = !pop.hidden;
    if (!pop.hidden) { $("#szCap").value = size.cap; $("#szRisk").value = size.risk; $("#szLev").value = size.lev; $("#szCap").focus(); }
  });
  pop.addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", () => (pop.hidden = true));
  pop.addEventListener("input", () => {
    const n = (id, lo, hi, d) => { const v = parseFloat($(id).value); return isFinite(v) && v >= lo && v <= hi ? v : d; };
    size.cap = n("#szCap", 1000, 1e10, size.cap); size.risk = n("#szRisk", 0.05, 10, size.risk); size.lev = n("#szLev", 1, 10, size.lev);
    try { localStorage.setItem("posSize", JSON.stringify(size)); } catch {}
    sizeLabel(); renderTable();
  });
}

const colsFor = () => {
  const base = state.mode === "intraday" && state.data && state.data.replay ? [...COLS.intraday, QTY_COL, OUTCOME_COL] : [...COLS[state.mode], QTY_COL];
  return base;
};
const DAY_FMT = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

// Every selectable scan time: 09:20 (the 09:15 candle has finished) … 15:30, every 5 minutes.
const TM_TIMES = (() => { const o = []; for (let m = 9 * 60 + 20; m <= 15 * 60 + 30; m += 5) o.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`); return o; })();
const istToday = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
// last finished 5-min candle right now (e.g. 10:52 → "10:50")
const istSlot = () => { const [h, m] = new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour12: false }).split(":").map(Number); const t = h * 60 + m - (m % 5); return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };

function renderTm(d) {
  const r = d && d.replay;
  const open = d && d.market && d.market.status === "open";
  const day = r ? r.date : (d && d.as_of_day) || istToday();
  // During the live market, today only offers the times that have already happened.
  const live = open && day === istToday();
  const upto = live ? istSlot() : "99:99";
  const times = (r ? r.times : TM_TIMES).filter((t) => t <= upto);
  const quick = ["09:20", "09:30", "10:00", "10:30", "11:00", "12:00", "13:00", "14:00", "15:00"].filter((t) => t <= upto);
  if (live && times.length && !quick.includes(times[times.length - 1])) quick.push(times[times.length - 1]);  // the latest finished candle
  $("#tmQuick").innerHTML = quick.map((t) => `<button class="chip ${r && r.time === t ? "on" : ""}" data-t="${t}">${t}${live && t === times[times.length - 1] ? " · latest" : ""}</button>`).join("")
    + (live ? `<span class="tm-hint">Live market: today's scan at any time so far, with what happened since</span>` : "");
  $("#tmLive").classList.toggle("on", !r);
  const shut = d && d.market && d.market.status !== "open";
  $("#tmLive").innerHTML = !r && d && d.as_of
    ? (shut ? `● Last session · ${d.as_of_day ? DAY_FMT(d.as_of_day) + " " : ""}${d.as_of}` : `● Live · as at ${d.as_of}`)
    : shut ? "● Last session" : "● Live";
  const days = r ? r.days : (d && d.tm_days) || [];
  $("#tmDate").innerHTML = days.length ? days.map((x) => `<option value="${x}">${x === istToday() ? "Today · " : ""}${DAY_FMT(x)}</option>`).join("") : `<option value="">Pick a day</option>`;
  $("#tmDate").value = days.includes(day) ? day : days[days.length - 1] || "";
  $("#tmTime").innerHTML = `<option value="">Pick a time</option>` + times.map((x) => `<option value="${x}">${x}</option>`).join("");
  $("#tmTime").value = r ? r.time : "";
  const s = r && r.summary;
  $("#tmSum").hidden = !r;
  if (!r) return;
  const oc = (k, n, c, label) => `<button class="tm-s ${state.oc === k ? "on" : ""} ${c}" data-oc="${k}"><b>${n}</b><span>${label}</span></button>`;
  $("#tmSum").innerHTML = r.future
    ? `<p class="muted">That time hasn't come yet today: showing the scan with the candles so far, and no outcomes.</p>`
    : `<div class="tm-head">Scan as at <b>${r.time}</b> on <b>${DAY_FMT(r.date)}</b> · outcome ${r.live_day ? "so far (market open)" : "by the close"}</div>
       <div class="tm-stats">
         ${oc("all", s.signals, "", "Trade plans")}
         ${oc("target", s.target, "up", "Target hit")}
         ${oc("stop", s.stop, "down", "Stop hit")}
         ${oc("open", s.open, "", r.live_day ? "Still open" : "Closed, no hit")}
         <div class="tm-s"><b class="${s.win_rate >= 50 ? "up" : s.win_rate != null ? "down" : ""}">${s.win_rate == null ? "—" : s.win_rate + "%"}</b><span>Win rate (target vs stop)</span></div>
         <div class="tm-s"><b class="${cls(s.avg_pnl)}">${pct(s.avg_pnl)}</b><span>Average result</span></div>
         <div class="tm-s"><b class="${cls(s.exp_r)}">${s.exp_r == null ? "—" : (s.exp_r > 0 ? "+" : "") + s.exp_r.toFixed(2) + "R"}</b><span>Average R after ${s.cost_pct}% costs</span></div>
         <div class="tm-s"><b class="${cls(s.strong_avg_pnl)}">${pct(s.strong_avg_pnl)}</b><span>Average, Strong signals (${s.strong})</span></div>
       </div>
       <p class="tm-note">Each stock is scanned with only the candles finished by ${r.time}; then the candles after that show whether its plan hit the target or the stop first (a candle touching both counts as a stop). With a 1:2 target you need to win more than 1 in 3 to make money, so judge by <b>Average R</b> (1R = the amount risked; above 0 = profitable) rather than win rate. Click a number to filter.</p>`;
}

// Market outlook card (Intraday tab): likely Up / Sideways / Down, with the reasons; in the time machine also
// whether NIFTY really went that way afterwards.
function renderOutlook(d) {
  const o = d && d.outlook, box = $("#outlook");
  box.hidden = state.mode !== "intraday" || !o;
  if (box.hidden) return;
  const V = { Up: ["up", "▲", "Likely to go UP"], Down: ["down", "▼", "Likely to go DOWN"], Sideways: ["side", "◆", "Likely SIDEWAYS"] }[o.view];
  const pos = (o.score + 100) / 2;
  const shut = !d.replay && d.market && d.market.status !== "open";
  const when = d.replay ? `as at ${d.replay.time} on ${DAY_FMT(d.replay.date)}`
    : shut ? `at the close${d.as_of_day ? ` on ${DAY_FMT(d.as_of_day)}` : ""} · market closed` : "now";
  const ck = o.check;
  box.innerHTML = `
    <div class="ol-main ${V[0]}">
      <div class="ol-k">Market outlook <span class="muted">· ${when}</span></div>
      <div class="ol-view"><span class="ol-ic">${V[1]}</span>${V[2]}</div>
      <div class="ol-sub">Score <b>${o.score > 0 ? "+" : ""}${o.score}</b> · strength ${o.strength}%${o.nifty ? ` · NIFTY ${fmt(o.nifty)} <span class="${cls(o.nifty_chg)}">${pct(o.nifty_chg)}</span>` : ""}${o.weak_trend ? ` · <span class="muted">weak trend (ADX &lt; 18)</span>` : ""}</div>
      <div class="ol-bar"><i style="left:${pos}%"></i></div>
      <div class="ol-scale"><span>Down</span><span>Sideways</span><span>Up</span></div>
    </div>
    <ul class="ol-why">${o.reasons.map((r) => `<li><span class="ol-dot ${r.lean}">${r.lean === "up" ? "▲" : r.lean === "down" ? "▼" : "–"}</span>
      <span class="l">${r.k}</span><span class="dt">${r.detail}</span></li>`).join("")}</ul>
    ${ck ? `<div class="ol-check ${ck.correct ? "ok" : "bad"}"><b>${ck.correct ? "✓ Outlook was right" : "✗ Outlook was wrong"}</b>
      <span>After ${d.replay.time}, NIFTY went <b>${ck.actual.toUpperCase()}</b>: <span class="${cls(ck.pts)}">${ck.pts > 0 ? "+" : ""}${fmt(ck.pts)} pts (${pct(ck.move)})</span> by ${ck.until}
      · high ${ck.high_pts > 0 ? "+" : ""}${fmt(ck.high_pts)} / low ${fmt(ck.low_pts)} pts</span></div>` : ""}
    <p class="ol-note">A reading of the current trend from fixed rules (NIFTY and BANK NIFTY 5-min trend, signal breadth, advance/decline, India VIX), not a forecast. Trends often continue but can reverse; use the time machine to see how it has done.</p>`;
}

// ---------- intraday backtest ----------
// The intraday scanner's trade plans replayed over about a month, scored in R after costs.
const R = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}R`);
function btTable(title, rows, note, first = "") {
  if (!rows || !rows.length) return "";
  return `<div class="bt-t"><h4>${title}</h4>${note ? `<p class="muted">${note}</p>` : ""}
    <table><thead><tr><th>${first}</th><th class="n">Trades</th><th class="n">Win %</th><th class="n">Target / Stop / 15:15</th><th class="n">Avg R</th><th class="n">Total R</th><th class="n">Profit factor</th></tr></thead>
    <tbody>${rows.map((x) => `<tr class="${x.current ? "cur" : ""}"><td>${x.name}</td><td class="n">${x.n}</td><td class="n">${x.win_rate}%</td>
      <td class="n"><span class="up">${x.target}</span> / <span class="down">${x.stop}</span> / ${x.closed}</td>
      <td class="n"><b class="${cls(x.exp)}">${R(x.exp)}</b></td><td class="n ${cls(x.total)}">${x.total > 0 ? "+" : ""}${x.total}R</td><td class="n">${x.pf ?? "—"}</td></tr>`).join("")}</tbody></table></div>`;
}

function renderBacktest(d) {
  const o = d.overall, perR = (size.cap * size.risk) / 100;
  const good = o.exp > 0;
  const days = d.daily.map((x) => x.total), mx = Math.max(1, ...days.map(Math.abs));
  $("#bt").innerHTML = `
    <div class="bt-head">
      <div><b>Backtest</b> <span class="muted">· ${d.universe_name}${d.capped ? ` (first ${d.stocks})` : ""} · ${DAY_FMT(d.from)} – ${DAY_FMT(d.to)} · ${d.days} trading days</span></div>
      <div class="bt-ctrl"><label>Costs <input id="btCost" type="number" step="0.01" min="0" max="1" value="${d.cost_pct}">%</label>
        <button class="btn" id="btRun">Run again</button><button class="icon-btn" id="btClose" aria-label="Close backtest">✕</button></div>
    </div>
    <div class="bt-verdict ${good ? "up" : "down"}">${good
      ? `These rules <b>made money</b>: ${R(o.exp)} per trade on average after costs.`
      : `These rules <b>lost money</b>: ${R(o.exp)} per trade on average after costs. Don't trade every signal; use the tables below to see what works.`}</div>
    ${(() => { const a = d.aplus, ru = d.aplus_rules; if (!ru) return ""; return `<div class="bt-aplus"><span class="aplus">A+</span> <b>A+ setups only</b>${a
      ? `: <b>${a.n}</b> trades, win rate <b>${a.win_rate}%</b>, <b class="${cls(a.exp)}">${R(a.exp)}</b> a trade, total <b class="${cls(a.total)}">${a.total > 0 ? "+" : ""}${a.total}R</b>, profit factor <b>${a.pf ?? "—"}</b>.`
      : ": no A+ trades in this period."}
      <span class="muted">A+ = ${ru.score}+ of 6 checks, Nifty scoring ${ru.nifty}+ the same way, volume ${ru.rvol}×+ usual, entry ${ru.from}–${ru.to}, within ${ru.vwap_atr} ATR of VWAP; target ${ru.rr}R.</span></div>`; })()}
    <div class="tm-stats bt-stats">
      <div class="tm-s"><b>${o.n}</b><span>Trades (first signal per stock per day)</span></div>
      <div class="tm-s"><b>${o.win_rate}%</b><span>Win rate (need &gt; 33% at 1:${d.reward_risk})</span></div>
      <div class="tm-s"><b class="${cls(o.exp)}">${R(o.exp)}</b><span>Average R per trade</span></div>
      <div class="tm-s"><b class="${cls(o.total)}">${o.total > 0 ? "+" : ""}${o.total}R</b><span>Total R</span></div>
      <div class="tm-s"><b>${o.pf ?? "—"}</b><span>Profit factor (&gt; 1 = profit)</span></div>
      <div class="tm-s"><b><span class="up">${R(o.avg_win)}</span> / <span class="down">${R(o.avg_loss)}</span></b><span>Average win / loss</span></div>
      <div class="tm-s"><b>${o.max_losing_streak}</b><span>Longest losing streak</span></div>
      <div class="tm-s"><b class="${cls(o.total)}">${o.total * perR >= 0 ? "+" : "−"}${rupees(Math.abs(o.total * perR))}</b><span>At your size (${rupees(perR)} risk a trade)</span></div>
    </div>
    <p class="tm-note">Every day the intraday scan is replayed at ${d.slots[0]}, ${d.slots[1]} … ${d.slots[d.slots.length - 1]} using only candles finished by then. Each stock's <b>first</b> signal of the day is traded at that price with the scanner's stop and a 1:${d.reward_risk} target; if neither is hit it's closed at ${d.square_off}. A candle touching both counts as a stop. <b>1R</b> = the amount risked. ${d.cost_pct}% is taken off each trade for brokerage, taxes and slippage. Minimum stop now: <b>${d.min_stop}%</b>.</p>
    <div class="bt-daily" title="Total R per day">${d.daily.map((x) => `<div class="bd"><i class="${x.total >= 0 ? "up" : "down"}" style="height:${Math.max(3, (Math.abs(x.total) / mx) * 100)}%"></i><span>${x.day.slice(8)}</span><em>${DAY_FMT(x.day)}: ${x.total > 0 ? "+" : ""}${x.total}R, ${x.n} trades</em></div>`).join("")}</div>
    <div class="bt-grid">
      ${btTable("Minimum stop width", d.stop_widths.map((x) => ({ ...x, name: x.min_stop ? `${x.min_stop}%${x.current ? " (now)" : ""}` : "None (old)" })), "The same trades with the stop pushed out to at least this % (target stays 2× the risk). Tight stops sit inside normal 5-min noise.", "Min stop")}
      ${btTable("By signal", d.by_signal, "First signal of that type per stock per day.", "Signal")}
      ${btTable("By time of entry", d.by_time, "If you only took signals in that window.", "Window")}
      ${btTable("By side", d.by_side, "", "Side")}
      ${btTable("By the scanner's own stop width", d.by_width, "How far the Supertrend/ATR stop was before the minimum was applied.", "Stop")}
      ${btTable("By setup tag", d.by_tag, "Best first. Only tags with 10+ trades.", "Setup")}
    </div>
    <details class="bt-recent"><summary>Latest ${d.recent.length} trades</summary>
      <table><thead><tr><th>Day</th><th>Time</th><th>Stock</th><th>Signal</th><th class="n">Entry</th><th class="n">Stop %</th><th>Result</th><th class="n">Exit</th><th class="n">R</th></tr></thead>
      <tbody>${d.recent.map((t) => `<tr><td>${DAY_FMT(t.day)}</td><td>${t.time}</td><td><b>${t.symbol}</b>${t.aplus ? ` <span class="aplus">A+</span>` : ""}</td><td>${t.signal}</td><td class="n">${fmt(t.entry)}</td><td class="n">${t.risk_pct}%</td>
        <td><span class="oc ${t.status}">${{ target: "✓ Target", stop: "✕ Stop", closed: "■ 15:15" }[t.status]}</span> <small class="muted">${t.at}</small></td><td class="n">${fmt(t.exit)}</td><td class="n"><b class="${cls(t.R)}">${R(t.R)}</b></td></tr>`).join("")}</tbody></table></details>
    <p class="tm-note">Past results on ${d.days} days don't guarantee future ones; a month is a small sample. Run in ${d.elapsed}s.</p>`;
  $("#bt").hidden = false;
  $("#btClose").addEventListener("click", () => { clearTimeout(btPoll); $("#bt").hidden = true; });
  $("#btRun").addEventListener("click", () => loadBacktest(true));
}

// Runs in the background on the server (scans keep working); this checks back every 2 s.
let btPoll = null;
async function loadBacktest(force = false) {
  clearTimeout(btPoll);
  const btn = $("#tmBt"), uni = state.universe, t0 = Date.now();
  const c = $("#btCost") ? $("#btCost").value : "";
  btn.disabled = true;
  const box = $("#bt");
  const showRunning = (p) => {
    const done = p && p.done, total = p && p.total;
    const frac = p && p.phase === "backtest" && total ? 0.15 + 0.85 * (done / total) : p && p.phase === "download" && total ? 0.15 * (done / total) : 0.03;
    box.innerHTML = `<div class="bt-head"><div><b>Backtest</b> <span class="muted">· running in the background</span></div>
      <div class="bt-ctrl"><button class="icon-btn" id="btClose" aria-label="Close backtest">✕</button></div></div>
      <div class="bt-run"><div class="spinner"></div><div>
        <b>${p && p.phase === "backtest" ? `Replaying the month: ${done || 0} / ${total} stocks` : "Downloading a month of 5-min candles…"}</b>
        <span>${p && p.remaining ? `About ${dur(p.remaining)} left · ` : ""}${dur((Date.now() - t0) / 1000)} so far. Scans keep working meanwhile (the backtest pauses for them), so carry on browsing.</span>
        <div class="sm-bar"><i style="width:${Math.max(3, frac * 100)}%"></i></div></div></div>`;
    box.hidden = false;
    $("#btClose").addEventListener("click", () => { clearTimeout(btPoll); box.hidden = true; btn.disabled = false; });
  };
  const step = async (first) => {
    if (state.universe !== uni || state.mode !== "intraday") { btn.disabled = false; return; }
    try {
      const r = await fetch(`/api/backtest?universe=${uni}${c ? `&cost=${c}` : ""}${force && first ? "&force=1" : ""}`);
      if (r.status === 401) { location.href = "/login"; return; }
      const d = await r.json().catch(() => ({}));
      if (r.status === 202) {
        showRunning(d.progress);
        if (first) box.scrollIntoView({ behavior: "smooth", block: "start" });
        btPoll = setTimeout(() => step(false), 2000);
        return;
      }
      if (!r.ok || d.error) throw new Error(d.error || `HTTP ${r.status}`);
      renderBacktest(d);
      if (first) box.scrollIntoView({ behavior: "smooth", block: "start" });
      btn.disabled = false;
    } catch (e) {
      box.innerHTML = `<div class="bt-verdict down">Backtest failed: ${e.message}</div>`;
      box.hidden = false;
      btn.disabled = false;
    }
  };
  step(true);
}

function setReplay(date, time) {
  state.replay = time ? { date: date || (state.replay && state.replay.date) || "", time } : null;
  state.oc = "all";
  const u = new URL(location.href);
  if (state.replay) { u.searchParams.set("at", state.replay.time); if (state.replay.date) u.searchParams.set("date", state.replay.date); }
  else { u.searchParams.delete("at"); u.searchParams.delete("date"); }
  history.replaceState(null, "", u);
  load();
}

function bindTm() {
  $("#tmLive").addEventListener("click", () => setReplay(null, null));
  $("#tmBt").addEventListener("click", () => loadBacktest());
  $("#tmQuick").addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (b) setReplay(null, b.dataset.t); });
  $("#tmTime").addEventListener("change", (e) => e.target.value && setReplay($("#tmDate").value, e.target.value));
  $("#tmDate").addEventListener("change", (e) => {
    if (!e.target.value) return;
    let t = $("#tmTime").value || "09:20";
    if (e.target.value === istToday() && t > istSlot()) t = istSlot() < "09:20" ? "09:20" : istSlot();  // not in the future
    setReplay(e.target.value, t);
  });
  $("#tmSum").addEventListener("click", (e) => {
    const b = e.target.closest("[data-oc]"); if (!b) return;
    state.oc = state.oc === b.dataset.oc ? "all" : b.dataset.oc;
    renderTm(state.data); renderTable();
  });
}

function filtered() {
  const q = state.q.trim().toUpperCase();
  const col = colsFor().find((c) => c.k === state.sort.key);
  const val = col && col.v ? col.v : (x) => x[state.sort.key];
  return state.data.results
    .filter((x) => !q || x.symbol.includes(q))
    .filter((x) => ({ all: true, bull: x.signal.includes("Buy"), bear: x.signal.includes("Sell"), strong: x.signal.startsWith("Strong") })[state.sig])
    .filter((x) => [...state.tags].every((t) => x.tags.includes(t)))
    .filter((x) => !state.data.replay || state.oc === "all" || (x.outcome && (state.oc === "open" ? ["open", "closed"].includes(x.outcome.status) : x.outcome.status === state.oc)))
    .sort((a, b) => {
      if (state.sort.key === "score" && !!a.aplus !== !!b.aplus) return a.aplus ? -1 : 1;  // A+ setups first
      const va = val(a), vb = val(b);
      if (va == null) return 1; if (vb == null) return -1;
      if (typeof va === "string") return state.sort.dir * va.localeCompare(vb);
      if (state.sort.key === "score" && va === vb) return state.sort.dir * (a.chg - b.chg) * Math.sign(va || 1);
      return state.sort.dir * (va - vb);
    });
}

function renderTable() {
  if (!state.data) return;
  const cols = colsFor();
  $("#thead").innerHTML = `<tr>${cols.map((c) =>
    `<th data-k="${c.k}" class="${c.n ? "n" : ""} ${state.sort.key === c.k ? "sorted" + (state.sort.dir > 0 ? " asc" : "") : ""}">${c.t}</th>`).join("")}</tr>`;
  const rows = filtered();
  $("#tbody").innerHTML = rows.map((x, i) =>
    `<tr data-s="${x.symbol}" class="${x.aplus ? "ap-row" : ""}" style="animation-delay:${Math.min(i, 20) * 12}ms">${cols.map((c) => `<td class="${c.n ? "n" : ""} ${c.cls || ""}">${c.r(x)}</td>`).join("")}</tr>`).join("");
  $("#emptyMsg").innerHTML = state.data.results.length
    ? "No stocks match these filters."
    : `The scan came back with no stocks${state.data.failed && state.data.failed.length ? ` (no data for ${state.data.failed.length})` : ""}. Press <b>Scan now</b> to try again.`;
  $("#empty").hidden = rows.length > 0;
  $("#count").textContent = `${rows.length} of ${state.data.results.length} stocks`;
}

// ---------- drawer ----------
function fundBlock(x) {
  const f = x.fund;
  if (!f) return `<div class="fund"><h4>Fundamentals</h4><p class="note">No fundamentals data for this stock.</p></div>`;
  const verdict = { Strong: "a healthy business: the fall looks more like a chance than a warning",
    Good: "a decent business with some weak spots", Weak: "several weak spots: the fall may have a reason",
    Poor: "a weak business: the fall may be justified, so be extra careful" }[f.grade];
  return `<div class="fund"><h4>Fundamentals <span class="fund-pill ${FUND_CLS[f.grade]}"><b>${f.score}</b>/100 ${f.grade}</span></h4>
    <p class="note">${f.sector ? `${f.sector}${f.industry ? " · " + f.industry : ""}. ` : ""}${f.grade}: ${verdict}.</p>
    <ul>${f.items.map((i) => `<li><span class="l">${i.label}</span><span class="fb"><i style="width:${(i.pts / i.max) * 100}%"></i></span><b>${i.pts}/${i.max}</b><span class="dt">${i.detail}</span></li>`).join("")}</ul>
    <p class="note">From Yahoo Finance (as of ${f.asof}); it can lag the latest quarterly results.</p></div>`;
}

function openDrawer(sym) {
  const x = state.data && state.data.results.find((r) => r.symbol === sym);
  if (!x) return;
  $("#dAv").outerHTML = `<span class="avatar lg" id="dAv" style="--h:${hue(sym)}">${initials(sym)}</span>`;
  $("#dSym").textContent = sym;
  $("#dSub").innerHTML = `<span class="pill ${sigCls[x.signal]}">${x.signal}</span><span class="muted">Score ${x.score > 0 ? "+" : ""}${x.score} / ${x.max_score} · ${{ intraday: `Intraday scan (5 min)${x.since ? ` · ${x.signal} since ${x.since}` : ""}`, swing: "Swing scan (daily)", smc: `SMC scan (15 min · ${smcLib() ? "smart-money-concepts library" : "Sowmax engine"})`, reversal: `Swing reversal (daily)${x.stage ? " · " + x.stage : ""}`, explode: `About to explode (daily)${x.stage ? " · " + x.stage : ""}` }[state.mode]}</span>`;
  $("#dPrice").innerHTML = `<span class="num">₹${fmt(x.ltp)}</span>${chgPill(x.chg)}`;
  $("#dChecks").innerHTML = x.checks.map((c) => {
    const k = c.v > 0 ? "u" : c.v < 0 ? "d" : "z";
    return `<li><span class="ic ${k}">${c.v > 0 ? "▲" : c.v < 0 ? "▼" : "–"}</span><span class="l">${c.label}</span>
      <span class="vv ${c.v > 0 ? "up" : c.v < 0 ? "down" : "muted"}">${c.v > 0 ? "Bullish" : c.v < 0 ? "Bearish" : "Neutral"}</span><span class="dt">${c.detail}</span></li>`;
  }).join("");
  const apc = x.aplus_checks || [];
  $("#dAplus").hidden = !apc.length;
  $("#dAplus").innerHTML = apc.length ? `<h4 class="ap-h">${x.aplus ? `<span class="aplus">A+</span> A+ setup` : `Not an A+ setup <span class="muted">· ${apc.filter((c) => c.ok).length} of ${apc.length}</span>`}</h4>
    <ul class="checks">${apc.map((c) => `<li><span class="ic ${c.ok ? "u" : "d"}">${c.ok ? "✓" : "✕"}</span><span class="l">${c.label}</span>
      <span class="vv ${c.ok ? "up" : "muted"}">${c.ok ? "Yes" : "No"}</span><span class="dt">${c.detail}</span></li>`).join("")}</ul>
    <p class="note">A+ signals made +0.12R a trade in a 60-day backtest, against −0.12R for every signal, with a closer 1.5R target that 1 in 3 trades reached. Check the Backtest for how they're doing lately.</p>` : "";
  $("#dRR").textContent = `· 1 : ${x.rr || 2} risk-reward${x.aplus ? " (A+: closer target)" : ""}`;
  const side = x.score > 0 ? "Long" : x.score < 0 ? "Short" : null;
  const risk = x.sl != null ? Math.abs(x.entry - x.sl) : 0;
  const canBuy = abReady() && state.mode === "intraday" && !state.replay && side === "Long" && x.sl != null && x.sl < x.entry;
  $("#dBuy").innerHTML = canBuy ? `<button class="btn primary ab-buy" id="dBuyBtn">Buy on Alice Blue</button>` : "";
  renderAiAsk(sym, x);
  if (canBuy) $("#dBuyBtn").onclick = () => openTicket({ kind: "stock", symbol: sym, entry: x.entry, stop: x.sl, target: x.target, qty: (sizeOf(x) || {}).q || 1, label: sym });
  $("#dPlan").innerHTML = side
    ? `<div class="box"><div class="k">${x.trigger ? "Buy above" : side + " entry"}</div><div class="v">${fmt(x.entry)}</div></div>
       <div class="box sl"><div class="k">Stop loss</div><div class="v down">${fmt(x.sl)}</div></div>
       <div class="box tg"><div class="k">Target</div><div class="v up">${fmt(x.target)}</div></div>
       <div class="rr"><div class="rr-bar" style="--rr:${x.rr || 2}"><i></i><i></i></div>
         <div class="rr-l"><span class="down">Risk ₹${fmt(risk)}/share (${(risk / x.entry * 100).toFixed(2)}%)</span><span class="up">Reward ₹${fmt(Math.abs(x.target - x.entry))}/share</span></div></div>
       ${(() => { const z = sizeOf(x); return z ? `<div class="pos">
         <div><small>Quantity</small><b>${z.q.toLocaleString("en-IN")}</b></div>
         <div><small>If stopped out</small><b class="down">−${rupees(z.risk)}</b></div>
         <div><small>If target hit</small><b class="up">+${rupees(z.reward)}</b></div>
         <div><small>Capital used</small><b>${rupees(z.need)}</b></div>
         <p>Sized to risk ${size.risk}% of ${rupees(size.cap)}${size.lev > 1 ? ` with ${size.lev}× leverage` : ""}${z.capped ? ": <b>limited by capital</b>, so you risk less than that" : ""}. Change it with the ₹ button above the table. Costs not included.</p></div>` : ""; })()}
       ${x.outcome && x.outcome.status ? `<p class="note oc-note">Time machine (${state.data.replay.time}): ${outcomeCell(x)} · best ${pct(x.outcome.best)}, worst ${pct(x.outcome.worst)} along the way</p>` : ""}
       <p class="note">${{ intraday: "Stop is set from the Supertrend line and ATR.", swing: "Stop is set from the 10-day swing low/high, kept within 1–3× ATR.", smc: "Stop is just beyond the nearest order block (or the last swing), kept within 0.5–3× ATR.", reversal: `Enter only if price trades <b>above ${fmt(x.entry)}</b> (today's high) in the next 3 sessions; otherwise skip it. Stop is below the lowest low of the last 5 days, kept within 1–3× ATR. A first target is the 20-day average (${fmt(x.mean)}).`, explode: x.stage === "Ready" ? `<b>Not yet.</b> Buy only if it <b>closes above ${fmt(x.level)}</b> (its 20-day high) on 1.5× its average volume, ideally 2.5×, with Nifty above its 50-day average. Stop below the 10-day low, kept within 0.8–2× ATR; target 2R; give it up to 20 sessions.` : `It closed above its 20-day high ${fmt(x.level)} on ${fmt(x.rvol, 1)}× volume. Stop below the 10-day low, kept within 0.8–2× ATR; target 2R; give it up to 20 sessions.${x.signal === "Neutral" ? " <b>Nifty is below its 50-day average:</b> these breakouts averaged only +0.06R in the backtest, so be choosy." : ""}` }[state.mode]}</p>`
    : `<p class="note">${state.mode === "reversal" ? "Not stretched enough, or no sign of a turn yet, so there is no reversal trade." : state.mode === "explode" ? "Not a leader near a breakout: it needs an uptrend, a 3-month return 10% better than Nifty's, and a close within 3% of its 20-day high." : "No clear direction, so there is no trade plan."}</p>`;
  if (state.mode === "reversal") $("#dPlan").insertAdjacentHTML("beforeend", fundBlock(x));
  $("#dTags").innerHTML = x.tags.length ? x.tags.map((t) => `<span class="tag ${tagCls(t)}">${t}</span>`).join("") : `<span class="muted">None</span>`;

  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#drawerBg").hidden = false;
  drawChart(sym, x);
}

function closeDrawer() {
  if ($("#chartCard").classList.contains("fs")) { toggleFullscreen(false); return; }
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#drawerBg").hidden = true;
}

// ---------- chart ----------
const IND = [
  { k: "ma", t: "EMA", c: "#f5a524" },
  { k: "vwap", t: "VWAP", c: "#22b8f0" },
  { k: "st", t: "Supertrend", c: "#2fd897" },
  { k: "bb", t: "Bollinger", c: "#a78bfa" },
  { k: "sig", t: "Signals", c: "#ff8a3d" },
  { k: "lvl", t: "Levels", c: "#94a3b8" },
  { k: "plan", t: "SL / Target", c: "#ff6b6f" },
  { k: "smc", t: "SMC", c: "#60a5fa" },
];
// SMC drawings are on by default in the SMC tab and off elsewhere; each has its own setting.
const smcKey = () => (state.mode === "smc" ? "smc" : "smcx");
const OVERLAY_STYLE = {
  "EMA 9": { ind: "ma", color: "#f5a524" }, "EMA 21": { ind: "ma", color: "#9b85ff" },
  "EMA 20": { ind: "ma", color: "#f5a524" }, "EMA 50": { ind: "ma", color: "#9b85ff" }, "EMA 200": { ind: "ma", color: "#22b8f0", width: 2.5 },
  VWAP: { ind: "vwap", color: "#22b8f0", width: 2, style: 0 },
  Supertrend: { ind: "st", color: "var(--up)", width: 1.5 },
  "BB upper": { ind: "bb", color: "#a78bfa", width: 1, style: 2 }, "BB mid": { ind: "bb", color: "#a78bfa", width: 1, style: 1 }, "BB lower": { ind: "bb", color: "#a78bfa", width: 1, style: 2 },
};
const TF_LABEL = { "1m": "1 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 hour", "1d": "Daily", "1wk": "Weekly" };
const TF_BARS = { "1m": 240, "5m": 150, "15m": 130, "30m": 120, "1h": 150, "1d": 130, "1wk": 120 };
const chartCache = new Map();
const prefs = (() => {
  const def = { tf: { intraday: "5m", swing: "1d", smc: "15m", reversal: "1d", explode: "1d" }, ind: { ma: true, vwap: true, st: true, bb: false, sig: true, lvl: true, plan: true, smc: true, smcx: false }, osc: "rsi" };
  try { const p = JSON.parse(localStorage.getItem("chartPrefs")); if (p) return { ...def, ...p, ind: { ...def.ind, ...p.ind }, tf: { ...def.tf, ...p.tf } }; } catch {}
  return def;
})();
const savePrefs = () => { try { localStorage.setItem("chartPrefs", JSON.stringify(prefs)); } catch {} };
let current = null; // { sym, x }

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtTime(t, intraday) {
  const d = new Date(t * 1000); // times are already shifted to IST, so read them as UTC
  const date = `${d.getUTCDate()} ${MON[d.getUTCMonth()]} '${String(d.getUTCFullYear()).slice(2)}`;
  return intraday ? `${date} · ${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}` : date;
}
const fmtVol = (v) => (v >= 1e7 ? (v / 1e7).toFixed(2) + " Cr" : v >= 1e5 ? (v / 1e5).toFixed(2) + " L" : v >= 1e3 ? (v / 1e3).toFixed(1) + " K" : String(Math.round(v)));

function renderChartControls() {
  const tf = prefs.tf[state.mode];
  $$("#tfGroup button").forEach((b) => b.classList.toggle("on", b.dataset.tf === tf));
  $$("#oscGroup button").forEach((b) => b.classList.toggle("on", b.dataset.osc === prefs.osc));
  const intraday = !["1d", "1wk"].includes(tf);
  $("#indGroup").innerHTML = IND.filter((i) => !(i.k === "vwap" && (!intraday || tf === "1h")))
    .map((i) => { const k = i.k === "smc" ? smcKey() : i.k; return `<button class="ind ${prefs.ind[k] ? "on" : ""}" data-ind="${k}" style="--c:${i.c}"><i></i>${i.t}</button>`; }).join("");
}

async function drawChart(sym, x) {
  current = { sym, x };
  renderChartControls();
  const tf = prefs.tf[state.mode];
  const eng = smcLib() ? "&engine=lib" : "";
  const key = `${sym}|${tf}${eng}`;
  const el = $("#chart");
  if (state.chart) { state.chart.remove(); state.chart = null; }
  $("#ohlc").innerHTML = "";
  let d = chartCache.get(key);
  if (!d || Date.now() - d._t > (tf === "1d" || tf === "1wk" ? 600e3 : 60e3)) {
    el.innerHTML = `<div class="loading"><div class="spinner"></div><span>Loading ${TF_LABEL[tf]} chart…</span></div>`;
    try {
      const r = await fetch(`/api/chart/${encodeURIComponent(sym)}?tf=${tf}${eng}`);
      if (!r.ok) throw new Error();
      d = await r.json();
      d._t = Date.now();
      chartCache.set(key, d);
    } catch { el.innerHTML = `<div class="empty">Chart unavailable for ${TF_LABEL[tf]}</div>`; return; }
    if (!current || current.sym !== sym || prefs.tf[state.mode] !== tf) return; // user moved on
  }
  el.innerHTML = "";
  try {
    buildChart(el, d, x);
  } catch (e) {
    showChartError(e);
  }
}

// Surface chart problems on screen (they'd otherwise leave an empty chart with no clue why)
function showChartError(e) {
  const el = $("#chart");
  if (!el || !el.isConnected) return;
  let box = el.querySelector(".chart-err");
  if (!box) { box = document.createElement("div"); box.className = "chart-err"; el.appendChild(box); }
  box.textContent = `Chart error: ${(e && (e.message || e.reason || e)) || "unknown"}`;
}
window.addEventListener("error", (ev) => { if ($("#chart") && $("#chart").children.length) showChartError(ev.error || ev.message); });
window.addEventListener("unhandledrejection", (ev) => { if ($("#chart") && $("#chart").children.length) showChartError(ev.reason); });

// opts (Chart tab): { ohlc: legend element, smc: true/false, clean: true } -- the drawer uses the defaults
function buildChart(el, d, x, opts = {}) {
  const ohlcEl = opts.ohlc || $("#ohlc");
  // opts.clean: no indicators at all (Chart tab); only the SMC layer and its SL/target when SMC is on
  const IN = opts.clean ? { plan: true } : prefs.ind, OSC = opts.clean ? "off" : (opts.osc || prefs.osc);
  const L = LightweightCharts;
  const css = getComputedStyle(document.documentElement);
  const v = (n) => css.getPropertyValue(n).trim();
  const col = (c) => (c.startsWith("var(") ? v(c.slice(4, -1)) : c);
  const UP = v("--up"), DN = v("--down");
  const intraday = d.intraday;

  const chart = L.createChart(el, {
    autoSize: true,
    layout: { attributionLogo: false, background: { color: "transparent" }, textColor: v("--muted"), fontFamily: "'Plus Jakarta Sans', -apple-system, system-ui, sans-serif", fontSize: 11, panes: { separatorColor: v("--line"), separatorHoverColor: v("--line") } },
    grid: { vertLines: { color: v("--line-2") }, horzLines: { color: v("--line-2") } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.14, bottom: 0.08 } },
    timeScale: { borderVisible: false, timeVisible: intraday, secondsVisible: false, rightOffset: 6 },
    crosshair: { mode: L.CrosshairMode.Normal },
    localization: { timeFormatter: (t) => fmtTime(t, intraday), priceFormatter: (p) => p.toFixed(2) },
  });
  if (!opts.ohlc) state.chart = chart;

  const plan = IN.plan && x && x.sl != null ? x : null;
  const cs = chart.addSeries(L.CandlestickSeries, {
    upColor: UP, downColor: DN, borderVisible: false, wickUpColor: UP, wickDownColor: DN,
    autoscaleInfoProvider: (orig) => {
      const r = orig();
      if (r && plan) {
        r.priceRange.minValue = Math.min(r.priceRange.minValue, plan.sl, plan.target);
        r.priceRange.maxValue = Math.max(r.priceRange.maxValue, plan.sl, plan.target);
      }
      return r;
    },
  });
  const ok = (v) => typeof v === "number" && isFinite(v);
  d.candles = d.candles.filter((c) => ok(c.time) && ok(c.open) && ok(c.high) && ok(c.low) && ok(c.close));
  cs.setData(d.candles);

  const hasVol = d.volume.some((b) => b.value > 0);  // indices have no volume: no empty volume strip or "Vol 0"
  if (hasVol) {
    const vs = chart.addSeries(L.HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    vs.setData(d.volume.map((b) => ({ time: b.time, value: b.value, color: b.up ? v("--up-line") : v("--down-line") })));
  }

  const legendSeries = [];
  Object.entries(d.overlays).forEach(([name, pts]) => {
    const st = OVERLAY_STYLE[name]; if (!st || !IN[st.ind] || !pts.length) return;
    const s = chart.addSeries(L.LineSeries, { color: col(st.color), lineWidth: st.width || 1.5, lineStyle: st.style || 0, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
    s.setData(name === "Supertrend" ? pts.map((p) => ({ time: p.time, value: p.value, color: p.up ? UP : DN })) : pts);
    if (name !== "Supertrend" && !name.startsWith("BB")) legendSeries.push([name, s, col(st.color)]);
  });

  const marks = [];
  if (IN.sig && d.markers.length) {
    marks.push(...d.markers.map((m) => m.side === "buy"
      ? { time: m.time, position: "belowBar", color: UP, shape: "arrowUp", text: "BUY" }
      : { time: m.time, position: "aboveBar", color: DN, shape: "arrowDown", text: "SELL" }));
  }
  if ((opts.smc ?? IN[smcKey()]) && d.smc) marks.push(...drawSmc(chart, cs, d, UP, DN));
  if (marks.length) L.createSeriesMarkers(cs, marks.sort((a, b) => a.time - b.time));
  if (IN.lvl && opts.levels !== false) {  // the latest day's PDH / PDL / PDC
    Object.entries(d.levels).forEach(([k, p]) => p != null && cs.createPriceLine({ price: p, color: "#94a3b8", lineWidth: 1, lineStyle: 1, axisLabelVisible: true, title: k }));
  }
  if (plan) {
    cs.createPriceLine({ price: plan.sl, color: DN, lineWidth: 1.5, lineStyle: 2, title: "SL" });
    cs.createPriceLine({ price: plan.target, color: UP, lineWidth: 1.5, lineStyle: 2, title: "Target" });
  }

  // lower pane
  let oscSeries = null;
  if (OSC === "rsi") {
    oscSeries = chart.addSeries(L.LineSeries, { color: "#a78bfa", lineWidth: 1.5, lastValueVisible: true, priceLineVisible: false, crosshairMarkerVisible: false }, 1);
    oscSeries.setData(d.osc.rsi);
    [[70, DN], [50, v("--muted")], [30, UP]].forEach(([p, c]) => oscSeries.createPriceLine({ price: p, color: c, lineWidth: 1, lineStyle: 2, axisLabelVisible: false }));
  } else if (OSC === "macd") {
    const h = chart.addSeries(L.HistogramSeries, { lastValueVisible: false, priceLineVisible: false }, 1);
    h.setData(d.osc.macd_hist.map((p) => ({ ...p, color: p.value >= 0 ? v("--up-line") : v("--down-line") })));
    oscSeries = chart.addSeries(L.LineSeries, { color: "#22b8f0", lineWidth: 1.5, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }, 1);
    oscSeries.setData(d.osc.macd);
    const sg = chart.addSeries(L.LineSeries, { color: "#f5a524", lineWidth: 1.5, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }, 1);
    sg.setData(d.osc.macd_signal);
  }
  if (oscSeries) { try { chart.panes()[1].setHeight(Math.round(el.clientHeight * 0.22)); } catch {} }

  const n = d.candles.length;
  chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - TF_BARS[d.tf]), to: n + 5 });

  // OHLC legend that follows the crosshair
  const idx = new Map(d.candles.map((c, i) => [c.time, i]));
  const volAt = new Map(d.volume.map((b) => [b.time, b.value]));
  const oscAt = new Map((OSC === "rsi" ? d.osc.rsi : OSC === "macd" ? d.osc.macd : []).map((p) => [p.time, p.value]));
  const overAt = legendSeries.map(([name, , c]) => [name, c, new Map(d.overlays[name].map((p) => [p.time, p.value]))]);
  const paint = (t) => {
    const i = idx.has(t) ? idx.get(t) : n - 1;
    const c = d.candles[i], prev = d.candles[i - 1];
    const ch = prev ? (c.close / prev.close - 1) * 100 : 0;
    const k = ch >= 0 ? "up" : "down";
    ohlcEl.innerHTML = `
      <div class="r1"><span>${d.symbol}</span><span class="tfb">${TF_LABEL[d.tf]}</span><span class="muted" style="font-size:11.5px">NSE · IST</span><span class="when">${fmtTime(c.time, intraday)}</span></div>
      <div class="r2"><span>O<b class="${k}">${fmt(c.open)}</b></span><span>H<b class="${k}">${fmt(c.high)}</b></span><span>L<b class="${k}">${fmt(c.low)}</b></span><span>C<b class="${k}">${fmt(c.close)}</b></span><span><b class="${k}">${ch >= 0 ? "+" : ""}${ch.toFixed(2)}%</b></span>${hasVol ? `<span>Vol<b>${fmtVol(volAt.get(c.time) || 0)}</b></span>` : ""}</div>
      <div class="r3">${overAt.map(([nm, cc, m]) => `<span style="--c:${cc}">${nm} ${m.has(c.time) ? fmt(m.get(c.time)) : "—"}</span>`).join("")}${oscAt.size ? `<span style="--c:#a78bfa">${OSC.toUpperCase()} ${oscAt.has(c.time) ? oscAt.get(c.time).toFixed(OSC === "rsi" ? 1 : 2) : "—"}</span>` : ""}</div>`;
  };
  // opts.at: the candle the legend shows when the mouse isn't on the chart (time machine: the chosen time)
  const rest = opts.at == null ? null : (d.candles.filter((c) => c.time <= opts.at).pop() || {}).time ?? null;
  paint(rest);
  chart.subscribeCrosshairMove((p) => paint(p && p.time != null ? p.time : rest));
  return chart;
}

// SMC layer: order blocks / FVGs as shaded boxes, BOS / CHoCH lines, liquidity and equilibrium levels.
// Returns the markers to add to the candles. None of it changes the price scale.
function drawSmc(chart, cs, d, UP, DN) {
  const L = LightweightCharts, s = d.smc, noScale = { autoscaleInfoProvider: () => null };
  const rgba = (hex, a) => { const n = parseInt(hex.replace("#", ""), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
  const hex = (c) => (c.startsWith("#") ? c : "#f5b942");
  const times = d.candles.map((c) => c.time);
  s.zones.forEach((z) => {
    const base = hex(z.dir > 0 ? UP : DN), a = z.kind === "OB" ? 0.2 : 0.1;
    const pts = times.filter((t) => t >= z.from && t <= z.to).map((t) => ({ time: t, value: z.top }));
    if (!pts.length) return;
    const b = chart.addSeries(L.BaselineSeries, {
      baseValue: { type: "price", price: z.bottom }, lineWidth: 1, lineStyle: z.kind === "OB" ? 0 : 2,
      topLineColor: rgba(base, 0.55), topFillColor1: rgba(base, a), topFillColor2: rgba(base, a),
      bottomLineColor: "rgba(0,0,0,0)", bottomFillColor1: "rgba(0,0,0,0)", bottomFillColor2: "rgba(0,0,0,0)",
      lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...noScale,
    });
    b.setData(pts);
    b.createPriceLine({ price: z.bottom, color: rgba(base, 0.55), lineWidth: 1, lineStyle: z.kind === "OB" ? 0 : 2, axisLabelVisible: false,
      title: `${z.dir > 0 ? "Bull" : "Bear"} ${z.kind}` });
  });
  const marks = [];
  s.breaks.forEach((e) => {
    const col = e.dir > 0 ? UP : DN;
    const ln = chart.addSeries(L.LineSeries, { color: col, lineWidth: 1, lineStyle: e.kind === "BOS" ? 0 : 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...noScale });
    ln.setData([{ time: e.from, value: e.level }, { time: e.to, value: e.level }].filter((p, i, arr) => i === 0 || p.time > arr[0].time));
    marks.push({ time: e.to, position: e.dir > 0 ? "aboveBar" : "belowBar", color: col, shape: "circle", size: 0.4, text: e.kind });
  });
  s.liquidity.forEach((q) => cs.createPriceLine({ price: q.price, color: "#f5a524", lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: q.label }));
  if (s.range && s.range.eq != null) cs.createPriceLine({ price: s.range.eq, color: "#60a5fa", lineWidth: 1, lineStyle: 1, axisLabelVisible: false, title: "EQ (50%)" });
  return marks;
}

function redrawFromCache() { if (current) drawChart(current.sym, current.x); }

function toggleFullscreen(force) {
  const c = $("#chartCard");
  const on = force != null ? force : !c.classList.contains("fs");
  c.classList.toggle("fs", on);
}

// ---------- magic indicator ----------
const mg = { sel: null, data: null, view: "option", chart: null, ltp: {} };
const SIG_TXT = { CALL: "▲ BUY CALL", PUT: "▼ BUY PUT", WAIT: "◷ WAIT" };

async function loadMagic() {
  const btn = $("#refresh");
  btn.disabled = true; btn.querySelector("span").textContent = "Scanning…";
  try {
    const r = await fetch("/api/magic");
    const d = await r.json();
    renderHeader({ indices: d.bar || [], market: d.market });
    renderMagicCards(d.indices);
    renderClosedNote();
    $("#foot").textContent = `Magic Indicator · updated ${new Date().toLocaleTimeString("en-IN")}`;
    if (mg.sel) await loadMagicDetail(mg.sel, true);
  } catch (e) {
    $("#foot").textContent = `Magic Indicator failed: ${e.message}`;
  } finally {
    btn.disabled = false; btn.querySelector("span").textContent = state.mode === "magic" ? "Refresh" : "Scan now";
  }
}

function renderMagicCards(list) {
  $("#mgCards").innerHTML = list.map((i) => {
    const pos = (i.score + 100) / 2;
    return `<button class="mg-card ${mg.sel === i.key ? "sel" : ""}" data-k="${i.key}">
      <div class="top"><div><div class="nm">${i.name}</div><div class="ex">${i.exchange} · Index options</div></div>
        <span class="sigbadge ${i.signal} ${state.market && state.market.status !== "open" ? "closed" : ""}" title="${state.market && state.market.status !== "open" ? "Market closed: this is how the last session ended, not a live trade" : ""}">${SIG_TXT[i.signal]}${state.market && state.market.status !== "open" ? " · at close" : ""}</span></div>
      <div class="px">${fmt(i.ltp)}</div>
      <div class="ch ${cls(i.chg)}">${i.pts > 0 ? "+" : ""}${fmt(i.pts)} (${pct(i.chg)})</div>
      ${spark(i.spark, i.prev, i.chg >= 0).replace("<svg", '<svg class="sp"')}
      <div class="meter-row"><span class="muted">MAGIC</span><span class="score-bar"><i style="left:${pos}%"></i></span><span class="${i.score >= 40 ? "up" : i.score <= -40 ? "down" : "muted"}">${i.score > 0 ? "+" : ""}${i.score}</span></div>
    </button>`;
  }).join("");
}

async function loadMagicDetail(key, quiet = false) {
  mg.sel = key;
  if (document.body.classList.contains("fullchart")) history.replaceState(null, "", `/?mode=magic&index=${key}&view=${mg.view}&full=1`);
  $$(".mg-card").forEach((c) => c.classList.toggle("sel", c.dataset.k === key));
  $("#mgEmpty").hidden = true;
  if (!quiet) $("#mgLoading").hidden = false;
  try {
    const r = await fetch(`/api/magic/${key}`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const d = await r.json();
    if (mg.sel !== key) return;
    mg.data = d;
    renderMagicDetail(d);
    if (!quiet && !document.body.classList.contains("fullchart")) $("#mgDetail").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    $("#foot").textContent = `Could not load ${key}: ${e.message}`;
  } finally {
    $("#mgLoading").hidden = true;
  }
}

function dial(score) {
  const a = Math.PI * (1 - (score + 100) / 200); // 180° (−100) … 0° (+100)
  const x = 60 + 46 * Math.cos(a), y = 60 - 46 * Math.sin(a);
  const c = score >= 40 ? "var(--up)" : score <= -40 ? "var(--down)" : "#e6a023";
  return `<div class="dial"><svg viewBox="0 0 120 68">
      <defs><linearGradient id="dg" x1="0" x2="1"><stop offset="0" stop-color="var(--down)"/><stop offset=".5" stop-color="#e6a023"/><stop offset="1" stop-color="var(--up)"/></linearGradient></defs>
      <path d="M14 60 A46 46 0 0 1 106 60" fill="none" stroke="var(--line)" stroke-width="10" stroke-linecap="round"/>
      <path d="M14 60 A46 46 0 0 1 106 60" fill="none" stroke="url(#dg)" stroke-width="10" stroke-linecap="round" opacity=".9"/>
      <line x1="60" y1="60" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--text)" stroke-width="3" stroke-linecap="round"/>
      <circle cx="60" cy="60" r="5" fill="var(--text)"/></svg>
    <div class="dv" style="color:${c}">${score > 0 ? "+" : ""}${score}</div><div class="dl">Magic score</div></div>`;
}

function renderMagicDetail(d) {
  $("#mgDetail").hidden = false;
  const p = d.plan;
  const ratio = mg.ltp[d.symbol] ? mg.ltp[d.symbol] / p.entry : 1;
  const sc = (v) => v * ratio;
  const pc = (v) => `${v >= p.entry ? "+" : ""}${((v / p.entry - 1) * 100).toFixed(0)}%`;
  const exp = new Date(d.expiry + "T00:00:00");
  const expTxt = exp.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

  const w = $("#mgWait");
  w.hidden = d.signal !== "WAIT";
  w.innerHTML = `<span>⚠️</span><div><b>No confirmed signal yet.</b> The Magic score is ${d.score > 0 ? "+" : ""}${d.score}; it needs to pass ±${d.threshold} to trigger.
    The ${d.kind === "CE" ? "CALL" : "PUT"} setup it leans towards is shown below for reference only. Wait for the score to cross the threshold before entering.</div>`;

  $("#mgReco").className = `card mg-reco ${d.kind}`;
  $("#mgReco").innerHTML = `
    <div class="reco-head">
      <div>
        <span class="sigbadge ${d.signal}">${SIG_TXT[d.signal]}</span>
        <div class="reco-sym">${d.key} ${d.strike}<span class="k ${d.kind}">${d.kind}</span></div>
        <div class="reco-meta"><span>Exp ${expTxt} · ${d.days_to_expiry}d</span><span>Lot ${d.lot}</span><span>Δ ${d.delta.toFixed(2)}</span><span>IV ${d.iv}%</span><span>Spot ${fmt(d.spot)}</span></div>
      </div>
      ${dial(d.score)}
    </div>
    <div class="levels">
      <div class="lv buy"><div class="k"><span>Buy above</span><span>${mg.ltp[d.symbol] ? "your LTP" : d.source === "live" ? "live LTP" : "model premium"}</span></div><div class="v">₹${fmt(sc(p.entry))}</div><div class="s">Index at ${fmt(d.spot)}</div></div>
      <div class="lv sl"><div class="k"><span>Stop-loss</span><span class="pc">${pc(p.sl)}</span></div><div class="v">₹${fmt(sc(p.sl))}</div><div class="s">Index ${fmt(p.idx_sl)}</div></div>
      <div class="lv tg"><div class="k"><span>Target 1</span><span class="pc">${pc(p.t1)}</span></div><div class="v">₹${fmt(sc(p.t1))}</div><div class="s">Index ${fmt(p.idx_t1)}</div></div>
      <div class="lv tg" style="grid-column:1/-1"><div class="k"><span>Target 2 (runner)</span><span class="pc">${pc(p.t2)}</span></div><div class="v">₹${fmt(sc(p.t2))}</div><div class="s">Index ${fmt(p.idx_t2)}</div></div>
    </div>
    <div class="rr-row"><span class="down">Risk / lot ₹${fmt(p.risk_lot * ratio, 0)}</span><span class="up">Reward (T1) / lot ₹${fmt(p.reward_lot * ratio, 0)}</span></div>
    <div class="trail">Trailing stop: <b>₹${fmt(sc(p.trail))}</b> (Magic line on the premium chart). Book half at T1, then trail the rest.</div>
    <div class="ltp-in">
      <label for="ltpIn">Your broker's LTP<small>Enter the live premium to rescale Buy / SL / Targets</small></label>
      <input id="ltpIn" type="number" step="0.05" min="0" inputmode="decimal" placeholder="${fmt(p.entry)}" value="${mg.ltp[d.symbol] || ""}">
    </div>`;
  $("#ltpIn").addEventListener("change", (e) => {
    const v = parseFloat(e.target.value);
    if (v > 0) mg.ltp[d.symbol] = v; else delete mg.ltp[d.symbol];
    renderMagicDetail(mg.data);
  });

  const total = d.components.reduce((s, c) => s + c.pts, 0);
  $("#mgComps").innerHTML = d.components.map((c) => {
    const wpct = (Math.abs(c.pts) / 35) * 50;
    const bar = c.pts >= 0 ? `left:50%;width:${wpct}%;background:var(--up)` : `right:50%;width:${wpct}%;background:var(--down)`;
    return `<li><span class="l">${c.label} <span class="muted" style="font-size:11px">×${c.weight}</span></span>
      <span class="bar"><i style="${bar}"></i></span><span class="p ${c.pts > 0 ? "up" : c.pts < 0 ? "down" : "muted"}">${c.pts > 0 ? "+" : ""}${c.pts}</span>
      <span class="d">${c.detail}</span></li>`;
  }).join("") + `</ul><div class="mg-total"><span>Raw total</span><span class="${total >= 0 ? "up" : "down"} num">${total > 0 ? "+" : ""}${total.toFixed(0)} → smoothed ${d.score > 0 ? "+" : ""}${d.score}</span></div>`;

  $("#mgLadder").innerHTML = `<thead><tr><th>Strike</th><th></th><th class="n">Premium</th><th>Delta</th></tr></thead><tbody>` +
    d.ladder.map((r) => `<tr class="${r.picked ? "pk" : ""}"><td>${r.picked ? "★ " : ""}${r.strike} ${d.kind}</td><td><span class="mn ${r.moneyness}">${r.moneyness}</span></td>
      <td class="n">₹${fmt(r.premium)}</td><td><span class="dbar"><i style="width:${r.delta * 100}%"></i></span>${r.delta.toFixed(2)}</td></tr>`).join("") + "</tbody>";

  const full = document.body.classList.contains("fullchart");
  $("#mgTab").href = `/?mode=magic&index=${d.key}&view=${mg.view}&full=1`;
  $$("#mgIdx button").forEach((b) => b.classList.toggle("on", b.dataset.k === d.key));
  if (full) {
    document.title = `${d.symbol} · Magic · Sowmax Scanner`;
    const r = mg.ltp[d.symbol] ? mg.ltp[d.symbol] / p.entry : 1;
    $("#mgStrip").innerHTML = `<span class="sigbadge ${d.signal}">${SIG_TXT[d.signal]}</span>
      <span>${d.symbol}</span><span class="b">BUY ${fmt(p.entry * r)}</span><span class="s">SL ${fmt(p.sl * r)}</span>
      <span class="t">T1 ${fmt(p.t1 * r)}</span><span class="t">T2 ${fmt(p.t2 * r)}</span><span>Magic ${d.score > 0 ? "+" : ""}${d.score}</span>`;
  }
  $("#mgLadderNote").textContent = d.source !== "live" ? "· model premiums, ★ = auto-selected"
    : d.chain_stale ? `· ${FEED_TXT[d.feed] || "broker"}'s option chain is lagging: premiums from each contract's latest 5-min candle, ★ = auto-selected`
    : `· live premiums from ${FEED_TXT[d.feed] || "broker"}, ★ = auto-selected`;
  $("#mgModel").textContent = mg.view === "option"
    ? (d.chart_source === "live" ? `${d.symbol} · 5 min · live premium (${FEED_TXT[d.feed] || "broker"}) · IV ${d.iv}%`
                                 : `${d.symbol} · 5 min · modelled premium (Black-Scholes, IV ${d.iv}%)`)
    : `${d.name} · 5 min · NSE/BSE · IST`;
  buildMagicChart(d);
}

function buildMagicChart(d) {
  const L = LightweightCharts;
  const el = $("#mgChart");
  if (mg.chart) { mg.chart.remove(); mg.chart = null; }
  el.innerHTML = "";
  const css = getComputedStyle(document.documentElement);
  const v = (n) => css.getPropertyValue(n).trim();
  const UP = v("--up"), DN = v("--down");
  const src = mg.view === "option" ? d.option : d.index;
  const ratio = mg.view === "option" && mg.ltp[d.symbol] ? mg.ltp[d.symbol] / d.plan.entry : 1;
  const chart = L.createChart(el, {
    autoSize: true,
    layout: { attributionLogo: false, background: { color: "transparent" }, textColor: v("--muted"), fontFamily: "'Plus Jakarta Sans', -apple-system, system-ui, sans-serif", fontSize: 11, panes: { separatorColor: v("--line") } },
    grid: { vertLines: { color: v("--line-2") }, horzLines: { color: v("--line-2") } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.16, bottom: 0.06 } },
    timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false, rightOffset: 6 },
    crosshair: { mode: L.CrosshairMode.Normal },
    localization: { timeFormatter: (t) => fmtTime(t, true), priceFormatter: (p) => p.toFixed(2) },
  });
  mg.chart = chart;
  const p = d.plan;
  const lv = mg.view === "option"
    ? [["BUY", p.entry * ratio, "#9b85ff", 0], ["SL", p.sl * ratio, DN, 2], ["T1", p.t1 * ratio, UP, 2], ["T2", p.t2 * ratio, UP, 1]]
    : [["Spot", d.spot, "#9b85ff", 0], ["SL", p.idx_sl, DN, 2], ["T1", p.idx_t1, UP, 2], ["T2", p.idx_t2, UP, 1]];
  const cs = chart.addSeries(L.CandlestickSeries, {
    upColor: UP, downColor: DN, borderVisible: false, wickUpColor: UP, wickDownColor: DN,
    autoscaleInfoProvider: (orig) => {
      const r = orig(); if (!r) return r;
      lv.forEach(([, price]) => { r.priceRange.minValue = Math.min(r.priceRange.minValue, price); r.priceRange.maxValue = Math.max(r.priceRange.maxValue, price); });
      return r;
    },
  });
  const sc = (c) => ratio === 1 ? c : { ...c, open: c.open * ratio, high: c.high * ratio, low: c.low * ratio, close: c.close * ratio };
  cs.setData(src.candles.map(sc));
  const lineColors = { "EMA 9": "#f5a524", "EMA 21": "#22b8f0", VWAP: "#a78bfa" };
  Object.entries(src.lines).forEach(([name, pts]) => {
    const isMagic = name === "Magic line";
    const s = chart.addSeries(L.LineSeries, { color: lineColors[name] || UP, lineWidth: isMagic ? 2.5 : 1.5, lastValueVisible: isMagic, priceLineVisible: false, crosshairMarkerVisible: false, title: isMagic ? "Magic" : "" });
    s.setData(pts.map((q) => ({ time: q.time, value: q.value * ratio, ...(isMagic ? { color: q.up ? UP : DN } : {}) })));
  });
  lv.forEach(([t, price, c, style]) => cs.createPriceLine({ price, color: c, lineWidth: t === "BUY" || t === "Spot" ? 2 : 1.5, lineStyle: style, title: t }));
  const callUp = mg.view === "index" || d.kind === "CE";
  L.createSeriesMarkers(cs, src.markers.map((m) => m.side === "buy"
    ? { time: m.time, position: "belowBar", color: UP, shape: "arrowUp", text: mg.view === "option" ? "BUY" : "CALL" }
    : { time: m.time, position: "aboveBar", color: DN, shape: "arrowDown", text: mg.view === "option" ? "EXIT" : "PUT" }));

  const hist = chart.addSeries(L.HistogramSeries, { priceLineVisible: false, lastValueVisible: true, title: "Magic" }, 1);
  hist.setData(src.magic.map((q) => ({ ...q, color: q.value >= 40 ? UP : q.value <= -40 ? DN : v("--neutral-bg") })));
  [[40, UP], [0, v("--muted")], [-40, DN]].forEach(([price, c]) => hist.createPriceLine({ price, color: c, lineWidth: 1, lineStyle: 2, axisLabelVisible: false }));
  try { chart.panes()[1].setHeight(Math.round(el.clientHeight * 0.24)); } catch {}

  const n = src.candles.length;
  chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 110), to: n + 6 });

  const idx = new Map(src.candles.map((c, i) => [c.time, i]));
  const mAt = new Map(src.magic.map((q) => [q.time, q.value]));
  const title = mg.view === "option" ? d.symbol : d.name;
  const paint = (t) => {
    const i = idx.has(t) ? idx.get(t) : n - 1;
    const c = sc(src.candles[i]), pv = i > 0 ? sc(src.candles[i - 1]) : c;
    const ch = (c.close / pv.close - 1) * 100, k = ch >= 0 ? "up" : "down";
    const m = mAt.get(c.time);
    $("#mgOhlc").innerHTML = `<div class="r1"><span>${title}</span><span class="tfb">5 min</span><span class="when">${fmtTime(c.time, true)}</span></div>
      <div class="r2"><span>O<b class="${k}">${fmt(c.open)}</b></span><span>H<b class="${k}">${fmt(c.high)}</b></span><span>L<b class="${k}">${fmt(c.low)}</b></span><span>C<b class="${k}">${fmt(c.close)}</b></span><span><b class="${k}">${ch >= 0 ? "+" : ""}${ch.toFixed(2)}%</b></span>
      <span>Magic<b class="${m >= 40 ? "up" : m <= -40 ? "down" : ""}">${m != null ? (m > 0 ? "+" : "") + m.toFixed(0) : "—"}</b></span></div>`;
  };
  paint(null);
  chart.subscribeCrosshairMove((q) => paint(q && q.time != null ? q.time : null));
}

// ---------- Chart tab ----------
// The tab asks "Which chart?" and opens the chart in a NEW TAB (?mode=chart&symbol=..&full=1).
// That chart is clean (candles only). Its SMC button runs the SMC engine: drawings on the chart plus a results panel.
const ct = { sym: null, tf: "15m", smc: false, chart: null, data: null, report: null, full: false };
const CT_QUICK = ["NIFTY", "BANKNIFTY", "SENSEX"];
const ctRecent = () => { try { return JSON.parse(localStorage.getItem("ctRecent")) || []; } catch { return []; } };
const ctUrl = (sym = ct.sym) => `/?${new URLSearchParams({ mode: "chart", symbol: sym, tf: ct.tf, ...(ct.smc ? { smc: 1 } : {}), full: 1 })}`;

function ctRenderAsk() {
  const recent = ctRecent().filter((s) => !CT_QUICK.includes(s));
  $("#ctQuick").innerHTML = [...CT_QUICK, ...recent].map((s) => `<button class="chip" data-s="${s}">${s}</button>`).join("");
}

async function ctLoadSymbols() {
  if ($("#ctList").options.length) return;
  try {
    const list = await (await fetch("/api/symbols")).json();
    $("#ctList").innerHTML = list.map((x) => `<option value="${x.s}">${x.n}${x.index ? " · Index" : ""}</option>`).join("");
  } catch {}
}

function ctShowAsk() {
  $("#ctAsk").hidden = false;
  $("#ctCard").hidden = true;
  ctRenderAsk(); ctLoadSymbols();
  setTimeout(() => $("#ctQ").focus(), 50);
}

// From the tab: open the chart in a new browser tab. Inside a chart tab: switch this tab to the new symbol.
function ctOpen(q) {
  const sym = (q || "").trim().toUpperCase();
  if (!sym) return;
  try { localStorage.setItem("ctRecent", JSON.stringify([sym, ...ctRecent().filter((s) => s !== sym)].slice(0, 6))); } catch {}
  if (ct.full) { ct.sym = sym; ct.data = ct.report = null; ctDraw(true); return; }
  const w = window.open(`/?${new URLSearchParams({ mode: "chart", symbol: sym, tf: ct.tf, full: 1 })}`, "_blank");
  if (!w) location.href = `/?${new URLSearchParams({ mode: "chart", symbol: sym, tf: ct.tf, full: 1 })}`;  // pop-ups blocked
  $("#ctQ").value = ""; ctRenderAsk();
}

async function ctFetchReport() {
  const r = await fetch(`/api/smc/${encodeURIComponent(ct.sym)}?tf=${ct.tf}`);
  if (!r.ok) throw new Error(r.status === 404 ? "Not enough candles on this timeframe for the SMC engine." : `SMC failed (HTTP ${r.status})`);
  return r.json();
}

async function ctDraw(fresh = false, keepView = false) {
  if (!ct.sym) return false;
  const el = $("#ctChart");
  $("#ctAsk").hidden = true;
  $("#ctCard").hidden = false;
  $("#ctSym").textContent = ct.sym;
  document.title = `${ct.sym}${ct.smc ? " · SMC" : ""} · Sowmax`;
  $$("#ctTf button").forEach((b) => b.classList.toggle("on", b.dataset.tf === ct.tf));
  $("#ctSmc").classList.toggle("on", ct.smc);
  $("#ctSmc span").textContent = ct.smc ? "SMC on" : "Run SMC";
  const view = keepView && ct.chart ? ct.chart.timeScale().getVisibleLogicalRange() : null;
  if (fresh || !ct.data || ct.data.tf !== ct.tf) {
    if (!view) el.innerHTML = `<div class="loading"><div class="spinner"></div><span>Loading ${ct.sym} · ${TF_LABEL[ct.tf]}…</span></div>`;
    try {
      const r = await fetch(`/api/chart/${encodeURIComponent(ct.sym)}?tf=${ct.tf}`);
      if (r.status === 404) throw new Error(`No chart found for "${ct.sym}". Check the symbol (e.g. NIFTY, BANKNIFTY, SENSEX, RELIANCE) with the search button.`);
      if (!r.ok) throw new Error(`Chart failed (HTTP ${r.status}). Try again.`);
      ct.data = await r.json();
    } catch (e) {
      el.innerHTML = `<div class="empty">${e.message}</div>`;
      $("#ctPanel").hidden = true;
      return false;
    }
  }
  ct.sym = ct.data.symbol;
  $("#ctSym").textContent = ct.sym;
  history.replaceState(null, "", ctUrl());

  // SMC engine output (only when SMC is on)
  ct.report = null;
  if (ct.smc) {
    $("#ctPanel").hidden = false;
    if (!view) $("#ctPanel").innerHTML = `<div class="ct-p-load"><div class="spinner"></div><span>Running SMC engine…</span></div>`;
    try { ct.report = await ctFetchReport(); renderSmcPanel(ct.report); }
    catch (e) { $("#ctPanel").innerHTML = `<p class="ct-err">${e.message}</p>`; }
  } else {
    $("#ctPanel").hidden = true;
  }
  const tr = ct.report ? ct.report.bias : null;
  $("#ctTrend").hidden = !tr;
  if (tr) { $("#ctTrend").textContent = `${tr} structure`; $("#ctTrend").className = `ct-trend ${biasCls(tr)}`; }
  $("#ctLegend").hidden = !ct.smc;

  if (ct.chart) { ct.chart.remove(); ct.chart = null; }
  el.innerHTML = "";
  try {
    ct.chart = buildChart(el, ct.data, ct.report, { ohlc: $("#ctOhlc"), smc: ct.smc, clean: true });
    if (view) ct.chart.timeScale().setVisibleLogicalRange(view);
  } catch (e) {
    el.innerHTML = `<div class="chart-err">Chart error: ${e.message || e}</div>`;
  }
  return true;
}

function renderSmcPanel(r) {
  const sideCls = r.side === "Long" ? "up" : r.side === "Short" ? "down" : "muted";
  const risk = r.sl != null ? Math.abs(r.entry - r.sl) : 0;
  const lean = r.signal === "Neutral" && r.side ? ` <span class="muted">(only leaning ${r.side.toLowerCase()})</span>` : "";
  const where = (l) => (l.where === "at price" || l.dist < 0.01 ? "at price" : `${l.dist.toFixed(2)}% ${l.where}`);
  $("#ctPanel").innerHTML = `
    <div class="ct-p-head">
      <div class="k">SMC engine · ${r.tf_label} · ${r.bars} candles</div>
      <div class="ct-p-sig"><span class="pill ${sigCls[r.signal]}">${r.signal}</span><span class="muted">Score ${r.score > 0 ? "+" : ""}${r.score} / ${r.max_score}</span></div>
      <div class="ct-p-bias"><span>${r.tf_label} <b class="${biasCls(r.bias)}">${r.bias}</b></span><span>${r.htf_name} <b class="${biasCls(r.htf)}">${r.htf}</b></span>
        <span>Range <b class="${r.pd < 40 ? "up" : r.pd > 60 ? "down" : ""}">${r.pd}%</b> <small class="muted">${r.pd < 50 ? "discount" : "premium"}</small></span></div>
    </div>
    <h4>Trade plan</h4>
    ${r.side ? `<div class="ct-p-plan">
        <div><small>${r.side} entry</small><b>${fmt(r.entry)}</b></div>
        <div><small>Stop loss</small><b class="down">${fmt(r.sl)}</b></div>
        <div><small>Target (2R)</small><b class="up">${fmt(r.target)}</b></div>
      </div>
      <p class="note">Risk ₹${fmt(risk)} (${(risk / r.entry * 100).toFixed(2)}%) per share${lean}. Stop is just beyond the nearest order block or last swing.</p>`
      : `<p class="note">No clear direction: no trade plan.</p>`}
    <h4>Checks</h4>
    <ul class="checks">${r.checks.map((c) => `<li><span class="ic ${c.v > 0 ? "u" : c.v < 0 ? "d" : "z"}">${c.v > 0 ? "▲" : c.v < 0 ? "▼" : "–"}</span><span class="l">${c.label}</span>
      <span class="vv ${c.v > 0 ? "up" : c.v < 0 ? "down" : "muted"}">${c.v > 0 ? "Bullish" : c.v < 0 ? "Bearish" : "Neutral"}</span><span class="dt">${c.detail}</span></li>`).join("")}</ul>
    <h4>Key levels <span class="muted">· nearest first</span></h4>
    <table class="ct-p-lv">${r.levels.map((l) => `<tr><td><i class="dotk ${l.dir > 0 ? "up" : l.dir < 0 ? "down" : ""}"></i>${l.kind}</td>
      <td class="n">${l.top === l.bottom ? fmt(l.top) : `${fmt(l.bottom)} – ${fmt(l.top)}`}</td><td class="n muted">${where(l)}</td></tr>`).join("")}</table>
    ${r.tags.length ? `<h4>Setups</h4><div class="tags">${r.tags.map((t) => `<span class="tag ${tagCls(t)}">${t}</span>`).join("")}</div>` : ""}
    <p class="note">Updated ${new Date(r.updated).toLocaleTimeString("en-IN")}. Rule-based SMC reading, not investment advice.</p>`;
}

function ctToggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
}

function bindChartTab() {
  $("#ctForm").addEventListener("submit", (e) => { e.preventDefault(); ctOpen($("#ctQ").value); });
  $("#ctQuick").addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (b) ctOpen(b.dataset.s); });
  $("#ctTf").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; ct.tf = b.dataset.tf; ctDraw(); });
  $("#ctSmc").addEventListener("click", () => { ct.smc = !ct.smc; ctDraw(false, true); });
  $("#ctChange").addEventListener("click", () => {
    const q = prompt("Which chart? (e.g. NIFTY, BANKNIFTY, SENSEX, RELIANCE)", ct.sym || "");
    if (q) ctOpen(q);
  });
  $("#ctFs").addEventListener("click", ctToggleFullscreen);
  document.addEventListener("fullscreenchange", () => $("#ctCard").classList.toggle("fs", !!document.fullscreenElement));
  document.addEventListener("keydown", (e) => {
    if (!ct.full || document.activeElement.tagName === "INPUT") return;
    if (e.key === "f" || e.key === "F") ctToggleFullscreen();
    if (e.key === "s" || e.key === "S") { ct.smc = !ct.smc; ctDraw(false, true); }
  });
}

function ctInit(p) {
  ct.sym = p.get("symbol") ? p.get("symbol").toUpperCase() : null;
  if (p.get("tf") && TF_LABEL[p.get("tf")]) ct.tf = p.get("tf");
  ct.smc = p.get("smc") === "1";
  ct.full = p.get("full") === "1" && !!ct.sym;
  if (ct.full) {
    document.body.classList.add("fullchart", "ctfull");
    $("#auto").checked = true;  // the chart tab keeps itself fresh
  }
}

// In the chart's own tab: draw / refresh it (force = fresh candles, keep zoom). In the main page: ask which chart.
async function loadHeaderBar() {
  try {
    const d = await (await fetch("/api/header")).json();
    if (d && d.market) { renderHeader({ indices: d.bar || [], market: d.market }); state.market = d.market; renderClosedNote(); }
  } catch { /* the cards keep their loading shimmer */ }
}

function loadChartTab(force) {
  if (force || $("#indices .skel")) loadHeaderBar();
  if (!ct.full) { ctShowAsk(); return; }
  if (!ct.data) return ctDraw(true);
  return ctDraw(!!force, true);
}


// ---------- Index Intraday: index option strikes graded for an intraday buy ----------
const io = { key: (() => { try { return localStorage.getItem("ioKey") || "NIFTY"; } catch { return "NIFTY"; } })(),
             filter: "all", data: null, open: null, busy: false, tm: null, days: [] };  // tm: {date, time}
const IO_VD = { "STRONG BUY": ["s", "Strong buy"], BUY: ["b", "Buy"], WATCH: ["w", "Watch"], AVOID: ["a", "Avoid"] };
const ioVd = (v) => `<span class="vd ${IO_VD[v][0]}">${IO_VD[v][1]}</span>`;
const ioSym = (d, r) => `<span class="ixn">${d.key} </span>${r.strike}<span class="k ${r.kind}">${r.kind}</span>`;

const ioMoney = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}₹${fmt(Math.abs(v), 0)}`;
const ioOc = (o) => o.result === "stop" ? ["loss", "✗ Stop"] : o.result === "t2" ? ["win", "✓ Target 2"] : o.result === "t1" ? ["win", "✓ Target 1"]
  : o.result === "close" ? [o.pnl > 0 ? "win" : o.pnl < 0 ? "loss" : "flat", `Closed ${o.pnl_pct > 0 ? "+" : ""}${o.pnl_pct}%`] : ["flat", "—"];

function ioTmSet(tm) {
  io.tm = tm; io.open = null;
  const u = new URL(location.href);
  u.searchParams.set("mode", "idxopt");
  if (tm) { u.searchParams.set("date", tm.date); u.searchParams.set("at", tm.time); }
  else { u.searchParams.delete("date"); u.searchParams.delete("at"); }
  history.replaceState(null, "", u);
  renderClosedNote();
  loadIdxOpt(true);
}

function renderIoTm() {
  const box = $("#ioTm"); if (!box) return;
  const days = io.days || [], tm = io.tm;
  const open = state.market && state.market.status === "open";
  const day = tm ? tm.date : (days[0] && days[0].date) || istToday();
  const upto = day === istToday() ? (open ? istSlot() : "15:30") : "99:99";
  const times = TM_TIMES.filter((t) => t >= "09:30" && t <= "15:10" && t <= upto);
  const quick = ["09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "13:00", "14:00"].filter((t) => t <= upto);
  const info = days.find((x) => x.date === day);
  box.innerHTML = `
    <div class="os-tm-row">
      <span class="os-tm-t">⏱ Time machine</span>
      <button class="chip ${tm ? "" : "on"}" data-live="1">● Live</button>
      <select id="ioTmDay" aria-label="Day">${days.map((x) => `<option value="${x.date}" ${x.date === day ? "selected" : ""}>${DAY_FMT(x.date)}${x.live ? "" : " · modelled"}</option>`).join("")}</select>
      <select id="ioTmTime" aria-label="Time"><option value="">Time…</option>${times.map((t) => `<option ${tm && tm.time === t ? "selected" : ""}>${t}</option>`).join("")}</select>
      <span class="os-tm-q">${quick.map((t) => `<button class="chip ${tm && tm.time === t ? "on" : ""}" data-t="${t}">${t}</button>`).join("")}</span>
    </div>
    <p class="muted os-tm-hint">${tm ? `Showing the scan as it stood at <b>${tm.time}</b> on <b>${DAY_FMT(tm.date)}</b>, and whether each trade then hit its target or its stop.${info && !info.live ? " Modelled premiums: there are no real option candles for that day (the broker drops expired weekly contracts)." : ""}`
      : "Pick a day and time to scan the option strikes as they stood then, and see whether each trade succeeded or failed."}</p>`;
  box.onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.live) return ioTmSet(null);
    if (b.dataset.t) ioTmSet({ date: $("#ioTmDay").value || day, time: b.dataset.t });
  };
  $("#ioTmTime").onchange = (e) => { if (e.target.value) ioTmSet({ date: $("#ioTmDay").value, time: e.target.value }); };
  $("#ioTmDay").onchange = (e) => ioTmSet({ date: e.target.value, time: (tm && tm.time) || "10:30" });
}

function renderIoRes(d) {
  const box = $("#ioRes");
  if (!d.tm) { box.hidden = true; return; }
  const line = (label, t) => !t.n ? `<div class="io-res-k"><small>${label}</small><b>None</b><span class="muted">no trades at this time</span></div>`
    : `<div class="io-res-k"><small>${label}</small><b><span class="up">${t.wins} won</span> · <span class="down">${t.losses} lost</span></b>
       <span class="muted">${t.targets} hit target · ${t.stops} stopped · </span><span class="${t.pnl_lot > 0 ? "up" : t.pnl_lot < 0 ? "down" : ""}">${ioMoney(t.pnl_lot)}/lot total (${t.r > 0 ? "+" : ""}${t.r}R)</span></div>`;
  box.innerHTML = `<div class="io-res-t">Result after ${d.tm.time} · ${DAY_FMT(d.tm.date)}</div>${line("Strong buys", d.tm.strong)}${line("All buys (Strong + Buy)", d.tm.buys)}`;
  box.hidden = false;
}

async function loadIdxOpt(force = false) {
  const btn = $("#refresh"), key = io.key, tm = io.tm, want = `${key} ${tm ? tm.date + " " + tm.time : ""}`;
  $$("#ioPick button").forEach((b) => b.classList.toggle("on", b.dataset.k === key));
  $$("#ioSide button").forEach((b) => b.classList.toggle("on", b.dataset.f === io.filter));
  if (io.busy && !force) return;
  io.busy = true;
  btn.disabled = true; btn.querySelector("span").textContent = "Scanning…";
  renderIoTm();
  if (!io.data || io.data.key !== key || !!io.data.tm !== !!tm || (tm && (io.data.tm.date !== tm.date || io.data.tm.time !== tm.time))) {
    $("#ioRes").hidden = true;
    $("#ioSum").innerHTML = ""; $("#ioBest").innerHTML = "";
    $("#ioList").innerHTML = `<div class="loading"><div class="spinner"></div><span>${tm ? `Scanning ${key} options as at ${tm.time}, ${DAY_FMT(tm.date)}…` : `Scanning ${key} option strikes…`}</span></div>`;
  }
  const now = () => `${io.key} ${io.tm ? io.tm.date + " " + io.tm.time : ""}`;
  try {
    const r = await fetch(`/api/idxopt?key=${key}${tm ? `&date=${tm.date}&time=${tm.time}` : ""}${force ? "&force=1" : ""}`);
    const d = await r.json();
    if (d.tm_days) { io.days = d.tm_days; }
    if (now() !== want || state.mode !== "idxopt") return;
    renderIoTm();
    if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
    io.data = d;
    renderHeader({ indices: d.bar || [], market: d.market });
    renderIdxOpt();
    renderClosedNote();
    $("#foot").textContent = `Index Intraday · ${d.name} options · ${d.tm ? `time machine ${d.tm.time}, ${DAY_FMT(d.tm.date)}` : `updated ${new Date().toLocaleTimeString("en-IN")}`}`;
  } catch (e) {
    $("#ioSum").innerHTML = ""; $("#ioBest").innerHTML = ""; $("#ioRes").hidden = true;
    if (now() === want) $("#ioList").innerHTML = `<div class="io-none" style="margin:14px">Could not scan ${key} options: ${e.message}</div>`;
  } finally {
    io.busy = false;
    btn.disabled = false; btn.querySelector("span").textContent = state.mode === "idxopt" ? "Refresh" : "Scan now";
  }
}

function renderIdxOpt() {
  const d = io.data; if (!d) return;
  const exp = DAY_FMT(d.expiry);
  const live = d.source === "live";
  $("#ioSum").innerHTML = [
    [d.name, fmt(d.spot), `<span class="${cls(d.chg)}">${d.pts > 0 ? "+" : ""}${fmt(d.pts)} (${pct(d.chg)})</span>`],
    ["Index trend", `<span class="${d.score >= d.threshold ? "up" : d.score <= -d.threshold ? "down" : ""}">${d.score > 0 ? "+" : ""}${d.score}</span>`,
     `<span class="muted">${d.bias === "CALL" ? "Bullish: calls" : d.bias === "PUT" ? "Bearish: puts" : `Sideways (needs ±${d.threshold})`}</span>`],
    ["Expiry", exp, `<span class="muted">${d.days_to_expiry === 0 ? "today" : `${d.days_to_expiry}d left`} · ATM ${d.atm}</span>`],
    ["Lot size", d.lot, `<span class="muted">India VIX ${fmt(d.vix)}</span>`],
    ["Strong buys", d.strong, `<span class="muted">of ${d.rows.length} strikes</span>`],
    ["Data", live ? (d.tm ? "Real prices" : "Live") : "Modelled", `<span class="muted">${live ? FEED_TXT[d.feed] || "broker" : "Black-Scholes"} · as at ${d.as_of}${d.tm ? ` · ${DAY_FMT(d.as_of_day)}` : ""}</span>`],
  ].map(([k, v, s]) => `<div class="k"><small>${k}</small><b>${v}</b>${s}</div>`).join("");

  const best = d.rows.find((r) => r.verdict === "STRONG BUY");
  if (best) {
    const p = best.plan;
    $("#ioBest").innerHTML = `<div class="io-pick ${best.kind}">
      <div class="hd">${ioVd(best.verdict)}<div class="sym">${d.key} ${best.strike} ${best.kind}</div>
        <div class="meta"><span>Score ${best.score}/100</span><span>${best.moneyness}</span><span>Δ ${best.delta.toFixed(2)}</span><span>Exp ${exp}</span><span>Lot ${d.lot}</span></div></div>
      <div class="io-lv"><div><small>Buy near</small><b>₹${fmt(p.entry)}</b></div><div class="sl"><small>Stop-loss (${p.sl_pct}%)</small><b>₹${fmt(p.sl)}</b></div>
        <div class="tg"><small>Target 1</small><b>₹${fmt(p.t1)}</b></div><div class="tg"><small>Target 2</small><b>₹${fmt(p.t2)}</b></div></div>
      <div class="ft">Risk ₹${fmt(p.risk_lot, 0)} per lot for ₹${fmt(p.reward_lot, 0)} at Target 1. Book half at T1, then trail the rest with the premium's Supertrend (₹${fmt(p.trail)}).</div>
      ${!d.tm && abReady() ? `<div class="ft"><button class="btn primary ab-buy" data-io-buy="${esc(best.symbol)}">Buy on Alice Blue</button></div>` : ""}
      ${best.outcome ? `<div class="io-what ${ioOc(best.outcome)[0]}"><b>What happened:</b> ${best.outcome.text}${best.outcome.pnl_lot != null ? ` · <b>${ioMoney(best.outcome.pnl_lot)}</b> per lot (${best.outcome.r > 0 ? "+" : ""}${best.outcome.r}R)` : ""}${best.outcome.best_pct != null ? ` · best ${best.outcome.best_pct > 0 ? "+" : ""}${best.outcome.best_pct}% after entry` : ""}</div>` : ""}
    </div>`;
  } else {
    const near = d.rows.find((r) => r.verdict === "BUY");
    const t = d.as_of >= "15:10" && d.tm ? "After 15:15 there's no time left to trade the same day: pick an earlier time."
      : d.as_of >= d.window.last ? `The scanner stops calling new option buys after ${d.window.last}: too little time left for the premium to work.`
      : d.as_of < d.window.first ? `Strong buys start after ${d.window.first}, once the opening range has formed.`
      : d.bias === "WAIT" ? `The ${d.name} trend score is ${d.score > 0 ? "+" : ""}${d.score}. It needs to pass ±${d.threshold} before any call or put becomes a Strong buy.`
      : d.tm ? "No strike passed every check then." : "No strike passes every check right now.";
    $("#ioBest").innerHTML = `<div class="io-none"><b>No Strong buy ${d.tm ? `at ${d.tm.time}` : "right now"}.</b> ${t}${near ? ` Closest: <b>${d.key} ${near.strike} ${near.kind}</b> (score ${near.score}${near.why.length ? `, ${near.why.join(", ")}` : ""}).` : ""}</div>`;
  }

  const rows = d.rows.filter((r) => io.filter === "all" || (io.filter === "buy" ? ["STRONG BUY", "BUY"].includes(r.verdict) : r.kind === io.filter));
  const dots = (r) => `<span class="io-dots">${r.checks.map((c) => `<i class="${c.ok === null ? "na" : c.ok ? "y" : ""}" title="${c.name}: ${c.text}"></i>`).join("")}</span>`;
  const sc = (r) => { const c = r.score >= 75 ? "var(--up)" : r.score >= 60 ? "var(--brand-2)" : r.score >= 40 ? "#e6a023" : "var(--down)";
    return `<span class="io-sc"><i style="--w:${r.score}%;--c:${c}"></i>${r.score}</span>`; };
  const tmv = !!d.tm, cols = tmv ? 9 : 8;
  const res = (r) => { const o = r.outcome; if (!o) return ""; const [c, t] = ioOc(o);
    return `<td><span class="oc ${c}">${t}</span>${o.pnl_lot != null ? `<small class="${o.pnl_lot > 0 ? "up" : o.pnl_lot < 0 ? "down" : "muted"}">${ioMoney(o.pnl_lot)}</small>` : ""}</td>`; };
  const detail = (r) => `<tr class="dt"><td colspan="${cols}">
      ${r.outcome ? `<p class="io-what ${ioOc(r.outcome)[0]}"><b>What happened:</b> ${r.outcome.text}${r.outcome.pnl_lot != null ? ` · ${ioMoney(r.outcome.pnl_lot)} per lot (${r.outcome.pnl_pct > 0 ? "+" : ""}${r.outcome.pnl_pct}% on the premium, ${r.outcome.r > 0 ? "+" : ""}${r.outcome.r}R) · best ${r.outcome.best_pct > 0 ? "+" : ""}${r.outcome.best_pct}% after entry` : ""}</p>` : ""}
      ${r.why.length ? `<p class="io-why">Not a Strong buy: ${r.why.join("; ")}.</p>` : ""}
      <ul class="io-chk">${r.checks.map((c) => `<li><span class="${c.ok === null ? "na" : c.ok ? "y" : "no"}">${c.ok === null ? "–" : c.ok ? "✓" : "✗"}</span><b>${c.name} <span class="muted">${c.got}/${c.pts}</span></b><span>${c.text}</span></li>`).join("")}</ul>
      ${!d.tm && abReady() && ["STRONG BUY", "BUY"].includes(r.verdict) ? `<button class="btn primary ab-buy" data-io-buy="${esc(r.symbol)}">Buy on Alice Blue</button>` : ""}
      <div class="io-plan">${r.symbol} · buy near ₹${fmt(r.plan.entry)} · SL ₹${fmt(r.plan.sl)} (${r.plan.sl_pct}%) · T1 ₹${fmt(r.plan.t1)} · T2 ₹${fmt(r.plan.t2)} · risk ₹${fmt(r.plan.risk_lot, 0)}/lot${r.volume != null ? ` · volume today ${fmtVol(r.volume)}` : ""}${r.thin ? " · thin" : ""}</div>
    </td></tr>`;
  $("#ioList").innerHTML = rows.length ? `<table><thead><tr><th>Strike</th><th class="n">Premium</th><th class="n hp">Chg</th><th class="${tmv ? "hs" : ""}">Score</th><th class="hp">Checks</th><th>Verdict</th><th class="hp">Stop → Target</th><th class="n hp">Risk / lot</th>${tmv ? "<th>Result</th>" : ""}</tr></thead><tbody>` +
    rows.map((r) => `<tr class="r ${r.verdict === "STRONG BUY" ? "top" : ""}" data-s="${r.symbol}">
      <td><span class="st">${ioSym(d, r)}</span><span class="mn">${r.moneyness}</span></td>
      <td class="n">₹${fmt(r.ltp)}</td><td class="n hp ${cls(r.chg)}">${pct(r.chg)}</td><td class="${tmv ? "hs" : ""}">${sc(r)}</td><td class="hp">${dots(r)}</td><td>${ioVd(r.verdict)}</td>
      <td class="hp"><span class="down">₹${fmt(r.plan.sl)}</span> → <span class="up">₹${fmt(r.plan.t1)}</span></td><td class="n hp">₹${fmt(r.plan.risk_lot, 0)}</td>${tmv ? res(r) : ""}</tr>${io.open === r.symbol ? detail(r) : ""}`).join("") + "</tbody></table>"
    : `<div class="io-none" style="margin:14px">No strikes match this filter.</div>`;

  renderIoRes(d);
  $("#ioNote").innerHTML = `${d.tm ? `Time machine: the scan uses only candles finished by ${d.tm.time}; <b>Result</b> follows each plan on the rest of that day (half booked at Target 1 with the stop moved to entry, the rest at Target 2, the stop or the 15:15 close; a candle touching both stop and target counts as the stop). ${live ? `Real option candles from ${FEED_TXT[d.feed] || "the broker"} for ${d.live_rows} of ${d.rows.length} strikes.` : "Expired weekly contracts aren't kept by the broker, so this day uses <b>modelled</b> premiums (Black-Scholes from the index)."} ` : ""}${live ? `Live premiums and 5-min candles from ${FEED_TXT[d.feed] || "your broker"}.` : "<b>Modelled premiums</b> (Black-Scholes from the index, India VIX as volatility): the VWAP and volume checks need live data, and the premium only echoes the index."}
    Strong buy = score 75+, index trend agreeing (±${d.threshold}), the premium's Supertrend green, between ${d.window.first} and ${d.window.last}, not stretched above its Supertrend and enough volume.
    Tap a row for its checks. These rules aren't backtested on real option prices: check the premium in your broker before you trade.`;
}


// ---------- Alice Blue: connect, order screen, orders (orders go out via the home order agent) ----------
const ab = { st: null, acct: null, timer: null, tk: null };
async function abFetch(url, body) {
  const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Sowmax": "1" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}
const abReady = () => ab.st && ab.st.alice_login;
async function abStatus() {
  try { ab.st = await abFetch("/api/broker/status"); } catch { ab.st = null; }
  const c = $("#abChip");
  if (!abReady()) { c.hidden = true; return ab.st; }
  c.hidden = false;
  c.className = `ab-chip ${ab.st.connected ? (ab.st.agent ? "on" : "half") : ""}`;
  c.querySelector("span").textContent = ab.st.connected ? `Alice Blue · ${ab.st.client}` : "Connect Alice Blue";
  c.title = ab.st.connected ? (ab.st.agent ? "Connected; home order agent running" : "Connected, but the home order agent isn't running") : "Connect your Alice Blue account";
  return ab.st;
}
const abNext = () => encodeURIComponent(location.pathname + location.search);
const abVal = (v) => (v == null || v === "" ? "—" : isNaN(+v) ? esc(String(v)) : `₹${fmt(+v)}`);

async function openAbPanel() {
  $("#abPanel").hidden = false;
  ab.acct = null;
  await renderAbPanel(true);
  clearInterval(ab.timer);
  ab.timer = setInterval(() => renderAbPanel(false), 5000);
}
function closeAbPanel() { $("#abPanel").hidden = true; clearInterval(ab.timer); }

async function renderAbPanel(withAccount) {
  const s = await abStatus(), box = $("#abPanelCard");
  if (!s) { box.innerHTML = `<p>Couldn't read the trading status.</p>`; return; }
  if (withAccount && s.connected && s.agent) { try { ab.acct = await abFetch("/api/broker/account"); } catch (e) { ab.acct = { err: e.message }; } }
  const row = (ok, t, d, act = "") => `<div class="ab-row"><span class="ab-dot ${ok === true ? "on" : ok === false ? "off" : "half"}"></span><div><b>${t}</b><small>${d}</small></div>${act}</div>`;
  const lim = ab.acct && Array.isArray(ab.acct.limits) ? ab.acct.limits[0] : ab.acct && ab.acct.limits;
  const pos = ab.acct && Array.isArray(ab.acct.positions) ? ab.acct.positions.filter((p) => +p.netQuantity || +p.dayBuyQuantity || +p.daySellQuantity) : [];
  box.innerHTML = `
    <div class="ab-top"><h3>Alice Blue</h3><button class="icon-btn" data-x="1" aria-label="Close">✕</button></div>
    ${row(s.connected, s.connected ? `Connected · ${esc(s.client)}` : "Not connected", s.connected ? `Since ${s.connected_at}. Connect again each morning (Alice Blue sessions end daily) and after the site restarts.` : "Sign in on Alice Blue's own page; the site keeps the session in server memory only.",
      s.connected ? `<button class="btn" data-dis="1">Disconnect</button>` : `<a class="btn primary" href="/login/aliceblue?next=${abNext()}">Connect Alice Blue</a>`)}
    ${row(s.agent, s.agent ? "Home order agent running" : "Home order agent not running", s.agent ? `On ${esc(s.agent_info.host || "your computer")} · IP ${esc(s.agent_info.ip || "?")} · checked ${s.agent_seen}s ago` : "Orders leave from your registered static IP through home_agent.py on your computer. Start it with ./run_agent.sh.")}
    ${row(s.trading && s.window === "open" ? true : s.trading ? null : false, s.trading ? "Trading on" : "Trading off", `${s.trading ? "" : "Set TRADING_ENABLED=1 on Render to allow orders. "}Max ₹${fmt(s.max_value, 0)} per order · ${s.window === "open" ? "market open for orders (9:15–15:15)" : esc(s.window)}`)}
    ${ab.acct ? `<div class="ab-sec"><h4>Funds</h4>${ab.acct.err || ab.acct.limits_error ? `<p class="down">${esc(ab.acct.err || ab.acct.limits_error)}</p>` : lim ? `<div class="ab-kv">${["tradingLimit", "openingCashLimit", "utilizedMargin", "collateralMargin"].map((k) => `<div><small>${k.replace(/([A-Z])/g, " $1").toLowerCase()}</small><b>${abVal(lim[k])}</b></div>`).join("")}</div>` : "<p class='muted'>—</p>"}</div>
      <div class="ab-sec"><h4>Positions today</h4>${ab.acct.positions_error ? `<p class="down">${esc(ab.acct.positions_error)}</p>` : pos.length ? `<table class="ab-t"><tr><th>Symbol</th><th>Net qty</th><th>Avg</th><th>Realised</th></tr>${pos.map((p) => `<tr><td>${esc(p.tradingSymbol)}</td><td>${p.netQuantity}</td><td>${abVal(p.netAveragePrice)}</td><td>${abVal(p.realizedPnl)}</td></tr>`).join("")}</table>` : "<p class='muted'>No positions today.</p>"}</div>` : ""}
    <div class="ab-sec"><h4>Orders from this site</h4>${s.orders.length ? s.orders.map((o) => `<div class="ab-o">
        <div class="ab-oh"><b>${esc(o.label)}</b><span class="oc ${o.state === "FILLED" || o.state === "EXITED" ? "win" : /REJ|CANC/.test(o.state) ? "loss" : "flat"}">${o.state}</span>
          ${o.sl_state ? `<span class="oc ${o.sl_state === "OPEN" ? "flat" : o.sl_state === "HIT" ? "loss" : "loss"}">SL ${o.sl_state}</span>` : ""}
          ${["OPEN", "PARTIAL"].includes(o.state) ? `<button class="btn" data-cancel="${o.id}">Cancel</button>` : ""}
          ${o.state === "FILLED" && o.sl_state !== "HIT" ? `<button class="btn sell" data-exit="${o.id}">Exit now</button>` : ""}</div>
        <ul>${o.events.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`).join("") : "<p class='muted'>None yet. Use Buy on an intraday stock or an Index Intraday strike.</p>"}</div>
    <p class="ab-err down" id="abErr"></p>`;
  box.onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.x) return closeAbPanel();
    const act = b.dataset.cancel ? ["cancel", b.dataset.cancel, `Cancel order ${b.dataset.cancel}?`]
      : b.dataset.exit ? ["exit", b.dataset.exit, "Exit now: cancel the stop-loss and SELL the whole position at market?"]
      : b.dataset.dis ? ["disconnect", null, "Disconnect Alice Blue from the site?"] : null;
    if (!act || !confirm(act[2])) return;
    b.disabled = true;
    try { await abFetch(`/api/broker/${act[0]}`, act[1] ? { id: act[1] } : {}); await renderAbPanel(true); }
    catch (err) { $("#abErr").textContent = err.message; b.disabled = false; }
  };
}

async function openTicket(spec) {
  const box = $("#abTicketCard");
  $("#abTicket").hidden = false;
  box.innerHTML = `<div class="sm-ring"><div class="spinner"></div></div><h3>Preparing the order…</h3><p class="sm-sub">Looking up ${esc(spec.label)} in Alice Blue and checking margin.</p>`;
  let t;
  try { t = await abFetch("/api/broker/preview", spec); }
  catch (e) { box.innerHTML = `<h3>Can't prepare this order</h3><p class="down">${esc(e.message)}</p><button class="btn" data-x="1">Close</button>`; box.onclick = (ev) => ev.target.closest("[data-x]") && ($("#abTicket").hidden = true); return; }
  ab.tk = t;
  const m = t.margin || {};
  box.innerHTML = `
    <div class="ab-top"><h3>Buy ${esc(t.label)}</h3><button class="icon-btn" data-x="1" aria-label="Close">✕</button></div>
    <p class="ab-real">⚠ This places a <b>real order</b> in your Alice Blue account (${esc(t.instrument.exchange)} · ${esc(t.instrument.symbol)} · INTRADAY).</p>
    <div class="ab-form">
      <label>Quantity${t.lot > 1 ? ` <small>(lot ${t.lot})</small>` : ""}<input id="tkQty" type="number" min="${t.lot}" step="${t.lot}" value="${t.qty}"></label>
      <label>Order type<select id="tkType"><option value="LIMIT">Limit</option><option value="MARKET">Market</option></select></label>
      <label>Limit price<input id="tkPrice" type="number" step="${t.instrument.tick}" value="${t.price}"></label>
    </div>
    <div class="ab-kv">
      <div><small>Order value</small><b id="tkVal"></b></div>
      <div class="sl"><small>Stop-loss (auto after fill)</small><b>₹${fmt(t.stop)}</b><small>SL sell, limit ₹${fmt(t.sl_limit)}</small></div>
      <div class="tg"><small>Target (shown, not placed)</small><b>${t.target ? `₹${fmt(t.target)}` : "—"}</b></div>
      <div><small>Loss if stopped</small><b class="down" id="tkRisk"></b></div>
      <div><small>Margin needed</small><b>${abVal(m.currentOrderMargin)}</b><small>for ${t.qty}</small></div>
      <div><small>Cash available</small><b>${abVal(m.totalCashAvailable)}</b>${+m.fundShort > 0 ? `<small class="down">short ₹${fmt(+m.fundShort)}</small>` : ""}</div>
    </div>
    ${t.margin_note ? `<p class="muted ab-note">Margin check: ${esc(t.margin_note)}</p>` : ""}
    ${t.notes && t.notes.length ? `<p class="ab-note">${t.notes.map(esc).join(" ")}</p>` : ""}
    <ul class="ab-prob" id="tkLim" hidden></ul>
    ${t.problems.length ? `<ul class="ab-prob">${t.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
    <p class="muted ab-note">When the buy fills, the site places a stop-loss SELL for the filled quantity. Book the target yourself or with <b>Exit now</b> in the Alice Blue panel. This screen is valid for 3 minutes.</p>
    <div class="ab-btns"><button class="btn" data-x="1">Cancel</button><button class="btn primary ab-place" id="tkGo" ${t.can_place ? "" : "disabled"}>Place BUY order</button></div>
    <p class="ab-err down" id="tkErr"></p>`;
  const upd = () => {
    const q = +$("#tkQty").value || 0, mk = $("#tkType").value === "MARKET", p = mk ? t.price : +$("#tkPrice").value || 0;
    $("#tkPrice").disabled = mk;
    $("#tkVal").textContent = `₹${fmt(q * p)}${mk ? " (approx.)" : ""}`;
    $("#tkRisk").textContent = `−₹${fmt(q * Math.max(0, p - t.stop))}`;
    const bad = [];
    if (q * p > t.max_value) bad.push(`Order value ₹${fmt(q * p, 0)} is above the ₹${fmt(t.max_value, 0)} limit.`);
    if (!q || q % t.lot) bad.push(`Quantity must be a multiple of ${t.lot}.`);
    if (!mk && p <= t.stop) bad.push("The limit price must be above the stop-loss.");
    $("#tkLim").hidden = !bad.length;
    $("#tkLim").innerHTML = bad.map((b) => `<li>${esc(b)}</li>`).join("");
    $("#tkGo").disabled = !t.can_place_base || bad.length > 0;
  };
  ["tkQty", "tkType", "tkPrice"].forEach((id) => $(`#${id}`).addEventListener("input", upd));
  upd();
  box.onclick = async (e) => {
    if (e.target.closest("[data-x]")) { $("#abTicket").hidden = true; return; }
    if (!e.target.closest("#tkGo")) return;
    const q = +$("#tkQty").value, mk = $("#tkType").value === "MARKET", p = +$("#tkPrice").value;
    if (!confirm(`Place a REAL order: BUY ${q} ${t.instrument.symbol} ${mk ? "at MARKET" : "at ₹" + p} (INTRADAY) in Alice Blue?`)) return;
    const go = $("#tkGo"); go.disabled = true; go.textContent = "Placing…";
    try {
      const o = await abFetch("/api/broker/order", { ticket_id: t.ticket_id, qty: q, order_type: mk ? "MARKET" : "LIMIT", price: p });
      box.innerHTML = `<div class="sm-ring ok">✓</div><h3>Order placed</h3><p class="sm-sub">Alice Blue order <b>${esc(o.id)}</b>: BUY ${o.qty} ${esc(o.symbol)}. The stop-loss goes in automatically when it fills.</p>
        <div class="ab-btns"><button class="btn" data-x="1">Close</button><button class="btn primary" data-panel="1">Follow it</button></div>`;
      box.onclick = (ev) => { if (ev.target.closest("[data-x]")) $("#abTicket").hidden = true; if (ev.target.closest("[data-panel]")) { $("#abTicket").hidden = true; openAbPanel(); } };
      abStatus();
    } catch (err) { $("#tkErr").textContent = err.message; go.textContent = "Place BUY order"; }
  };
}

// ---------- Ask Claude: take this intraday trade or not? (drawer, on click only) ----------
const aiAns = new Map();  // symbol|signal|since -> answer, for this page
function renderAiAsk(sym, x) {
  const box = $("#dAi");
  if (!box) return;
  if (state.mode !== "intraday" || state.replay || !x.score || x.sl == null) { box.innerHTML = ""; return; }
  const k = `${sym}|${x.signal}|${x.since}`;
  const on = state.data && state.data.ai_review;
  const done = aiAns.get(k);
  if (done) return renderAiAnswer(box, done, sym, x);
  box.dataset.sym = sym;
  box.innerHTML = `<div class="ai-ask"><button class="btn ai-btn" id="aiGo" ${on ? "" : "disabled"}><span class="ai-ic">✦</span> Ask Claude: should I take this ${x.score > 0 ? "buy" : "sell"}?</button>
    <small class="muted">${on ? "Claude checks the setup, Nifty, the time of day and the last 2 hours of candles against what has worked in the backtest. About 5 US cents a check." : "Off: add <b>ANTHROPIC_API_KEY</b> on Render to turn on Claude's analysis."}</small></div>`;
  if (!on) return;
  $("#aiGo").onclick = async () => {
    box.innerHTML = `<div class="ai-card busy"><div class="spinner"></div><div><b>Claude is analysing ${esc(sym)}…</b><small>Usually 10–30 seconds.</small></div></div>`;
    let out;
    try {
      const r = await fetch("/api/ai/review", { method: "POST", headers: { "Content-Type": "application/json", "X-Sowmax": "1" }, body: JSON.stringify({ symbol: sym, universe: state.universe }) });
      out = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
    } catch (e) { out = { error: "Couldn't reach the server." }; }
    if (out.verdict) aiAns.set(k, out);
    if ($("#dSym").textContent !== sym) return;  // the drawer moved on to another stock
    renderAiAnswer(box, out, sym, x);
  };
}
function renderAiAnswer(box, a, sym, x) {
  if (a.error) {
    box.innerHTML = `<div class="ai-card err"><b>Claude couldn't answer</b><small>${esc(a.error)}</small><button class="btn" id="aiAgain">Try again</button></div>`;
    $("#aiAgain").onclick = () => { aiAns.delete(`${sym}|${x.signal}|${x.since}`); renderAiAsk(sym, x); };
    return;
  }
  const V = { TAKE: ["take", "✓ TAKE"], WAIT: ["wait", "⏳ WAIT"], SKIP: ["skip", "✕ SKIP"] }[a.verdict];
  const li = (xs) => (xs || []).map((t) => `<li>${esc(t)}</li>`).join("");
  box.innerHTML = `<div class="ai-card v-${V[0]}">
    <div class="ai-top"><span class="ai-verdict">${V[1]}</span><span class="ai-conf">${esc(a.confidence)} confidence</span><span class="muted ai-meta">Claude · ${esc(a.at || "")}${a.cached ? " · saved answer" : ""}</span></div>
    <p class="ai-head">${esc(a.headline)}</p>
    <div class="ai-cols"><div><h5 class="up">For</h5><ul>${li(a.reasons_for)}</ul></div><div><h5 class="down">Against</h5><ul>${li(a.reasons_against)}</ul></div></div>
    <p class="ai-plan"><b>${a.verdict === "TAKE" ? "How" : a.verdict === "WAIT" ? "Wait for" : "Would change if"}:</b> ${esc(a.plan)}</p>
    <p class="ai-watch"><b>Watch:</b> ${esc(a.watch)}</p>
    <small class="muted">An AI opinion from the scanner's data only (no news). Not investment advice: you decide, and always use the stop.</small>
  </div>`;
}

function ioBuySpec(d, r) {
  const per = r.plan.entry - r.plan.sl;
  const lots = Math.max(1, Math.floor((size.cap * size.risk) / 100 / (per * d.lot)));
  return { kind: "option", key: d.key, type: r.kind, strike: r.strike, expiry: d.expiry, entry: r.plan.entry, stop: r.plan.sl,
           target: r.plan.t1, qty: lots * d.lot, label: `${d.key} ${r.strike} ${r.kind}` };
}

// ---------- misc ----------
function setAuto() {
  clearInterval(state.timer);
  const sec = { swing: 900, reversal: 900, explode: 900, smc: 120, options: 120, chart: ["1d", "1wk"].includes(ct.tf) ? 300 : 60 }[state.mode] || 60;
  $("#autoLbl").textContent = `Auto ${sec < 120 ? sec + "s" : sec / 60 + "m"}`;
  state.autoSec = sec; state.autoStart = Date.now();  // for "next auto-refresh at …" in the pop-up
  if ($("#auto").checked) state.timer = setInterval(() => (state.mode === "chart" ? loadChartTab(true) : loadBusy ? null : load()), sec * 1000);  // skip if a scan is still running
}

function moveIndicator() {
  const a = $(".mode.active"), ind = $("#modeInd");
  ind.style.width = `${a.offsetWidth}px`;
  ind.style.transform = `translateX(${a.offsetLeft - 5}px)`;
}

// ---------- Options Strategy (NIFTY) ----------
const os_ = { data: null, ai: null, aiBusy: false, tm: null, days: [] };  // tm: {date, time} = time machine
const INR = (v, d = 0) => (v == null ? "—" : "₹" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }));
const PTS = (v) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });

async function loadStrategy(force = false) {
  const btn = $("#refresh");
  btn.disabled = true; btn.querySelector("span").textContent = "Loading…";
  try {
    const want = os_.tm ? `${os_.tm.date} ${os_.tm.time}` : "";
    const r = await fetch(os_.tm ? `/api/strategy?date=${os_.tm.date}&time=${os_.tm.time}` : "/api/strategy");
    if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); return; }
    const d = await r.json();
    if (d.tm_days) os_.days = d.tm_days;
    if (!r.ok || d.error) { renderOsTm(); throw new Error(d.error || `HTTP ${r.status}`); }
    if (state.mode !== "options" || want !== (os_.tm ? `${os_.tm.date} ${os_.tm.time}` : "")) return;  // changed meanwhile
    const sameIdea = os_.data && aiKey(os_.data) === aiKey(d);
    os_.data = d;
    if (!sameIdea) os_.ai = null;
    state.market = d.market;
    renderHeader({ indices: d.bar || [], market: d.market });
    renderClosedNote();
    renderOsTm();
    renderStrategy();
    ptRefresh();
    $("#foot").textContent = `Options Strategy · ${d.source === "live" ? "live premiums from " + (FEED_TXT[d.feed] || d.feed) : "premiums estimated (Black-Scholes, India VIX)"} · updated ${new Date().toLocaleTimeString("en-IN")}`;
    if (d.ai && !os_.ai && !d.replay) loadStrategyAi();
  } catch (e) {
    $("#osBody").innerHTML = `<div class="card os-err">Couldn't build a strategy: ${esc(e.message)}. Press <b>Refresh</b> to try again.</div>`;
    $("#foot").textContent = `Options Strategy failed: ${e.message}`;
  } finally {
    btn.disabled = false; btn.querySelector("span").textContent = "Refresh";
  }
}

let osPhone = window.innerWidth < 560;
window.addEventListener("resize", () => {
  const ph = window.innerWidth < 560;
  if (ph !== osPhone && state.mode === "options" && os_.data) { osPhone = ph; renderStrategy(); }
});

function aiKey(d) { return d.expiry + d.strategy.id + d.legs.map((l) => l.action + l.strike + l.kind).join(","); }

async function loadStrategyAi() {
  if (os_.aiBusy) return;
  os_.aiBusy = true; os_.ai = { busy: true }; renderAiBox();
  try {
    const r = await fetch("/api/strategy/ai", { method: "POST" });
    os_.ai = await r.json();
  } catch (e) {
    os_.ai = { error: `Couldn't reach the server (${e.message}).` };
  } finally {
    os_.aiBusy = false; renderAiBox();
  }
}

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

function renderAiBox() {
  const box = $("#osAi"); if (!box) return;
  const d = os_.data, a = os_.ai;
  let body;
  if (d.replay) body = `<p class="muted">The AI explanation is written for the live plan only. Press <b>● Live</b> above to see it.</p>`;
  else if (!d.ai) body = `<p class="muted">AI write-up is off. Add <code>ANTHROPIC_API_KEY</code> in the Render environment to turn it on. The strategy and numbers above work without it.</p>`;
  else if (!a || a.busy) body = `<p class="os-ai-wait"><span class="spin"></span> Claude is writing the explanation…</p>`;
  else if (a.error) body = `<p class="muted">${esc(a.error)}</p><button class="btn ghost sm" id="osAiRetry">Try again</button>`;
  else body = a.text.split(/\n\s*\n|\n(?=[A-Z][a-z ]+:)/).filter((p) => p.trim()).map((p) => {
    const m = p.trim().match(/^([A-Z][A-Za-z ]{2,20}):\s*(.*)$/s);
    return m ? `<p><b>${esc(m[1])}:</b> ${esc(m[2])}</p>` : `<p>${esc(p.trim())}</p>`;
  }).join("");
  box.innerHTML = `<h3>✦ AI explanation</h3>${body}${a && a.text ? `<small class="muted">Written by Claude from the numbers on this page. Not investment advice.</small>` : ""}`;
  const rb = $("#osAiRetry"); if (rb) rb.onclick = () => { os_.ai = null; loadStrategyAi(); };
}

function payoffSvg(p, lot) {
  // On phones draw on a narrower canvas so the labels come out bigger when it is scaled to the screen
  const phone = window.innerWidth < 560;
  const W = phone ? 380 : 640, H = phone ? 250 : 260, L = phone ? 52 : 58, R = 10, T = 14, B = 30;
  const xs = p.S, ys = p.expiry.concat(p.today);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const x = (v) => L + (v - xs[0]) / (xs[xs.length - 1] - xs[0]) * (W - L - R);
  const y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  const path = (arr) => arr.map((v, i) => `${i ? "L" : "M"}${x(xs[i]).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const zero = y(0);
  // profit / loss fills under the expiry line
  const area = `${path(p.expiry)}L${x(xs[xs.length - 1]).toFixed(1)},${zero.toFixed(1)}L${x(xs[0]).toFixed(1)},${zero.toFixed(1)}Z`;
  const ticks = [];
  const step = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4)));
  const st = [1, 2, 5, 10].map((m) => m * step).find((s) => (hi - lo) / s <= 6) || step * 10;
  for (let v = Math.ceil(lo / st) * st; v <= hi; v += st) ticks.push(v);
  const xt = [];
  const span = xs[xs.length - 1] - xs[0];
  const xst = phone ? (span > 2000 ? 1000 : span > 1000 ? 400 : 200) : span > 1500 ? 500 : 200;
  for (let v = Math.ceil(xs[0] / xst) * xst; v <= xs[xs.length - 1]; v += xst) xt.push(v);
  return `<svg class="os-pay" viewBox="0 0 ${W} ${H}" role="img" aria-label="Payoff chart">
    <defs><clipPath id="osUp"><rect x="0" y="0" width="${W}" height="${zero}"/></clipPath><clipPath id="osDn"><rect x="0" y="${zero}" width="${W}" height="${H}"/></clipPath></defs>
    <rect x="${x(p.range[0])}" y="${T}" width="${x(p.range[1]) - x(p.range[0])}" height="${H - T - B}" class="os-band"/>
    ${ticks.map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="os-grid"/><text x="${L - 6}" y="${y(v) + 4}" class="os-tick" text-anchor="end">${v >= 0 ? "" : "−"}₹${Math.abs(v).toLocaleString("en-IN")}</text>`).join("")}
    ${xt.map((v) => `<text x="${x(v)}" y="${H - 10}" class="os-tick" text-anchor="middle">${PTS(v)}</text>`).join("")}
    <path d="${area}" class="os-fill-up" clip-path="url(#osUp)"/><path d="${area}" class="os-fill-dn" clip-path="url(#osDn)"/>
    <line x1="${L}" x2="${W - R}" y1="${zero}" y2="${zero}" class="os-zero"/>
    <path d="${path(p.today)}" class="os-today"/>
    <path d="${path(p.expiry)}" class="os-exp"/>
    <line x1="${x(p.spot)}" x2="${x(p.spot)}" y1="${T}" y2="${H - B}" class="os-spot"/>
    <text x="${x(p.spot) + 4}" y="${T + 10}" class="os-tick os-spot-t">Nifty ${PTS(p.spot)}</text>
  </svg>`;
}

function renderStrategy() {
  const d = os_.data; if (!d) return;
  const v = d.view, s = d.strategy, n = d.numbers, ex = d.exit;
  const bull = v.bias >= 15, bear = v.bias <= -15;
  const tone = bull ? "up" : bear ? "down" : "neu";
  const exp = new Date(d.expiry + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  const credit = s.side === "credit";
  const pos = (v.bias + 100) / 2;
  const legs = d.legs.map((l) => `<tr><td><span class="os-act ${l.action === "BUY" ? "buy" : "sell"}">${l.action}</span></td>
      <td class="mono">${l.symbol}</td><td class="mono num">${INR(l.premium, 2)}${l.live ? ` <i class="os-live" title="Live premium">●</i>` : ""}</td><td class="mono num muted os-iv">${l.iv}%</td></tr>`).join("");
  const rr = n.rr == null ? (n.max_profit == null ? "Open-ended" : "—") : credit ? `1 : ${(1 / n.rr).toFixed(2)}` : `1 : ${n.rr.toFixed(2)}`;
  const rrNote = credit ? "risk : reward is shown as reward 1 for risk x — credit trades win more often but risk more" : "risk 1 for reward x";
  $("#osBody").innerHTML = `${d.outcome ? outcomeCard(d) : ""}
  <div class="os-grid">
    <div class="os-left">
      <div class="card os-reco t-${tone}">
        ${d.replay ? `<div class="os-asat">⏱ Plan as at <b>${d.replay.time}</b> on <b>${DAY_FMT(d.replay.date)}</b> · Nifty ${PTS(d.spot)}</div>` : ""}
        <div class="os-view"><span class="os-pill ${tone}">${v.label}</span><span class="muted">Market score ${v.bias > 0 ? "+" : ""}${v.bias}</span></div>
        <div class="os-meter"><i style="left:${pos}%"></i></div>
        <h2 class="os-name">${s.name} <small class="os-side ${s.side}">${credit ? "Credit · you receive" : "Debit · you pay"}</small></h2>
        <p class="os-how">${s.how}</p>
        <p class="os-why">${s.reason}</p>
        <table class="os-legs"><thead><tr><th></th><th>Contract</th><th class="num">Premium</th><th class="num os-iv">IV</th></tr></thead><tbody>${legs}</tbody></table>
        <div class="os-src muted">${d.source === "live" ? "● Live premiums" : "Estimated premiums (no live option feed) — check live prices in your broker"} · Expiry ${exp} (${d.days_to_expiry} day${d.days_to_expiry === 1 ? "" : "s"}, ${+d.sessions_left.toFixed(1)} trading session${d.sessions_left === 1 ? "" : "s"} left) · Lot ${d.lot}</div>
        ${d.replay ? `<p class="muted os-paper-off">Paper trading is for the live plan. Premiums above are modelled for that time (Black-Scholes, India VIX then).</p>` : `<div class="os-paper-add">
          <label>Lots <input type="number" id="osLots" min="1" max="50" step="1" value="${ptLots()}"></label>
          <button class="btn primary sm" id="osPaperBtn" type="button">📝 Paper trade this</button>
          <span class="muted" id="osPaperMsg"></span>
        </div>`}
      </div>
      <div class="card os-nums">
        <h3>Risk and reward · per lot (${d.lot} qty)</h3>
        <div class="os-kpis">
          <div><span>${credit ? "Credit received" : "Debit paid"}</span><b>${INR(Math.abs(n.net_lot))}</b><small>${INR(Math.abs(n.net), 2)} × ${d.lot}</small></div>
          <div class="up"><span>Max profit</span><b>${n.max_profit_lot == null ? "Unlimited" : INR(n.max_profit_lot)}</b><small>${n.max_profit == null ? "on a big move" : "at expiry"}</small></div>
          <div class="down"><span>Max loss</span><b>${INR(n.max_loss_lot)}</b><small>capped by the hedge</small></div>
          <div><span>Max reward : max risk</span><b>${n.rr == null ? rr : n.rr.toFixed(2) + "×"}</b><small>${n.rr == null ? "best case vs worst case" : credit ? "best vs worst case at expiry · credit trades win more often" : "best vs worst case at expiry"}</small></div>
          <div><span>Chance of profit</span><b>${n.pop}%</b><small>at expiry (from IV)</small></div>
          <div><span>Breakeven${n.breakevens.length > 1 ? "s" : ""}</span><b class="mono">${n.breakevens.map(PTS).join(" / ") || "—"}</b><small>Nifty at expiry</small></div>
        </div>
      </div>
      <div class="card os-exit">
        <h3>Trade plan</h3>
        <ul>
          <li><b class="up">Target</b><span>${ex.target}</span></li>
          <li><b class="down">Stop</b><span>${ex.stop}</span></li>
          <li><b>Time</b><span>${ex.time}</span></li>
        </ul>
        <p class="muted os-rrline">Planned target : stop = ${(ex.target_lot / ex.stop_lot).toFixed(2)}× — risk ${INR(ex.stop_lot)} to make ${INR(ex.target_lot)} per lot, exiting at the target or stop above (not the max reward : max risk, which assumes holding to expiry).</p>
      </div>
    </div>
    <div class="os-right">
      <div class="card os-chart">
        <h3>Payoff per lot</h3>
        <div class="os-legend"><span><i class="l-exp"></i>At expiry</span><span><i class="l-today"></i>Today</span><span><i class="l-band"></i>Expected range ±${PTS(v.expected_move)} pts</span></div>
        ${payoffSvg(d.payoff, d.lot)}
      </div>
      <div class="card os-ai" id="osAi"></div>
      <div class="card os-why-card">
        <h3>Why the engine chose this</h3>
        <ul class="os-checks">
          ${v.checks.map((c) => `<li><span class="${c.pts > 0 ? "up" : c.pts < 0 ? "down" : "muted"}">${c.pts > 0 ? "+" : ""}${c.pts}</span><b>${c.label}</b><small>${c.detail}</small></li>`).join("")}
          <li><span class="${v.magic > 0 ? "up" : v.magic < 0 ? "down" : "muted"}">${v.magic > 0 ? "+" : ""}${v.magic}</span><b>Magic score (intraday)</b><small>40% of the market score; daily trend ${v.daily > 0 ? "+" : ""}${v.daily} is 60%</small></li>
          <li><span class="muted">${v.vix}</span><b>India VIX</b><small>${v.iv_regime} · ${v.vix_pct}th percentile of the last year</small></li>
        </ul>
        <p class="muted os-rules">Strongly bullish → Bull Call Spread (Bull Put if VIX is high) · Bullish → Bull Put Spread · Neutral → Iron Condor (Long Strangle if VIX is low and the range is tightening) · Bearish → Bear Call Spread · Strongly bearish → Bear Put Spread (Bear Call if VIX is high).</p>
      </div>
    </div>
  </div>
  <div class="card os-paper" id="osPaper"></div>`;
  renderAiBox();
  if ($("#osPaperBtn")) $("#osPaperBtn").onclick = ptAdd;
  if ($("#osLots")) $("#osLots").onchange = (e) => { try { localStorage.setItem("paperLots", String(ptLotsFrom(e.target.value))); } catch {} };
  ptRender();
}

// ---------- Paper trades (stored in this browser only) ----------
const PT_KEY = "paperTrades";
const pt = { vals: {}, spot: null, asOf: null, busy: false, err: null };

function ptAll() { try { return JSON.parse(localStorage.getItem(PT_KEY) || "[]"); } catch { return []; } }
function ptSave(list) { try { localStorage.setItem(PT_KEY, JSON.stringify(list)); } catch {} }
function ptLotsFrom(v) { return Math.min(50, Math.max(1, Math.round(+v || 1))); }
function ptLots() { try { return ptLotsFrom(localStorage.getItem("paperLots") || 1); } catch { return 1; } }
const ptQty = (l) => (l.action === "BUY" ? 1 : -1);
// P&L per unit of the underlying (₹ per share of the lot) at the given leg premiums
const ptUnit = (t, prem) => t.legs.reduce((a, l, i) => a + ptQty(l) * (prem[i] - l.entry), 0);
const ptLegTxt = (t) => t.legs.map((l) => `${l.action === "BUY" ? "B" : "S"} ${l.strike} ${l.kind}`).join(" / ");
const ptDate = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

function ptAdd() {
  const d = os_.data; if (!d) return;
  const lots = ptLotsFrom($("#osLots").value);
  const list = ptAll();
  if (list.filter((t) => t.status === "open").length >= 50) { $("#osPaperMsg").textContent = "Limit: 50 open paper trades."; return; }
  const t = {
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    opened: new Date().toISOString(), name: d.strategy.name, side: d.strategy.side,
    expiry: d.expiry, lot: d.lot, lots, spot: d.spot, source: d.source,
    legs: d.legs.map((l) => ({ action: l.action, kind: l.kind, strike: l.strike, entry: l.premium })),
    target_lot: d.exit.target_lot, stop_lot: d.exit.stop_lot,
    max_profit_lot: d.numbers.max_profit_lot, max_loss_lot: d.numbers.max_loss_lot,
    status: "open",
  };
  list.unshift(t); ptSave(list);
  $("#osPaperMsg").textContent = `Added: ${lots} lot${lots > 1 ? "s" : ""} of ${t.name}.`;
  pt.vals[t.id] = { legs: t.legs.map((l) => l.entry), live: d.source === "live", settled: false };
  ptRender();
  $("#osPaper").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function ptClose(t, prem, reason, spot, time) {
  const unit = ptUnit(t, prem);
  t.status = "closed";
  t.exit = { time: time || new Date().toISOString(), reason, legs: prem, spot, pnl: Math.round(unit * t.lot * t.lots) };
}

async function ptRefresh() {
  const open = ptAll().filter((t) => t.status === "open");
  if (!open.length || pt.busy) { ptRender(); return; }
  pt.busy = true;
  try {
    const r = await fetch("/api/strategy/value", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trades: open.map((t) => ({ id: t.id, expiry: t.expiry, legs: t.legs })) }),
    });
    const d = await r.json();
    if (!r.ok || d.error) throw new Error(d.error || `HTTP ${r.status}`);
    pt.spot = d.spot; pt.asOf = d.as_of; pt.err = null;
    Object.assign(pt.vals, d.trades);
    // Auto-close: expiry settles at Nifty's close; otherwise the plan's target / stop (checked at each refresh)
    const list = ptAll();
    let changed = false;
    for (const t of list) {
      const v = d.trades[t.id];
      if (t.status !== "open" || !v) continue;
      const perLot = ptUnit(t, v.legs) * t.lot;
      if (v.settled) { ptClose(t, v.legs, `Expired · Nifty ${PTS(v.settle)}`, v.settle, `${t.expiry}T15:30:00+05:30`); changed = true; }
      else if (t.target_lot && perLot >= t.target_lot) { ptClose(t, v.legs, "Target hit", d.spot); changed = true; }
      else if (t.stop_lot && perLot <= -t.stop_lot) { ptClose(t, v.legs, "Stop hit", d.spot); changed = true; }
    }
    if (changed) ptSave(list);
  } catch (e) {
    pt.err = e.message;
  } finally {
    pt.busy = false; ptRender();
  }
}

function ptAct(e) {
  const b = e.target.closest("[data-pt]"); if (!b) return;
  const list = ptAll(), t = list.find((x) => x.id === b.dataset.id); 
  if (b.dataset.pt === "clear") {
    if (!confirm("Remove all closed paper trades?")) return;
    ptSave(list.filter((x) => x.status === "open")); ptRender(); return;
  }
  if (!t) return;
  if (b.dataset.pt === "close") {
    const v = pt.vals[t.id];
    if (!v) { alert("Prices aren't loaded yet. Press Refresh and try again."); return; }
    ptClose(t, v.legs, "Closed by you", pt.spot);
    ptSave(list); ptRender();
  } else if (b.dataset.pt === "del") {
    if (!confirm(`Delete this paper trade (${t.name}, ${ptDate(t.opened)})?`)) return;
    ptSave(list.filter((x) => x.id !== t.id)); delete pt.vals[t.id]; ptRender();
  }
}

function ptRender() {
  const box = $("#osPaper"); if (!box) return;
  const list = ptAll();
  const money = (v) => `<b class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : v < 0 ? "−" : ""}${INR(Math.abs(v))}</b>`;
  let openPnl = 0, realised = 0, wins = 0, closed = 0;
  const rows = list.map((t) => {
    const entryLot = ptUnit(t, t.legs.map(() => 0)) * t.lot;  // >0 credit received, <0 debit paid
    const entryTxt = `${entryLot >= 0 ? "Credit" : "Debit"} ${INR(Math.abs(entryLot * t.lots))}`;
    let pnl = null, now = "—", status;
    if (t.status === "open") {
      const v = pt.vals[t.id];
      if (v) {
        pnl = Math.round(ptUnit(t, v.legs) * t.lot * t.lots); openPnl += pnl;
        now = (v.live ? '<i class="os-live" title="Live premiums">●</i> ' : "") + INR(Math.abs(t.legs.reduce((a, l, i) => a + ptQty(l) * v.legs[i], 0)), 2);
      }
      status = `<span class="pt-st open">Open</span><small>Target +${INR(t.target_lot * t.lots)} · Stop −${INR(t.stop_lot * t.lots)}</small>`;
    } else {
      pnl = t.exit.pnl; realised += pnl; closed++; if (pnl > 0) wins++;
      now = INR(Math.abs(t.legs.reduce((a, l, i) => a + ptQty(l) * t.exit.legs[i], 0)), 2);
      const cls = /Target/.test(t.exit.reason) ? "win" : /Stop/.test(t.exit.reason) ? "loss" : "done";
      status = `<span class="pt-st ${cls}">${esc(t.exit.reason)}</span><small>${ptDate(t.exit.time)}</small>`;
    }
    const pct = pnl != null && t.max_loss_lot ? ` <small>${(pnl / (t.max_loss_lot * t.lots) * 100).toFixed(0)}% of risk</small>` : "";
    return `<tr class="${t.status}">
      <td><b>${esc(t.name)}</b><small class="mono">${ptLegTxt(t)}</small></td>
      <td data-l="Opened">${ptDate(t.opened)}<small>Nifty ${PTS(t.spot)}</small></td>
      <td data-l="Expiry">${new Date(t.expiry + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</td>
      <td class="num" data-l="Lots">${t.lots}</td>
      <td class="num" data-l="Entry">${entryTxt}<small>${INR(Math.abs(entryLot / t.lot), 2)} / unit</small></td>
      <td class="num mono" data-l="Now / exit">${now}</td>
      <td class="num" data-l="P&amp;L">${pnl == null ? "—" : money(pnl)}${pct}</td>
      <td data-l="Status">${status}</td>
      <td class="pt-btns">${t.status === "open" ? `<button class="btn sm" data-pt="close" data-id="${t.id}">Close</button>` : ""}<button class="btn sm ghost" data-pt="del" data-id="${t.id}" title="Delete">✕</button></td>
    </tr>`;
  }).join("");
  const nOpen = list.filter((t) => t.status === "open").length;
  box.innerHTML = `
    <div class="pt-head">
      <h3>📝 Paper trades</h3>
      <div class="pt-sum">
        <span>Open <b>${nOpen}</b></span>
        <span>Open P&amp;L ${money(Math.round(openPnl))}</span>
        <span>Booked P&amp;L ${money(Math.round(realised))}</span>
        <span>Win rate <b>${closed ? Math.round(wins / closed * 100) + "%" : "—"}</b> <small class="muted">(${wins}/${closed})</small></span>
        ${closed ? `<button class="btn sm ghost" data-pt="clear">Clear closed</button>` : ""}
      </div>
    </div>
    ${list.length ? `<div class="pt-wrap"><table class="pt-table"><thead><tr><th>Strategy</th><th>Opened</th><th>Expiry</th><th class="num">Lots</th><th class="num">Entry</th><th class="num">Now / exit</th><th class="num">P&amp;L</th><th>Status</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<p class="muted pt-empty">No paper trades yet. Press <b>📝 Paper trade this</b> on the strategy above to practise it without real money.</p>`}
    <p class="muted pt-note">Saved in this browser only (not on the server, not on your other devices). Prices: ${pt.asOf ? `Nifty ${PTS(pt.spot)} at ${pt.asOf}, ` : ""}${os_.data && os_.data.source === "live" ? "live premiums" : "estimated premiums (Black-Scholes)"}. Target and stop are checked each time this page refreshes (turn on Auto to keep checking); at expiry a trade settles at Nifty's close.${pt.err ? ` <span class="down">Couldn't update prices: ${esc(pt.err)}</span>` : ""}</p>`;
  box.onclick = ptAct;
}

// ---------- Options Strategy time machine ----------
function osTmSet(tm) {
  os_.tm = tm; os_.ai = null;
  const u = new URL(location.href);
  if (tm) { u.searchParams.set("date", tm.date); u.searchParams.set("at", tm.time); }
  else { u.searchParams.delete("date"); u.searchParams.delete("at"); }
  history.replaceState(null, "", u);
  renderOsTm(); renderClosedNote();
  loadStrategy();
}

function renderOsTm() {
  const box = $("#osTm"); if (!box) return;
  const days = os_.days || [], tm = os_.tm;
  const open = state.market && state.market.status === "open";
  const day = tm ? tm.date : days[0] || istToday();
  const upto = open && day === istToday() ? istSlot() : "99:99";  // today: only times that have passed
  const times = TM_TIMES.filter((t) => t <= upto);
  const quick = ["09:30", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00"].filter((t) => t <= upto);
  box.innerHTML = `
    <div class="os-tm-row">
      <span class="os-tm-t">⏱ Time machine</span>
      <button class="chip ${tm ? "" : "on"}" data-live="1">● Live</button>
      <select id="osTmDay" aria-label="Day">${days.map((x) => `<option value="${x}" ${x === day ? "selected" : ""}>${DAY_FMT(x)}</option>`).join("")}</select>
      <select id="osTmTime" aria-label="Time"><option value="">Time…</option>${times.map((t) => `<option ${tm && tm.time === t ? "selected" : ""}>${t}</option>`).join("")}</select>
      <span class="os-tm-q">${quick.map((t) => `<button class="chip ${tm && tm.time === t ? "on" : ""}" data-t="${t}">${t}</button>`).join("")}</span>
    </div>
    <p class="muted os-tm-hint">${tm ? `Showing the plan the engine would have made at <b>${tm.time}</b> on <b>${DAY_FMT(tm.date)}</b>, and what happened if you took it.` : "Pick a day and time to see the plan the engine would have made then, and whether it ended in profit or loss."}</p>`;
  box.onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.live) return osTmSet(null);
    if (b.dataset.t) osTmSet({ date: $("#osTmDay").value || day, time: b.dataset.t });
  };
  $("#osTmTime").onchange = (e) => { if (e.target.value) osTmSet({ date: $("#osTmDay").value, time: e.target.value }); };
  $("#osTmDay").onchange = (e) => {
    const t = (tm && tm.time) || "09:30";
    osTmSet({ date: e.target.value, time: t });
  };
}

function outcomeCard(d) {
  const o = d.outcome, lot = d.lot;
  const cls = { target: "win", stop: "loss", time: "done", open: "open", none: "done" }[o.state] || "done";
  const money = (v) => `<b class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : v < 0 ? "−" : ""}${INR(Math.abs(v))}</b>`;
  const verdict = o.state === "none" ? "" : o.pnl_lot > 0 ? "in profit" : o.pnl_lot < 0 ? "in loss" : "flat";
  const when = o.state === "open" ? `as of ${o.time}` : o.time ? `at ${o.time}` : "";
  return `<div class="card os-out ${cls}">
    <h3>If you took this at ${d.replay.time} on ${DAY_FMT(d.replay.date)}</h3>
    <div class="os-out-top">
      <span class="pt-st ${cls}">${esc(o.label)}</span>
      ${o.state === "none" ? "" : `<span class="os-out-pl">${money(o.pnl_lot)} <small>per lot ${when}</small></span>`}
    </div>
    ${o.state === "none" ? `<p class="muted">${esc(o.label)}.</p>` : `<div class="os-out-grid"><div>
    <p class="os-out-say">You would be <b class="${o.pnl_lot > 0 ? "up" : o.pnl_lot < 0 ? "down" : ""}">${verdict}</b>${o.state === "open" ? " (trade still open)" : ""}: ${money(o.pnl_lot)} per lot (${lot} qty) · Nifty ${PTS(o.spot)}.</p>
    <div class="os-out-kv"><span>Best seen ${money(o.best_lot)}</span><span>Worst seen ${money(o.worst_lot)}</span><span>Target +${INR(o.target_lot)} · Stop −${INR(o.stop_lot)}</span></div>
    </div>${outcomeSvg(o)}</div>`}
    <small class="muted">Premiums re-modelled on each 5-minute close (Black-Scholes, India VIX at that time). Target and stop are checked on 5-minute closes; open trades are closed at 15:15 the day before expiry. Real fills, slippage and costs will differ.</small>
  </div>`;
}

function outcomeSvg(o) {
  const p = o.path; if (!p || p.length < 2) return "";
  const phone = window.innerWidth < 560;
  const W = phone ? 360 : 600, H = phone ? 170 : 150, L = 8, R = 8, T = 10, B = 18;
  const ys = p.map((x) => x.pnl).concat([o.target_lot, -o.stop_lot, 0]);
  let lo = Math.min(...ys), hi = Math.max(...ys); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const x = (i) => L + i / (p.length - 1) * (W - L - R);
  const y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  const line = p.map((pt, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(pt.pnl).toFixed(1)}`).join("");
  const lvl = (v, c, t) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="${c}"/><text x="${W - R - 2}" y="${y(v) - 3}" text-anchor="end" class="os-tick">${t}</text>`;
  return `<svg class="os-out-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="P&L path">
    ${lvl(o.target_lot, "os-lv-t", "Target")}${lvl(-o.stop_lot, "os-lv-s", "Stop")}${lvl(0, "os-zero", "")}
    <path d="${line}" class="os-out-line ${o.pnl_lot >= 0 ? "pos" : "neg"}"/>
    <text x="${L}" y="${H - 4}" class="os-tick">${p[0].t}</text><text x="${W - R}" y="${H - 4}" text-anchor="end" class="os-tick">${p[p.length - 1].t}</text>
  </svg>`;
}

function tickClock() {
  $("#clock").textContent = new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) + " IST";
}

function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("theme", t); } catch {}
  if (state.data) renderHeader(state.data);
  if (state.mode === "magic" && mg.data) renderMagicDetail(mg.data);
  drawIx(true);  // chart colours come from the theme
  if ($("#drawer").classList.contains("open")) openDrawer($("#dSym").textContent);
}

function setMode(mode) {
  state.mode = mode;
  $$(".mode").forEach((x) => x.classList.toggle("active", x.dataset.mode === (["reversal", "explode"].includes(mode) ? "swing" : mode)));
  $("#swingSub").hidden = !["swing", "reversal", "explode"].includes(mode);
  renderSwingNote();
  $("#smcSub").hidden = mode !== "smc";
  if (mode === "smc") renderSmcSub();
  // Chart tab has its own controls: hide Scan now / Auto there; Magic's button just refreshes
  $("#refresh").hidden = mode === "chart";
  $(".actions .toggle").hidden = mode === "chart";
  $("#refresh span").textContent = ["magic", "options", "idxopt"].includes(mode) ? "Refresh" : "Scan now";
  renderClosedNote();
  $$("#swingSub [data-m]").forEach((x) => x.classList.toggle("on", x.dataset.m === mode));
  const isMagic = mode === "magic", isChart = mode === "chart", isOpt = mode === "options", isIo = mode === "idxopt";
  const noScan = isMagic || isChart || isOpt || isIo;
  $("#idxOpt").hidden = !isIo;
  $("#magic").hidden = !isMagic;
  $("#optStrat").hidden = !isOpt;
  $("#chartTab").hidden = !isChart;
  $("#tm").hidden = mode !== "intraday";
  if (mode !== "intraday") $("#bt").hidden = true;
  if (mode !== "intraday") $("#outlook").hidden = true;
  if (mode !== "intraday") $("#ixChart").hidden = true;
  $("#stats").hidden = noScan;
  $(".board").hidden = noScan;
  $("#universeWrap").hidden = noScan;
  if (noScan) $("#picksWrap").hidden = true;
  moveIndicator();
}

// ---------- events ----------
function bind() {
  $$(".mode").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.mode === state.mode) return;
    setMode(b.dataset.mode);
    state.tags.clear();
    state.sort = { key: "score", dir: -1 };
    setAuto();
    load();
  }));
  $("#ioPick").addEventListener("click", (e) => {
    const b = e.target.closest("[data-k]");
    if (!b || b.dataset.k === io.key) return;
    io.key = b.dataset.k; io.open = null;
    try { localStorage.setItem("ioKey", io.key); } catch {}
    loadIdxOpt();
  });
  $("#ioSide").addEventListener("click", (e) => {
    const b = e.target.closest("[data-f]");
    if (!b) return;
    io.filter = b.dataset.f;
    $$("#ioSide button").forEach((x) => x.classList.toggle("on", x === b));
    renderIdxOpt();
  });
  $("#idxOpt").addEventListener("click", (e) => {
    const b = e.target.closest("[data-io-buy]");
    if (!b || !io.data) return;
    const r = io.data.rows.find((x) => x.symbol === b.dataset.ioBuy);
    if (r) openTicket(ioBuySpec(io.data, r));
  });
  $("#abChip").addEventListener("click", openAbPanel);
  $("#abPanel").addEventListener("click", (e) => { if (e.target.id === "abPanel") closeAbPanel(); });
  $("#abTicket").addEventListener("click", (e) => { if (e.target.id === "abTicket") $("#abTicket").hidden = true; });
  $("#ioList").addEventListener("click", (e) => {
    const tr = e.target.closest("tr.r");
    if (!tr) return;
    io.open = io.open === tr.dataset.s ? null : tr.dataset.s;
    renderIdxOpt();
  });
  $("#smcSub").addEventListener("click", (e) => {
    const b = e.target.closest("[data-e]");
    if (!b || b.dataset.e === smcEngine) return;
    smcEngine = b.dataset.e;
    try { localStorage.setItem("smcEngine", smcEngine); } catch {}
    const u = new URL(location.href);
    if (smcEngine === "lib") u.searchParams.set("engine", "lib"); else u.searchParams.delete("engine");
    history.replaceState(null, "", u);
    renderSmcSub();
    state.tags.clear();
    load();
  });
  $("#swingSub").addEventListener("click", (e) => {
    const b = e.target.closest("[data-m]");
    if (!b || b.dataset.m === state.mode) return;
    setMode(b.dataset.m);
    state.tags.clear();
    state.sort = { key: "score", dir: -1 };
    const u = new URL(location.href); u.searchParams.set("mode", b.dataset.m); history.replaceState(null, "", u);
    setAuto();
    load();
  });
  $("#refresh").addEventListener("click", () => load(true));
  $("#universe").addEventListener("change", (e) => { state.universe = e.target.value; state.tags.clear(); $("#bt").hidden = true; load(); });
  $("#auto").addEventListener("change", setAuto);
  $("#q").addEventListener("input", (e) => { state.q = e.target.value; renderTable(); });
  $("#sigFilter").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    state.sig = b.dataset.f;
    $$("#sigFilter button").forEach((x) => x.classList.toggle("on", x === b));
    renderTable();
  });
  $("#ixPick").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || b.dataset.s === IX.sym) return;
    IX.sym = b.dataset.s;
    try { localStorage.setItem("ixSym", IX.sym); } catch {}
    drawIx(true);
  });
  $("#ixToggle").addEventListener("click", () => {
    IX.open = !IX.open;
    try { localStorage.setItem("ixOpen", IX.open ? "1" : "0"); } catch {}
    drawIx(true);
  });
  $("#tagChips").addEventListener("click", (e) => {
    const b = e.target.closest(".chip"); if (!b) return;
    const t = b.dataset.t;
    state.tags.has(t) ? state.tags.delete(t) : state.tags.add(t);
    b.classList.toggle("on");
    renderTable();
  });
  $("#thead").addEventListener("click", (e) => {
    const th = e.target.closest("th"); if (!th) return;
    const col = colsFor().find((c) => c.k === th.dataset.k);
    if (!col || col.nosort) return;
    state.sort = state.sort.key === col.k ? { key: col.k, dir: -state.sort.dir } : { key: col.k, dir: col.k === "symbol" ? 1 : -1 };
    renderTable();
  });
  $("#tbody").addEventListener("click", (e) => { const tr = e.target.closest("tr"); if (tr) openDrawer(tr.dataset.s); });
  $("#picks").addEventListener("click", (e) => { const p = e.target.closest(".pick"); if (p) openDrawer(p.dataset.s); });
  $("#dClose").addEventListener("click", closeDrawer);
  $("#tfGroup").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    prefs.tf[state.mode] = b.dataset.tf; savePrefs(); redrawFromCache();
  });
  $("#oscGroup").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    prefs.osc = b.dataset.osc; savePrefs(); redrawFromCache();
  });
  $("#indGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".ind"); if (!b) return;
    prefs.ind[b.dataset.ind] = !prefs.ind[b.dataset.ind]; savePrefs(); redrawFromCache();
  });
  $("#fsBtn").addEventListener("click", () => toggleFullscreen());
  $("#mgCards").addEventListener("click", (e) => { const c = e.target.closest(".mg-card"); if (c && c.dataset.k) loadMagicDetail(c.dataset.k); });
  $("#mgIdx").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) loadMagicDetail(b.dataset.k); });
  $("#mgFs").addEventListener("click", () => $("#mgCard").classList.toggle("fs"));
  $("#mgView").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !mg.data) return;
    mg.view = b.dataset.v;
    if (document.body.classList.contains("fullchart")) history.replaceState(null, "", `/?mode=magic&index=${mg.sel}&view=${mg.view}&full=1`);
    $$("#mgView button").forEach((x) => x.classList.toggle("on", x === b));
    renderMagicDetail(mg.data);
  });
  $("#drawerBg").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { if ($("#mgCard").classList.contains("fs")) { $("#mgCard").classList.remove("fs"); return; } closeDrawer(); }
    const typing = document.activeElement && document.activeElement.tagName === "INPUT";
    if (!typing && $("#drawer").classList.contains("open")) {
      const keys = { 1: "1m", 2: "5m", 3: "15m", 4: "30m", 5: "1h", 6: "1d", 7: "1wk" };
      if (keys[e.key]) { prefs.tf[state.mode] = keys[e.key]; savePrefs(); redrawFromCache(); }
      if (e.key === "f" || e.key === "F") toggleFullscreen();
    }
    if (e.key === "/" && document.activeElement !== $("#q")) { e.preventDefault(); $("#q").focus(); }
  });
  $("#themeBtn").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
  window.addEventListener("resize", moveIndicator);
}

async function init() {
  let t = null;
  try { t = localStorage.getItem("theme"); } catch {}
  document.documentElement.dataset.theme = t || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const p = new URLSearchParams(location.search);
  if (p.get("engine")) smcEngine = p.get("engine") === "lib" ? "lib" : "sowmax";  // ?mode=smc&engine=lib
  setMode(["swing", "reversal", "explode", "magic", "smc", "chart", "options", "idxopt"].includes(p.get("mode")) ? p.get("mode") : "intraday");
  if (state.mode === "idxopt" && p.get("index")) io.key = p.get("index").toUpperCase();
  if (state.mode === "idxopt" && p.get("at") && p.get("date")) io.tm = { date: p.get("date"), time: p.get("at") };
  if (state.mode === "chart") ctInit(p);
  if (state.mode === "options" && p.get("at") && p.get("date")) os_.tm = { date: p.get("date"), time: p.get("at") };
  if (state.mode === "intraday" && p.get("at")) state.replay = { date: p.get("date") || "", time: p.get("at") };
  if (p.get("index")) mg.sel = p.get("index").toUpperCase();
  if (p.get("view") === "index") {
    mg.view = "index";
    $$("#mgView button").forEach((x) => x.classList.toggle("on", x.dataset.v === "index"));
  }
  if (p.get("full") === "1" && state.mode === "magic") {
    document.body.classList.add("fullchart");
    $("#auto").checked = true; // the full-tab chart keeps itself fresh
    if (!mg.sel) mg.sel = "NIFTY";
  }
  if (document.fonts) document.fonts.ready.then(moveIndicator);
  tickClock(); setInterval(tickClock, 1000);
  showQuotes($("#quote"), 20000);
  setTimeout(() => document.body.classList.remove("intro"), 2500);  // card entrance animations: first load only  // a new quote every 20 s; click for the next one
  try {
    const u = await (await fetch("/api/universes")).json();
    $("#universe").innerHTML = Object.entries(u).map(([k, n]) => `<option value="${k}">${n}</option>`).join("");
    $("#universe").value = state.universe;
  } catch {}
  bind();
  bindChartTab();
  bindTm();
  bindSize();
  $("#smHide").addEventListener("click", () => { sm.hidden = true; scanModalStop(); });
  setAuto();
  load();
  abStatus().then(() => { if (state.mode === "idxopt" && io.data) renderIdxOpt(); });  // Buy buttons need the trading status
  setInterval(abStatus, 30000);
  if (state.mode === "intraday" && new URLSearchParams(location.search).get("bt")) loadBacktest();  // ?bt=1 opens the backtest  // ?bt=1 opens the backtest
  feedStatus();
}

async function feedStatus() {
  const b = $("#feedChip");
  try {
    const g = (await (await fetch("/api/feed")).json()).groww;
    if (!g.configured) return;  // no broker set up: plain Yahoo, no chip
    b.hidden = false;
    b.classList.toggle("on", g.connected);
    b.classList.toggle("err", !g.connected);
    b.textContent = g.connected ? "Groww live" : "Groww offline";
    b.title = g.connected ? "Live data from Groww" : `Groww login failed, using Yahoo. ${g.error || ""}`;
    setDataNote(g.connected ? "groww" : "yahoo");
  } catch {}
}
init();
