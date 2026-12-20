/* ==========================================================================
   WiMon-CSUCC · front-end core: helpers, navigation, polling, charts, modal/drawer
   Every page polls /api/state and is rendered from the state object.
   ========================================================================== */
"use strict";

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#039;");
const js = (v) => esc(JSON.stringify(v));
const POLL_MS = 4000;

let S = null;            // last /api/state
let page = "overview";
let alTab = "OPEN";
let lastOk = 0;

const PAGES = {
  overview: ["MONITOR", "Overview"],
  alerts: ["MONITOR", "Degradation Alerts"],
  series: ["MONITOR", "Time Series & Records"],
  forecast: ["PREDICT & OPTIMIZE", "Forecasts"],
  placement: ["PREDICT & OPTIMIZE", "Coverage & AP Placement"],
  nodes: ["SENSING NETWORK", "Nodes & Server"],
  buildings: ["SENSING NETWORK", "Site & Floor Plan"],
  ml: ["ANALYTICS", "Machine Learning"],
  status: ["SYSTEM", "System Status"],
  settings: ["SYSTEM", "Settings & Data"],
};
const CAUSE = {
  WEAK_SIGNAL: "Weak signal at serving AP", UPSTREAM: "Upstream / WAN", INTERFERENCE: "Channel interference",
  CONGESTION: "Congestion / high load", UNEXPLAINED: "No single cause",
};
const TRUTH = { AP_OFF: "AP outage / weak signal", CONGESTION: "Congestion", UPSTREAM: "Upstream degradation", INTERFERENCE: "Interference" };
const STATUS = {
  UNVERIFIED: ["outline", "Unverified"], CONFIRMED: ["evil", "Confirmed"], DISMISSED: ["", "Dismissed"], EXPECTED: ["safe", "Expected / known"],
};
const METRICS = {
  rssi_dbm: ["RSSI (dBm)", "dBm", 0, "low"], latency_ms_mean: ["Latency to server (ms)", "ms", 1, "high"],
  latency_inet_ms: ["Latency to internet (ms)", "ms", 1, "high"], packet_loss_pct: ["Packet loss (%)", "%", 2, "high"],
  throughput_local_mbps: ["Wi-Fi throughput (Mbps)", "Mbps", 1, "low"], throughput_internet_mbps: ["Internet throughput (Mbps)", "Mbps", 1, "low"],
  neighbor_count: ["Neighbouring APs", "", 0, "high"],
};
const THR_KEY = { rssi_dbm: "thr_rssi_dbm", latency_ms_mean: "thr_latency_ms", packet_loss_pct: "thr_loss_pct", throughput_local_mbps: "thr_local_mbps", throughput_internet_mbps: "thr_inet_mbps" };
const NODE_COLORS = ["#0a6b3a", "#3f6ad8", "#c77700", "#8a3ab9", "#0b8aa6", "#b5446e"];

