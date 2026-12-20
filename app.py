"""WiMon-CSUCC - Flask backend + dashboard.

Run:  python app.py [--host 0.0.0.0] [--port 5000] [--no-demo]
ESP32-C5 nodes post to /api/ingest and /api/heartbeat.  There is no separate gateway device: this
server measures the wired reference path itself (wimon/probe.py) and serves the nodes' throughput
test file at /testfile.bin.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import secrets
import sys
import threading
import time

from flask import Flask, Response, jsonify, render_template, request, send_file

from wimon import APP_FULL, APP_NAME, CAMPUS_REF, RESEARCH_TITLE, VERSION, db, features, ml, pipeline, probe, radio, simulator

app = Flask(__name__)
app.json.sort_keys = False
_boot_lock = threading.Lock()


def ok(**kw):
    return jsonify(dict(ok=True, **kw))


@app.errorhandler(Exception)
def on_error(e):
    code = 404 if isinstance(e, LookupError) else 400 if isinstance(e, (ValueError, KeyError)) else 500
    if code == 500:
        app.logger.exception("unhandled error")
    return jsonify(ok=False, error=str(e) or e.__class__.__name__), code


# ------------------------------------------------------------------ pages / state
@app.get("/")
def index():
    return render_template("index.html", app_name=APP_NAME, app_full=APP_FULL, version=VERSION, research_title=RESEARCH_TITLE,
                           campus=CAMPUS_REF)


@app.get("/api/state")
def api_state():
    return jsonify(pipeline.build_state())


@app.get("/api/series")
def api_series():
    nodes = [x for x in request.args.get("nodes", "").split(",") if x]
    return jsonify(pipeline.series(request.args.get("metric", "throughput_internet_mbps"), float(request.args.get("hours", 48)), nodes))


@app.get("/api/measurements")
def api_measurements():
    rows = pipeline.measurements(request.args.get("node", ""), request.args.get("source", ""), int(request.args.get("limit", 250)))
    return jsonify(ok=True, rows=rows, total=db.scalar("SELECT COUNT(*) FROM measurements", (), 0))


@app.get("/api/measurements.csv")
def api_measurements_csv():
    rows = pipeline.measurements(request.args.get("node", ""), request.args.get("source", ""), int(request.args.get("limit", 200000)))
    cols = ["record_id", "node_id", "ts", "building", "floor", "area", "connected_bssid", "ssid", "rssi_dbm", "channel", "band",
            "neighbor_count", "neighbor_max_rssi", "latency_ms_mean", "latency_ms_p95", "latency_inet_ms", "packet_loss_pct",
            "throughput_local_mbps", "throughput_internet_mbps", "target", "test_type", "source", "label"]
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c, "") for c in cols])
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=wimon_measurements.csv"})


# ------------------------------------------------------------------ uplink (ESP32-C5 / gateway)
def _auth(node_id):
    if not pipeline.check_key(node_id, request.headers.get("X-API-Key")):
        raise PermissionError("Invalid or missing X-API-Key")


@app.errorhandler(PermissionError)
def on_perm(e):
    return jsonify(ok=False, error=str(e)), 401


@app.post("/api/ingest")
def api_ingest():
    p = request.get_json(force=True, silent=True) or {}
    _auth(str(p.get("node_id", "")))
    return jsonify(pipeline.ingest(p, request.remote_addr or ""))


@app.post("/api/server")
@app.post("/api/gateway")               # kept so an older firmware/agent build keeps working
def api_server_probe():
    """Wired reference reading posted from outside. Normally this server measures it itself."""
    p = request.get_json(force=True, silent=True) or {}
    _auth(str(p.get("node_id", "SRV-01")))
    return jsonify(pipeline.ingest_gateway(p, request.remote_addr or ""))


@app.get("/testfile.bin")
def api_testfile():
    """Fixed-size file the ESP32-C5 nodes download to measure Wi-Fi-leg throughput (was served by the Pi)."""
    return send_file(probe.testfile_path(), mimetype="application/octet-stream",
                     as_attachment=False, max_age=0)


@app.post("/api/probe/run")
def api_probe_run():
    """Run the wired reference test once, now."""
    return ok(result=probe.run_once())


@app.post("/api/heartbeat")
def api_heartbeat():
    p = request.get_json(force=True, silent=True) or {}
    _auth(str(p.get("node_id", "")))
    return jsonify(pipeline.heartbeat(p, request.remote_addr or ""))


# ------------------------------------------------------------------ alerts
@app.get("/api/alerts")
def api_alerts():
    status = request.args.get("status", "")
    node = request.args.get("node", "")
    w, a = [], []
    if status:
        w.append("status=?"); a.append(status)
    if node:
        w.append("node_id=?"); a.append(node)
    rows = db.q(f"SELECT * FROM alerts {('WHERE ' + ' AND '.join(w)) if w else ''} ORDER BY ts_start DESC LIMIT ?", (*a, int(request.args.get("limit", 500))))
    for r in rows:
        r["features"] = json.loads(r["features"]) if r["features"] else {}
    return ok(alerts=rows, counts={r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM alerts GROUP BY status")})


@app.get("/api/alerts.csv")
def api_alerts_csv():
    rows = db.q("SELECT id,node_id,ts_start,ts_end,windows,score,severity,cause,status,truth,note,model_version FROM alerts ORDER BY ts_start DESC")
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["id", "node_id", "ts_start", "ts_end", "windows", "score", "severity", "cause", "status", "ground_truth_event", "note", "model"])
    for r in rows:
        w.writerow(list(r.values()))
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=wimon_alerts.csv"})


@app.get("/api/alert/<int:aid>")
def api_alert(aid):
    a = db.one("SELECT * FROM alerts WHERE id=?", (aid,))
    if not a:
        raise LookupError("Alert not found")
    a["features"] = json.loads(a["features"]) if a["features"] else {}
    pad = 3 * 3600
    rows = db.q("""SELECT ts,rssi_dbm,latency_ms_mean,packet_loss_pct,throughput_local_mbps,throughput_internet_mbps,neighbor_count,label
                   FROM measurements WHERE node_id=? AND ts BETWEEN ? AND ? ORDER BY ts""", (a["node_id"], a["ts_start"] - pad, a["ts_end"] + pad))
    others = db.q("SELECT node_id,severity,cause FROM alerts WHERE node_id<>? AND ts_start<=? AND ts_end>=?", (a["node_id"], a["ts_end"], a["ts_start"]))
    gw = db.q("SELECT ts,wired_inet_mbps FROM gateway_tests WHERE ts BETWEEN ? AND ? ORDER BY ts", (a["ts_start"] - pad, a["ts_end"] + pad))
    node = db.one("SELECT n.*, b.name AS building FROM nodes n LEFT JOIN buildings b ON b.id=n.building_id WHERE node_id=?", (a["node_id"],))
    if node:
        node.pop("api_key", None)
    return ok(alert=a, history=rows, gateway=gw, concurrent=others, node=node, cause_label=pipeline.CAUSE_LABEL.get(a["cause"], a["cause"]))


@app.post("/api/alert/<int:aid>/verify")
def api_verify(aid):
    p = request.get_json(force=True, silent=True) or {}
    return jsonify(pipeline.verify_alert(aid, p.get("action", ""), p.get("note", "")))


# ------------------------------------------------------------------ forecasts / ML
@app.get("/api/forecast")
def api_forecast():
    return jsonify(ml.forecast(request.args.get("node", "N1"), request.args.get("metric", "throughput_internet_mbps"),
                               hist_h=int(request.args.get("hist", 96))))


@app.get("/api/ml")
def api_ml():
    models = db.q("SELECT id,version,kind,name,created,active,simulated,n_train,n_val,n_test FROM models ORDER BY id DESC")
    act = {k: db.one("SELECT * FROM models WHERE kind=? AND active=1 ORDER BY id DESC LIMIT 1", (k,)) for k in ("anomaly", "forecast")}
    for k, v in act.items():
        if v:
            v["metrics"] = json.loads(v["metrics"] or "{}"); v["params"] = json.loads(v["params"] or "{}")
            if k == "forecast":   # drop heavy per-series blocks from the summary response
                v["metrics"]["groups"] = [dict(node=g["node"], metric=g["metric"], best=g["best"], test=g["test"], val=g["val"]) for g in v["metrics"].get("groups", [])]
    m, g = features.load_raw()
    win = None
    if not m.empty:
        st = db.settings()
        w = features.make_windows(m, g, int(st["window_min"]) * 60, float(st["tz_offset_h"]))
        win = dict(windows=int(len(w)), labeled=int((w["label"] != "").sum()), sources=m["source"].value_counts().to_dict(),
                   from_ts=float(m["ts"].min()), to_ts=float(m["ts"].max()))
    return ok(models=models, active=act, dataset=win, features=[dict(name=f, help=features.FEAT_HELP.get(f, "")) for f in features.FEATS],
              default_features=ml.ANOM_FEATS_DEFAULT, metrics=[dict(key=k, label=v[0], side=v[2]) for k, v in ml.FORECAST_METRICS.items()])


@app.post("/api/ml/anomaly/train")
def api_train_anomaly():
    p = request.get_json(force=True, silent=True) or {}
    r = ml.train_anomaly(float(p.get("contamination", 0.03)), p.get("features") or None)
    pipeline.scan_alerts(reset_unverified=True)
    return ok(version=r["version"], simulated=r["simulated"])


@app.post("/api/ml/forecast/train")
def api_train_forecast():
    p = request.get_json(force=True, silent=True) or {}
    r = ml.train_forecast(p.get("metrics") or None, int(p.get("horizon", 24)))
    return ok(version=r["version"], simulated=r["simulated"])


@app.post("/api/ml/activate")
def api_activate():
    p = request.get_json(force=True, silent=True) or {}
    row = db.one("SELECT * FROM models WHERE id=?", (int(p.get("id", 0)),))
    if not row:
        raise LookupError("Model not found")
    db.ex("UPDATE models SET active=0 WHERE kind=?", (row["kind"],))
    db.ex("UPDATE models SET active=1 WHERE id=?", (row["id"],))
    ml._cache["anom"] = ml._cache["fc"] = None
    if row["kind"] == "anomaly":
        pipeline.scan_alerts(reset_unverified=True)
    db.audit("activate_model", row["version"], "")
    db.bump()
    return ok()


# ------------------------------------------------------------------ floors / coverage / placement
def _floor_summary(f):
    return dict(id=f["id"], building_id=f["building_id"], floor=f["floor"], name=f["name"], width_m=f["width_m"], height_m=f["height_m"],
                aps=json.loads(f["aps"]), synthetic=bool(f["synthetic"]), note=f["note"], n_survey=db.scalar("SELECT COUNT(*) FROM survey_points WHERE floor_id=?", (f["id"],), 0))


@app.get("/api/floors")
def api_floors():
    out = []
    for f in db.q("SELECT * FROM floors ORDER BY id"):
        s = _floor_summary(f)
        try:
            c = radio.coverage_map(f["id"])
            s["coverage"] = c["coverage"]; s["estimator"] = c["estimator"]; s["tau"] = c["tau"]
        except Exception:
            s["coverage"] = None
        out.append(s)
    return ok(floors=out, buildings=db.q("SELECT id,code,name FROM buildings"))


@app.get("/api/floor/<int:fid>")
def api_floor(fid):
    f = radio.floor_row(fid)
    rows = db.q("SELECT x,y,rssi_dbm,source FROM survey_points WHERE floor_id=?", (fid,))
    f["survey"] = rows
    return ok(floor=f)


@app.post("/api/floor/<int:fid>")
def api_floor_save(fid):
    p = request.get_json(force=True, silent=True) or {}
    f = radio.floor_row(fid)
    for k in ("aps", "walls", "candidates"):
        if k in p:
            if not isinstance(p[k], list):
                raise ValueError(f"{k} must be a list")
            f[k] = p[k]
    W = float(p.get("width_m", f["width_m"])); H = float(p.get("height_m", f["height_m"]))
    if W < 5 or H < 5 or W > 400 or H > 400:
        raise ValueError("Floor size must be between 5 and 400 m")
    for a in f["aps"]:
        a["x"] = float(a["x"]); a["y"] = float(a["y"]); a["tx"] = float(a.get("tx", 20))
    if p.get("regen_candidates"):
        f["candidates"] = radio.candidate_grid(W, H, float(p.get("step", 5)))
    # Room boxes are drawn on the plan, so rescale them when the floor is resized (e.g. estimated
    # dimensions replaced by measured ones); otherwise the labelled rooms drift off the walls.
    zones = f.get("zones") or None
    if zones and (W != f["width_m"] or H != f["height_m"]) and f["width_m"] and f["height_m"]:
        kx, ky = W / float(f["width_m"]), H / float(f["height_m"])
        for r in zones.get("rooms", []):
            r["x1"] *= kx; r["x2"] *= kx; r["y1"] *= ky; r["y2"] *= ky
        for o in zones.get("openings", []):
            o["x1"] *= kx; o["x2"] *= kx; o["y"] *= ky
    db.ex("UPDATE floors SET name=?, width_m=?, height_m=?, aps=?, walls=?, candidates=?, zones=?, synthetic=?, note=? WHERE id=?",
          (p.get("name", f["name"]), W, H, json.dumps(f["aps"]), json.dumps(f["walls"]), json.dumps(f["candidates"]),
           json.dumps(zones) if zones else None,
           0 if p.get("measured") else f["synthetic"], p.get("note", f["note"]), fid))
    db.audit("edit_floor", f["name"], "plan edited")
    db.bump()
    return ok()


@app.post("/api/floor/<int:fid>/survey/simulate")
def api_survey_sim(fid):
    p = request.get_json(force=True, silent=True) or {}
    return ok(points=radio.simulate_survey(fid, int(p.get("n", 70))))


@app.post("/api/floor/<int:fid>/survey/import")
def api_survey_import(fid):
    text = (request.get_json(force=True, silent=True) or {}).get("csv", "")
    rd = csv.DictReader(io.StringIO(text))
    rows = []
    for r in rd:
        try:
            x = float(r.get("x_m") or r.get("x")); y = float(r.get("y_m") or r.get("y")); v = float(r.get("rssi_dbm") or r.get("rssi"))
        except (TypeError, ValueError):
            continue
        if -110 <= v <= -10:
            rows.append((fid, x, y, v, "MEASURED", time.time()))
    if not rows:
        raise ValueError("No valid rows. Expected columns: x_m, y_m, rssi_dbm")
    db.exmany("INSERT INTO survey_points(floor_id,x,y,rssi_dbm,source,ts) VALUES(?,?,?,?,?,?)", rows)
    db.audit("survey_import", f"floor {fid}", f"{len(rows)} points")
    db.bump()
    return ok(points=len(rows))


@app.post("/api/floor/<int:fid>/survey/clear")
def api_survey_clear(fid):
    src = (request.get_json(force=True, silent=True) or {}).get("source")
    if src:
        db.ex("DELETE FROM survey_points WHERE floor_id=? AND source=?", (fid, src))
    else:
        db.ex("DELETE FROM survey_points WHERE floor_id=?", (fid,))
    db.bump()
    return ok()


@app.get("/api/floor/<int:fid>/coverage")
def api_coverage(fid):
    return jsonify(radio.coverage_map(fid, request.args.get("estimator", "Plan-aware log-distance")))


@app.get("/api/floor/<int:fid>/compare")
def api_compare(fid):
    return jsonify(radio.compare_estimators(fid))


@app.post("/api/floor/<int:fid>/optimize")
def api_optimize(fid):
    p = request.get_json(force=True, silent=True) or {}
    r = radio.optimize(fid, p.get("tau"), p.get("lam"), p.get("kmax"), int(p.get("seed", 0)))
    # coverage maps for baseline vs. recommended (GA) set, for drawing
    ga = r["results"]["ga"]["aps"]
    r["map_after"] = radio.coverage_map(fid, "Plan-aware log-distance", [dict(x=a["x"], y=a["y"], tx=20.0) for a in ga]) if ga else None
    r["map_before"] = radio.coverage_map(fid, "Plan-aware log-distance")
    db.audit("optimize_placement", f"floor {fid}", f"tau={r['tau']} lam={r['lam']} k<={r['kmax']}")
    return jsonify(r)


# ------------------------------------------------------------------ nodes / buildings / settings
@app.post("/api/node")
def api_node_save():
    p = request.get_json(force=True, silent=True) or {}
    nid = str(p.get("node_id", "")).strip()
    if not nid or len(nid) > 20 or not all(c.isalnum() or c in "-_" for c in nid):
        raise ValueError("node_id must be 1-20 letters/digits/-/_")
    lat = p.get("latitude"); lon = p.get("longitude")
    lat = float(lat) if lat not in (None, "") else None; lon = float(lon) if lon not in (None, "") else None
    if (lat is None) != (lon is None):
        raise ValueError("Enter both latitude and longitude, or neither")
    fields = (p.get("name", nid), p.get("kind", "NODE") if p.get("kind") in ("NODE", "GATEWAY") else "NODE",
              p.get("building_id") or None, str(p.get("floor", "1")), p.get("area", ""), lat, lon, p.get("hardware", ""), p.get("note", ""))
    ex = db.one("SELECT id FROM nodes WHERE node_id=?", (nid,))
    if ex:
        db.ex("UPDATE nodes SET name=?,kind=?,building_id=?,floor=?,area=?,latitude=?,longitude=?,hardware=?,note=? WHERE id=?", (*fields, ex["id"]))
    else:
        db.ex("INSERT INTO nodes(name,kind,building_id,floor,area,latitude,longitude,hardware,note,node_id,api_key,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (*fields, nid, secrets.token_hex(12), time.time()))
    REJECTED = pipeline.REJECTED; REJECTED.pop(nid, None)
    db.audit("save_node", nid, "")
    db.bump()
    return ok()


@app.delete("/api/node/<int:nid>")
def api_node_delete(nid):
    n = db.one("SELECT node_id FROM nodes WHERE id=?", (nid,))
    if not n:
        raise LookupError("Node not found")
    db.ex("DELETE FROM nodes WHERE id=?", (nid,))
    db.audit("delete_node", n["node_id"], "registry entry removed (measurements kept)")
    db.bump()
    return ok()


@app.get("/api/node/<int:nid>/credential")
def api_node_cred(nid):
    n = db.one("SELECT node_id, api_key FROM nodes WHERE id=?", (nid,))
    if not n:
        raise LookupError("Node not found")
    return ok(node_id=n["node_id"], api_key=n["api_key"])


@app.post("/api/node/<int:nid>/rotate")
def api_node_rotate(nid):
    k = secrets.token_hex(12)
    db.ex("UPDATE nodes SET api_key=? WHERE id=?", (k, nid))
    db.audit("rotate_credential", str(nid), "")
    return ok(api_key=k)


@app.post("/api/building")
def api_building_save():
    p = request.get_json(force=True, silent=True) or {}
    code = str(p.get("code", "")).strip().upper()
    if not code or not p.get("name"):
        raise ValueError("Code and name are required")
    lat = float(p["latitude"]) if p.get("latitude") not in (None, "") else None
    lon = float(p["longitude"]) if p.get("longitude") not in (None, "") else None
    ex = db.one("SELECT id FROM buildings WHERE id=?", (p.get("id") or 0,))
    vals = (code, p["name"], lat, lon, int(p.get("floors") or 1), 0 if p.get("confirmed") else 1, p.get("note", ""))
    if ex:
        db.ex("UPDATE buildings SET code=?,name=?,latitude=?,longitude=?,floors=?,approx=?,note=? WHERE id=?", (*vals, ex["id"]))
    else:
        db.ex("INSERT INTO buildings(code,name,latitude,longitude,floors,approx,note) VALUES(?,?,?,?,?,?,?)", vals)
    db.audit("save_building", code, "")
    db.bump()
    return ok()


@app.delete("/api/building/<int:bid>")
def api_building_delete(bid):
    if db.scalar("SELECT COUNT(*) FROM nodes WHERE building_id=?", (bid,), 0):
        raise ValueError("Reassign or delete the nodes in this building first")
    db.ex("DELETE FROM floors WHERE building_id=?", (bid,))
    db.ex("DELETE FROM buildings WHERE id=?", (bid,))
    db.bump()
    return ok()


@app.post("/api/settings")
def api_settings():
    p = request.get_json(force=True, silent=True) or {}
    for k, v in p.items():
        if k not in db.DEFAULTS:
            continue
        d = db.DEFAULTS[k]
        try:
            v = type(d)(v) if not isinstance(d, str) else str(v)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid value for {k}")
        db.set_setting(k, v)
    db.audit("save_settings", "", ", ".join(p.keys()))
    db.bump()
    return ok()


# ------------------------------------------------------------------ simulation / data management
@app.post("/api/sim/tick")
def api_sim_tick():
    r = simulator.tick()
    pipeline.maybe_scan(force=True)
    return ok(**r)


@app.post("/api/sim/event")
def api_sim_event():
    p = request.get_json(force=True, silent=True) or {}
    r = simulator.inject_event(p.get("type", "CONGESTION"), p.get("node_id"), int(p.get("minutes", 45)), float(p.get("severity", 0.8)))
    # emit a few rounds immediately so the effect is visible
    now = time.time()
    for k in range(8):   # back-fill the last ~14 minutes so one full analysis window shows the event
        simulator.tick(now - (7 - k) * 110)
    pipeline.maybe_scan(force=True)
    db.audit("sim_event", p.get("type", ""), f"nodes {r['nodes']}")
    return ok(**r)


@app.post("/api/sim/backfill")
def api_sim_backfill():
    p = request.get_json(force=True, silent=True) or {}
    threading.Thread(target=bootstrap, kwargs=dict(days=int(p.get("days", 35)), force=True), daemon=True).start()
    return ok(started=True)


@app.post("/api/clear")
def api_clear():
    scope = (request.get_json(force=True, silent=True) or {}).get("scope", "")
    if scope == "simulated":
        db.ex("DELETE FROM measurements WHERE source='SIMULATED'")
        db.ex("DELETE FROM gateway_tests WHERE source='SIMULATED'")
        db.ex("DELETE FROM sim_events"); db.ex("DELETE FROM alerts"); db.ex("DELETE FROM survey_points WHERE source='SIMULATED'")
        db.ex("UPDATE models SET active=0 WHERE simulated=1")
        db.ex("UPDATE nodes SET last_seen=NULL,last_source=NULL,total_records=0 WHERE last_source='SIMULATED'")
        db.set_setting("auto_sim_s", 0); db.set_setting("demo_data", 0)
    elif scope == "measurements":
        for t in ("measurements", "gateway_tests", "alerts", "sim_events"):
            db.ex(f"DELETE FROM {t}")
        db.ex("UPDATE nodes SET last_seen=NULL,last_source=NULL,total_records=0")
    elif scope == "models":
        db.ex("DELETE FROM models"); ml._cache["anom"] = ml._cache["fc"] = None
    elif scope == "all":
        db.init(reset=True); radio.seed_floors(); ml._cache["anom"] = ml._cache["fc"] = None
    else:
        raise ValueError("Unknown scope")
    pipeline.REJECTED.clear()
    db.audit("clear_data", scope, "")
    db.bump()
    return ok()


@app.get("/api/audit")
def api_audit():
    return ok(rows=db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 200"))


# ------------------------------------------------------------------ bootstrap + background threads
def bootstrap(days: int = 84, force: bool = False):      # 84 days = the 12 weeks the study specifies
    """Load simulated history, train both models and prepare the placement demo (runs in a thread)."""
    if not _boot_lock.acquire(blocking=False):
        return
    B = pipeline.BOOT
    try:
        B.update(running=True, done=False, error="", step="Generating simulated node data…")
        if force:
            for t in ("measurements", "gateway_tests", "alerts", "sim_events"):
                db.ex(f"DELETE FROM {t}")
            db.ex("DELETE FROM models WHERE simulated=1")
        simulator.backfill(days)
        B["step"] = "Training anomaly detection (Isolation Forest vs. thresholds)…"
        ml.train_anomaly()
        B["step"] = "Scanning history for degradation events…"
        pipeline.scan_alerts(reset_unverified=True)
        B["step"] = "Training per-node forecasts (seasonal naive / Random Forest / Gradient Boosting)…"
        ml.train_forecast()
        B["step"] = "Preparing floor plans and the signal survey…"
        radio.seed_floors()
        for f in db.q("SELECT id FROM floors"):
            if not db.scalar("SELECT COUNT(*) FROM survey_points WHERE floor_id=?", (f["id"],), 0):
                radio.simulate_survey(f["id"])
        db.set_setting("demo_data", 1)
        # The live simulation is left OFF so the dataset stays frozen and the figures on the Machine
        # Learning page keep matching any document that quotes them. Turn it on in Settings for a demo.
        db.set_setting("auto_sim_s", 0)
        db.audit("bootstrap", "demo", f"{days} days of SIMULATED data")
        B.update(step="Ready", done=True)
    except Exception as e:  # keep the UI alive and show the reason
        app.logger.exception("bootstrap failed")
        B.update(error=str(e), step="Failed")
    finally:
        B["running"] = False
        db.bump()
        _boot_lock.release()


def auto_sim_loop():
    last = 0.0
    while True:
        time.sleep(2)
        try:
            every = int(db.settings().get("auto_sim_s", 0) or 0)
            if every > 0 and time.time() - last >= every and not pipeline.BOOT["running"]:
                simulator.tick(); pipeline.maybe_scan(); last = time.time()
        except Exception:
            pass


def create_app(demo: bool = True):
    db.init(); radio.seed_floors()
    st = db.settings()
    if demo and db.scalar("SELECT COUNT(*) FROM measurements", (), 0) == 0 and st.get("demo_data", 1):
        threading.Thread(target=bootstrap, daemon=True).start()
    else:
        pipeline.BOOT.update(done=True, step="Ready")
    threading.Thread(target=auto_sim_loop, daemon=True).start()
    probe.start()                      # wired reference test, measured by this server (off until configured)
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("WIMON_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("WIMON_PORT", 5000)))
    ap.add_argument("--no-demo", action="store_true", help="do not generate simulated demo data on an empty database")
    a = ap.parse_args()
    create_app(demo=not a.no_demo)
    print(f"\n  {APP_NAME} {VERSION}  ->  http://{'127.0.0.1' if a.host == '0.0.0.0' else a.host}:{a.port}\n")
    app.run(host=a.host, port=a.port, threaded=True, debug=False)
