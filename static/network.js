/* ==================================================================== COVERAGE & PLACEMENT */
const pl = { floors: null, fid: null, floor: null, cov: null, opt: null, after: false, est: "Plan-aware log-distance", show: { survey: true, cand: false, walls: true, rooms: true }, compare: null, busy: false };
async function renderPlacementPage(force) {
  if (pl.busy) return;
  if (!pl.floors || force === true && !pl.floors) {
    try { pl.floors = (await api("/api/floors")).floors; } catch (e) { return; }
    pl.fid = pl.fid || pl.floors[0]?.id;
    return selectFloor(pl.fid);
  }
  if (force === true && pl.fid) { drawPlan(); }
}
async function openBuildingHeatmap(bid) {
  try {
    if (!pl.floors) pl.floors = (await api("/api/floors")).floors;
    const f = pl.floors.find((x) => x.building_id === bid);
    if (!f) { toast("No floor plan for this site yet. The prototype ships one plan: the CSUCC Atheneum ground floor.", "bad"); return; }
    openPage("placement");
    await selectFloor(f.id);
  } catch (e) { toast(e.message, "bad"); }
}
async function selectFloor(fid) {
  pl.busy = true;
  try {
    pl.fid = fid; pl.opt = null; pl.after = false; pl.compare = null;
    const [f, c] = await Promise.all([api("/api/floor/" + fid), api(`/api/floor/${fid}/coverage?estimator=${encodeURIComponent(pl.est)}`)]);
    pl.floor = f.floor; pl.cov = c;
    renderPlacementChrome();
    drawPlan();
    loadCompare();
  } catch (e) { toast(e.message, "bad"); }
  pl.busy = false;
}
function renderPlacementChrome() {
  const f = pl.floor, st = S.settings;
  $("floorTabs").innerHTML = pl.floors.map((x) => `<div class="tab ${x.id === pl.fid ? "active" : ""}" onclick="selectFloor(${x.id})">${esc(x.name)}<b>${x.coverage == null ? "—" : pct(x.coverage, 0)}</b></div>`).join("");
  $("plEyebrow").textContent = pl.after ? "RECOMMENDED SET (GA)" : "CURRENT COVERAGE";
  $("plTitle").textContent = `${f.name}`;
  $("plTools").innerHTML = `<select id="plEst" onchange="plSetEst(this.value)">${["Plan-aware log-distance", "Log-distance (no walls)", "IDW (k=8, p=2)", "Random Forest"].map((k) => `<option ${k === pl.est ? "selected" : ""}>${k}</option>`).join("")}</select>` +
    [["survey", "Survey"], ["cand", "Candidates"], ["walls", "Walls"], ["rooms", "Rooms"]].map(([k, t]) => `<span class="chip ${pl.show[k] ? "on" : ""}" onclick="pl.show.${k}=!pl.show.${k};renderPlacementChrome();drawPlan()"><i></i>${t}</span>`).join("");
  $("plScale").innerHTML = `<span>−95 dBm</span><i></i><span>−40 dBm</span><span class="muted">· cells below τ = ${pl.cov.tau} dBm are hatched (blind spot)</span>`;
  $("plNote").innerHTML = `${f.synthetic ? "<b>Layout traced from the Atheneum plan</b>, but the dimensions, wall losses and AP position are <b>estimates</b> and the survey is simulated - illustration only, not a measurement of the CSUCC network. " : ""}Estimator: <b>${esc(pl.cov.estimator)}</b> · coverage ${pct(pl.cov.coverage)} ≥ ${pl.cov.tau} dBm · mean ${n(pl.cov.mean_rssi, 0)} dBm · weakest 10 % below ${n(pl.cov.p10, 0)} dBm`;
  $("plSurveyInfo").innerHTML = `${f.survey.length} survey points (${[...new Set(f.survey.map((s) => s.source))].join(", ") || "none"}). The estimators are fitted on these; with fewer than 20 a nominal model is used.`;
  if (!$("plForm").dataset.fid || $("plForm").dataset.fid != pl.fid) {
    $("plForm").dataset.fid = pl.fid;
    $("plForm").innerHTML = field("plTau", "Coverage threshold τ (dBm)", st.coverage_tau_dbm, { type: "number" }) + field("plLam", "Penalty λ per new AP", st.place_lambda, { type: "number", step: "0.005" }) +
      field("plK", "Max new APs", st.place_kmax, { type: "number" }) + field("plSeed", "GA random seed", 0, { type: "number" });
    $("plResult").innerHTML = "";
  }
  $("plApList").innerHTML = f.aps.map((a) => `<div class="ap-row"><span><b class="mono">${esc(a.id)}</b> ${esc(a.label || "")}</span><span class="mono small">x ${n(a.x, 1)} m · y ${n(a.y, 1)} m · ${n(a.tx, 0)} dBm</span></div>`).join("") +
    `<p class="muted small">${f.width_m} × ${f.height_m} m · ${f.walls.length} wall segments · ${f.candidates.length} candidate positions.${f.synthetic ? " <b>Estimated</b> - replace with measured dimensions and the AP register from CSUCC IT, then tick <i>Plan is measured</i>." : ""}</p>`;
}
async function plSetEst(e) { pl.est = e; try { pl.cov = await api(`/api/floor/${pl.fid}/coverage?estimator=${encodeURIComponent(e)}`); pl.after = false; renderPlacementChrome(); drawPlan(); } catch (x) { toast(x.message, "bad"); } }
function rssiColor(v) {
  const t = Math.max(0, Math.min(1, (v + 95) / 55));
  const stops = [[140, 28, 43], [217, 106, 43], [232, 197, 58], [123, 201, 111], [13, 138, 76]];
  const p = t * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(p)), f = p - i;
  return stops[i].map((c, k) => Math.round(c + (stops[i + 1][k] - c) * f));
}
function drawPlan() {
  const cv = $("plCanvas");
  if (!cv || !pl.floor || !pl.cov) return;
  const map = pl.after && pl.opt?.map_after ? pl.opt.map_after : pl.cov;
  const box = cv.parentElement, dpr = window.devicePixelRatio || 1;
  const W = box.clientWidth, H = box.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const f = pl.floor, m = 14, sc = Math.min((W - 2 * m) / f.width_m, (H - 2 * m) / f.height_m);
  const ox = (W - f.width_m * sc) / 2, oy = (H - f.height_m * sc) / 2;
  const X = (x) => ox + x * sc, Y = (y) => oy + y * sc;
  const nx = map.xs, ny = map.ys, step = map.step;
  for (let r = 0; r < ny; r++) for (let c = 0; c < nx; c++) {
    const v = map.grid[r * nx + c], [R, G, B] = rssiColor(v);
    g.fillStyle = `rgb(${R},${G},${B})`; g.fillRect(X(c * step), Y(r * step), step * sc + .6, step * sc + .6);
    if (v < map.tau) { g.strokeStyle = "rgba(0,0,0,.35)"; g.lineWidth = 1; g.beginPath(); g.moveTo(X(c * step), Y((r + 1) * step)); g.lineTo(X((c + 1) * step), Y(r * step)); g.stroke(); }
  }
  g.strokeStyle = "#14231a"; g.lineWidth = 2; g.strokeRect(X(0), Y(0), f.width_m * sc, f.height_m * sc);
  const zs = f.zones && f.zones.rooms ? f.zones.rooms : [];
  if (pl.show.rooms && zs.length) {           // named rooms from the Atheneum layout
    g.save();
    g.font = "600 " + Math.max(8, Math.min(12, sc * 0.55)).toFixed(0) + "px " + cssVar("--label");
    g.textAlign = "center"; g.textBaseline = "middle";
    zs.forEach((z) => {
      const w = (z.x2 - z.x1) * sc, h = (z.y2 - z.y1) * sc;
      g.fillStyle = "rgba(255,255,255,.14)"; g.fillRect(X(z.x1), Y(z.y1), w, h);
      g.strokeStyle = "rgba(20,35,26,.30)"; g.lineWidth = 1; g.strokeRect(X(z.x1), Y(z.y1), w, h);
      if (w > 22 && h > 12) {                 // shrink the label until it fits inside its room
        const base = Math.max(8, Math.min(12, sc * 0.55));
        let size = base, label = z.label;
        for (; size >= 7; size -= 0.5) {
          g.font = "600 " + size.toFixed(1) + "px " + cssVar("--label");
          if (g.measureText(label).width <= w - 6) break;
        }
        if (g.measureText(label).width > w - 6 && label.indexOf(" ") > 0) {
          label = label.split(" ")[0];          // "Technical room" -> "Technical"
          if (g.measureText(label).width > w - 6) label = "";
        }
        if (label) {
          const cxm = X((z.x1 + z.x2) / 2), cym = Y(z.y1) + Math.min(h / 2, size + 4);
          g.lineWidth = 3; g.strokeStyle = "rgba(255,255,255,.85)"; g.strokeText(label, cxm, cym);
          g.fillStyle = "#14231a"; g.fillText(label, cxm, cym);
        }
        g.font = "600 " + base.toFixed(1) + "px " + cssVar("--label");
      }
    });
    (f.zones.openings || []).forEach((o) => {
      g.strokeStyle = "#c47f1a"; g.lineWidth = 4; g.beginPath();
      g.moveTo(X(o.x1), Y(o.y)); g.lineTo(X(o.x2), Y(o.y)); g.stroke();
    });
    g.restore();
  }
  if (pl.show.walls) { g.lineWidth = 2.2; g.strokeStyle = "rgba(20,35,26,.85)"; f.walls.forEach((w) => { g.globalAlpha = Math.min(1, .45 + (w.loss || 5) / 12); g.beginPath(); g.moveTo(X(w.x1), Y(w.y1)); g.lineTo(X(w.x2), Y(w.y2)); g.stroke(); }); g.globalAlpha = 1; }
  if (pl.show.cand) { g.strokeStyle = "#14231a"; g.fillStyle = "rgba(255,255,255,.7)"; f.candidates.forEach((c) => { g.beginPath(); g.arc(X(c.x), Y(c.y), 3.2, 0, 7); g.fill(); g.stroke(); }); }
  if (pl.show.survey) f.survey.forEach((s) => { const [R, G, B] = rssiColor(s.rssi_dbm); g.beginPath(); g.arc(X(s.x), Y(s.y), 3.6, 0, 7); g.fillStyle = `rgb(${R},${G},${B})`; g.fill(); g.strokeStyle = "#fff"; g.lineWidth = 1.4; g.stroke(); g.strokeStyle = "#14231a"; g.lineWidth = .8; g.stroke(); });
  g.font = "600 11px " + cssVar("--label");
  f.aps.forEach((a) => {   // existing APs: blue squares
    g.fillStyle = "#3f6ad8"; g.strokeStyle = "#fff"; g.lineWidth = 2; g.fillRect(X(a.x) - 7, Y(a.y) - 7, 14, 14); g.strokeRect(X(a.x) - 7, Y(a.y) - 7, 14, 14);
    g.fillStyle = "#fff"; g.textAlign = "center"; g.fillText(a.id.replace("AP-", ""), X(a.x), Y(a.y) + 4);
  });
  if (pl.after && pl.opt) pl.opt.results.ga.aps.forEach((a, i) => {   // recommended: green diamonds
    const x = X(a.x), y = Y(a.y); g.beginPath(); g.moveTo(x, y - 11); g.lineTo(x + 11, y); g.lineTo(x, y + 11); g.lineTo(x - 11, y); g.closePath();
    g.fillStyle = "#0a6b3a"; g.fill(); g.strokeStyle = "#fff"; g.lineWidth = 2; g.stroke(); g.fillStyle = "#fff"; g.textAlign = "center"; g.fillText("+" + (i + 1), x, y + 4);
  });
  $("plCanvas").dataset.geo = JSON.stringify({ ox, oy, sc, nx, ny, step });
  if (!cv.dataset.hover) {
    cv.dataset.hover = "1";
    const tip = document.createElement("div"); tip.className = "chart-tip"; document.body.appendChild(tip);
    cv.addEventListener("mouseleave", () => { tip.style.display = "none"; });
    cv.addEventListener("mousemove", (e) => {
      const geo = JSON.parse(cv.dataset.geo || "null"); if (!geo || !pl.cov) return;
      const mp = pl.after && pl.opt?.map_after ? pl.opt.map_after : pl.cov;
      const r = cv.getBoundingClientRect(), x = (e.clientX - r.left - geo.ox) / geo.sc, y = (e.clientY - r.top - geo.oy) / geo.sc;
      const c = Math.floor(x / geo.step), rr = Math.floor(y / geo.step);
      if (c < 0 || rr < 0 || c >= geo.nx || rr >= geo.ny) { tip.style.display = "none"; return; }
      const v = mp.grid[rr * geo.nx + c];
      tip.innerHTML = `x ${x.toFixed(1)} m · y ${y.toFixed(1)} m<br><b>${v.toFixed(0)} dBm</b> ${v < mp.tau ? "· blind spot" : ""}`; tip.style.display = "block";
      tip.style.left = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 14) + "px";
    });
  }
}
async function loadCompare() {
  $("plCompare").innerHTML = `<tbody><tr><td class="muted">Cross-validating estimators…</td></tr></tbody>`;
  try {
    const r = await api(`/api/floor/${pl.fid}/compare`);
    if (!r.ok) { $("plCompare").innerHTML = `<tbody><tr><td><div class="empty">${esc(r.error)}</div></td></tr></tbody>`; $("plCompareNote").textContent = ""; return; }
    pl.compare = r;
    const mx = Math.max(...r.table.map((t) => t.rmse));
    $("plCompare").innerHTML = `<thead><tr><th>Estimator</th><th class="num">RMSE (dB)</th><th class="num">MAE (dB)</th><th class="num">Bias (dB)</th></tr></thead><tbody>${
      r.table.map((t, i) => `<tr class="${i === 0 ? "best" : ""}"><td>${esc(t.model)} ${i === 0 ? '<span class="badge accent">BEST</span>' : ""}</td><td class="num">${n(t.rmse, 2)}</td><td class="num">${n(t.mae, 2)}</td><td class="num">${n(t.bias, 2)}</td></tr>`).join("")}</tbody>`;
    const a = r.params.aware;
    $("plCompareNote").innerHTML = `${r.n} survey points, ${r.folds}-fold CV. Fitted plan-aware model: PL₀ ${n(a.pl0, 1)} dB, n ${n(a.n, 2)}, wall factor ${n(a.wall_scale, 2)}. Only model-based estimators can place hypothetical APs, so optimization uses the plan-aware model.`;
  } catch (e) { $("plCompare").innerHTML = `<tbody><tr><td class="muted">${esc(e.message)}</td></tr></tbody>`; }
}
async function runOptimize() {
  toast("Running greedy + genetic search…");
  try {
    const r = await post(`/api/floor/${pl.fid}/optimize`, { tau: Number(val("plTau")), lam: Number(val("plLam")), kmax: Number(val("plK")), seed: Number(val("plSeed")) });
    pl.opt = r; pl.after = !!r.map_after; pl.cov = r.map_before || pl.cov;
    renderPlacementChrome(); drawPlan(); renderOptResult(r);
  } catch (e) { toast(e.message, "bad"); }
}
function plShowAfter(on) { pl.after = on && !!pl.opt?.map_after; renderPlacementChrome(); drawPlan(); }
function renderOptResult(r) {
  const R = r.results, rows = [["none", "No new AP"], ["random", "Random k APs (mean)"], ["greedy", "Greedy"], ["ga", "Genetic algorithm"], ["exhaustive", "Exhaustive (reference)"]].filter(([k]) => R[k]);
  const fmtAp = (v) => v.aps?.length ? v.aps.map((a) => `${a.id} (${n(a.x, 0)}, ${n(a.y, 0)})`).join(", ") : "—";
  $("plResult").innerHTML = `<div class="table-wrap"><table class="table result-tbl"><thead><tr><th>Strategy</th><th class="num">Coverage</th><th class="num">F(A)</th><th>New APs (x, y m)</th></tr></thead><tbody>${
    rows.map(([k, t]) => `<tr class="${k === "ga" ? "best" : ""}"><td>${t}${R[k].seconds ? `<span class="sub">${n(R[k].seconds, 2)} s</span>` : ""}</td><td class="num">${pct(R[k].cov)}</td><td class="num">${n(R[k].F, 3)}</td><td class="mono small wrap">${fmtAp(R[k])}</td></tr>`).join("")}</tbody></table></div>
    <div class="chart-box" style="height:120px"><canvas id="plGa"></canvas></div><div class="muted small">GA best-so-far F(A) per generation (population ${R.ga.pop}, ${R.ga.gens} generations).</div>
    ${r.truth_check ? `<div class="note sim">Check against the simulated ground-truth propagation: current ${pct(r.truth_check.none)} → greedy ${pct(r.truth_check.greedy)} · GA ${pct(r.truth_check.ga)}. Only possible because this floor is synthetic.</div>` : ""}
    <div class="note">Advisory result: parameters are ${esc(r.params_note)} (PL₀ ${n(r.params.pl0, 1)} dB, n ${n(r.params.n, 2)}). Validate any recommendation with a site walk-through; ties between equal-F positions are broken arbitrarily.</div>
    <div class="btn-row"><button class="btn tiny" onclick="plShowAfter(true)">Show recommended (GA)</button><button class="btn tiny ghost" onclick="plShowAfter(false)">Show current</button></div>`;
  drawChart("plGa", { series: [{ name: "F(A)", color: "#0a6b3a", pts: R.ga.history.map((v, i) => [i, v]), width: 1.8 }], fmt: (v) => v.toFixed(3), xMin: 0, xMax: R.ga.history.length - 1, xNum: true });
}
async function surveySim() { try { await post(`/api/floor/${pl.fid}/survey/simulate`, { n: 70 }); toast("Simulated survey created", "ok"); pl.floors = null; renderPlacementPage(true); } catch (e) { toast(e.message, "bad"); } }
async function surveyClear() { if (!confirm("Remove all survey points for this floor?")) return; try { await post(`/api/floor/${pl.fid}/survey/clear`, {}); pl.floors = null; renderPlacementPage(true); } catch (e) { toast(e.message, "bad"); } }
async function surveyImport(inp) {
  const f = inp.files[0]; if (!f) return;
  try { const r = await post(`/api/floor/${pl.fid}/survey/import`, { csv: await f.text() }); toast(`${r.points} survey points imported`, "ok"); pl.floors = null; renderPlacementPage(true); } catch (e) { toast(e.message, "bad"); }
  inp.value = "";
}
function floorForm() {
  const f = pl.floor;
  openModal(`<h3>Edit floor plan · ${esc(f.name)}</h3>
    <p class="muted">Coordinates are metres from the floor's top-left corner (x right, y down). Replace the synthetic layout with measured dimensions, real wall positions and the real AP positions from the CSUCC network office.</p>
    <div class="form-grid">${field("fName", "Name", f.name, { full: true })}${field("fW", "Width (m)", f.width_m, { type: "number" })}${field("fH", "Height (m)", f.height_m, { type: "number" })}
    ${field("fAps", "Existing APs (one per line: id, x, y, tx_dBm, label)", f.aps.map((a) => [a.id, a.x, a.y, a.tx, a.label || ""].join(", ")).join("\n"), { textarea: true, rows: 4, full: true })}
    ${field("fWalls", "Walls (one per line: x1, y1, x2, y2, loss_dB)", f.walls.map((w) => [w.x1, w.y1, w.x2, w.y2, w.loss].join(", ")).join("\n"), { textarea: true, rows: 6, full: true })}
    ${field("fStep", "Candidate grid spacing (m)", 5, { type: "number" })}
    <div class="field"><label>Options</label><label class="check"><input type="checkbox" id="fRegen" checked> Regenerate candidate grid</label><label class="check"><input type="checkbox" id="fMeasured"> Plan is measured (not synthetic)</label></div></div>
    <div class="modal-actions"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn primary" onclick="saveFloor()">Save plan</button></div>`);
}
async function saveFloor() {
  try {
    const aps = val("fAps").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const p = l.split(",").map((x) => x.trim()); return { id: p[0], x: +p[1], y: +p[2], tx: +(p[3] || 20), label: p[4] || "" }; });
    const walls = val("fWalls").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const p = l.split(",").map((x) => +x.trim()); return { x1: p[0], y1: p[1], x2: p[2], y2: p[3], loss: p[4] || 5 }; });
    if (aps.some((a) => !a.id || !isFinite(a.x) || !isFinite(a.y)) || walls.some((w) => [w.x1, w.y1, w.x2, w.y2].some((v) => !isFinite(v)))) throw new Error("Check the AP / wall lines: numbers expected.");
    await post("/api/floor/" + pl.fid, { name: val("fName"), width_m: +val("fW"), height_m: +val("fH"), aps, walls, regen_candidates: val("fRegen"), step: +val("fStep"), measured: val("fMeasured") });
    closeModal(); toast("Floor plan saved", "ok"); pl.floors = null; renderPlacementPage(true);
  } catch (e) { toast(e.message, "bad"); }
}