/* ------------------------------------------------------------------ helpers */
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const fmtTime = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const fmtShort = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";
const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const n = (v, d = 1) => (v === null || v === undefined || v === "" || isNaN(v)) ? "—" : Number(v).toFixed(d);
const pct = (v, d = 1) => (v === null || v === undefined) ? "—" : (v * 100).toFixed(d) + "%";
function ago(ts) {
  if (!ts) return "never";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return Math.round(s) + "s ago";
  if (s < 3600) return Math.round(s / 60) + "m ago";
  if (s < 86400) return Math.round(s / 3600) + "h ago";
  return Math.round(s / 86400) + "d ago";
}
function dur(sec) {
  if (sec < 3600) return Math.round(sec / 60) + " min";
  if (sec < 86400) return (sec / 3600).toFixed(1) + " h";
  return (sec / 86400).toFixed(1) + " d";
}
const sevBadge = (s) => `<span class="badge sev-${esc(s)}">${esc(s)}</span>`;
const causeBadge = (c) => `<span class="badge cause-${esc(c)}">${esc(CAUSE[c] || c)}</span>`;
function stBadge(v) {
  const [k, t] = STATUS[v] || STATUS.UNVERIFIED;
  return `<span class="badge ${k}">${t}</span>`;
}
const simBadge = (x) => x ? `<span class="badge sim sim-flag">SIMULATED</span>` : "";
function toast(msg, kind = "") {
  const t = document.createElement("div");
  t.className = "toast " + kind;
  t.textContent = msg;
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), 4200);
}
async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData)) {
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  let j = {};
  try { j = await r.json(); } catch (e) { /* non-JSON */ }
  if (!r.ok || j.ok === false) throw new Error(j.error || `Request failed (${r.status})`);
  return j;
}
const post = (path, body) => api(path, { method: "POST", body: body || {} });
const nodeById = (id) => (S?.nodes || []).find((x) => x.node_id === id);
const sensing = () => (S?.nodes || []).filter((x) => x.kind === "NODE");
function field(id, label, value = "", o = {}) {
  const v = value ?? "";
  let input;
  if (o.options) {
    input = `<select id="${id}">${o.options.map((x) => {
      const [val, txt] = Array.isArray(x) ? x : [x, x];
      return `<option value="${esc(val)}" ${String(val) === String(v) ? "selected" : ""}>${esc(txt)}</option>`;
    }).join("")}</select>`;
  } else if (o.textarea) {
    input = `<textarea id="${id}" rows="${o.rows || 2}" placeholder="${esc(o.ph || "")}">${esc(v)}</textarea>`;
  } else {
    input = `<input id="${id}" type="${o.type || "text"}" value="${esc(v)}" placeholder="${esc(o.ph || "")}" ${o.step ? `step="${o.step}"` : ""}>`;
  }
  return `<div class="field ${o.full ? "full" : ""}"><label for="${id}">${esc(label)}</label>${input}${o.hint ? `<div class="hint">${o.hint}</div>` : ""}</div>`;
}
const val = (id) => { const e = $(id); return e ? (e.type === "checkbox" ? e.checked : e.value.trim()) : undefined; };
function kpi(label, value, sub, cls, go, tab) {
  return `<div class="kpi ${cls || ""}" ${go ? `data-go="${go}"` : ""} ${tab ? `data-tab="${tab}"` : ""}><div class="k-label">${label}</div><div class="k-value">${value}</div><div class="k-sub">${esc(sub)}</div></div>`;
}
function bindKpiLinks(root) {
  document.querySelectorAll(`${root} .kpi[data-go]`).forEach((e) => e.addEventListener("click", () => {
    if (e.dataset.tab) alTab = e.dataset.tab;
    openPage(e.dataset.go);
  }));
}
function barRow(label, v, cls, tip, tag, sub, max = 1) {
  const w = v == null ? 0 : Math.max(0, Math.min(1, v / max)) * 100;
  return `<div class="cbar" data-tip="${esc(tip)}"><div class="cbar-name">${label}${tag ? ` <span class="badge accent">${tag}</span>` : ""}${sub ? `<small>${sub}</small>` : ""}</div>
    <div class="cbar-track"><div class="cbar-grid"></div>${v == null ? `<span class="muted small cbar-na">n/a</span>` : `<div class="cbar-fill ${cls}" style="width:${w}%"></div>`}</div>
    <div class="cbar-val">${v == null ? "—" : n(v, 3)}</div></div>`;
}
(() => {   // hover tooltip for bars
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  document.body.appendChild(tip);
  document.addEventListener("mousemove", (e) => {
    const t = e.target.closest?.("[data-tip]");
    if (!t) { tip.style.display = "none"; return; }
    tip.textContent = t.dataset.tip;
    tip.style.display = "block";
    tip.style.left = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = (e.clientY + 14) + "px";
  });
})();

