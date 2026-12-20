/* ==================================================================== TIME SERIES & RECORDS */
const tsState = { init: false, sel: null, t: 0 };
function renderSeriesPage(force) {
  if (!tsState.init) {
    tsState.init = true;
    $("tsMetric").innerHTML = Object.entries(METRICS).map(([k, v]) => `<option value="${k}">${esc(v[0])}</option>`).join("");
    $("tsMetric").value = "throughput_internet_mbps";
    $("obsNode").insertAdjacentHTML("beforeend", sensing().map((x) => `<option>${esc(x.node_id)}</option>`).join(""));
    wireChartHover("tsChart");
  }
  if (!tsState.sel) tsState.sel = new Set(sensing().map((x) => x.node_id));
  $("tsNodes").innerHTML = sensing().map((x, i) => `<span class="chip ${tsState.sel.has(x.node_id) ? "on" : ""}" onclick="toggleTsNode('${esc(x.node_id)}')" style="${tsState.sel.has(x.node_id) ? `border-color:${NODE_COLORS[i % 6]}` : ""}"><i style="color:${NODE_COLORS[i % 6]}"></i>${esc(x.node_id)}</span>`).join("");
  if (force || Date.now() - tsState.t > 12000) { loadSeries(); loadRecords(); }
}
function toggleTsNode(id) { tsState.sel.has(id) ? tsState.sel.delete(id) : tsState.sel.add(id); renderSeriesPage(true); }
async function loadSeries() {
  tsState.t = Date.now();
  const metric = val("tsMetric") || "throughput_internet_mbps", hours = Number(val("tsRange") || 24);
  const nodes = [...(tsState.sel || [])];
  if (!nodes.length) { drawChart("tsChart", { series: [] }); return; }
  try {
    const r = await api(`/api/series?metric=${metric}&hours=${hours}&nodes=${nodes.join(",")}`);
    const ids = sensing().map((x) => x.node_id);
    const series = Object.entries(r.series).map(([nid, pts]) => ({ name: nid, color: NODE_COLORS[ids.indexOf(nid) % 6], pts, width: hours > 100 ? 1.2 : 1.6, gap: (r.bucket || 600) * 4 }));
    const bands = val("tsShade") ? r.alerts.filter((a) => nodes.includes(a.node_id)).map((a) => ({ x0: a.ts_start, x1: a.ts_end, color: a.severity === "HIGH" ? "rgba(210,44,60,.18)" : "rgba(199,119,0,.14)" })) : [];
    const hl = [];
    if (val("tsThr") && THR_KEY[metric]) hl.push({ y: S.settings[THR_KEY[metric]], color: cssVar("--evil"), label: `threshold ${S.settings[THR_KEY[metric]]}` });
    drawChart("tsChart", { series, bands, hlines: hl, xMin: r.since, xMax: r.until, fmt: (v) => v.toFixed(METRICS[metric][2] > 0 && Math.abs(v) < 100 ? 1 : 0) });
    $("tsLegend").innerHTML = series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("") +
      (val("tsShade") ? `<span><i class="box" style="background:var(--evil)"></i>alert window</span>` : "") + (hl.length ? `<span style="color:var(--evil)"><i class="dash"></i>threshold</span>` : "") +
      `<span class="muted">${r.bucket ? `averaged over ${r.bucket / 60} min` : "raw records"}</span>`;
  } catch (e) { toast(e.message, "bad"); }
}
async function loadRecords() {
  try {
    const r = await api(`/api/measurements?node=${val("obsNode") || ""}&source=${val("obsSource") || ""}&limit=${val("obsLimit") || 250}`);
    $("obsCount").textContent = `${r.rows.length} of ${r.total.toLocaleString()} records`;
    $("obsTable").innerHTML = `<thead><tr><th>Time</th><th>Node</th><th>Building</th><th>RSSI</th><th>Ch</th><th>Nbrs</th><th>Lat (ms)</th><th>p95</th><th>Inet lat</th><th>Loss %</th><th>Wi-Fi Mbps</th><th>Inet Mbps</th><th>Source</th></tr></thead><tbody>${
      r.rows.map((x) => `<tr><td>${fmtShort(x.ts)}</td><td>${esc(x.node_id)}</td><td>${esc(x.building || "")}</td><td>${n(x.rssi_dbm, 0)}</td><td>${x.channel || "—"}</td><td>${x.neighbor_count ?? "—"}</td>
        <td>${n(x.latency_ms_mean, 1)}</td><td>${n(x.latency_ms_p95, 1)}</td><td>${n(x.latency_inet_ms, 0)}</td><td>${n(x.packet_loss_pct, 2)}</td><td>${n(x.throughput_local_mbps, 1)}</td><td>${n(x.throughput_internet_mbps, 1)}</td>
        <td>${x.source === "SIMULATED" ? '<span class="badge sim">SIM</span>' : esc(x.source)}</td></tr>`).join("") || `<tr><td colspan="13"><div class="empty">No records.</div></td></tr>`}</tbody>`;
  } catch (e) { /* ignore */ }
}

