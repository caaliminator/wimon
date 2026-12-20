"""Post fake ESP32-C5 / gateway uplinks to a running WiMon-CSUCC server (tests the real HTTP path).

Usage:
    python tools/node_simulator.py                       # one round for the three Atheneum nodes + GW-01, http://127.0.0.1:5000
    python tools/node_simulator.py --loop 30             # keep sending every 30 s
    python tools/node_simulator.py --url http://192.168.1.20:5000 --key N1=<api-key>

Only standard-library modules are used. Data posted here has source "ESP32" (it goes through the same endpoint as the real boards),
so remove it afterwards with Settings -> Clear all measurements.
"""
import argparse
import json
import math
import random
import time
import urllib.request

# Atheneum zones: N1 reading hall, N2 graduates wing (weakest), N3 west wing.
NODES = {"N1": (-60, 36), "N2": (-71, 44), "N3": (-67, 149)}
seq = {k: 0 for k in NODES}


def post(url, body, key=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **({"X-API-Key": key} if key else {})})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def load(now):
    h = (time.gmtime(now + 8 * 3600).tm_hour + time.gmtime(now).tm_min / 60)
    return 0.1 + 0.8 * math.exp(-((h - 11) / 3) ** 2)


def round_(url, keys):
    now = time.time()
    ld = load(now)
    for nid, (rssi, ch) in NODES.items():
        seq[nid] += 1
        rec = dict(ts=now, connected_bssid="02:AC:AD:00:00:0" + nid[1], ssid="EXAMPLE-SSID", rssi_dbm=round(rssi + random.gauss(0, 1.8), 1), channel=ch, band="5 GHz",
                   neighbor_count=int(10 + 6 * ld + random.gauss(0, 1.4)), neighbor_max_rssi=-62, latency_ms_mean=round((6 + 14 * ld ** 1.5) * random.lognormvariate(0, .15), 2),
                   latency_ms_p95=round(20 * random.lognormvariate(0, .2), 2), latency_inet_ms=round(30 + 20 * ld, 1), packet_loss_pct=round(abs(random.gauss(0.3, .2)), 2),
                   throughput_local_mbps=round(36 * (1 - .45 * ld) * random.lognormvariate(0, .1), 2), throughput_internet_mbps=round(16 * (1 - .4 * ld) * random.lognormvariate(0, .1), 2))
        print(nid, post(url + "/api/ingest", dict(node_id=nid, seq=seq[nid], firmware="node_simulator/1.0", uptime_s=int(now) % 100000, free_heap=200000, records=[rec]), keys.get(nid)))
    print("GW-01", post(url + "/api/gateway", dict(node_id="GW-01", ts=now, wired_inet_mbps=round(42 * (1 - .4 * ld) * random.lognormvariate(0, .06), 2),
                                                  wired_latency_ms=round(11 + random.gauss(0, 1), 1), wired_loss_pct=0.0), keys.get("GW-01")))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5000")
    ap.add_argument("--loop", type=int, default=0, help="seconds between rounds (0 = once)")
    ap.add_argument("--key", action="append", default=[], help="NODE=api-key (needed only when 'Require API key' is on)")
    a = ap.parse_args()
    keys = dict(k.split("=", 1) for k in a.key)
    while True:
        round_(a.url.rstrip("/"), keys)
        if not a.loop:
            break
        time.sleep(a.loop)