/* ==================================================================== NODES */
function renderNodes() {
  const nodes = S.nodes, nn = sensing(), gw = S.gateway.node;
  const del = nn.filter((s) => s.delivery_pct != null);
  $("nodeKpis").innerHTML = [
    kpi("Sensing nodes", `${nn.length}<small>/3 planned</small>`, "ESP32-C5 · reading hall · graduates wing · west wing", "accent"),
    kpi("Online", S.kpi.nodes_online, S.kpi.nodes_sim ? `${S.kpi.nodes_sim} simulated` : "heard within timeout", "safe"),
    kpi("Offline", S.kpi.nodes_offline, `timeout ${S.settings.online_timeout_s}s`, "rogue"),
    kpi("Server", gw ? gw.status : "—", gw ? `${gw.hardware}` : "not registered", gw && gw.status === "ONLINE" ? "est" : ""),
    kpi("Delivery rate", del.length ? n(del.reduce((x, s) => x + s.delivery_pct, 0) / del.length) + "%" : "—", "from sequence numbers", ""),
    kpi("Records", S.kpi.records.toLocaleString(), `${S.kpi.records_real.toLocaleString()} measured · ${S.kpi.records_sim.toLocaleString()} simulated`, ""),
  ].join("");
  $("nodeTable").innerHTML = `<thead><tr><th>Node</th><th>Location</th><th>Coordinates</th><th>Status</th><th>Last record</th><th>Device</th><th>Delivery</th><th></th></tr></thead><tbody>${
    nodes.map((s) => `<tr><td><b class="mono">${esc(s.node_id)}</b><span class="sub">${esc(s.name)} · ${s.kind}</span></td>
      <td>${esc(s.building || "—")}<span class="sub">Floor ${esc(s.floor)} · ${esc(s.area || "")}</span></td>
      <td class="mono">${s.placed ? `${n(s.latitude, 6)}<span class="sub">${n(s.longitude, 6)}</span>` : '<span class="badge rogue">unplaced</span>'}</td>
      <td><span class="badge ${s.status === "ONLINE" ? (s.last_source === "SIMULATED" ? "sim" : "safe") : s.status === "OFFLINE" ? "evil" : ""}"><i class="dot"></i>${s.status}</span><span class="sub">${s.last_seen ? ago(s.last_seen) : "never"}${s.last_source ? " · " + esc(s.last_source) : ""}</span></td>
      <td class="mono">${s.total_records.toLocaleString()}<span class="sub">last batch ${s.last_batch || 0}</span></td>
      <td class="mono small">${esc(s.hardware || "")}<span class="sub">${esc(s.firmware || "fw —")}${s.ip ? " · " + esc(s.ip) : ""}${s.uptime_s ? " · up " + dur(s.uptime_s) : ""}</span></td>
      <td class="mono">${s.delivery_pct != null ? s.delivery_pct + "%" : "—"}</td>
      <td><div class="btn-row" style="margin:0;flex-wrap:nowrap"><button class="btn tiny" onclick='nodeForm(${js(s)})'>Edit</button><button class="btn tiny ghost" onclick="showCred(${s.id})">Key</button><button class="btn tiny danger" onclick="delNode(${s.id},'${esc(s.node_id)}')">Delete</button></div></td></tr>`).join("")}</tbody>`;
  const steps = [
    [nn.length >= 3 && !!gw, "Registry complete", "3 sensing nodes + the WiMon server are registered."],
    [nodes.every((x) => x.placed), "Positions set", "Every node and the server have coordinates (use Pick on map)."],
    [gw && gw.last_source === "SERVER", "Wired reference running", "This server measures the wired path itself (Settings \u2192 wired reference test)."],
    [S.kpi.records_real > 0, "First ESP32-C5 uplink received", "Records arrive via /api/ingest (source ESP32)."],
    [nn.length && nn.every((x) => x.last_source === "ESP32" && x.status === "ONLINE"), "All three nodes reporting", "Each node online with source ESP32."],
    [S.kpi.records_sim === 0, "Simulated data removed", S.kpi.records_sim ? `<button class="btn tiny" onclick="clearData('simulated')">Remove simulated data</button>` : "Dashboard shows measured data only."],
    [S.ml.anomaly && !S.ml.anomaly.simulated, "Models retrained on measured data", "After about a week of real data, retrain both models on the ML page."],
  ];
  $("bringup").innerHTML = `<div class="checklist">${steps.map(([ok, t, h]) => `<div class="${ok ? "done" : ""}"><i></i><span><b>${t}</b><small>${h}</small></span></div>`).join("")}</div>`;
  const host = location.origin;
  $("uplinkCode").textContent = `POST ${host}/api/ingest
X-API-Key: <node key>        (only when "Require API key" is on)
{
  "node_id": "N1", "seq": 42, "firmware": "wimon-c5/0.1.0",
  "uptime_s": 3600, "free_heap": 212000,
  "records": [{
    "ts": 1790000000, "connected_bssid": "AA:BB:CC:11:22:33", "ssid": "EXAMPLE-SSID",
    "rssi_dbm": -61, "channel": 36, "band": "5 GHz",
    "neighbor_count": 9, "neighbor_max_rssi": -58,
    "latency_ms_mean": 12.4, "latency_ms_p95": 25.1, "latency_inet_ms": 38.0,
    "packet_loss_pct": 0.0,
    "throughput_local_mbps": 31.2, "throughput_internet_mbps": 12.1
  }]
}
POST ${host}/api/gateway
{"node_id":"GW-01","ts":1790000000,"wired_inet_mbps":41.5,
 "wired_latency_ms":11.2,"wired_loss_pct":0.0}
POST ${host}/api/heartbeat   {"node_id":"N1","uptime_s":3600}`;
  const rej = S.system.rejected || [];
  $("rejectedCard").hidden = !rej.length;
  $("rejectedList").innerHTML = rej.map((r) => `<div class="btn-row" style="justify-content:space-between"><span><b class="mono">${esc(r.node_id)}</b> <span class="muted small">${esc(r.ip || "")} · ${ago(r.last_attempt)}</span></span><button class="btn tiny" onclick='nodeForm({node_id:${js(r.node_id)}})'>Register</button></div>`).join("");
}
function nodeForm(s = {}) {
  const isNew = !s.id;
  const bopts = [["", "— none —"], ...S.buildings.map((b) => [b.id, `${b.name} (${b.code})`])];
  openModal(`<h3>${isNew ? "Register node" : "Edit " + esc(s.node_id)}</h3>
    <div class="form-grid">
      ${field("fId", "Node ID", s.node_id || "", { ph: "N4", hint: "Letters / digits / - / _ (used in the firmware)." })}${field("fName", "Name", s.name || "")}
      ${field("fKind", "Type", s.kind || "NODE", { options: [["NODE", "ESP32-C5 sensing node"], ["SERVER", "WiMon server (wired laptop/desktop)"]] })}${field("fBld", "Site", s.building_id || "", { options: bopts })}
      ${field("fFloor", "Floor", s.floor || "1")}${field("fArea", "Area / room", s.area || "")}
      ${field("fLat", "Latitude", s.latitude ?? "", { type: "number", step: "any" })}${field("fLon", "Longitude", s.longitude ?? "", { type: "number", step: "any" })}
      ${pickerHtml()}${field("fHw", "Hardware", s.hardware || "ESP32-C5 DevKit")}${field("fNote", "Note", s.note || "")}
    </div><div class="modal-actions"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn primary" onclick="saveNode()">Save</button></div>`);
  if (!isNew) $("fId").readOnly = true;
}
async function saveNode() {
  try {
    await post("/api/node", { node_id: val("fId"), name: val("fName"), kind: val("fKind"), building_id: val("fBld") || null, floor: val("fFloor"), area: val("fArea"), latitude: val("fLat"), longitude: val("fLon"), hardware: val("fHw"), note: val("fNote") });
    closeModal(); toast("Saved", "ok"); M.lastSig = null; await refresh();
  } catch (e) { toast(e.message, "bad"); }
}
async function delNode(id, nid) { if (!confirm(`Remove ${nid} from the registry? Its measurements are kept.`)) return; try { await api("/api/node/" + id, { method: "DELETE" }); toast("Removed"); M.lastSig = null; await refresh(); } catch (e) { toast(e.message, "bad"); } }
async function showCred(id) {
  try {
    const r = await api(`/api/node/${id}/credential`);
    openModal(`<h3>Credential · ${esc(r.node_id)}</h3><p class="muted">Send as <span class="mono">X-API-Key</span>. It is only checked when <b>Require API key</b> is on (Settings).</p>
      <pre class="code" id="credKey">${esc(r.api_key)}</pre><div class="modal-actions"><button class="btn ghost" onclick="rotateCred(${id})">Generate new key</button><button class="btn primary" onclick="closeModal()">Close</button></div>`);
  } catch (e) { toast(e.message, "bad"); }
}
async function rotateCred(id) { if (!confirm("The old key stops working. Continue?")) return; try { const r = await post(`/api/node/${id}/rotate`); $("credKey").textContent = r.api_key; toast("New key generated", "ok"); } catch (e) { toast(e.message, "bad"); } }

