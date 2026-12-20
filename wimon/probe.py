"""Wired reference test, measured by the WiMon server itself (standard library only).

This replaces the separate Raspberry Pi gateway.  The laptop or desktop running WiMon-CSUCC is wired to
the campus network, so it can measure the wired path directly:

  * latency and packet loss to a reference host (system `ping`), and
  * download throughput of a small external test file.

That wired reading is the reference that separates a Wi-Fi problem from an upstream / WAN problem: when a
node's internet throughput falls but the server's wired throughput is normal, the fault is on the Wi-Fi leg;
when both fall together, it is upstream.  Results are stored in `gateway_tests` with source 'SERVER'.

The server also serves the fixed test file the ESP32-C5 nodes download for their Wi-Fi-leg throughput test
(see /testfile.bin in app.py), so no second machine is needed.

Get CSUCC network-office approval before running periodic tests on the campus network.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import urllib.request

from . import db

TESTFILE_MB = 2
_testfile_lock = threading.Lock()
_stop = threading.Event()


def testfile_path() -> str:
    """Path of the fixed file the nodes download; created on first use."""
    path = os.path.join(db.BASE_DIR, "testfile.bin")
    want = TESTFILE_MB * 1024 * 1024
    with _testfile_lock:
        if not os.path.exists(path) or os.path.getsize(path) != want:
            with open(path, "wb") as f:
                f.write(os.urandom(want))
    return path


def ping(host: str, count: int = 5) -> tuple[float | None, float]:
    """Mean round-trip time (ms) and packet loss (%) using the system ping. Works on Windows and Linux."""
    win = os.name == "nt"
    cmd = ["ping", "-n" if win else "-c", str(count)] + ([] if win else ["-W", "2"]) + [host]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return None, 100.0
    loss = 100.0
    m = re.search(r"([\d.]+)%\s*(?:packet\s*)?loss", out, re.I)
    if m:
        loss = float(m.group(1))
    rtt = None
    m = re.search(r"=\s*[\d.]+/([\d.]+)/", out)          # linux/mac: min/avg/max
    if m:
        rtt = float(m.group(1))
    else:
        m = re.search(r"Average\s*=\s*(\d+)\s*ms", out, re.I)   # windows
        if m:
            rtt = float(m.group(1))
    return rtt, loss


def download_mbps(url: str, max_bytes: int = 8 * 1024 * 1024) -> float | None:
    t0, got = time.time(), 0
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            while got < max_bytes:
                chunk = r.read(65536)
                if not chunk:
                    break
                got += len(chunk)
    except Exception:
        return None
    dt = max(time.time() - t0, 1e-3)
    return round(got * 8 / dt / 1e6, 2)


def server_node_id() -> str:
    r = db.one("SELECT node_id FROM nodes WHERE kind='SERVER' LIMIT 1")
    return r["node_id"] if r else "SRV-01"


def run_once() -> dict:
    """Measure the wired path once and store it. Returns the stored row."""
    st = db.settings()
    host = st.get("probe_ping_host") or "1.1.1.1"
    url = st.get("probe_inet_file") or ""
    lat, loss = ping(host)
    mbps = download_mbps(url) if url else None
    ts = time.time()
    nid = server_node_id()
    db.ex("""INSERT OR IGNORE INTO gateway_tests(node_id,ts,wired_inet_mbps,wired_latency_ms,wired_loss_pct,source)
             VALUES(?,?,?,?,?,'SERVER')""", (nid, ts, mbps, lat, loss))
    db.ex("UPDATE nodes SET last_seen=?, last_source='SERVER' WHERE node_id=?", (ts, nid))
    db.bump()
    return dict(node_id=nid, ts=ts, wired_inet_mbps=mbps, wired_latency_ms=lat, wired_loss_pct=loss,
                ping_host=host, file_url=url or None)


def loop(stop: threading.Event | None = None) -> None:
    """Background thread: run the wired reference test every `probe_interval_s` seconds (0 = off)."""
    ev = stop or _stop
    while not ev.is_set():
        st = db.settings()
        every = int(st.get("probe_interval_s") or 0)
        if every <= 0:
            ev.wait(30)
            continue
        try:
            run_once()
        except Exception as e:                                    # never kill the thread
            db.audit("probe_error", "SRV-01", str(e)[:200])
        ev.wait(max(every, 30))


def start() -> threading.Thread:
    t = threading.Thread(target=loop, daemon=True, name="wimon-probe")
    t.start()
    return t
