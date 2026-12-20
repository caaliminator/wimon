"""Raspberry Pi 3 B+ gateway agent for WiMon-CSUCC (runs on the wired Pi, standard library only).

What it does
  1. Serves a fixed test file over HTTP (default port 8080) - the ESP32-C5 nodes download it to measure the Wi-Fi-leg throughput.
  2. Every INTERVAL seconds measures the WIRED path: latency/loss to an internet host (system `ping`) and download throughput of an
     external test file, then POSTs the result to the WiMon server (/api/gateway). This is the reference that separates
     "Wi-Fi problem" from "upstream / WAN problem".

Run (on the Pi):   python3 gateway_agent.py --server http://<laptop-ip>:5000 --internet-file https://<test-file-url>
Keep the external test file small (a few MB) and get CSUCC network-office approval before running periodic tests on the campus network.
"""
import argparse
import http.server
import json
import os
import re
import socketserver
import subprocess
import threading
import time
import urllib.request


def serve_file(port: int, size_mb: int):
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gw_files")
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "testfile.bin")
    if not os.path.exists(path) or os.path.getsize(path) != size_mb * 1024 * 1024:
        with open(path, "wb") as f:
            f.write(os.urandom(size_mb * 1024 * 1024))

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=root, **k)

        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"serving {path} on port {port}  ->  http://<pi-ip>:{port}/testfile.bin")


def ping(host: str, count: int = 5):
    try:
        out = subprocess.run(["ping", "-c", str(count), "-W", "2", host], capture_output=True, text=True, timeout=30).stdout
        loss = float(re.search(r"([\d.]+)% packet loss", out).group(1))
        m = re.search(r"= [\d.]+/([\d.]+)/", out)
        return (float(m.group(1)) if m else None), loss
    except Exception:
        return None, 100.0


def download_mbps(url: str, max_bytes: int = 8 * 1024 * 1024):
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


def post(url, body, key=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **({"X-API-Key": key} if key else {})})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True, help="WiMon server, e.g. http://192.168.1.20:5000")
    ap.add_argument("--id", default="GW-01")
    ap.add_argument("--key", default=None, help="gateway API key (only if 'Require API key' is on)")
    ap.add_argument("--internet-file", required=True, help="small external test file URL (a few MB)")
    ap.add_argument("--ping-host", default="1.1.1.1")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--file-mb", type=int, default=2)
    a = ap.parse_args()
    serve_file(a.port, a.file_mb)
    while True:
        lat, loss = ping(a.ping_host)
        mbps = download_mbps(a.internet_file)
        body = dict(node_id=a.id, ts=time.time(), wired_inet_mbps=mbps, wired_latency_ms=lat, wired_loss_pct=loss)
        try:
            print(time.strftime("%H:%M:%S"), body, post(a.server.rstrip("/") + "/api/gateway", body, a.key))
        except Exception as e:
            print("post failed:", e)
        time.sleep(a.interval)