/* ==================================================================== BUILDINGS */
function renderBuildings() {
  $("buildingTable").innerHTML = `<thead><tr><th>Code</th><th>Name</th><th>Floors</th><th>Coordinates</th><th>Position</th><th>Nodes</th><th></th></tr></thead><tbody>${
    S.buildings.map((b) => `<tr><td class="mono"><b>${esc(b.code)}</b></td><td>${esc(b.name)}</td><td>${b.floors}</td><td class="mono">${b.latitude != null ? `${n(b.latitude, 6)}<span class="sub">${n(b.longitude, 6)}</span>` : "—"}</td>
      <td><span class="badge ${b.approx ? "rogue" : "safe"}">${b.approx ? "approximate" : "confirmed"}</span></td><td>${S.nodes.filter((x) => x.building_id === b.id).map((x) => esc(x.node_id)).join(", ") || "—"}</td>
      <td><div class="btn-row" style="margin:0"><button class="btn tiny" onclick='buildingForm(${js(b)})'>Edit</button><button class="btn tiny danger" onclick="delBuilding(${b.id})">Delete</button></div></td></tr>`).join("")}</tbody>`;
}
function buildingForm(b = {}) {
  closeDrawer();
  openModal(`<h3>${b.id ? "Edit " + esc(b.name) : "Add site"}</h3><div class="form-grid">
    ${field("bCode", "Code", b.code || "")}${field("bName", "Name", b.name || "")}${field("bFloors", "Floors", b.floors || 1, { type: "number" })}
    <div class="field"><label>Position</label><label class="check"><input type="checkbox" id="bConf" ${b.approx === 0 ? "checked" : ""}> Position confirmed</label></div>
    ${field("fLat", "Latitude", b.latitude ?? "", { type: "number", step: "any" })}${field("fLon", "Longitude", b.longitude ?? "", { type: "number", step: "any" })}${pickerHtml()}${field("bNote", "Note", b.note || "", { full: true })}</div>
    <div class="modal-actions"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn primary" onclick="saveBuilding(${b.id || 0})">Save</button></div>`);
}
async function saveBuilding(id) {
  try { await post("/api/building", { id, code: val("bCode"), name: val("bName"), floors: val("bFloors"), latitude: val("fLat"), longitude: val("fLon"), confirmed: val("bConf"), note: val("bNote") }); closeModal(); toast("Saved", "ok"); M.lastSig = null; await refresh(); }
  catch (e) { toast(e.message, "bad"); }
}
async function delBuilding(id) { if (!confirm("Delete this site (and its floor plans)?")) return; try { await api("/api/building/" + id, { method: "DELETE" }); M.lastSig = null; await refresh(); } catch (e) { toast(e.message, "bad"); } }

