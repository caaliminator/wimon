"""Ingest, alert generation, cause hints, and the aggregated dashboard state."""
from __future__ import annotations

import json
import threading
import time

import numpy as np
import pandas as pd

from . import db, features as F, ml, radio

_scan_lock = threading.Lock()
_last_scan = [0.0]
REJECTED: dict = {}
_state_cache: dict = {"k": None, "v": None, "t": 0.0}
_spark_cache: dict = {"k": None, "v": None}

CAUSE_LABEL = {
    "WEAK_SIGNAL": "Weak signal at the serving AP",
    "UPSTREAM": "Upstream / WAN degradation",
    "INTERFERENCE": "Channel interference",
    "CONGESTION": "Wi-Fi congestion / high load",
    "UNEXPLAINED": "Deviation without a clear single cause",
}
TRUTH_TO_CAUSE = {"AP_OFF": "WEAK_SIGNAL", "UPSTREAM": "UPSTREAM", "INTERFERENCE": "INTERFERENCE", "CONGESTION": "CONGESTION"}
NUM_FIELDS = ["rssi_dbm", "neighbor_count", "neighbor_max_rssi", "latency_ms_mean", "latency_ms_p95", "latency_inet_ms",
              "packet_loss_pct", "throughput_local_mbps", "throughput_internet_mbps", "channel"]


# ------------------------------------------------------------------ ingest
def _num(v):
    try:
        f = float(v)
        return None if np.isnan(f) or np.isinf(f) else f
    except (TypeError, ValueError):
        return None


def check_key(node_id: str, key: str | None) -> bool:
    if not db.settings().get("require_auth"):
        return True
    n = db.one("SELECT api_key FROM nodes WHERE node_id=?", (node_id,))
    return bool(n and key and key == n["api_key"])


