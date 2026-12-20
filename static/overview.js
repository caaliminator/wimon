/* ==================================================================== OVERVIEW */
let covCache = { t: 0, v: null, busy: false };
const sevColor = (s) => s === "HIGH" ? "var(--evil)" : s === "MEDIUM" ? "var(--rogue)" : "var(--est)";

function renderOverview() {
  const k = S.kpi, open = S.alerts_open;
  let cls = "idle", tag = "NO DATA", text = "No measurements yet. The simulated demo data loads on first start, or connect the ESP32-C5 nodes.";
  if (k.records) {
    if (!k.nodes_online) { cls = "evil"; tag = "NODES OFFLINE"; text = `No sensing node has reported within ${S.settings.online_timeout_s} s.`; }
    else if (k.high_alerts) { cls = "evil"; tag = "DEGRADATION"; text = `<b>${k.high_alerts}</b> high-severity degradation alert${k.high_alerts > 1 ? "s" : ""} in the last 6 hours (${k.open_alerts} open in total).`; }
    else if (k.open_alerts) { cls = "rogue"; tag = "WATCH"; text = `<b>${k.open_alerts}</b> degradation alert${k.open_alerts > 1 ? "s" : ""} awaiting review.`; }
    else { cls = "clear"; tag = "ALL NORMAL"; text = "No open degradation alerts in the last 6 hours."; }
  }
  $("posture").className = "posture " + cls;
  $("posture").innerHTML = `<span class="ptag">${tag}</span><span class="ptext">${text}</span><span class="pright">${k.records_real ? "live ESP32 data" : k.records_sim ? "SIMULATED data" : "no data"} · last ${fmtTime(k.last_sync)}</span>`;

  $("kpis").innerHTML = [
    kpi("Nodes online", `${k.nodes_online}<small>/${k.nodes_total}</small>`, `${k.nodes_offline} offline${k.nodes_sim ? ` · ${k.nodes_sim} simulated` : ""}`, "accent", "nodes"),
    kpi("Open alerts", k.open_alerts, `${k.high_alerts} high · ${k.unverified} unverified in total`, k.high_alerts ? "evil" : k.open_alerts ? "rogue" : "safe", "alerts", "OPEN"),
    kpi("Healthy windows", `${n(k.healthy_pct, 1)}<small>%</small>`, "last 24 h, all nodes", "safe", "series"),
    kpi("Internet throughput", `${n(k.now_thr_i, 1)}<small> Mbps</small>`, `Wi-Fi leg ${n(k.now_thr_l, 1)} Mbps · last hour`, "est", "series"),
    kpi("Latency (to gateway)", `${n(k.now_lat, 1)}<small> ms</small>`, `loss ${n(k.now_loss, 2)}% · RSSI ${n(k.now_rssi, 0)} dBm`, "", "series"),
    kpi("Predicted degradation", k.predicted, "threshold crossings, next 24 h", k.predicted ? "rogue" : "safe", "forecast"),
  ].join("");
  bindKpiLinks("#kpis");

  $("nodeCards").innerHTML = sensing().map((nd, i) => {
    const h = nd.hour || {}, sp = S.spark[nd.node_id];
    const lbl = nd.health === "NORMAL" ? "Normal" : nd.health === "DEGRADED" ? "Degraded" : nd.health === "OFFLINE" ? "Offline" : "Never seen";
    const bcls = nd.health === "NORMAL" ? "safe" : nd.health === "DEGRADED" ? "rogue" : nd.health === "OFFLINE" ? "evil" : "";
    return `<div class="ncard ${nd.health}" onclick="${nd.open_alert ? `openAlert(${nd.open_alert})` : `nodeForm(${js(nd)})`}">
      <h4>${esc(nd.node_id)}<small>${esc(nd.building || "—")}</small></h4><span class="badge ${bcls}"><i class="dot"></i>${lbl}</span>
      <div class="nvals"><span><small>RSSI dBm</small><b>${n(h.rssi, 0)}</b></span><span><small>Latency ms</small><b>${n(h.lat, 1)}</b></span>
        <span><small>Loss %</small><b>${n(h.loss, 2)}</b></span><span><small>Wi-Fi Mbps</small><b>${n(h.thr_l, 1)}</b></span><span><small>Inet Mbps</small><b>${n(h.thr_i, 1)}</b></span></div>
      <div style="grid-column:1/-1">${sparkSvg(sp?.thr, NODE_COLORS[i % 6])}<small class="muted">internet throughput · last 24 h · ${nd.last_source === "SIMULATED" ? "simulated" : ago(nd.last_seen)}</small></div></div>`;
  }).join("") || `<div class="empty">No nodes registered.</div>`;

  const feed = [...S.alerts].slice(0, 7);
  $("feed").innerHTML = feed.length ? feed.map((a) => `
    <div class="feed-item" style="--c:${sevColor(a.severity)}" onclick="openAlert(${a.id})">
      <span class="bar"></span>
      <div><b>${esc(a.node_id)} · ${esc(CAUSE[a.cause] || a.cause)}</b><small>${fmtShort(a.ts_start)} · ${dur(a.ts_end - a.ts_start)} · score ${n(a.score, 2)}×</small></div>
      <div>${sevBadge(a.severity)}</div></div>`).join("") : `<div class="empty">No alerts yet.</div>`;

  $("predBox").innerHTML = S.predicted.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Node</th><th>Metric</th><th>Crosses</th><th>First</th><th class="num">Hours</th><th>Model</th></tr></thead><tbody>${
    S.predicted.map((p) => `<tr class="click" onclick="openForecast('${esc(p.node)}','${esc(p.metric)}')"><td class="mono">${esc(p.node)}</td><td>${esc(p.label)}</td>
      <td class="mono">${p.side === "low" ? "<" : ">"} ${p.threshold} (worst ${n(p.worst, 1)})</td><td>${fmtShort(p.first)}</td><td class="num">${p.hours}</td><td class="small">${esc(p.model)}</td></tr>`).join("")}</tbody></table></div>
    <p class="muted small">Forecast crossings of your configured thresholds - a prompt to look earlier, not a certainty.</p>`
    : `<div class="empty">${S.ml.forecast ? "No forecast crosses the configured thresholds in the next 24 hours." : "No forecast model trained yet."}</div>`;

  const fresh = k.last_sync && Date.now() / 1000 - k.last_sync < S.settings.online_timeout_s;
  const am = S.ml.anomaly, fm = S.ml.forecast, gw = S.gateway.node;
  const steps = [
    ["ESP32-C5 nodes", k.nodes_online ? "ok" : "off", `${k.nodes_online}/${k.nodes_total} online`],
    ["Wi-Fi performance tests", fresh ? "ok" : "off", fresh ? ago(k.last_sync) : "idle"],
    ["Pi gateway (wired)", gw && gw.status === "ONLINE" ? "ok" : "warn", gw ? gw.status.toLowerCase() : "not registered"],
    ["Backend ingest", "ok", k.last_esp32 ? `ESP32 ${ago(k.last_esp32)}` : "no ESP32 uplink yet"],
    ["Window features", k.records ? "ok" : "off", `${S.settings.window_min}-min windows`],
    ["Anomaly model", am ? "ok" : "warn", am ? am.version : "none"],
    ["Alerts & cause hints", "ok", `${k.open_alerts} open`],
    ["Forecast model", fm ? "ok" : "warn", fm ? fm.version : "none"],
    ["Database", "ok", `${k.records.toLocaleString()} records`],
    ["Dashboard", "ok", "live"],
  ];
  $("pipeline").innerHTML = steps.map(([t, st, sub]) => `<div class="pstep ${st}"><i></i><span>${t}</span><small>${esc(sub)}</small></div>`).join("");

  $("mlMini").innerHTML = am ? `<div class="kv-list">
      <span>Active model</span><b>Isolation Forest · ${esc(am.version)}</b>
      <span>Test F1 (IF / fixed thr.)</span><b>${n(am.f1_if, 3)} / ${n(am.f1_fixed, 3)}</b>
      <span>Precision · recall</span><b>${n(am.precision, 3)} · ${n(am.recall, 3)}</b>
      <span>Windows tr / val / test</span><b>${am.n_train} / ${am.n_val} / ${am.n_test}</b>
      <span>Verified labels</span><b>${S.ml.feedback.confirmed + S.ml.feedback.dismissed}</b></div>
      ${am.simulated ? `<div class="note sim">Trained on simulated data - not a CSUCC result.</div>` : ""}`
    : `<p class="muted">No anomaly model yet. Open the ML page to train one.</p><button class="btn tiny" onclick="openPage('ml')">Open ML workspace</button>`;
  $("fcMini").innerHTML = fm ? `<div class="kv-list">
      <span>Active model set</span><b>${esc(fm.version)} · ${fm.series} series</b>
      <span>Horizon</span><b>${fm.horizon} h</b>
      <span>RMSE vs. seasonal naive</span><b>${n(fm.skill, 2)}× ${fm.skill < 1 ? "(better)" : "(no better)"}</b></div>
      ${fm.simulated ? `<div class="note sim">Trained on simulated data - not a CSUCC result.</div>` : ""}`
    : `<p class="muted">No forecast model yet.</p><button class="btn tiny" onclick="openPage('ml')">Open ML workspace</button>`;
  loadCovMini();
}
async function loadCovMini() {
  if (covCache.busy || Date.now() - covCache.t < 60000) { if (covCache.v) renderCovMini(); return; }
  covCache.busy = true;
  try { covCache.v = (await api("/api/floors")).floors; covCache.t = Date.now(); renderCovMini(); } catch (e) { /* ignore */ }
  covCache.busy = false;
}
function renderCovMini() {
  if (!$("covMini") || !covCache.v) return;
  $("covMini").innerHTML = `<div class="kv-list">${covCache.v.map((f) => `<span>${esc(f.name.split(" · ")[0])}</span><b>${f.coverage == null ? "—" : pct(f.coverage)} ≥ ${f.tau} dBm${f.synthetic ? " · synthetic plan" : ""}</b>`).join("")}</div>
    <p class="muted small">Coverage = share of floor area with estimated RSSI ≥ τ.</p><button class="btn tiny" onclick="openPage('placement')">Open placement</button>`;
}

/* ==================================================================== MAP */
const M = { map: null, groups: {}, fitted: false, toggles: { nodes: true, buildings: true, gateway: true } };
const TOGGLES = [["buildings", "Site"], ["nodes", "Nodes"], ["gateway", "Gateway"]];
function initMap() {
  $("mapTools").innerHTML = TOGGLES.map(([k, t]) => `<span class="chip ${M.toggles[k] ? "on" : ""}" data-k="${k}"><i></i>${t}</span>`).join("");
  $("mapTools").querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
    M.toggles[c.dataset.k] = !M.toggles[c.dataset.k]; c.classList.toggle("on"); M.lastSig = null; drawMap();
  }));
  if (typeof L === "undefined") {
    $("campusMap").innerHTML = `<div class="map-empty">Map tiles could not be loaded (no internet?).<br>Everything else still works.</div>`;
    return;
  }
  M.map = L.map("campusMap", { zoomControl: true, maxZoom: 21 }).setView(WIMON.campus, 18);
  const sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 21, maxNativeZoom: 19, attribution: "Imagery © Esri" });
  const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 21, maxNativeZoom: 19, attribution: "© OpenStreetMap" });
  sat.addTo(M.map);
  L.control.layers({ Satellite: sat, Streets: osm }, null, { position: "topright" }).addTo(M.map);
  ["buildings", "gateway", "nodes"].forEach((g) => { M.groups[g] = L.layerGroup().addTo(M.map); });
}
function drawMap() {
  if (!M.map || !S) return;
  const sig = JSON.stringify([M.toggles, S.nodes.map((x) => [x.node_id, x.latitude, x.longitude, x.health, x.hour?.thr_i && Math.round(x.hour.thr_i)]), S.buildings.map((b) => [b.id, b.latitude, b.longitude, b.approx])]);
  if (sig === M.lastSig) return;
  M.lastSig = sig;
  Object.values(M.groups).forEach((g) => g.clearLayers());
  const pts = [];
  S.buildings.filter((b) => b.latitude != null).forEach((b) => {
    pts.push([b.latitude, b.longitude]);
    if (!M.toggles.buildings) return;
    L.circle([b.latitude, b.longitude], { radius: 28, color: cssVar("--accent"), weight: 1.5, dashArray: "5 4", fillOpacity: .08, interactive: false }).addTo(M.groups.buildings);
    L.marker([b.latitude, b.longitude], { icon: L.divIcon({ className: "", html: `<div class="mk-bldg">${esc(b.name)}${b.approx ? " ≈" : ""}</div>`, iconSize: [0, 0] }), zIndexOffset: 50 })
      .bindPopup(`<div class="pop"><h4>${esc(b.name)}</h4><span class="badge ${b.approx ? "rogue" : "safe"}">${b.approx ? "APPROXIMATE POSITION" : "POSITION CONFIRMED"}</span>
        <div class="kv"><span>Code</span><b>${esc(b.code)}</b><span>Floors</span><b>${b.floors}</b><span>Coordinates</span><b>${n(b.latitude, 6)}, ${n(b.longitude, 6)}</b></div>
        <div class="btn-row"><button class="btn tiny" onclick="openBuildingHeatmap(${b.id})">View floor heat map</button><button class="btn tiny ghost" onclick="buildingForm(${js(b)})">Edit</button></div></div>`).addTo(M.groups.buildings);
  });
  S.nodes.filter((x) => x.placed).forEach((x) => {
    const ll = [x.latitude, x.longitude];
    if (x.kind === "GATEWAY") {
      if (!M.toggles.gateway) return;
      L.marker(ll, { icon: L.divIcon({ className: "", html: `<div class="mk-gw"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] }), zIndexOffset: 150 })
        .bindPopup(`<div class="pop"><h4>${esc(x.node_id)} · ${esc(x.name)}</h4><span class="badge ${x.status === "ONLINE" ? "safe" : "evil"}">${x.status}</span>
          <div class="kv"><span>Hardware</span><b>${esc(x.hardware)}</b><span>Wired internet</span><b>${n(S.gateway.last?.wired_inet_mbps, 1)} Mbps</b><span>Last seen</span><b>${ago(x.last_seen)}</b></div>
          <div class="warnline">Wired reference: separates Wi-Fi problems from upstream problems.</div></div>`).addTo(M.groups.gateway);
      return;
    }
    if (!M.toggles.nodes) return;
    const h = x.hour || {};
    L.marker(ll, { icon: L.divIcon({ className: "", html: `<div class="mk-node ${x.health}">${esc(x.node_id.replace("N", ""))}</div>`, iconSize: [24, 24], iconAnchor: [12, 12] }), zIndexOffset: 200 })
      .bindPopup(`<div class="pop"><h4>${esc(x.node_id)} · ${esc(x.name)}</h4><span class="badge ${x.health === "NORMAL" ? "safe" : x.health === "DEGRADED" ? "rogue" : x.health === "OFFLINE" ? "evil" : ""}">${x.health}</span> ${x.last_source === "SIMULATED" ? '<span class="badge sim">SIMULATED</span>' : ""}
        <div class="kv"><span>Building</span><b>${esc(x.building || "—")} · F${esc(x.floor)}</b><span>RSSI</span><b>${n(h.rssi, 0)} dBm</b><span>Latency</span><b>${n(h.lat, 1)} ms</b>
        <span>Loss</span><b>${n(h.loss, 2)}%</b><span>Internet</span><b>${n(h.thr_i, 1)} Mbps</b><span>Last seen</span><b>${ago(x.last_seen)}</b></div>
        <div class="btn-row"><button class="btn tiny" onclick="nodeForm(${js(x)})">Edit</button></div></div>`).addTo(M.groups.nodes);
  });
  if (!M.fitted && pts.length) { M.map.fitBounds(pts, { padding: [60, 60], maxZoom: 19 }); M.fitted = true; }
}