/* ==================================================================== STATUS */
function renderStatus() {
  const sy = S.system, k = S.kpi, gw = S.gateway.node, am = S.ml.anomaly, fm = S.ml.forecast;
  const tile = (label, value, sub, st) => `<div class="stile ${st}"><div class="s-label">${label}</div><div class="s-val"><i></i>${esc(value)}</div><div class="s-sub">${esc(sub)}</div></div>`;
  const src = k.records_real && k.records_sim ? "MIXED" : k.records_real ? "MEASURED" : k.records_sim ? "SIMULATED" : "NONE";
  $("statusGrid").innerHTML = [
    tile("Backend", "ONLINE", `uptime ${dur(sy.uptime_s)}`, "ok"),
    tile("Database", `${sy.db_mb} MB`, `${k.records.toLocaleString()} measurement records`, "ok"),
    tile("Data source", src, src === "SIMULATED" ? "synthetic demo data - not CSUCC results" : src === "MEASURED" ? "live ESP32-C5 data" : src === "MIXED" ? "measured + simulated mixed - remove simulated data" : "no data", src === "MEASURED" ? "ok" : "warn"),
    tile("ESP32 uplink", k.last_esp32 ? ago(k.last_esp32) : "none yet", k.last_esp32 ? "last record from a real node" : "waiting for hardware", k.last_esp32 ? "ok" : "warn"),
    tile("Sensing nodes", `${k.nodes_online}/${k.nodes_total} online`, k.nodes_sim ? `${k.nodes_sim} simulated` : "ESP32-C5", k.nodes_online === k.nodes_total && k.nodes_total ? "ok" : "warn"),
    tile("Server", gw ? gw.status : "—", gw ? `${gw.hardware} · ${gw.last_source || "no data"}` : "not registered", gw && gw.status === "ONLINE" ? "ok" : "warn"),
    tile("Anomaly model", am ? am.version : "none", am ? (am.simulated ? "trained on simulated data" : "trained on measured data") : "train on the ML page", am ? "ok" : "warn"),
    tile("Forecast model", fm ? fm.version : "none", fm ? `${fm.series} series · ${fm.horizon} h` : "train on the ML page", fm ? "ok" : "warn"),
    tile("Simulation stream", sy.auto_sim ? `every ${sy.auto_sim} s` : "off", sy.auto_sim ? "turn off when the real nodes report" : "no simulated rounds are being added", sy.auto_sim ? "warn" : "ok"),
  ].join("");
  $("auditTable").innerHTML = `<thead><tr><th>Time</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>${
    S.audit.length ? S.audit.map((a) => `<tr><td class="mono small">${fmtDate(a.ts)}</td><td class="mono">${esc(a.action)}</td><td class="mono">${esc(a.target)}</td><td class="wrap small">${esc(a.detail)}</td></tr>`).join("") : `<tr><td colspan="4"><div class="empty">No actions yet.</div></td></tr>`}</tbody>`;
  const al = [["Nodes & Server", "Distributed IoT sensing architecture"], ["Time Series & Records", "Data collection (RSSI, latency, loss, throughput)"], ["Degradation Alerts", "Performance degradation detection"], ["Forecasts", "Performance degradation prediction"], ["Coverage & AP Placement", "Signal estimation & access-point placement"], ["Machine Learning", "Model comparison against baselines"], ["Verification + audit", "Administrator feedback loop"], ["Settings", "Thresholds & experiment parameters"]];
  $("alignBox").innerHTML = `<div class="align">${al.map(([a, b]) => `<span>${a}</span><span>→</span><span>${b}</span>`).join("")}</div>
    <p class="muted small" style="margin-top:12px">WiMon-CSUCC is the implementation platform. The research contribution remains: <i>${esc(window.WIMON.title)}</i>.</p>`;
}

