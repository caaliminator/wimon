"""SQLite storage for WiMon-CSUCC: schema, seed data, small query helpers."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time

from . import CAMPUS_REF

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("WIMON_DB", os.path.join(BASE_DIR, "wimon.db"))
MODEL_DIR = os.path.join(BASE_DIR, "models")

_local = threading.local()
_ver_lock = threading.Lock()
_DATA_VER = [0]


def data_ver() -> int:
    return _DATA_VER[0]


def bump() -> None:
    with _ver_lock:
        _DATA_VER[0] += 1


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.c = c
    return c


def q(sql: str, args=()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql: str, args=()) -> dict | None:
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def scalar(sql: str, args=(), default=None):
    r = conn().execute(sql, args).fetchone()
    return default if r is None or r[0] is None else r[0]


def ex(sql: str, args=()) -> int:
    c = conn()
    cur = c.execute(sql, args)
    c.commit()
    return cur.lastrowid


def exmany(sql: str, rows) -> None:
    c = conn()
    c.executemany(sql, rows)
    c.commit()


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS buildings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, name TEXT, latitude REAL, longitude REAL,
  floors INTEGER DEFAULT 1, approx INTEGER DEFAULT 1, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS nodes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT UNIQUE, name TEXT, kind TEXT DEFAULT 'NODE',
  building_id INTEGER, floor TEXT DEFAULT '1', area TEXT DEFAULT '', latitude REAL, longitude REAL,
  hardware TEXT DEFAULT '', firmware TEXT DEFAULT '', bands TEXT DEFAULT '2.4 + 5 GHz',
  api_key TEXT, created REAL, last_seen REAL, last_source TEXT, last_batch INTEGER DEFAULT 0,
  total_records INTEGER DEFAULT 0, last_seq INTEGER, seq_expected INTEGER DEFAULT 0, seq_received INTEGER DEFAULT 0,
  uptime_s REAL, free_heap INTEGER, ip TEXT, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS measurements (
  id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT, node_id TEXT NOT NULL, ts REAL NOT NULL,
  connected_bssid TEXT, ssid TEXT, rssi_dbm REAL, channel INTEGER, band TEXT,
  neighbor_count INTEGER, neighbor_max_rssi REAL,
  latency_ms_mean REAL, latency_ms_p95 REAL, latency_inet_ms REAL, packet_loss_pct REAL,
  throughput_local_mbps REAL, throughput_internet_mbps REAL,
  target TEXT, test_type TEXT, source TEXT DEFAULT 'ESP32', label TEXT DEFAULT '', seq INTEGER, received REAL,
  UNIQUE(node_id, ts));
CREATE INDEX IF NOT EXISTS ix_meas_ts ON measurements(ts);
CREATE INDEX IF NOT EXISTS ix_meas_node_ts ON measurements(node_id, ts);
CREATE TABLE IF NOT EXISTS gateway_tests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT, ts REAL NOT NULL, wired_inet_mbps REAL,
  wired_latency_ms REAL, wired_loss_pct REAL, source TEXT DEFAULT 'SIMULATED', UNIQUE(node_id, ts));
CREATE INDEX IF NOT EXISTS ix_gw_ts ON gateway_tests(ts);
CREATE TABLE IF NOT EXISTS sim_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts_start REAL, ts_end REAL, node_id TEXT, type TEXT, severity REAL, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT, ts_start REAL, ts_end REAL, windows INTEGER DEFAULT 1,
  score REAL, severity TEXT, cause TEXT, cause_detail TEXT, features TEXT, model_version TEXT,
  status TEXT DEFAULT 'UNVERIFIED', note TEXT DEFAULT '', truth TEXT DEFAULT '', created REAL, updated REAL,
  UNIQUE(node_id, ts_start));
CREATE TABLE IF NOT EXISTS models (
  id INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT, kind TEXT, name TEXT, created REAL, active INTEGER DEFAULT 0,
  simulated INTEGER DEFAULT 0, n_train INTEGER, n_val INTEGER, n_test INTEGER, metrics TEXT, params TEXT, path TEXT);
CREATE TABLE IF NOT EXISTS floors (
  id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER, floor TEXT, name TEXT, width_m REAL, height_m REAL,
  aps TEXT, walls TEXT, candidates TEXT, truth TEXT, zones TEXT, synthetic INTEGER DEFAULT 1, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS survey_points (
  id INTEGER PRIMARY KEY AUTOINCREMENT, floor_id INTEGER, x REAL, y REAL, rssi_dbm REAL, source TEXT DEFAULT 'SIMULATED', ts REAL);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, action TEXT, target TEXT, detail TEXT);
"""