/* ==================================================================== FORECAST */
const FC_METRICS = ["throughput_internet_mbps", "throughput_local_mbps", "latency_ms_mean", "packet_loss_pct", "rssi_dbm"];
const fcState = { init: false, t: 0, ml: null, last: null };
function openForecast(node, metric) { fcState.pick = [node, metric]; openPage("forecast"); }
function renderForecastPage(force) {
  if (!fcState.init) {
    fcState.init = true;
    $("fcNode").innerHTML = sensing().map((x) => `<option value="${esc(x.node_id)}">${esc(x.node_id)} · ${esc(x.building || "")}</option>`).join("");
    $("fcMetric").innerHTML = FC_METRICS.map((k) => `<option value="${k}">${esc(METRICS[k][0])}</option>`).join("");
    wireChartHover("fcChart");
  }
  if (fcState.pick) { $("fcNode").value = fcState.pick[0]; $("fcMetric").value = fcState.pick[1]; fcState.pick = null; force = true; }
  renderPredTable();
  if (force || Date.now() - fcState.t > 30000) loadForecast();
}
function renderPredTable() {
  $("fcPred").innerHTML = `<thead><tr><th>Node</th><th>Metric</th><th>Threshold</th><th>First crossing</th><th class="num">Hours</th><th class="num">Worst</th></tr></thead><tbody>${
    S.predicted.length ? S.predicted.map((p) => `<tr class="click" onclick="openForecast('${esc(p.node)}','${esc(p.metric)}')"><td class="mono">${esc(p.node)}</td><td>${esc(p.label)}</td><td class="mono">${p.side === "low" ? "<" : ">"} ${p.threshold}</td>
      <td>${fmtShort(p.first)}</td><td class="num">${p.hours}</td><td class="num">${n(p.worst, 1)}</td></tr>`).join("") : `<tr><td colspan="6"><div class="empty">No threshold crossings forecast.</div></td></tr>`}</tbody>`;
}
async function loadForecast() {
  fcState.t = Date.now();
  const node = val("fcNode"), metric = val("fcMetric");
  if (!node) return;
  try {
    if (!fcState.ml || Date.now() - fcState.mlT > 60000) { fcState.ml = await api("/api/ml"); fcState.mlT = Date.now(); }
    const r = await api(`/api/forecast?node=${node}&metric=${metric}&hist=96`);
    if (!r.ok) { $("fcInfo").textContent = r.error; drawChart("fcChart", { series: [] }); return; }
    const last = r.history[r.history.length - 1];
    const series = [{ name: "Observed (hourly mean)", color: "#0a6b3a", pts: r.history, width: 1.8 },
      { name: `Forecast · ${r.model}`, color: "#3f6ad8", pts: [last, ...r.forecast.map((x) => [x[0], x[1]])], width: 2, dash: [6, 4] }];
    const area = [{ pts: r.forecast.map((x) => [x[0], x[2], x[3]]), color: "rgba(63,106,216,.14)" }];
    const hl = THR_KEY[metric] ? [{ y: S.settings[THR_KEY[metric]], color: cssVar("--evil"), label: `threshold ${S.settings[THR_KEY[metric]]}` }] : [];
    drawChart("fcChart", { series, area, hlines: hl, vlines: [{ x: last[0], label: "forecast origin" }], fmt: (v) => v.toFixed(METRICS[metric][2] > 0 ? 1 : 0) });
    $("fcLegend").innerHTML = `<span><i style="background:#0a6b3a"></i>observed</span><span><i style="background:#3f6ad8"></i>forecast (${esc(r.model)})</span><span><i class="box" style="background:#3f6ad8"></i>≈90 % band (±${n(1.64 * r.rmse, 2)})</span>${hl.length ? `<span style="color:var(--evil)"><i class="dash"></i>threshold</span>` : ""}`;
    $("fcInfo").innerHTML = `${esc(r.version)} · test RMSE ${n(r.rmse, 2)} (${r.horizon || 24} h-ahead) ${r.simulated ? '<span class="badge sim">trained on SIMULATED data</span>' : ""}`;
    renderFcCompare(node, metric);
  } catch (e) { toast(e.message, "bad"); }
}
function renderFcCompare(node, metric) {
  const fm = fcState.ml?.active?.forecast;
  if (!fm) { $("fcCmp").innerHTML = `<div class="empty">No trained forecast model.</div>`; return; }
  const g = fm.metrics.groups.find((x) => x.node === node && x.metric === metric);
  const sk = fm.metrics.skill || {};
  $("fcCmpTitle").textContent = `${node} · ${METRICS[metric][0]}`;
  if (!g) { $("fcCmp").innerHTML = `<div class="empty">No comparison for this series.</div>`; return; }
  const names = ["Seasonal naive", "Random Forest", "Gradient Boosting"];
  const mx = Math.max(...names.map((k) => g.test[k].rmseH)) * 1.1;
  $("fcCmp").innerHTML = `<div class="cbar-legend"><span><i class="model"></i>Machine-learning model</span><span><i class="base"></i>Seasonal-naive baseline</span></div><div class="cbars">${
    names.map((k) => barRow(esc(k), g.test[k].rmseH, k === "Seasonal naive" ? "base" : "model",
      `${k}: 24-h RMSE ${n(g.test[k].rmseH, 3)} · MAE ${n(g.test[k].maeH, 3)} · 1-step RMSE ${n(g.test[k].rmse1, 3)} · 1-step MAE ${n(g.test[k].mae1, 3)}`,
      k === g.best ? "DEPLOYED" : "", `1-step RMSE ${n(g.test[k].rmse1, 2)} · MAE ${n(g.test[k].mae1, 2)}`, mx)).join("")}</div>
    <p class="muted small">24-hour-ahead RMSE on the held-out test period (lower is better), rolling origins every 12 h. The deployed model had the lowest <b>validation</b> RMSE.</p>
    <div class="kv-list"><span>Mean RMSE ratio vs naive (all series)</span><b>RF ${n(sk["Random Forest"], 2)}× · GB ${n(sk["Gradient Boosting"], 2)}× · deployed mix ${n(fm.metrics.deployed_skill, 2)}×</b>
      <span>Deployed winners</span><b>${Object.entries(fm.metrics.winners || {}).map(([k, v]) => `${k}: ${v}`).join(" · ")}</b></div>
    ${fm.simulated ? `<div class="note sim">Simulated data has a clean daily/weekly rhythm, so seasonal naive is hard to beat. Real campus data decides this comparison.</div>` : ""}`;
}