/* ==================================================================== SETTINGS */
const SET_FIELDS = [
  ["interval_s", "Measurement interval (s)", "number", "How often each node runs its test cycle."], ["online_timeout_s", "Offline after (s)", "number", "Silence before a node counts as offline."],
  ["tz_offset_h", "Campus UTC offset (h)", "number", "Drives hour-of-day and weekday features (Philippines = 8)."], ["window_min", "Analysis window (min)", "number", "Change, then retrain the anomaly model."],
  ["thr_rssi_dbm", "RSSI threshold (dBm)", "number", "Degraded below this."], ["thr_latency_ms", "Latency threshold (ms)", "number", "Degraded above this."],
  ["thr_loss_pct", "Loss threshold (%)", "number", "Degraded above this."], ["thr_local_mbps", "Wi-Fi throughput threshold (Mbps)", "number", "Degraded below this."],
  ["thr_inet_mbps", "Internet throughput threshold (Mbps)", "number", "Degraded below this."], ["coverage_tau_dbm", "Coverage threshold τ (dBm)", "number", "Working design threshold."],
  ["place_lambda", "Placement penalty λ", "number", "Per additional AP."], ["place_kmax", "Max new APs", "number", ""],
  ["ga_pop", "GA population", "number", ""], ["ga_gens", "GA generations", "number", ""],
  ["monitored_ssid", "Monitored SSID", "text", "Placeholder until confirmed with the network office."], ["require_auth", "Require API key (1 = yes, 0 = no)", "number", "Check X-API-Key on uplinks."],
];
function renderSettings() {
  const f = $("settingsForm");
  if (f.dataset.filled === JSON.stringify(S.settings) || document.activeElement?.closest?.("#settingsForm")) return;
  f.dataset.filled = JSON.stringify(S.settings);
  f.innerHTML = SET_FIELDS.map(([k, l, t, h]) => field("set_" + k, l, S.settings[k], { type: t, step: "any", hint: h })).join("");
}
async function saveSettings() {
  const body = {}; SET_FIELDS.forEach(([k]) => { body[k] = val("set_" + k); });
  try { await post("/api/settings", body); toast("Settings saved", "ok"); $("settingsForm").dataset.filled = ""; await refresh(); } catch (e) { toast(e.message, "bad"); }
}
async function clearData(scope) {
  const msg = { simulated: "Remove ALL simulated measurements, alerts and simulated models, and stop the simulation stream?", measurements: "Delete every measurement and alert?", models: "Delete all trained models?", all: "FULL RESET: delete everything including the registry. Continue?" }[scope];
  if (!confirm(msg)) return;
  try { await post("/api/clear", { scope }); toast("Done", "ok"); alData.t = 0; fcState.ml = null; mlState.t = 0; pl.floors = null; covCache.t = 0; M.lastSig = null; await refresh(); } catch (e) { toast(e.message, "bad"); }
}
async function regenDemo() {
  if (!confirm("Replace current measurements with freshly generated simulated history (35 days) and retrain both models?")) return;
  try { await post("/api/sim/backfill", { days: 35 }); toast("Regenerating… watch the banner at the top", "ok"); pl.floors = null; await refresh(); } catch (e) { toast(e.message, "bad"); }
}