def ingest(payload: dict, ip: str = "") -> dict:
    nid = str(payload.get("node_id", "")).strip()
    node = db.one("SELECT * FROM nodes WHERE node_id=?", (nid,))
    if not node:
        REJECTED[nid or "(none)"] = dict(node_id=nid or "(none)", ip=ip, last_attempt=time.time())
        raise LookupError(f"Node '{nid}' is not registered. Register it under Nodes first.")
    recs = payload.get("records") or []
    if not isinstance(recs, list) or not recs:
        raise ValueError("records[] is empty")
    now = time.time()
    rows, last_ts = [], 0.0
    for r in recs[:500]:
        ts = _num(r.get("ts")) or _num(payload.get("ts")) or now
        if ts > now + 3600 or ts < 1.0e9:   # clock not set (NTP) or future
            ts = now
        v = {k: _num(r.get(k)) for k in NUM_FIELDS}
        rows.append((str(r.get("record_id") or f"{nid}-{int(ts)}"), nid, ts, str(r.get("connected_bssid") or "")[:20],
                     str(r.get("ssid") or "")[:40], v["rssi_dbm"], int(v["channel"] or 0), str(r.get("band") or "")[:10],
                     int(v["neighbor_count"] or 0), v["neighbor_max_rssi"], v["latency_ms_mean"], v["latency_ms_p95"],
                     v["latency_inet_ms"], v["packet_loss_pct"], v["throughput_local_mbps"], v["throughput_internet_mbps"],
                     str(r.get("target") or "gateway+internet")[:30], str(r.get("test_type") or "http_download")[:30],
                     "ESP32", "", _num(payload.get("seq")), now))
        last_ts = max(last_ts, ts)
    before = db.scalar("SELECT COUNT(*) FROM measurements WHERE node_id=?", (nid,), 0)
    db.exmany("""INSERT OR IGNORE INTO measurements(record_id,node_id,ts,connected_bssid,ssid,rssi_dbm,channel,band,
                 neighbor_count,neighbor_max_rssi,latency_ms_mean,latency_ms_p95,latency_inet_ms,packet_loss_pct,
                 throughput_local_mbps,throughput_internet_mbps,target,test_type,source,label,seq,received)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    total = db.scalar("SELECT COUNT(*) FROM measurements WHERE node_id=?", (nid,), 0)
    seq = payload.get("seq")
    exp, rec = node["seq_expected"] or 0, node["seq_received"] or 0
    if isinstance(seq, (int, float)):
        if node["last_seq"] is not None and seq > node["last_seq"]:
            exp += int(seq - node["last_seq"]); rec += 1
        elif node["last_seq"] is None:
            exp, rec = 1, 1
    db.ex("""UPDATE nodes SET last_seen=?, last_source='ESP32', last_batch=?, total_records=?, last_seq=?, seq_expected=?,
             seq_received=?, firmware=COALESCE(?,firmware), ip=COALESCE(?,ip), uptime_s=COALESCE(?,uptime_s),
             free_heap=COALESCE(?,free_heap) WHERE node_id=?""",
          (now, len(rows), total, seq if isinstance(seq, (int, float)) else node["last_seq"], exp, rec,
           payload.get("firmware"), payload.get("ip") or ip, _num(payload.get("uptime_s")), payload.get("free_heap"), nid))
    db.bump()
    maybe_scan()
    return dict(ok=True, accepted=total - before, received=len(rows))


def ingest_gateway(payload: dict, ip: str = "") -> dict:
    nid = str(payload.get("node_id", "GW-01"))
    if not db.one("SELECT 1 FROM nodes WHERE node_id=? AND kind='SERVER'", (nid,)):
        raise LookupError(f"Server '{nid}' is not registered.")
    ts = _num(payload.get("ts")) or time.time()
    db.ex("INSERT OR IGNORE INTO gateway_tests(node_id,ts,wired_inet_mbps,wired_latency_ms,wired_loss_pct,source) VALUES(?,?,?,?,?,'SERVER')",
          (nid, ts, _num(payload.get("wired_inet_mbps")), _num(payload.get("wired_latency_ms")), _num(payload.get("wired_loss_pct"))))
    db.ex("UPDATE nodes SET last_seen=?, last_source='SERVER', ip=COALESCE(?,ip), uptime_s=COALESCE(?,uptime_s) WHERE node_id=?",
          (time.time(), payload.get("ip") or ip, _num(payload.get("uptime_s")), nid))
    db.bump()
    return dict(ok=True)


def heartbeat(payload: dict, ip: str = "") -> dict:
    nid = str(payload.get("node_id", ""))
    if not db.one("SELECT 1 FROM nodes WHERE node_id=?", (nid,)):
        REJECTED[nid or "(none)"] = dict(node_id=nid or "(none)", ip=ip, last_attempt=time.time())
        raise LookupError(f"Node '{nid}' is not registered.")
    db.ex("UPDATE nodes SET last_seen=?, uptime_s=COALESCE(?,uptime_s), free_heap=COALESCE(?,free_heap), ip=COALESCE(?,ip), firmware=COALESCE(?,firmware) WHERE node_id=?",
          (time.time(), _num(payload.get("uptime_s")), payload.get("free_heap"), payload.get("ip") or ip, payload.get("firmware"), nid))
    db.bump()
    return dict(ok=True)


# ------------------------------------------------------------------ alerts
def attribute(r: pd.Series, others: bool, st: dict) -> tuple[str, str]:
    """Rule-based hypothesis for the likely cause. A hint for the administrator, not a diagnosis."""
    rssi_drop = r.get("d_rssi", 0.0)
    if rssi_drop < -10 or r["rssi_mean"] < st["thr_rssi_dbm"]:
        return "WEAK_SIGNAL", (f"RSSI {r['rssi_mean']:.0f} dBm is {abs(rssi_drop):.0f} dB below this node's usual level for the hour. "
                               "Check whether the serving AP is powered, or whether the node roamed to a distant AP.")
    wired_low = r.get("d_wired", 0.0) < -0.30
    if (wired_low or (others and r.get("d_thr_inet", 0) < -0.35 and r.get("d_thr_local", 0) > -0.30)):
        return "UPSTREAM", (f"Server wired throughput is {np.exp(r.get('d_wired', 0)) * 100:.0f}% of normal"
                            f"{' and other nodes degrade at the same time' if others else ''}, while the Wi-Fi leg is "
                            "comparatively normal. Look at the uplink / WAN rather than the access points.")
    if r.get("d_nbr", 0) >= 5 and r["rssi_mean"] > st["thr_rssi_dbm"]:
        return "INTERFERENCE", (f"{r['nbr_count']:.0f} neighbouring APs seen ({r.get('d_nbr', 0):+.0f} vs normal), loss {r['loss']:.1f}% with a good "
                                "RSSI. Consider a channel survey and channel re-planning.")
    if r.get("d_lat", 0) > np.log(1.8) or r.get("d_thr_local", 0) < -0.30:
        return "CONGESTION", (f"Latency is {np.exp(r.get('d_lat', 0)):.1f}× and local throughput {np.exp(r.get('d_thr_local', 0)) * 100:.0f}% "
                              "of normal with a healthy signal - the medium or the AP is saturated.")
    return "UNEXPLAINED", "Several metrics jointly deviate from this node's normal pattern; no single rule explains it."


def _severity(margin: float) -> str:
    return "HIGH" if margin >= 1.30 else "MEDIUM" if margin >= 1.12 else "LOW"


def scan_alerts(since: float | None = None, reset_unverified: bool = False) -> dict:
    """Score windows with the active anomaly model and upsert alert episodes."""
    with _scan_lock:
        row, bundle = ml.active_anomaly()
        if not bundle:
            return dict(ok=False, error="No active anomaly model")
        st = db.settings()
        wsec = bundle["wsec"]
        if reset_unverified:
            db.ex("DELETE FROM alerts WHERE status='UNVERIFIED'")
        lo = None if since is None else since - 3 * 3600
        m, g = F.load_raw(since=lo)
        if m.empty:
            return dict(ok=True, new=0)
        w = F.make_windows(m, g, wsec, bundle["tz"], bundle["baseline"])
        if since is not None:
            w = w[w["win"] >= since - wsec]
        w = ml.score_windows(w, bundle)
        flagged = w[w["flag"]].sort_values(["node_id", "win"])
        by_win = flagged.groupby("win")["node_id"].nunique().to_dict()
        new = 0
        now = time.time()
        for nid, d in flagged.groupby("node_id"):
            ep, last = [], None
            for _, r in d.iterrows():
                if last is not None and r["win"] - last > wsec * 2:
                    new += _store_episode(nid, ep, by_win, st, row["version"], wsec, now); ep = []
                ep.append(r); last = r["win"]
            if ep:
                new += _store_episode(nid, ep, by_win, st, row["version"], wsec, now)
        _last_scan[0] = time.time()
        db.bump()
        return dict(ok=True, new=new, windows=int(len(w)), flagged=int(len(flagged)))


def _store_episode(nid, ep, by_win, st, version, wsec, now) -> int:
    best = max(ep, key=lambda r: r["score"])
    others = any(by_win.get(r["win"], 1) > 1 for r in ep)
    cause, detail = attribute(best, others, st)
    labels = [r["label"] for r in ep if r["label"]]
    truth = max(set(labels), key=labels.count) if labels else ""
    feats = {k: (None if pd.isna(best.get(k)) else round(float(best.get(k)), 3)) for k in
             ["rssi_mean", "lat_mean", "lat_p95", "lat_inet", "loss", "thr_local", "thr_inet", "wired_inet", "nbr_count",
              "d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet", "d_wired", "d_nbr", "inet_ratio"]}
    start, end = float(ep[0]["win"]), float(ep[-1]["win"] + wsec)
    ex = db.one("SELECT id,status FROM alerts WHERE node_id=? AND ts_start=?", (nid, start))
    sev = _severity(float(best["margin"]))
    if ex:
        db.ex("UPDATE alerts SET ts_end=?, windows=?, score=?, severity=?, cause=?, cause_detail=?, features=?, model_version=?, truth=?, updated=? WHERE id=?",
              (end, len(ep), float(best["margin"]), sev, cause, detail, json.dumps(feats), version, truth, now, ex["id"]))
        return 0
    db.ex("""INSERT INTO alerts(node_id,ts_start,ts_end,windows,score,severity,cause,cause_detail,features,model_version,status,truth,created,updated)
             VALUES(?,?,?,?,?,?,?,?,?,?,'UNVERIFIED',?,?,?)""",
          (nid, start, end, len(ep), float(best["margin"]), sev, cause, detail, json.dumps(feats), version, truth, now, now))
    return 1


def maybe_scan(force: bool = False) -> None:
    if not force and time.time() - _last_scan[0] < 15:
        return
    try:
        scan_alerts(since=time.time() - 6 * 3600)
    except Exception:
        pass


def verify_alert(aid: int, action: str, note: str = "") -> dict:
    status = {"confirm": "CONFIRMED", "dismiss": "DISMISSED", "expected": "EXPECTED", "reset": "UNVERIFIED"}.get(action)
    if not status:
        raise ValueError("unknown action")
    a = db.one("SELECT * FROM alerts WHERE id=?", (aid,))
    if not a:
        raise LookupError("Alert not found")
    db.ex("UPDATE alerts SET status=?, note=?, updated=? WHERE id=?", (status, note, time.time(), aid))
    db.audit("verify_alert", f"#{aid} {a['node_id']}", f"{status} {note}")
    db.bump()
    return dict(ok=True, status=status)


# ------------------------------------------------------------------ series / exports
METRIC_COLS = {k: v[1] for k, v in ml.FORECAST_METRICS.items()}
METRIC_COLS["latency_inet_ms"] = "latency_inet_ms"
METRIC_COLS["neighbor_count"] = "neighbor_count"
METRIC_LABEL = {k: v[0] for k, v in ml.FORECAST_METRICS.items()}
METRIC_LABEL.update(latency_inet_ms="Latency to internet (ms)", neighbor_count="Neighbouring APs")


def series(metric: str, hours: float, nodes: list[str] | None = None) -> dict:
    if metric not in METRIC_COLS:
        raise ValueError("unknown metric")
    now = time.time(); since = now - hours * 3600
    m, _ = F.load_raw(since=since)
    if m.empty:
        return dict(ok=True, series={}, alerts=[], events=[], label=METRIC_LABEL[metric])
    bucket = 0 if hours <= 36 else 900 if hours <= 24 * 8 else 3600
    out = {}
    for nid, d in m.groupby("node_id"):
        if nodes and nid not in nodes:
            continue
        if bucket:
            k = (d["ts"] // bucket * bucket)
            s = d.groupby(k)[METRIC_COLS[metric]].mean()
            out[nid] = [[float(t), round(float(v), 2)] for t, v in s.items() if v == v]
        else:
            out[nid] = [[float(t), round(float(v), 2)] for t, v in zip(d["ts"], d[METRIC_COLS[metric]]) if v == v]
    al = db.q("SELECT id,node_id,ts_start,ts_end,severity,cause,status,truth FROM alerts WHERE ts_end>=? ORDER BY ts_start", (since,))
    ev = db.q("SELECT node_id,ts_start,ts_end,type FROM sim_events WHERE ts_end>=?", (since,))
    return dict(ok=True, series=out, alerts=al, events=ev, label=METRIC_LABEL[metric], since=since, until=now, bucket=bucket)


def measurements(node: str = "", source: str = "", limit: int = 250, since: float | None = None) -> list[dict]:
    w, a = [], []
    if node:
        w.append("node_id=?"); a.append(node)
    if source:
        w.append("source=?"); a.append(source)
    if since:
        w.append("ts>=?"); a.append(since)
    where = ("WHERE " + " AND ".join(w)) if w else ""
    rows = db.q(f"""SELECT m.*, b.name AS building, n.floor, n.area FROM measurements m
                    LEFT JOIN nodes n ON n.node_id=m.node_id LEFT JOIN buildings b ON b.id=n.building_id
                    {where.replace('node_id', 'm.node_id').replace('source', 'm.source').replace(' ts', ' m.ts')}
                    ORDER BY m.ts DESC LIMIT ?""", (*a, int(limit)))
    return rows


# ------------------------------------------------------------------ state
def node_status(n: dict, st: dict, now: float) -> str:
    if not n["last_seen"]:
        return "NEVER"
    return "ONLINE" if now - n["last_seen"] <= st["online_timeout_s"] else "OFFLINE"


def _spark(now: float) -> dict:
    key = int(now // 20)
    if _spark_cache["k"] == (key, db.data_ver()):
        return _spark_cache["v"]
    m, _ = F.load_raw(since=now - 24 * 3600)
    out: dict = {}
    if not m.empty:
        m = m.copy(); m["b"] = m["ts"] // 1800 * 1800
        for nid, d in m.groupby("node_id"):
            g = d.groupby("b").agg(thr=("throughput_internet_mbps", "mean"), lat=("latency_ms_mean", "mean"), rssi=("rssi_dbm", "mean"))
            out[nid] = dict(thr=[round(float(x), 2) for x in g["thr"]], lat=[round(float(x), 2) for x in g["lat"]],
                            rssi=[round(float(x), 1) for x in g["rssi"]])
    _spark_cache["k"] = (key, db.data_ver()); _spark_cache["v"] = out
    return out


def build_state() -> dict:
    now = time.time()
    k = (int(now // 3), db.data_ver())
    if _state_cache["k"] == k:
        return _state_cache["v"]
    st = db.settings()
    nodes = db.q("""SELECT n.*, b.name AS building, b.code AS building_code FROM nodes n LEFT JOIN buildings b ON b.id=n.building_id ORDER BY n.kind, n.node_id""")
    since1h = now - 3600
    last = {r["node_id"]: r for r in db.q("""SELECT m.* FROM measurements m JOIN (SELECT node_id, MAX(ts) AS t FROM measurements GROUP BY node_id) x
                                             ON x.node_id=m.node_id AND x.t=m.ts""")}
    hr = {r["node_id"]: r for r in db.q("""SELECT node_id, AVG(rssi_dbm) rssi, AVG(latency_ms_mean) lat, AVG(packet_loss_pct) loss,
            AVG(throughput_local_mbps) thr_l, AVG(throughput_internet_mbps) thr_i, AVG(neighbor_count) nbr, COUNT(*) n
            FROM measurements WHERE ts>=? GROUP BY node_id""", (since1h,))}
    alerts_open = db.q("SELECT * FROM alerts WHERE status='UNVERIFIED' AND ts_end>=? ORDER BY ts_start DESC", (now - 6 * 3600,))
    open_nodes = {a["node_id"]: a for a in alerts_open}
    for n in nodes:
        n["status"] = node_status(n, st, now)
        n["placed"] = n["latitude"] is not None
        n["delivery_pct"] = round(100 * n["seq_received"] / n["seq_expected"], 1) if n["seq_expected"] else None
        n["last_record"] = last.get(n["node_id"])
        n["hour"] = hr.get(n["node_id"])
        a = open_nodes.get(n["node_id"])
        n["health"] = ("OFFLINE" if n["status"] == "OFFLINE" else "NEVER" if n["status"] == "NEVER"
                       else "DEGRADED" if a else "NORMAL") if n["kind"] == "NODE" else n["status"]
        n["open_alert"] = a["id"] if a else None
        n.pop("api_key", None)
    sensing = [n for n in nodes if n["kind"] == "NODE"]
    gw = next((n for n in nodes if n["kind"] == "SERVER"), None)
    gwt = db.one("SELECT * FROM gateway_tests ORDER BY ts DESC LIMIT 1")
    arow, abundle = ml.active_anomaly()
    frow, _fb = ml.active_forecast()
    pred = ml.predicted_degradation(st, [n["node_id"] for n in sensing]) if frow else []
    flagged24 = db.scalar("SELECT COALESCE(SUM(windows),0) FROM alerts WHERE ts_end>=?", (now - 24 * 3600,), 0)
    tot24 = max(1, int(24 * 3600 / (int(st["window_min"]) * 60)) * max(1, len(sensing)))
    meas_total = db.scalar("SELECT COUNT(*) FROM measurements", (), 0)
    sim_total = db.scalar("SELECT COUNT(*) FROM measurements WHERE source='SIMULATED'", (), 0)
    real_total = meas_total - sim_total
    last_sync = db.scalar("SELECT MAX(ts) FROM measurements")
    last_esp = db.scalar("SELECT MAX(ts) FROM measurements WHERE source='ESP32'")
    ev_recent = db.q("SELECT * FROM alerts ORDER BY ts_start DESC LIMIT 60")
    allhr = db.one("SELECT AVG(rssi_dbm) rssi, AVG(latency_ms_mean) lat, AVG(throughput_internet_mbps) thr_i, AVG(throughput_local_mbps) thr_l, AVG(packet_loss_pct) loss FROM measurements WHERE ts>=?", (since1h,)) or {}
    state = dict(
        now=now, settings=st, nodes=nodes, buildings=db.q("SELECT * FROM buildings ORDER BY id"),
        gateway=dict(node=gw, last=gwt),
        kpi=dict(nodes_total=len(sensing), nodes_online=sum(1 for n in sensing if n["status"] == "ONLINE"),
                 nodes_sim=sum(1 for n in sensing if n["status"] == "ONLINE" and n["last_source"] == "SIMULATED"),
                 nodes_offline=sum(1 for n in sensing if n["status"] == "OFFLINE"),
                 open_alerts=len(alerts_open), high_alerts=sum(1 for a in alerts_open if a["severity"] == "HIGH"),
                 unverified=db.scalar("SELECT COUNT(*) FROM alerts WHERE status='UNVERIFIED'", (), 0),
                 healthy_pct=round(100 * max(0, 1 - flagged24 / tot24), 1), predicted=len(pred),
                 records=meas_total, records_sim=sim_total, records_real=real_total, last_sync=last_sync, last_esp32=last_esp,
                 now_rssi=allhr.get("rssi"), now_lat=allhr.get("lat"), now_thr_i=allhr.get("thr_i"), now_thr_l=allhr.get("thr_l"),
                 now_loss=allhr.get("loss"), gateway_online=bool(gw and gw["status"] == "ONLINE")),
        alerts=ev_recent, alerts_open=alerts_open, predicted=pred[:12], spark=_spark(now),
        ml=dict(anomaly=_model_brief(arow), forecast=_model_brief(frow),
                feedback=dict(confirmed=db.scalar("SELECT COUNT(*) FROM alerts WHERE status='CONFIRMED'", (), 0),
                              dismissed=db.scalar("SELECT COUNT(*) FROM alerts WHERE status='DISMISSED'", (), 0))),
        system=dict(uptime_s=now - START, db_mb=_db_mb(), rejected=list(REJECTED.values()),
                    boot=BOOT, auto_sim=int(st.get("auto_sim_s", 0) or 0), pending_sim=sim_total > 0),
        audit=db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 30"),
    )
    _state_cache.update(k=k, v=state)
    return state


def _model_brief(row):
    if not row:
        return None
    m = json.loads(row["metrics"]) if row["metrics"] else {}
    out = dict(version=row["version"], name=row["name"], created=row["created"], simulated=bool(row["simulated"]),
               n_train=row["n_train"], n_val=row["n_val"], n_test=row["n_test"])
    if row["kind"] == "anomaly":
        c = {x["model"]: x["test"] for x in m.get("comparison", [])}
        out.update(f1_if=c.get("Isolation Forest", {}).get("f1"), f1_fixed=c.get("Fixed thresholds (baseline)", {}).get("f1"),
                   precision=c.get("Isolation Forest", {}).get("precision"), recall=c.get("Isolation Forest", {}).get("recall"))
    else:
        out.update(skill=m.get("deployed_skill"), series=len(m.get("groups", [])), horizon=m.get("horizon"))
    return out


def _db_mb() -> float:
    try:
        import os
        return round(os.path.getsize(db.DB_PATH) / 1e6, 1)
    except Exception:
        return 0.0


START = time.time()
BOOT = dict(running=False, step="", done=False, error="")