/* ==================================================================== ALERTS */
let alData = { t: 0, rows: [], counts: {} };
async function loadAlerts(force) {
  if (!force && Date.now() - alData.t < 3500) return;
  alData.t = Date.now();
  try { const r = await api("/api/alerts?limit=600"); alData.rows = r.alerts; alData.counts = r.counts; } catch (e) { /* ignore */ }
}
function alMatch(a, tab) {
  const recent = a.ts_end >= S.now - 6 * 3600;
  if (tab === "OPEN") return a.status === "UNVERIFIED" && recent;
  if (tab === "REVIEW") return a.status === "UNVERIFIED";
  if (tab === "CONFIRMED") return a.status === "CONFIRMED";
  if (tab === "CLOSED") return a.status === "DISMISSED" || a.status === "EXPECTED";
  return true;
}
async function renderAlerts(force) {
  await loadAlerts(force);
  const rows = alData.rows;
  const tabs = [["OPEN", "Open (6 h)", "rogue"], ["REVIEW", "Needs review", ""], ["CONFIRMED", "Confirmed", "evil"], ["CLOSED", "Dismissed / expected", "safe"], ["ALL", "All", ""]];
  $("alTabs").innerHTML = tabs.map(([k, t, c]) => `<div class="tab ${c} ${alTab === k ? "active" : ""}" onclick="alTab='${k}';renderAlerts()">${t}<b>${rows.filter((a) => alMatch(a, k)).length}</b></div>`).join("");
  const ns = $("alNode"), cs = $("alCause");
  if (ns.options.length <= 1) sensing().forEach((x) => ns.insertAdjacentHTML("beforeend", `<option>${esc(x.node_id)}</option>`));
  if (cs.options.length <= 1) Object.entries(CAUSE).forEach(([k, v]) => cs.insertAdjacentHTML("beforeend", `<option value="${k}">${esc(v)}</option>`));
  const q = ($("alSearch").value || "").toLowerCase();
  const list = rows.filter((a) => alMatch(a, alTab) && (!ns.value || a.node_id === ns.value) && (!cs.value || a.cause === cs.value)
    && (!q || `${a.node_id} ${a.cause} ${a.note} ${CAUSE[a.cause]} ${a.truth}`.toLowerCase().includes(q)));
  $("alCount").textContent = `${list.length} shown`;
  const hasTruth = rows.some((a) => a.truth) || S.kpi.records_sim > 0;
  $("alTable").innerHTML = `<thead><tr><th>Window start</th><th>Duration</th><th>Node</th><th>Severity</th><th>Likely cause (hypothesis)</th><th>Status</th><th class="num">Score</th>${hasTruth ? "<th>Simulated event</th>" : ""}</tr></thead><tbody>${
    list.length ? list.slice(0, 300).map((a) => {
      const nd = nodeById(a.node_id);
      return `<tr class="click" onclick="openAlert(${a.id})"><td class="mono">${fmtShort(a.ts_start)}</td><td>${dur(a.ts_end - a.ts_start)}</td>
        <td><b class="mono">${esc(a.node_id)}</b><span class="sub">${esc(nd?.building || "")}</span></td><td>${sevBadge(a.severity)}</td><td>${causeBadge(a.cause)}</td>
        <td>${stBadge(a.status)}</td><td class="num">${n(a.score, 2)}×</td>
        ${hasTruth ? `<td class="small">${a.truth ? esc(TRUTH[a.truth] || a.truth) : '<span class="muted">none - false alarm</span>'}</td>` : ""}</tr>`;
    }).join("") : `<tr><td colspan="8"><div class="empty">No alerts in this view.</div></td></tr>`}</tbody>`;
}