DEFAULTS = {
    "interval_s": 300,            # node measurement interval
    "online_timeout_s": 900,      # node considered offline after this silence (3 intervals)
    "tz_offset_h": 8,             # Philippines (UTC+8) - drives hour-of-day / class-day features
    "window_min": 15,             # anomaly window length
    "thr_rssi_dbm": -75,          # degradation thresholds (placeholders - tune from the baseline survey)
    "thr_latency_ms": 30,
    "thr_loss_pct": 2.0,
    "thr_local_mbps": 18,
    "thr_inet_mbps": 6,
    "coverage_tau_dbm": -70,
    "place_lambda": 0.02,
    "place_kmax": 3,
    "ga_pop": 40,
    "ga_gens": 60,
    "forecast_horizon_h": 24,
    "monitored_ssid": "EXAMPLE-SSID",
    "require_auth": 0,
    "probe_interval_s": 0,        # wired reference test by the server itself (0 = off; 300 once approved)
    "probe_ping_host": "1.1.1.1",
    "probe_inet_file": "",        # small external test file URL, approved by CSUCC IT
    "auto_sim_s": 0,
    "demo_data": 1,
}


def settings() -> dict:
    out = dict(DEFAULTS)
    for r in q("SELECT key,value FROM settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except Exception:
            out[r["key"]] = r["value"]
    return out


def set_setting(key: str, value) -> None:
    ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def audit(action: str, target: str = "", detail: str = "") -> None:
    ex("INSERT INTO audit(ts,action,target,detail) VALUES(?,?,?,?)", (time.time(), action, target, detail))


# The study site is a single building: the CSUCC Atheneum (university library).
# The coordinate is APPROXIMATE - confirm with the map picker.
SEED_BUILDINGS = [
    ("ATHE", "CSUCC Atheneum (Library)", 9.117818, 125.535292, 1,
     "Approximate position - confirm on the map. Study site of WiMon-CSUCC."),
]
# Three ESP32-C5 nodes inside the Atheneum, one per monitored zone, plus the laptop/desktop server.
# There is no separate gateway device: the server is wired to the campus network and measures the
# wired reference path itself (wimon/probe.py) and serves the nodes' throughput test file.
# (node_id, name, kind, building code, floor, area, hardware, firmware)
SEED_NODES = [
    ("N1", "Reading hall node", "NODE", "ATHE", "G", "Main reading hall (Biblioteca side)", "ESP32-C5 DevKit", "wimon-c5/0.1.0"),
    ("N2", "Graduates wing node", "NODE", "ATHE", "G", "Graduates room / QUAMS wing (east)", "ESP32-C5 DevKit", "wimon-c5/0.1.0"),
    ("N3", "West wing node", "NODE", "ATHE", "G", "Museum / PWD area (west)", "ESP32-C5 DevKit", "wimon-c5/0.1.0"),
    ("SRV-01", "WiMon server", "SERVER", "ATHE", "G", "Technical room (wired)", "Laptop / desktop (wired to the campus network)", "wimon-server/0.2.0"),
]
# Approximate position of each node INSIDE the Atheneum, in floor-plan metres (x east, y south from the
# north-west corner).  These drive the floor-plan markers; the map markers use the lat/lon offsets below.
NODE_PLAN_XY = {"N1": (14.0, 7.0), "N2": (28.4, 6.5), "N3": (4.5, 5.0), "SRV-01": (1.8, 8.3)}


def init(reset: bool = False) -> None:
    os.makedirs(MODEL_DIR, exist_ok=True)
    if reset and os.path.exists(DB_PATH):
        c = getattr(_local, "c", None)
        if c:
            c.close()
            _local.c = None
        os.remove(DB_PATH)
    conn().executescript(SCHEMA)
    _add_missing_columns()
    conn().commit()
    if not scalar("SELECT COUNT(*) FROM buildings"):
        seed_registry()
    else:
        migrate_to_atheneum()
        migrate_drop_gateway()


# Columns added after the first release; CREATE TABLE IF NOT EXISTS will not add them to an existing file.
_LATER_COLUMNS = {"floors": [("zones", "TEXT")]}


def _add_missing_columns() -> None:
    for table, cols in _LATER_COLUMNS.items():
        have = {r["name"] for r in q(f"PRAGMA table_info({table})")}
        for name, decl in cols:
            if name not in have:
                conn().execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


# Codes seeded by the three-building version of the prototype, before the study was narrowed to the Atheneum.
LEGACY_CODES = ("ACAD", "LIB", "ADMIN")


def migrate_to_atheneum() -> bool:
    """Re-point an existing database from the three-building seed to the single Atheneum site.

    Measurements, alerts and models are kept: the node IDs (N1/N2/N3/GW-01) do not change, only the site
    they belong to, their names and their positions.  The three old floor plans and their simulated survey
    points are removed so the Atheneum plan can be seeded in their place.
    """
    codes = {b["code"] for b in q("SELECT code FROM buildings")}
    if "ATHE" in codes or not (codes & set(LEGACY_CODES)):
        return False

    old = q("SELECT * FROM buildings WHERE code IN (?,?,?)", LEGACY_CODES)
    # Reuse the old Library coordinate if it was confirmed on the map; otherwise fall back to the seed.
    lib = next((b for b in old if b["code"] == "LIB"), None)
    code, name, lat, lon, floors, note = SEED_BUILDINGS[0]
    if lib and not lib["approx"] and lib["latitude"] is not None:
        lat, lon, note = lib["latitude"], lib["longitude"], "Position carried over from the Library record."
    ex("INSERT INTO buildings(code,name,latitude,longitude,floors,approx,note) VALUES(?,?,?,?,?,?,?)",
       (code, name, lat, lon, floors, 0 if (lib and not lib["approx"]) else 1, note))
    athe = one("SELECT * FROM buildings WHERE code='ATHE'")

    # Move every node into the Atheneum and give it its zone name, area and floor-plan position.
    M_LAT, M_LON = 9.045e-6, 9.098e-6
    cx, cy = 16.0, 7.0
    for nid, nname, kind, _c, floor, area, hw, fw in SEED_NODES:
        x, y = NODE_PLAN_XY.get(nid, (cx, cy))
        ex("""UPDATE nodes SET building_id=?, name=?, floor=?, area=?, latitude=?, longitude=?
              WHERE node_id=?""",
           (athe["id"], nname, floor, area, athe["latitude"] - (y - cy) * M_LAT,
            athe["longitude"] + (x - cx) * M_LON, nid))
    # Any other node the user added by hand still points at a building that is about to go.
    ex("UPDATE nodes SET building_id=? WHERE building_id IN (SELECT id FROM buildings WHERE code IN (?,?,?))",
       (athe["id"], *LEGACY_CODES))

    old_ids = [b["id"] for b in old]
    marks = ",".join("?" * len(old_ids))
    ex(f"DELETE FROM survey_points WHERE floor_id IN (SELECT id FROM floors WHERE building_id IN ({marks}))", old_ids)
    ex(f"DELETE FROM floors WHERE building_id IN ({marks})", old_ids)
    ex(f"DELETE FROM buildings WHERE id IN ({marks})", old_ids)

    kept = scalar("SELECT COUNT(*) FROM measurements", (), 0)
    audit("migrate", "ATHE",
          f"Re-scoped from {', '.join(LEGACY_CODES)} to the CSUCC Atheneum. "
          f"{kept} existing measurement(s) kept; they were generated with the previous three-building "
          f"profiles, so clear them (Settings) and regenerate before quoting any number.")
    bump()
    return True


def migrate_drop_gateway() -> bool:
    """Replace the separate Raspberry Pi gateway with the WiMon server itself.

    The wired reference test and the nodes' throughput test file both moved onto the machine that runs
    WiMon-CSUCC (wimon/probe.py and /testfile.bin), so the gateway device is gone.  The stored wired
    readings are kept: only the node that owns them is renamed.
    """
    gw = one("SELECT * FROM nodes WHERE kind='GATEWAY' OR node_id='GW-01' LIMIT 1")
    if not gw:
        return False
    nid, name, kind, _c, floor, area, hw, fw = SEED_NODES[-1]
    if one("SELECT 1 FROM nodes WHERE node_id=?", (nid,)):
        ex("DELETE FROM nodes WHERE id=?", (gw["id"],))          # server row already exists
    else:
        ex("""UPDATE nodes SET node_id=?, name=?, kind=?, hardware=?, firmware=?, floor=?, area=?, bands=?
              WHERE id=?""", (nid, name, kind, hw, fw, floor, area, "wired (Ethernet)", gw["id"]))
        ex("UPDATE gateway_tests SET node_id=? WHERE node_id=?", (nid, gw["node_id"]))
    ex("UPDATE gateway_tests SET source='SERVER' WHERE source='GATEWAY'")
    audit("migrate", nid, f"Raspberry Pi gateway ({gw['node_id']}) replaced by the WiMon server; "
                          f"wired reference readings kept.")
    bump()
    return True


def seed_registry() -> None:
    for code, name, lat, lon, floors, note in SEED_BUILDINGS:
        ex("INSERT OR IGNORE INTO buildings(code,name,latitude,longitude,floors,approx,note) VALUES(?,?,?,?,?,1,?)",
           (code, name, lat, lon, floors, note))
    bmap = {b["code"]: b for b in q("SELECT * FROM buildings")}
    # Convert each node's floor-plan position (metres from the north-west corner) into a map offset from
    # the building centre, so the campus map and the floor plan agree.  ~1 m at CSUCC's latitude:
    M_LAT, M_LON = 9.045e-6, 9.098e-6
    cx, cy = 16.0, 7.0   # centre of the estimated 32 x 14 m Atheneum footprint
    offs = {nid: (-(y - cy) * M_LAT, (x - cx) * M_LON) for nid, (x, y) in NODE_PLAN_XY.items()}
    for nid, name, kind, code, floor, area, hw, fw in SEED_NODES:
        b = bmap[code]
        dy, dx = offs.get(nid, (0, 0))
        ex("""INSERT OR IGNORE INTO nodes(node_id,name,kind,building_id,floor,area,latitude,longitude,hardware,firmware,
              bands,api_key,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
           (nid, name, kind, b["id"], floor, area, b["latitude"] + dy, b["longitude"] + dx, hw, fw,
            "2.4 + 5 GHz" if kind == "NODE" else "wired (Ethernet)", secrets.token_hex(12), time.time()))