/* ------------------------------------------------------------------ navigation */
function openPage(p) {
  if (!PAGES[p]) p = "overview";
  page = p;
  document.querySelectorAll(".page").forEach((x) => x.classList.toggle("active", x.id === "page-" + p));
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.page === p));
  $("crumb").textContent = PAGES[p][0];
  $("pageTitle").textContent = PAGES[p][1];
  $("rail").classList.remove("open");
  try { history.replaceState(null, "", "#" + p); } catch (e) { /* ignore */ }
  if (S) renderPage(true);
  if (p === "overview" && M.map) setTimeout(() => { M.map.invalidateSize(); }, 120);
  window.scrollTo({ top: 0 });
}
document.querySelectorAll("#nav button").forEach((b) => b.addEventListener("click", () => openPage(b.dataset.page)));
$("railMesh").addEventListener("click", () => openPage("nodes"));
$("railToggle").addEventListener("click", () => $("rail").classList.toggle("open"));

/* ------------------------------------------------------------------ polling */
async function refresh() {
  try {
    S = await api("/api/state");
    lastOk = Date.now();
    renderChrome();
    renderPage(false);
    drawMap();
  } catch (e) {
    $("livePill").className = "live-pill bad";
    $("liveText").textContent = "Backend unreachable";
  }
}
function renderChrome() {
  const k = S.kpi, b = S.system.boot;
  $("livePill").className = "live-pill ok";
  $("liveText").textContent = k.last_sync ? `Live · data ${ago(k.last_sync)}` : "Live · no measurements yet";
  const as = String(S.system.auto_sim || 0), sel = $("autoSim");
  if (document.activeElement !== sel) {
    if (![...sel.options].some((o) => o.value === as)) sel.insertAdjacentHTML("beforeend", `<option value="${as}">Simulation: ${as} s</option>`);
    sel.value = as;
  }
  sel.classList.toggle("on", as !== "0");
  $("navAlerts").textContent = k.open_alerts || "";
  const nodes = sensing();
  $("railMeshCount").textContent = `${k.nodes_online}/${k.nodes_total}`;
  $("railMeshDots").innerHTML = nodes.map((s) => `<i class="${s.status === "ONLINE" ? (s.last_source === "SIMULATED" ? "sim" : "on") : s.status === "OFFLINE" ? "off" : "slot"}" title="${esc(s.node_id)} · ${s.health}"></i>`).join("");
  const bb = $("bootBanner");
  if (b.running) { bb.hidden = false; bb.className = "boot"; bb.innerHTML = `<span class="spin"></span><span><b>Preparing demo data…</b> ${esc(b.step)} <span class="muted">(first start only, ~30 s)</span></span>`; }
  else if (b.error) { bb.hidden = false; bb.className = "boot err"; bb.innerHTML = `<b>Demo data setup failed:</b> ${esc(b.error)}`; }
  else bb.hidden = true;
}
function renderPage(force) {
  ({
    overview: renderOverview, alerts: renderAlerts, series: renderSeriesPage, forecast: renderForecastPage,
    placement: renderPlacementPage, nodes: renderNodes, buildings: renderBuildings, ml: renderML, status: renderStatus,
    settings: renderSettings,
  })[page]?.(force);
}

/* ------------------------------------------------------------------ canvas line chart */
const charts = {};
function niceTimeStep(span) {
  const steps = [300, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];
  return steps.find((s) => span / s <= 8) || 604800;
}
/**
 * drawChart(canvasId, {series:[{name,color,pts:[[t,v]],dash,width}], bands:[{x0,x1,color}], area:[{pts:[[t,lo,hi]],color}],
 *   hlines:[{y,color,label}], vlines:[{x,label}], fmt:(v)=>string, yMin, yMax})
 */