/* ==================================================================== MACHINE LEARNING */
const mlState = { data: null, t: 0, metric: "f1", feats: null };
async function renderML(force) {
  if (force || Date.now() - mlState.t > 8000) {
    try { mlState.data = await api("/api/ml"); mlState.t = Date.now(); } catch (e) { return; }
  }
  const d = mlState.data;
  if (!d) return;
  const an = d.active.anomaly, fc = d.active.forecast, ds = d.dataset;
  const cmp = an ? Object.fromEntries(an.metrics.comparison.map((c) => [c.model, c.test])) : {};
  $("mlKpis").innerHTML = [
    kpi("Anomaly model", an ? an.version : "—", an ? `${an.simulated ? "trained on simulated data" : "trained on measured data"}` : "none trained", "accent"),
    kpi("Isolation Forest F1", an ? n(cmp["Isolation Forest"]?.f1, 3) : "—", an ? `fixed thresholds ${n(cmp["Fixed thresholds (baseline)"]?.f1, 3)}` : "test split", "est"),
    kpi("Forecast model", fc ? fc.version : "—", fc ? `${fc.metrics.groups.length} node × metric series` : "none trained", "accent"),
    kpi("Forecast vs naive", fc ? `${n(fc.metrics.deployed_skill, 2)}<small>×</small>` : "—", "24-h RMSE ratio (<1 = better)", fc && fc.metrics.deployed_skill < 1 ? "safe" : "rogue"),
    kpi("Windows", ds ? ds.windows.toLocaleString() : "0", ds ? `${ds.labeled} with simulated ground-truth events` : "no data", ""),
    kpi("Verified labels", S.ml.feedback.confirmed + S.ml.feedback.dismissed, `${S.ml.feedback.confirmed} confirmed · ${S.ml.feedback.dismissed} dismissed`, "safe"),
  ].join("");
  $("mlDataset").innerHTML = ds ? `<div class="kv-list"><span>Records by source</span><b>${Object.entries(ds.sources).map(([k, v]) => `${esc(k)}: ${v.toLocaleString()}`).join(" · ")}</b>
      <span>Period</span><b>${fmtShort(ds.from_ts)} → ${fmtShort(ds.to_ts)} (${dur(ds.to_ts - ds.from_ts)})</b>
      <span>${S.settings.window_min}-min windows</span><b>${ds.windows.toLocaleString()}</b>
      <span>Windows inside simulated events</span><b>${ds.labeled}</b>
      <span>Split</span><b>chronological 70 / 15 / 15 (no shuffling)</b></div>
      ${ds.sources.SIMULATED ? `<div class="note sim">The dataset is mostly simulated. Metrics below describe how the <i>method</i> behaves on synthetic events, not how it will perform at CSUCC.</div>` : ""}
      <p class="muted small">With real data, events are not labelled automatically: verified alerts (Confirm / Dismiss) provide the labels, and ground-truth events from the site survey can be added.</p>`
    : `<div class="empty">No measurements yet.</div>`;
  if (!mlState.feats) mlState.feats = new Set(d.default_features);
  $("mlFeatures").innerHTML = d.features.map((f) => `<label title="${esc(f.help)}"><input type="checkbox" ${mlState.feats.has(f.name) ? "checked" : ""} onchange="mlFeat('${f.name}',this.checked)"> <span class="mono">${esc(f.name)}</span></label>`).join("");
  $("mlFeatHint").textContent = `${mlState.feats.size} selected`;
  renderMlResults(an, fc);
  $("mlModels").innerHTML = `<thead><tr><th>Version</th><th>Kind</th><th>Trained</th><th>Data</th><th></th></tr></thead><tbody>${
    d.models.map((m) => `<tr><td class="mono"><b>${esc(m.version)}</b> ${m.active ? '<span class="badge accent">ACTIVE</span>' : ""}</td><td>${esc(m.kind)}</td><td>${fmtShort(m.created)}</td>
      <td>${m.simulated ? '<span class="badge sim">SIMULATED</span>' : '<span class="badge safe">measured</span>'}</td><td>${m.active ? "" : `<button class="btn tiny" onclick="mlActivate(${m.id})">Activate</button>`}</td></tr>`).join("") || `<tr><td colspan="5"><div class="empty">No models trained.</div></td></tr>`}</tbody>`;
}
function mlFeat(f, on) { on ? mlState.feats.add(f) : mlState.feats.delete(f); $("mlFeatHint").textContent = `${mlState.feats.size} selected`; }
function renderMlResults(an, fc) {
  let html = "";
  if (an) {
    const m = an.metrics, rows = m.comparison;
    const base = rows[0];
    const bars = rows.map((r) => ({ name: r.model, v: r.test[mlState.metric], r }));
    const label = { f1: "F1", precision: "Precision", recall: "Recall" }[mlState.metric];
    html += `<div class="grid-2"><div class="card"><div class="card-head"><div><div class="eyebrow">ANOMALY DETECTION · TEST SPLIT</div><h2>${label} by method</h2></div>
      <select onchange="mlState.metric=this.value;renderMlResults(mlState.data.active.anomaly, mlState.data.active.forecast)">${["f1", "precision", "recall"].map((k) => `<option value="${k}" ${k === mlState.metric ? "selected" : ""}>${k}</option>`).join("")}</select></div>
      <div class="cbar-legend"><span><i class="model"></i>Machine-learning model</span><span><i class="base"></i>Baseline</span></div>
      <div class="cbars">${bars.map((b) => barRow(esc(b.name), b.v, b.name === "Isolation Forest" ? "model" : "base",
        `${b.name}: precision ${n(b.r.test.precision, 3)} · recall ${n(b.r.test.recall, 3)} · F1 ${n(b.r.test.f1, 3)} · TP ${b.r.test.tp} FP ${b.r.test.fp} FN ${b.r.test.fn}`, "", `TP ${b.r.test.tp} · FP ${b.r.test.fp} · FN ${b.r.test.fn}`)).join("")}</div>
      <div class="cbar-axis"><span>0</span><span>0.25</span><span>0.50</span><span>0.75</span><span>1.00</span></div>
      <p class="muted small">Test windows n=${m.split.test} (${m.events.test} abnormal). Alert threshold: ${m.threshold_how}. ${m.events.test < 30 ? "<b>Few abnormal test windows - treat differences as indicative only.</b>" : ""}</p></div>
      <div class="card"><div class="eyebrow">PER EVENT TYPE</div><h2>Recall on the test split</h2>
      <div class="table-wrap"><table class="table"><thead><tr><th>Simulated event</th><th class="num">Windows</th><th class="num">Isolation Forest</th><th class="num">Fixed thresholds</th></tr></thead><tbody>${
        Object.entries(m.per_type).map(([k, v]) => `<tr><td>${esc(TRUTH[k] || k)}</td><td class="num">${v.n}</td><td class="num">${pct(v.iforest, 0)}</td><td class="num">${pct(v.fixed, 0)}</td></tr>`).join("") || `<tr><td colspan="4"><div class="empty">No labelled events in the test split.</div></td></tr>`}</tbody></table></div>
      <p class="muted small">Windows used: train ${m.split.train} (${m.events.train} abnormal) · validation ${m.split.val} (${m.events.val}) · test ${m.split.test} (${m.events.test}). The model never sees labels while fitting.</p>
      ${an.simulated ? `<div class="note sim">Synthetic events were designed by the simulator; do not quote these scores as research results.</div>` : ""}</div></div>`;
  }
  if (fc) {
    const g = fc.metrics.groups;
    html += `<div class="card flush"><div class="card-head pad"><div><div class="eyebrow">FORECASTING · TEST PERIOD</div><h2>Per node and metric: 24-hour-ahead RMSE</h2></div></div>
      <div class="table-wrap"><table class="table"><thead><tr><th>Node</th><th>Metric</th><th class="num">Seasonal naive</th><th class="num">Random Forest</th><th class="num">Gradient Boosting</th><th>Deployed</th></tr></thead><tbody>${
        g.map((x) => `<tr><td class="mono">${esc(x.node)}</td><td>${esc(METRICS[x.metric]?.[0] || x.metric)}</td>${["Seasonal naive", "Random Forest", "Gradient Boosting"].map((k) => `<td class="num ${k === x.best ? "best" : ""}">${n(x.test[k].rmseH, 3)}</td>`).join("")}<td>${esc(x.best)}</td></tr>`).join("")}</tbody></table></div></div>`;
  }
  $("mlResults").innerHTML = html || `<div class="note">Train the models to see results.</div>`;
}
async function mlTrainAnomaly() {
  $("mlMsg").textContent = "Training Isolation Forest and scanning history… (a few seconds)";
  try {
    const r = await post("/api/ml/anomaly/train", { contamination: Number(val("mlCont")), features: [...mlState.feats] });
    toast(`Trained ${r.version}`, "ok"); $("mlMsg").textContent = ""; alData.t = 0; await refresh(); renderML(true);
  } catch (e) { $("mlMsg").textContent = ""; toast(e.message, "bad"); }
}
async function mlTrainForecast() {
  toast("Training forecasts for every node and metric… about 15 s");
  $("mlMsg") && ($("mlMsg").textContent = "Training forecasts (3 models × nodes × metrics)…");
  try {
    const r = await post("/api/ml/forecast/train", {});
    toast(`Trained ${r.version}`, "ok"); $("mlMsg") && ($("mlMsg").textContent = ""); fcState.ml = null; fcState.t = 0; await refresh(); if (page === "forecast") loadForecast(); if (page === "ml") renderML(true);
  } catch (e) { $("mlMsg") && ($("mlMsg").textContent = ""); toast(e.message, "bad"); }
}
async function mlActivate(id) {
  try { await post("/api/ml/activate", { id }); toast("Model activated", "ok"); alData.t = 0; await refresh(); renderML(true); } catch (e) { toast(e.message, "bad"); }
}
