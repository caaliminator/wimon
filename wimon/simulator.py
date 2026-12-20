"""Simulated ESP32-C5 node + wired-reference measurements (clearly tagged SIMULATED).

The simulator exists only so the dashboard, models and optimizer can be developed and demonstrated before the
hardware arrives.  Everything it produces is synthetic: it must never be reported as a CSUCC result.
Events (AP_OFF, CONGESTION, UPSTREAM, INTERFERENCE) are injected with known start/end so detection can be scored.
"""
from __future__ import annotations

import time
import zlib

import numpy as np

from . import db

# Per-zone profile for the three nodes inside the CSUCC Atheneum: rssi base, neighbor base,
# load shape ('class' | 'library' | 'office'), load scale.
# N1 main reading hall - busiest, closest to the assumed AP.
# N2 graduates / QUAMS wing (east) - behind partitions and furthest from the AP, so the weakest zone.
# N3 museum / PWD / technical wing (west) - staff-hour pattern, moderate signal.
PROFILES = {
    "N1": dict(rssi=-60, nbr=12, shape="library", scale=1.00, bssid="02:AC:AD:00:00:01", ch=36),
    "N2": dict(rssi=-71, nbr=9, shape="library", scale=0.65, bssid="02:AC:AD:00:00:02", ch=44),
    "N3": dict(rssi=-67, nbr=10, shape="office", scale=0.55, bssid="02:AC:AD:00:00:03", ch=149),
}
EVENT_TYPES = ["AP_OFF", "CONGESTION", "UPSTREAM", "INTERFERENCE"]


def _g(h, mu, s):
    return np.exp(-((h - mu) / s) ** 2)