function drawChart(id, o) {
  const cv = $(id);
  if (!cv) return;
  const box = cv.parentElement;
  const dpr = window.devicePixelRatio || 1;
  const W = box.clientWidth, H = box.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const pad = { l: 46, r: 12, t: 10, b: 24 };
  const all = [];
  (o.series || []).forEach((s) => s.pts.forEach((p) => all.push(p)));
  (o.area || []).forEach((a) => a.pts.forEach((p) => { all.push([p[0], p[1]]); all.push([p[0], p[2]]); }));
  if (!all.length) { g.fillStyle = cssVar("--muted"); g.font = "13px " + cssVar("--sans"); g.fillText("No data in this range yet.", pad.l + 8, H / 2); charts[id] = null; return; }
  let x0 = o.xMin ?? Math.min(...all.map((p) => p[0])), x1 = o.xMax ?? Math.max(...all.map((p) => p[0]));
  if (x1 === x0) x1 = x0 + 1;
  let ys = all.map((p) => p[1]).filter((v) => v != null);
  (o.hlines || []).forEach((h) => ys.push(h.y));
  let y0 = o.yMin ?? Math.min(...ys), y1 = o.yMax ?? Math.max(...ys);
  if (y1 === y0) { y1 += 1; y0 -= 1; }
  const m = (y1 - y0) * 0.08; if (o.yMin == null) y0 -= m; if (o.yMax == null) y1 += m;
  const X = (t) => pad.l + (t - x0) / (x1 - x0) * (W - pad.l - pad.r);
  const Y = (v) => H - pad.b - (v - y0) / (y1 - y0) * (H - pad.t - pad.b);
  // grid + axes
  g.font = "11px " + cssVar("--label"); g.fillStyle = cssVar("--muted"); g.strokeStyle = cssVar("--line"); g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = y0 + (y1 - y0) * i / 4, y = Y(v);
    g.beginPath(); g.moveTo(pad.l, y); g.lineTo(W - pad.r, y); g.stroke();
    g.textAlign = "right"; g.fillText((o.fmt || ((q) => q.toFixed(Math.abs(y1 - y0) < 5 ? 1 : 0)))(v), pad.l - 6, y + 4);
  }
  const spanDays = (x1 - x0) / 86400;
  let step;
  if (o.xNum) { const raw = (x1 - x0) / 6, pw = Math.pow(10, Math.floor(Math.log10(raw))); step = [1, 2, 5, 10].map((k) => k * pw).find((v) => v >= raw) || raw; }
  else step = niceTimeStep(x1 - x0);
  g.textAlign = "center";
  for (let t = Math.ceil(x0 / step) * step; t <= x1; t += step) {
    const x = X(t);
    g.beginPath(); g.moveTo(x, pad.t); g.lineTo(x, H - pad.b); g.strokeStyle = "rgba(10,107,58,.07)"; g.stroke();
    const d = new Date(t * 1000);
    const lab = o.xNum ? String(Math.round(t)) : spanDays > 2 ? d.toLocaleDateString([], { month: "short", day: "2-digit" }) + (step < 86400 ? " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "")
      : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    g.fillStyle = cssVar("--muted"); g.fillText(lab, Math.min(Math.max(x, pad.l + 18), W - pad.r - 18), H - 7);
  }
  // bands
  (o.bands || []).forEach((b) => {
    const a = Math.max(X(b.x0), pad.l), c = Math.min(X(b.x1), W - pad.r);
    if (c <= a) return;
    g.fillStyle = b.color; g.fillRect(a, pad.t, Math.max(2, c - a), H - pad.t - pad.b);
  });
  (o.area || []).forEach((a) => {
    g.beginPath();
    a.pts.forEach((p, i) => { i ? g.lineTo(X(p[0]), Y(p[2])) : g.moveTo(X(p[0]), Y(p[2])); });
    [...a.pts].reverse().forEach((p) => g.lineTo(X(p[0]), Y(p[1])));
    g.closePath(); g.fillStyle = a.color; g.fill();
  });
  (o.hlines || []).forEach((h) => {
    g.save(); g.setLineDash([6, 4]); g.strokeStyle = h.color; g.lineWidth = 1.3;
    g.beginPath(); g.moveTo(pad.l, Y(h.y)); g.lineTo(W - pad.r, Y(h.y)); g.stroke(); g.restore();
    if (h.label) { g.fillStyle = h.color; g.textAlign = "left"; g.fillText(h.label, pad.l + 6, Y(h.y) - 4); }
  });
  (o.vlines || []).forEach((v) => {
    if (v.x < x0 || v.x > x1) return;
    g.save(); g.setLineDash([3, 3]); g.strokeStyle = cssVar("--text-2"); g.beginPath(); g.moveTo(X(v.x), pad.t); g.lineTo(X(v.x), H - pad.b); g.stroke(); g.restore();
    if (v.label) { g.fillStyle = cssVar("--text-2"); g.textAlign = "left"; g.fillText(v.label, X(v.x) + 4, pad.t + 11); }
  });
  (o.series || []).forEach((s) => {
    g.beginPath(); g.strokeStyle = s.color; g.lineWidth = s.width || 1.7; g.lineJoin = "round";
    if (s.dash) g.setLineDash(s.dash); else g.setLineDash([]);
    let started = false, prev = null;
    s.pts.forEach((p) => {
      const gap = prev !== null && (p[0] - prev) > (s.gap || 6 * 3600);
      if (!started || gap) { g.moveTo(X(p[0]), Y(p[1])); started = true; } else g.lineTo(X(p[0]), Y(p[1]));
      prev = p[0];
    });
    g.stroke(); g.setLineDash([]);
  });
  charts[id] = { o, X, Y, x0, x1, y0, y1, pad, W, H };
}
function wireChartHover(id) {
  const cv = $(id);
  if (!cv || cv.dataset.hover) return;
  cv.dataset.hover = "1";
  const tip = document.createElement("div");
  tip.className = "chart-tip"; document.body.appendChild(tip);
  cv.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  cv.addEventListener("mousemove", (e) => {
    const c = charts[id]; if (!c) return;
    const r = cv.getBoundingClientRect(), px = e.clientX - r.left;
    const t = c.x0 + (px - c.pad.l) / (c.W - c.pad.l - c.pad.r) * (c.x1 - c.x0);
    if (t < c.x0 || t > c.x1) { tip.style.display = "none"; return; }
    const lines = [];
    (c.o.series || []).forEach((s) => {
      let best = null;
      for (const p of s.pts) { if (best === null || Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p; }
      if (best && Math.abs(best[0] - t) < (c.x1 - c.x0) / 40 + 1800) lines.push(`${s.name}: ${(c.o.fmt || ((q) => q.toFixed(2)))(best[1])}`);
    });
    if (!lines.length) { tip.style.display = "none"; return; }
    tip.innerHTML = `<b>${esc(fmtShort(t))}</b><br>${lines.map(esc).join("<br>")}`;
    tip.style.display = "block";
    tip.style.left = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = (e.clientY + 14) + "px";
  });
}
window.addEventListener("resize", () => { Object.keys(charts).forEach((id) => { const c = charts[id]; if (c && $(id)) drawChart(id, c.o); }); if (page === "placement" && typeof drawPlan === "function") drawPlan(); });
function sparkSvg(vals, color) {
  if (!vals || vals.length < 2) return `<svg class="spark" viewBox="0 0 100 26"></svg>`;
  const mn = Math.min(...vals), mx = Math.max(...vals), r = mx - mn || 1;
  const pts = vals.map((v, i) => `${(i / (vals.length - 1) * 100).toFixed(1)},${(24 - (v - mn) / r * 22).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 100 26" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}

/* ------------------------------------------------------------------ modal / drawer / picker */
let pickerMap = null;
function openModal(html) { $("modalCard").innerHTML = html; $("modal").classList.add("open"); $("scrim").classList.add("show"); }
function closeModal() {
  $("modal").classList.remove("open");
  if (!$("drawer").classList.contains("open")) $("scrim").classList.remove("show");
  if (pickerMap) { pickerMap.remove(); pickerMap = null; }
}
function closeDrawer() { $("drawer").classList.remove("open"); if (!$("modal").classList.contains("open")) $("scrim").classList.remove("show"); }
$("modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeModal(); closeDrawer(); } });
function pickerHtml() { return `<div class="full"><div class="btn-row" style="margin:0"><button type="button" class="btn tiny" onclick="togglePicker()">Pick on map</button><span class="muted small">Click the map to set coordinates.</span></div><div id="pickerMap" class="picker-map" hidden></div></div>`; }
function togglePicker(latId = "fLat", lonId = "fLon") {
  const el = $("pickerMap");
  if (typeof L === "undefined") { toast("Map tiles unavailable (offline?)", "bad"); return; }
  if (!el.hidden) { el.hidden = true; if (pickerMap) { pickerMap.remove(); pickerMap = null; } return; }
  el.hidden = false;
  const lat = parseFloat(val(latId)), lon = parseFloat(val(lonId));
  const c = isFinite(lat) && isFinite(lon) ? [lat, lon] : WIMON.campus;
  pickerMap = L.map("pickerMap", { maxZoom: 21 }).setView(c, 18);
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 21, maxNativeZoom: 19, attribution: "Imagery &copy; Esri" }).addTo(pickerMap);
  let mk = isFinite(lat) && isFinite(lon) ? L.marker(c).addTo(pickerMap) : null;
  pickerMap.on("click", (e) => {
    $(latId).value = e.latlng.lat.toFixed(6); $(lonId).value = e.latlng.lng.toFixed(6);
    if (mk) mk.setLatLng(e.latlng); else mk = L.marker(e.latlng).addTo(pickerMap);
  });
  setTimeout(() => pickerMap.invalidateSize(), 80);
}

/* ------------------------------------------------------------------ simulation controls */
async function setAutoSim(v) {
  try { await post("/api/settings", { auto_sim_s: Number(v) }); toast(Number(v) ? `Simulated stream every ${v} s` : "Simulated stream stopped", "ok"); await refresh(); }
  catch (e) { toast(e.message, "bad"); }
}
async function simTick() {
  try { await post("/api/sim/tick"); toast("Simulated measurement round stored", "ok"); await refresh(); } catch (e) { toast(e.message, "bad"); }
}
function eventForm() {
  const nodes = sensing().map((x) => [x.node_id, `${x.node_id} · ${x.building || ""}`]);
  openModal(`<h3>Inject a simulated degradation event</h3>
    <p class="muted">Creates a labelled event on the <b>simulated</b> nodes so you can watch detection, cause hints and alerts react. It cannot affect real nodes.</p>
    <div class="form-grid">
      ${field("evType", "Event type", "CONGESTION", { options: [["AP_OFF", "AP outage / weak signal"], ["CONGESTION", "Congestion (high load)"], ["UPSTREAM", "Upstream / WAN slowdown (all nodes)"], ["INTERFERENCE", "Channel interference"]] })}
      ${field("evNode", "Node", nodes[0]?.[0], { options: nodes, hint: "Ignored for upstream events." })}
      ${field("evMin", "Duration (minutes)", 45, { type: "number" })}
      ${field("evSev", "Severity (0.3 – 1.0)", 0.8, { type: "number", step: "0.05" })}
    </div>
    <div class="modal-actions"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn primary" onclick="saveEvent()">Inject</button></div>`);
}
async function saveEvent() {
  try {
    await post("/api/sim/event", { type: val("evType"), node_id: val("evNode"), minutes: Number(val("evMin")), severity: Number(val("evSev")) });
    closeModal(); toast("Event injected - an alert should appear within about a minute", "ok"); await refresh();
  } catch (e) { toast(e.message, "bad"); }
}