async function openAlert(id) {
  $("drawerBody").innerHTML = `<div class="d-sec muted">Loading alert #${id}…</div>`;
  $("drawer").classList.add("open"); $("scrim").classList.add("show");
  try { renderAlertDrawer(await api("/api/alert/" + id)); } catch (e) { $("drawerBody").innerHTML = `<div class="d-sec">${esc(e.message)}</div>`; }
}
function renderAlertDrawer(d) {
  const a = d.alert, f = a.features || {}, nd = d.node || {};
  const conc = d.concurrent || [];
  $("drawerBody").innerHTML = `
    <div class="d-head">
      <button class="icon-btn d-close" onclick="closeDrawer()"><svg><use href="#i-close"/></svg></button>
      ${sevBadge(a.severity)} ${causeBadge(a.cause)} ${stBadge(a.status)} ${a.truth !== undefined && S.kpi.records_sim ? '<span class="badge sim">SIMULATED</span>' : ""}
      <h3>${esc(a.node_id)} · ${esc(nd.building || "")}</h3>
      <div class="mono">${fmtDate(a.ts_start)} → ${fmtDate(a.ts_end)} · ${dur(a.ts_end - a.ts_start)} · ${a.windows} window${a.windows > 1 ? "s" : ""} · score ${n(a.score, 2)}×</div>
    </div>
    <div class="d-sec"><h4>Likely cause (hypothesis)</h4>
      <p style="margin:0 0 6px"><b>${esc(CAUSE[a.cause] || a.cause)}</b></p><p class="muted" style="margin:0">${esc(a.cause_detail)}</p>
      ${conc.length ? `<div class="note warn">Also flagged at the same time: ${conc.map((c) => `<b>${esc(c.node_id)}</b>`).join(", ")}. Several nodes degrading together points away from a single AP.</div>` : ""}
      ${S.kpi.records_sim && a.truth ? `<div class="note sim">Simulation ground truth: <b>${esc(TRUTH[a.truth] || a.truth)}</b> ${TRUTH[a.truth] && (a.truth === "AP_OFF" ? "WEAK_SIGNAL" : a.truth) === a.cause ? "(hint matched)" : "(hint differs)"}.</div>` : S.kpi.records_sim ? `<div class="note sim">Simulation ground truth: no injected event in this window (false alarm).</div>` : ""}
      <p class="muted small">Cause hints are rule-based over the metric pattern. They suggest where to look first; they are not a diagnosis.</p></div>
    <div class="d-sec"><h4>Administrator verification</h4>
      <div class="field"><input id="alNote" placeholder="Optional note (e.g. findings, ticket number)" value="${esc(a.note || "")}"></div>
      <div class="btn-row" style="margin-top:0">
        <button class="btn danger" onclick="verifyAlert(${a.id},'confirm')">Confirm real degradation</button>
        <button class="btn" onclick="verifyAlert(${a.id},'dismiss')">Dismiss (false alarm)</button>
        <button class="btn" onclick="verifyAlert(${a.id},'expected')">Expected / known cause</button>
        ${a.status !== "UNVERIFIED" ? `<button class="btn ghost" onclick="verifyAlert(${a.id},'reset')">Reset</button>` : ""}</div>
      <p class="muted small">Verified verdicts become labels for the next training run (feedback loop).</p></div>
    <div class="d-sec"><h4>Around the event (±3 h)</h4>
      <div class="muted small">RSSI (dBm)</div><div class="chart-box" style="height:120px"><canvas id="adC1"></canvas></div>
      <div class="muted small">Latency to gateway (ms)</div><div class="chart-box" style="height:120px"><canvas id="adC2"></canvas></div>
      <div class="muted small">Throughput - node internet vs. gateway wired (Mbps)</div><div class="chart-box" style="height:130px"><canvas id="adC3"></canvas></div></div>
    <div class="d-sec"><h4>Window features at peak</h4>
      <div class="feat">${Object.entries(f).map(([k, v]) => `<span>${esc(k)}</span><b>${v === null ? "—" : esc(v)}</b>`).join("")}</div>
      <p class="muted small"><span class="mono">d_*</span> columns compare this window with the node's usual value for the same hour of the week (log-ratio for latency/throughput, difference for RSSI/loss/neighbours).</p></div>
    <div class="d-sec"><h4>Node</h4><div class="kv-list"><span>Location</span><b>${esc(nd.building || "—")} · floor ${esc(nd.floor || "")} · ${esc(nd.area || "")}</b>
      <span>Hardware</span><b>${esc(nd.hardware || "")} · ${esc(nd.firmware || "")}</b><span>Model</span><b>${esc(a.model_version)}</b></div></div>`;
  const h = d.history, band = [{ x0: a.ts_start, x1: a.ts_end, color: "rgba(210,44,60,.14)" }];
  const mk = (id, key, color) => drawChart(id, { yMin: key === "rssi_dbm" ? undefined : 0, series: [{ name: key, color, pts: h.filter((r) => r[key] != null).map((r) => [r.ts, r[key]]), width: 1.5 }], bands: band, fmt: (v) => v.toFixed(1) });
  mk("adC1", "rssi_dbm", "#0a6b3a"); mk("adC2", "latency_ms_mean", "#c77700");
  drawChart("adC3", { yMin: 0, series: [{ name: "Node internet", color: "#3f6ad8", pts: h.map((r) => [r.ts, r.throughput_internet_mbps]).filter((p) => p[1] != null), width: 1.5 },
    { name: "Gateway wired", color: "#7a8f83", pts: d.gateway.map((r) => [r.ts, r.wired_inet_mbps]).filter((p) => p[1] != null), width: 1.3, dash: [4, 3] }], bands: band, fmt: (v) => v.toFixed(0) });
  ["adC1", "adC2", "adC3"].forEach(wireChartHover);
}
async function verifyAlert(id, action) {
  try { await post(`/api/alert/${id}/verify`, { action, note: val("alNote") || "" }); toast("Verification saved", "ok"); await refresh(); await loadAlerts(true); openAlert(id); if (page === "alerts") renderAlerts(); }
  catch (e) { toast(e.message, "bad"); }
}