def load_curve(ts: np.ndarray, shape: str, tz_h: float) -> np.ndarray:
    """Relative usage load 0..1 from local hour and weekday."""
    loc = ts + tz_h * 3600.0
    h = (loc % 86400) / 3600.0
    dow = ((loc // 86400) + 3) % 7  # 1970-01-01 was a Thursday -> Monday = 0
    if shape == "class":
        base = 0.85 * _g(h, 10.2, 2.0) + 0.80 * _g(h, 14.2, 2.1) + 0.06
    elif shape == "library":
        base = 0.55 * _g(h, 11.0, 2.4) + 0.95 * _g(h, 15.2, 2.6) + 0.30 * _g(h, 19.0, 1.5) + 0.05
    else:  # office hours, sharp 8-17
        base = 0.9 * np.where((h >= 8) & (h <= 17), 1.0, 0.0) * (0.75 + 0.25 * _g(h, 10, 3)) + 0.04
        base = np.convolve(base, np.ones(3) / 3, mode="same")
    wk = np.where(dow < 5, 1.0, np.where(dow == 5, 0.30, 0.12))
    return np.clip(base * wk, 0.02, 1.0)


def gen_events(t0: float, t1: float, rng: np.random.Generator, nodes: list[str]) -> list[dict]:
    """Roughly one labelled event every ~1.5 days, spread so every chronological split contains some."""
    ev = []
    day = 86400.0
    d = t0
    while d < t1 - 3 * 3600:
        if rng.random() < 0.8:
            typ = rng.choice(EVENT_TYPES, p=[0.22, 0.34, 0.20, 0.24])
            start = d + rng.uniform(0.5, 22) * 3600
            dur = rng.uniform(30, 150) * 60
            sev = float(rng.uniform(0.35, 1.0))
            if start + dur > t1:
                d += day
                continue
            targets = nodes if typ == "UPSTREAM" else [str(rng.choice(nodes))]
            for nid in targets:
                ev.append(dict(ts_start=float(start), ts_end=float(start + dur), node_id=nid, type=str(typ), severity=sev))
        d += day
    return ev


def _event_effect(ts: np.ndarray, node_id: str, events: list[dict]):
    """Return per-timestamp (label, severity) for the strongest overlapping event of this node."""
    lab = np.array([""] * len(ts), dtype=object)
    sev = np.zeros(len(ts))
    for e in events:
        if e["node_id"] != node_id:
            continue
        m = (ts >= e["ts_start"]) & (ts <= e["ts_end"]) & (e["severity"] > sev)
        lab[m] = e["type"]
        sev[m] = e["severity"]
    return lab, sev


def generate(ts: np.ndarray, node_id: str, events: list[dict], tz_h: float, rng: np.random.Generator,
             ssid: str = "EXAMPLE-SSID") -> dict:
    """Vectorised measurement generation for one node over timestamps `ts` (epoch seconds)."""
    p = PROFILES.get(node_id, PROFILES["N1"])
    n = len(ts)
    load = load_curve(ts, p["shape"], tz_h) * p["scale"]
    # slow day-to-day drift so days are not identical
    day_idx = np.floor((ts + tz_h * 3600) / 86400).astype(int)
    # zlib.crc32 is stable across processes; Python's hash() is salted per run, which would make
    # every regeneration of the dataset produce slightly different numbers.
    drift = 1.0 + 0.10 * np.sin(day_idx * 1.7 + (zlib.crc32(node_id.encode()) % 7))
    load = np.clip(load * drift, 0.02, 1.0)

    rssi = p["rssi"] - 1.5 * load + rng.normal(0, 1.8, n)
    nbr = np.round(p["nbr"] + 6 * load + rng.normal(0, 1.4, n)).clip(1)
    nbr_max = -62 + rng.normal(0, 3, n)
    lat = (6 + 14 * load ** 1.5) * rng.lognormal(0, 0.16, n)
    p95 = lat * (2.0 + rng.normal(0, 0.18, n)).clip(1.3)
    lat_i = (28 + 25 * load ** 1.5) * rng.lognormal(0, 0.10, n)
    loss = (0.15 + 1.1 * load ** 2 + np.abs(rng.normal(0, 0.18, n))).clip(0, 100)
    thr_l = 38 * (1 - 0.45 * load) * rng.lognormal(0, 0.12, n)
    wired = 45 * (1 - 0.5 * load ** 1.2) * rng.lognormal(0, 0.08, n)
    wired_lat = (10 + 6 * load ** 1.5) * rng.lognormal(0, 0.08, n)
    wired_loss = (0.03 + 0.05 * load + np.abs(rng.normal(0, 0.03, n))).clip(0, 100)
    ch = np.full(n, p["ch"])

    lab, sev = _event_effect(ts, node_id, events)
    for typ in EVENT_TYPES:
        m = lab == typ
        if not m.any():
            continue
        s = sev[m]
        k = int(m.sum())
        if typ == "AP_OFF":          # serving AP weak / gone: roam to far AP
            rssi[m] = rssi[m] - (12 + 22 * s) + rng.normal(0, 2, k)
            loss[m] += 2 + 14 * s
            lat[m] *= 1 + 3 * s
            thr_l[m] *= (1 - 0.8 * s)
            lat_i[m] += 30 * s
        elif typ == "CONGESTION":    # radio fine, medium saturated by clients
            lat[m] *= 1 + 3.5 * s
            p95[m] *= 1.5
            loss[m] += 0.5 + 5 * s
            thr_l[m] *= (1 - 0.7 * s)
            nbr[m] += np.round(2 * s)
            lat_i[m] += 25 * s
        elif typ == "UPSTREAM":      # WAN problem: Wi-Fi leg fine, internet + wired both degrade
            wired[m] *= (1 - 0.85 * s)
            wired_lat[m] += 80 * s
            wired_loss[m] += 4 * s
            lat_i[m] += 120 * s
        elif typ == "INTERFERENCE":  # co-channel noise: neighbours up, loss + retries up, RSSI fine
            nbr[m] += np.round(8 + 10 * s)
            nbr_max[m] += 6 * s
            loss[m] += 1.5 + 8 * s
            lat[m] *= 1 + 1.8 * s
            p95[m] *= 1 + 1.2 * s
            thr_l[m] *= (1 - 0.55 * s)
    thr_i = np.minimum(thr_l * 0.85, wired * 0.4) * rng.lognormal(0, 0.10, n)
    thr_i = np.where(lab == "UPSTREAM", np.minimum(thr_i, wired * 0.4), thr_i)

    return dict(
        node_id=node_id, ts=ts, rssi_dbm=np.round(rssi, 1), channel=ch, neighbor_count=nbr.astype(int),
        neighbor_max_rssi=np.round(nbr_max, 1), latency_ms_mean=np.round(lat, 2), latency_ms_p95=np.round(p95, 2),
        latency_inet_ms=np.round(lat_i, 1), packet_loss_pct=np.round(loss, 2), throughput_local_mbps=np.round(thr_l, 2),
        throughput_internet_mbps=np.round(thr_i, 2), label=lab, bssid=p["bssid"], ssid=ssid,
        wired_inet_mbps=np.round(wired, 2), wired_latency_ms=np.round(wired_lat, 1), wired_loss_pct=np.round(wired_loss, 2),
    )


def _store(g: dict, source: str = "SIMULATED") -> int:
    ts = g["ts"]
    rows = []
    now = time.time()
    for i in range(len(ts)):
        t = float(ts[i])
        rows.append((f"{g['node_id']}-{int(t)}", g["node_id"], t, g["bssid"], g["ssid"], float(g["rssi_dbm"][i]),
                     int(g["channel"][i]), "5 GHz", int(g["neighbor_count"][i]), float(g["neighbor_max_rssi"][i]),
                     float(g["latency_ms_mean"][i]), float(g["latency_ms_p95"][i]), float(g["latency_inet_ms"][i]),
                     float(g["packet_loss_pct"][i]), float(g["throughput_local_mbps"][i]),
                     float(g["throughput_internet_mbps"][i]), "gateway+internet", "http_download", source,
                     str(g["label"][i]), None, now))
    db.exmany("""INSERT OR IGNORE INTO measurements(record_id,node_id,ts,connected_bssid,ssid,rssi_dbm,channel,band,
                 neighbor_count,neighbor_max_rssi,latency_ms_mean,latency_ms_p95,latency_inet_ms,packet_loss_pct,
                 throughput_local_mbps,throughput_internet_mbps,target,test_type,source,label,seq,received)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    return len(rows)


def _store_gw(gw_id: str, ts, wired, wl, wloss, source="SIMULATED"):
    db.exmany("INSERT OR IGNORE INTO gateway_tests(node_id,ts,wired_inet_mbps,wired_latency_ms,wired_loss_pct,source) VALUES(?,?,?,?,?,?)",
              [(gw_id, float(ts[i]), float(wired[i]), float(wl[i]), float(wloss[i]), source) for i in range(len(ts))])


def sim_nodes() -> list[str]:
    return [r["node_id"] for r in db.q("SELECT node_id FROM nodes WHERE kind='NODE' ORDER BY node_id")]


def backfill(days: int = 35, seed: int = 7, end_ts: float | None = None) -> dict:
    """Generate `days` of history at the configured interval, ending now, with labelled events."""
    st = db.settings()
    interval = int(st["interval_s"])
    end = float(end_ts or time.time())
    end = end - (end % interval)
    start = end - days * 86400
    ts = np.arange(start, end, interval, dtype=float)
    rng = np.random.default_rng(seed)
    nodes = sim_nodes()
    events = gen_events(start, end, rng, nodes)
    db.exmany("INSERT INTO sim_events(ts_start,ts_end,node_id,type,severity,note) VALUES(?,?,?,?,?,?)",
              [(e["ts_start"], e["ts_end"], e["node_id"], e["type"], e["severity"], "backfill") for e in events])
    total = 0
    gw_id = (db.one("SELECT node_id FROM nodes WHERE kind='SERVER' LIMIT 1") or {}).get("node_id", "SRV-01")
    wired_acc = None
    for nid in nodes:
        g = generate(ts, nid, events, float(st["tz_offset_h"]), rng, st["monitored_ssid"])
        total += _store(g)
        if wired_acc is None:
            wired_acc = g  # the gateway series is shared; any node's wired series has the same events for UPSTREAM
    # gateway: only UPSTREAM events affect the wired path
    up = [e for e in events if e["type"] == "UPSTREAM"]
    g = generate(ts, nodes[0], up, float(st["tz_offset_h"]), rng, st["monitored_ssid"])
    _store_gw(gw_id, ts, g["wired_inet_mbps"], g["wired_latency_ms"], g["wired_loss_pct"])
    now = time.time()
    db.ex("UPDATE nodes SET last_seen=?, last_source='SIMULATED', total_records=(SELECT COUNT(*) FROM measurements WHERE node_id=nodes.node_id) WHERE kind='NODE'", (end,))
    db.ex("UPDATE nodes SET last_seen=?, last_source='SIMULATED' WHERE kind='SERVER'", (end,))
    db.bump()
    return dict(records=total, events=len(events), days=days, start=start, end=end)


def tick(ts: float | None = None) -> dict:
    """One measurement round for every node 'now' (used by Simulated tick / auto-simulation)."""
    st = db.settings()
    t = float(ts or time.time())
    rng = np.random.default_rng(int(t) % 2**32)
    events = db.q("SELECT * FROM sim_events WHERE ts_end >= ? AND ts_start <= ?", (t - 60, t + 60))
    arr = np.array([t])
    n = 0
    nodes = sim_nodes()
    for nid in nodes:
        g = generate(arr, nid, events, float(st["tz_offset_h"]), rng, st["monitored_ssid"])
        n += _store(g)
        db.ex("""UPDATE nodes SET last_seen=?, last_source='SIMULATED', last_batch=1,
                 total_records=(SELECT COUNT(*) FROM measurements WHERE node_id=?) WHERE node_id=?""", (t, nid, nid))
    up = [e for e in events if e["type"] == "UPSTREAM"]
    g = generate(arr, nodes[0], up, float(st["tz_offset_h"]), rng, st["monitored_ssid"])
    gw = (db.one("SELECT node_id FROM nodes WHERE kind='SERVER' LIMIT 1") or {}).get("node_id", "SRV-01")
    _store_gw(gw, arr, g["wired_inet_mbps"], g["wired_latency_ms"], g["wired_loss_pct"])
    db.ex("UPDATE nodes SET last_seen=?, last_source='SIMULATED' WHERE kind='SERVER'", (t,))
    db.bump()
    return dict(records=n, ts=t)


def inject_event(kind: str, node_id: str | None, minutes: int, severity: float) -> dict:
    """Start a labelled event now (lasting `minutes`). UPSTREAM affects all nodes."""
    if kind not in EVENT_TYPES:
        raise ValueError("unknown event type")
    t = time.time()
    nodes = sim_nodes()
    targets = nodes if kind == "UPSTREAM" else [node_id or nodes[0]]
    for nid in targets:   # starts 10 min in the past so the manual rounds below are inside the event
        db.ex("INSERT INTO sim_events(ts_start,ts_end,node_id,type,severity,note) VALUES(?,?,?,?,?,'manual')",
              (t - 600, t + minutes * 60, nid, kind, severity))
    db.bump()
    return dict(nodes=targets, until=t + minutes * 60)
