"""Window features for anomaly detection (computed from raw measurement records)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import db

FEATS = ["rssi_mean", "rssi_std", "rssi_min", "lat_mean", "lat_p95", "lat_inet", "loss", "thr_local", "thr_inet",
         "wired_inet", "nbr_count", "nbr_max_rssi", "d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet", "d_nbr", "d_wired",
         "inet_ratio", "hour_sin", "hour_cos", "weekend"]
FEAT_HELP = {
    "rssi_mean": "mean RSSI of the connected AP in the window", "rssi_std": "RSSI standard deviation",
    "rssi_min": "minimum RSSI", "lat_mean": "mean latency to the gateway (Wi-Fi leg)",
    "lat_p95": "worst 95th-percentile latency", "lat_inet": "mean latency to the internet target",
    "loss": "packet loss %", "thr_local": "download throughput from the gateway (Wi-Fi leg)",
    "thr_inet": "download throughput from the external test file", "wired_inet": "gateway wired throughput (upstream reference)",
    "nbr_count": "neighbouring APs seen", "nbr_max_rssi": "strongest neighbour RSSI",
    "d_rssi": "RSSI minus the node's hour-of-week baseline", "d_lat": "latency ratio vs baseline",
    "d_loss": "loss minus baseline", "d_thr_local": "local throughput ratio vs baseline",
    "d_thr_inet": "internet throughput ratio vs baseline", "d_nbr": "neighbour count minus baseline", "d_wired": "gateway wired throughput ratio vs baseline", "inet_ratio": "node internet ÷ wired internet",
    "hour_sin": "time of day (sin)", "hour_cos": "time of day (cos)", "weekend": "weekend flag",
}


def load_raw(since: float | None = None, until: float | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    w, a = [], []
    if since is not None:
        w.append("ts >= ?"); a.append(since)
    if until is not None:
        w.append("ts <= ?"); a.append(until)
    where = ("WHERE " + " AND ".join(w)) if w else ""
    m = pd.DataFrame(db.q(f"SELECT * FROM measurements {where} ORDER BY ts", a))
    g = pd.DataFrame(db.q(f"SELECT * FROM gateway_tests {where} ORDER BY ts", a))
    return m, g


def _how(ts: pd.Series, tz_h: float) -> pd.Series:
    loc = ts + tz_h * 3600
    dow = ((loc // 86400) + 3) % 7
    hour = ((loc % 86400) // 3600)
    return (dow * 24 + hour).astype(int)


def make_windows(m: pd.DataFrame, g: pd.DataFrame, window_s: int, tz_h: float, baseline: dict | None = None) -> pd.DataFrame:
    """One row per (node, window).  `baseline` (from fit_baseline) adds deviation features."""
    if m.empty:
        return pd.DataFrame()
    m = m.copy()
    m["win"] = (m["ts"] // window_s * window_s).astype(float)
    agg = m.groupby(["node_id", "win"]).agg(
        n=("ts", "size"), rssi_mean=("rssi_dbm", "mean"), rssi_std=("rssi_dbm", "std"), rssi_min=("rssi_dbm", "min"),
        lat_mean=("latency_ms_mean", "mean"), lat_p95=("latency_ms_p95", "max"), lat_inet=("latency_inet_ms", "mean"),
        loss=("packet_loss_pct", "mean"), thr_local=("throughput_local_mbps", "mean"),
        thr_inet=("throughput_internet_mbps", "mean"), nbr_count=("neighbor_count", "mean"),
        nbr_max_rssi=("neighbor_max_rssi", "max"),
        label=("label", lambda s: next((x for x in s if x), "")),
        source=("source", "first"),
    ).reset_index()
    agg["rssi_std"] = agg["rssi_std"].fillna(0.0)
    if g is not None and not g.empty:
        g = g.copy()
        g["win"] = (g["ts"] // window_s * window_s).astype(float)
        gw = g.groupby("win").agg(wired_inet=("wired_inet_mbps", "mean"), wired_lat=("wired_latency_ms", "mean")).reset_index()
        agg = agg.merge(gw, on="win", how="left")
    else:
        agg["wired_inet"] = np.nan
        agg["wired_lat"] = np.nan
    agg["wired_inet"] = agg["wired_inet"].fillna(agg.groupby("node_id")["thr_inet"].transform("median") / 0.4)
    agg["inet_ratio"] = agg["thr_inet"] / agg["wired_inet"].clip(lower=0.1)
    loc = agg["win"] + tz_h * 3600
    hr = (loc % 86400) / 3600.0
    agg["hour_sin"] = np.sin(2 * np.pi * hr / 24)
    agg["hour_cos"] = np.cos(2 * np.pi * hr / 24)
    agg["weekend"] = ((((loc // 86400) + 3) % 7) >= 5).astype(float)
    agg["how"] = _how(agg["win"], tz_h)
    if baseline is not None:
        for col, key, mode in (("d_rssi", "rssi_mean", "diff"), ("d_nbr", "nbr_count", "diff"), ("d_lat", "lat_mean", "ratio"), ("d_loss", "loss", "diff"),
                               ("d_thr_local", "thr_local", "ratio"), ("d_thr_inet", "thr_inet", "ratio")):
            ref = agg.apply(lambda r: baseline_value(baseline, r["node_id"], int(r["how"]), key), axis=1)
            if mode == "diff":
                agg[col] = agg[key] - ref
            else:
                agg[col] = np.log((agg[key].clip(lower=0.05)) / ref.clip(lower=0.05))
        wb = baseline.get("_wired", {"how": {}, "all": 1.0})
        refw = agg["how"].map(lambda h: wb["how"].get(int(h), wb["all"]))
        agg["d_wired"] = np.log(agg["wired_inet"].clip(lower=0.05) / refw.clip(lower=0.05))
    return agg


def fit_baseline(w: pd.DataFrame) -> dict:
    """Median per (node, hour-of-week) with node-level fallback - fitted on TRAINING windows only."""
    base: dict = {}
    for nid, d in w.groupby("node_id"):
        if nid == "_wired":
            continue
        node_med = {k: float(d[k].median()) for k in ("rssi_mean", "lat_mean", "loss", "thr_local", "thr_inet", "nbr_count")}
        by = {}
        for how, dd in d.groupby("how"):
            if len(dd) >= 3:
                by[int(how)] = {k: float(dd[k].median()) for k in node_med}
        base[nid] = {"node": node_med, "how": by}
    wh = {int(h): float(dd["wired_inet"].median()) for h, dd in w.groupby("how") if len(dd) >= 6}
    base["_wired"] = {"how": wh, "all": float(w["wired_inet"].median())}
    return base


def baseline_value(base: dict, node: str, how: int, key: str) -> float:
    b = base.get(node)
    if b is None or node == "_wired":
        return 1.0
    return b["how"].get(how, b["node"])[key] if how in b["how"] else b["node"][key]


def fixed_threshold_flag(w: pd.DataFrame, st: dict) -> np.ndarray:
    """Baseline method: a window is degraded when any raw metric crosses its fixed threshold."""
    return ((w["rssi_mean"] < st["thr_rssi_dbm"]) | (w["lat_mean"] > st["thr_latency_ms"]) | (w["loss"] > st["thr_loss_pct"])
            | (w["thr_local"] < st["thr_local_mbps"]) | (w["thr_inet"] < st["thr_inet_mbps"])).to_numpy()
