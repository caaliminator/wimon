"""Machine learning: anomaly detection (Isolation Forest vs fixed thresholds) and hourly forecasting."""
from __future__ import annotations

import json
import os
import time
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, IsolationForest, RandomForestRegressor

from . import db, features as F

warnings.filterwarnings("ignore")
ANOM_FEATS_DEFAULT = ["rssi_mean", "rssi_std", "lat_mean", "lat_p95", "lat_inet", "loss", "thr_local", "thr_inet",
                      "nbr_count", "nbr_max_rssi", "d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet", "d_nbr", "d_wired",
                      "inet_ratio", "hour_sin", "hour_cos", "weekend"]
FORECAST_METRICS = {
    "rssi_dbm": ("RSSI (dBm)", "rssi_dbm", "low"),
    "latency_ms_mean": ("Latency to gateway (ms)", "latency_ms_mean", "high"),
    "packet_loss_pct": ("Packet loss (%)", "packet_loss_pct", "high"),
    "throughput_local_mbps": ("Wi-Fi throughput (Mbps)", "throughput_local_mbps", "low"),
    "throughput_internet_mbps": ("Internet throughput (Mbps)", "throughput_internet_mbps", "low"),
}
_cache: dict = {"anom": None, "fc": None}


# ------------------------------------------------------------------ metrics
def prf(y, p) -> dict:
    y = np.asarray(y, bool); p = np.asarray(p, bool)
    tp = int((y & p).sum()); fp = int((~y & p).sum()); fn = int((y & ~p).sum()); tn = int((~y & ~p).sum())
    pr = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
    return dict(precision=pr, recall=rc, f1=f1, tp=tp, fp=fp, fn=fn, tn=tn, n=int(len(y)), positives=int(y.sum()))


def _split(w: pd.DataFrame, fr=(0.70, 0.15)):
    """Chronological split on window start time (no shuffling -> no look-ahead leakage)."""
    cut1 = w["win"].quantile(fr[0]); cut2 = w["win"].quantile(fr[0] + fr[1])
    return w[w["win"] <= cut1], w[(w["win"] > cut1) & (w["win"] <= cut2)], w[w["win"] > cut2]


# ------------------------------------------------------------------ anomaly
def _zscore_flag(w, ref_std, z=3.5):
    cols = ["d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet"]
    zz = np.abs(w[cols].to_numpy() / np.array([ref_std[c] for c in cols]))
    return (zz.max(axis=1) > z)


def train_anomaly(contamination: float = 0.03, feats: list[str] | None = None, seed: int = 42) -> dict:
    st = db.settings()
    wsec = int(st["window_min"]) * 60
    tz = float(st["tz_offset_h"])
    feats = [f for f in (feats or ANOM_FEATS_DEFAULT) if f in F.FEATS]
    m, g = F.load_raw()
    if m.empty:
        raise ValueError("No measurements yet - load simulated data or connect the ESP32 nodes first.")
    w0 = F.make_windows(m, g, wsec, tz)
    tr0, _, _ = _split(w0)
    base = F.fit_baseline(tr0)
    w = F.make_windows(m, g, wsec, tz, base)
    w = w[w["n"] >= 1].reset_index(drop=True)
    w["y"] = w["label"].astype(str) != ""
    tr, va, te = _split(w)
    if len(tr) < 50:
        raise ValueError("Not enough windows to train (need at least ~50).")
    iso = IsolationForest(n_estimators=300, contamination=contamination, random_state=seed, n_jobs=1)
    iso.fit(tr[feats])
    s_tr = -iso.score_samples(tr[feats]); s_va = -iso.score_samples(va[feats]); s_te = -iso.score_samples(te[feats])
    thr_default = float(np.quantile(s_tr, 1 - contamination))
    thr, how = thr_default, "train quantile (contamination)"
    if va["y"].sum() >= 3:   # tune the decision threshold on VALIDATION labels only
        best = (-1, thr_default)
        for t in np.unique(np.quantile(s_va, np.linspace(0.80, 0.995, 40))):
            f1 = prf(va["y"], s_va >= t)["f1"]
            if f1 > best[0]:
                best = (f1, float(t))
        thr, how = best[1], "tuned on validation F1"
    ref_std = {c: float(max(tr[c].std(), 1e-6)) for c in ["d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet"]}
    comp = []
    for name, p in (("Fixed thresholds (baseline)", F.fixed_threshold_flag(te, st)),
                    ("Z-score of deviations (baseline)", _zscore_flag(te, ref_std)),
                    ("Isolation Forest", s_te >= thr)):
        comp.append(dict(model=name, val=None, test=prf(te["y"], p)))
    comp[0]["val"] = prf(va["y"], F.fixed_threshold_flag(va, st))
    comp[1]["val"] = prf(va["y"], _zscore_flag(va, ref_std))
    comp[2]["val"] = prf(va["y"], s_va >= thr)
    # per-event-type recall of the Isolation Forest on the test split
    per_type = {}
    p_te = s_te >= thr
    fx_te = F.fixed_threshold_flag(te, st)
    for typ in sorted(set(te.loc[te["y"], "label"])):
        mk = (te["label"] == typ).to_numpy()
        per_type[typ] = dict(n=int(mk.sum()), iforest=float(p_te[mk].mean()), fixed=float(fx_te[mk].mean()))
    simulated = bool((m["source"] == "SIMULATED").mean() > 0.5)
    ver = f"anom-v{(db.scalar('SELECT COUNT(*) FROM models WHERE kind=?', ('anomaly',), 0) or 0) + 1}"
    path = os.path.join(db.MODEL_DIR, ver + ".pkl")
    joblib.dump(dict(model=iso, feats=feats, baseline=base, threshold=thr, ref_std=ref_std, wsec=wsec, tz=tz), path)
    metrics = dict(comparison=comp, per_type=per_type, threshold=thr, threshold_how=how, contamination=contamination,
                   split=dict(train=len(tr), val=len(va), test=len(te)),
                   events=dict(train=int(tr["y"].sum()), val=int(va["y"].sum()), test=int(te["y"].sum())),
                   ts_range=[float(w["win"].min()), float(w["win"].max())],
                   test_from=float(te["win"].min()))
    db.ex("UPDATE models SET active=0 WHERE kind='anomaly'")
    db.ex("""INSERT INTO models(version,kind,name,created,active,simulated,n_train,n_val,n_test,metrics,params,path)
             VALUES(?,?,?,?,1,?,?,?,?,?,?,?)""",
          (ver, "anomaly", "Isolation Forest", time.time(), int(simulated), len(tr), len(va), len(te),
           json.dumps(metrics), json.dumps(dict(features=feats, contamination=contamination, window_s=wsec)), path))
    _cache["anom"] = None
    db.bump()
    db.audit("train_anomaly", ver, f"windows train/val/test {len(tr)}/{len(va)}/{len(te)}; F1(IF)={comp[2]['test']['f1']:.3f}")
    return dict(version=ver, metrics=metrics, simulated=simulated)


def active_anomaly():
    row = db.one("SELECT * FROM models WHERE kind='anomaly' AND active=1 ORDER BY id DESC LIMIT 1")
    if not row:
        return None, None
    if _cache["anom"] and _cache["anom"][0] == row["version"]:
        return row, _cache["anom"][1]
    try:
        bundle = joblib.load(row["path"])
    except Exception:
        return row, None
    _cache["anom"] = (row["version"], bundle)
    return row, bundle


def score_windows(w: pd.DataFrame, bundle) -> pd.DataFrame:
    """Add anomaly_score (>=1 means flagged when scaled by the threshold) and flag."""
    w = w.copy()
    s = -bundle["model"].score_samples(w[bundle["feats"]])
    w["score"] = s
    w["flag"] = s >= bundle["threshold"]
    w["margin"] = s / bundle["threshold"]
    return w


# ------------------------------------------------------------------ forecasting
def hourly_series(m: pd.DataFrame, node: str, col: str) -> pd.Series:
    d = m[m["node_id"] == node]
    if d.empty:
        return pd.Series(dtype=float)
    hr = (d["ts"] // 3600 * 3600).astype(float)
    s = d.groupby(hr)[col].mean()
    full = np.arange(s.index.min(), s.index.max() + 1, 3600.0)
    return s.reindex(full).interpolate(limit=6).ffill().bfill()


def _row(y: np.ndarray, i: int, tz: float, ts: float) -> list[float]:
    loc = ts + tz * 3600
    hr = (loc % 86400) / 3600.0
    dow = ((loc // 86400) + 3) % 7
    lag = lambda k: y[i - k] if i - k >= 0 else y[max(i - 1, 0)]
    # NOTE: y may be a list or ndarray; only indices < i are read (no look-ahead).
    return [np.sin(2 * np.pi * hr / 24), np.cos(2 * np.pi * hr / 24), float(dow >= 5), float(dow),
            lag(1), lag(2), lag(3), lag(24), lag(168), float(np.mean([lag(k) for k in range(1, 7)]))]


def _design(y: np.ndarray, t0: float, tz: float, start: int = 24):
    X, Y, I = [], [], []
    for i in range(start, len(y)):
        X.append(_row(y, i, tz, t0 + 3600 * i)); Y.append(y[i]); I.append(i)
    return np.array(X), np.array(Y), np.array(I)


def _naive(y: np.ndarray, i: int, season: int = 168) -> float:
    return float(y[i - season]) if i - season >= 0 else float(y[max(i - 24, 0)])


def recursive(est, y_hist: np.ndarray, t0: float, tz: float, H: int, kind: str) -> np.ndarray:
    y = list(map(float, y_hist))
    out = []
    for h in range(H):
        i = len(y)
        if kind == "naive":
            arr = np.array(y + [0.0]); v = _naive(arr, i, 168 if i >= 168 else 24)
        else:
            arr = np.array(y + [0.0])
            v = float(est.predict(np.array([_row(arr, i, tz, t0 + 3600 * i)]))[0])
        y.append(v); out.append(v)
    return np.array(out)


def recursive_batch(kind: str, est, y: np.ndarray, origins: list[int], t0: float, tz: float, H: int) -> np.ndarray:
    """H-step recursive forecasts from many origins at once -> array (len(origins), H)."""
    hist = [list(map(float, y[:i])) for i in origins]
    out = np.zeros((len(origins), H))
    for h in range(H):
        if kind == "naive":
            vals = np.array([_naive(np.array(hh + [0.0]), len(hh), 168 if len(hh) >= 168 else 24) for hh in hist])
        else:
            rows = [_row(hh, len(hh), tz, t0 + 3600 * len(hh)) for hh in hist]
            vals = est.predict(np.array(rows))
        for k, v in enumerate(vals):
            hist[k].append(float(v)); out[k, h] = v
    return out


def train_forecast(metrics: list[str] | None = None, horizon: int = 24, seed: int = 11) -> dict:
    st = db.settings(); tz = float(st["tz_offset_h"])
    m, _ = F.load_raw()
    if m.empty:
        raise ValueError("No measurements yet.")
    nodes = [r["node_id"] for r in db.q("SELECT node_id FROM nodes WHERE kind='NODE' ORDER BY node_id")]
    metrics = [k for k in (metrics or list(FORECAST_METRICS)) if k in FORECAST_METRICS]
    bundle: dict = {"groups": {}, "tz": tz, "horizon": horizon}
    rows = []
    for nid in nodes:
        for key in metrics:
            col = FORECAST_METRICS[key][1]
            s = hourly_series(m, nid, col)
            if len(s) < 24 * 8:
                continue
            y = s.to_numpy(float); t0 = float(s.index[0])
            X, Y, I = _design(y, t0, tz, 24)
            n = len(Y); a, b = int(n * 0.70), int(n * 0.85)
            rf = RandomForestRegressor(n_estimators=80, min_samples_leaf=2, random_state=seed, n_jobs=1).fit(X[:a], Y[:a])
            gb = GradientBoostingRegressor(n_estimators=120, max_depth=3, learning_rate=0.06, subsample=0.9, random_state=seed).fit(X[:a], Y[:a])
            ests = {"Seasonal naive": ("naive", None), "Random Forest": ("est", rf), "Gradient Boosting": ("est", gb)}

            def evaluate(lo, hi):
                res = {}
                idx = np.arange(lo, hi)
                origins = [int(I[j]) for j in range(lo, hi - horizon, 12)]
                for k, (kind, e) in ests.items():
                    if kind == "naive":
                        p1 = np.array([_naive(y, int(I[j]), 168 if I[j] >= 168 else 24) for j in idx])
                    else:
                        p1 = e.predict(X[idx])
                    e1 = p1 - Y[idx]
                    if origins:
                        pr = recursive_batch(kind, e, y, origins, t0, tz, horizon)
                        tgt = np.array([y[i:i + horizon] for i in origins])
                        eH = (pr - tgt).ravel()
                    else:
                        eH = np.array([np.nan])
                    res[k] = dict(mae1=float(np.mean(np.abs(e1))), rmse1=float(np.sqrt(np.mean(e1 ** 2))),
                                  maeH=float(np.nanmean(np.abs(eH))), rmseH=float(np.sqrt(np.nanmean(eH ** 2))))
                return res
            val = evaluate(a, b); test = evaluate(b, n)
            best = min(val, key=lambda k: val[k]["rmseH"])
            # refit the winner on train+val for deployment
            deploy = ests[best][1]
            if best == "Random Forest":
                deploy = RandomForestRegressor(n_estimators=80, min_samples_leaf=2, random_state=seed, n_jobs=1).fit(X[:b], Y[:b])
            elif best == "Gradient Boosting":
                deploy = GradientBoostingRegressor(n_estimators=120, max_depth=3, learning_rate=0.06, subsample=0.9, random_state=seed).fit(X[:b], Y[:b])
            bundle["groups"][f"{nid}|{key}"] = dict(model=best, est=deploy, resid=float(test[best]["rmseH"]))
            rows.append(dict(node=nid, metric=key, best=best, val=val, test=test, n_hours=len(y)))
    if not rows:
        raise ValueError("Need at least ~8 days of data to train forecasts.")
    # relative skill vs seasonal naive (mean of per-group RMSE ratios; <1 = better than naive)
    skill = {k: float(np.mean([r["test"][k]["rmseH"] / max(r["test"]["Seasonal naive"]["rmseH"], 1e-9) for r in rows]))
             for k in ("Seasonal naive", "Random Forest", "Gradient Boosting")}
    deployed = float(np.mean([r["test"][r["best"]]["rmseH"] / max(r["test"]["Seasonal naive"]["rmseH"], 1e-9) for r in rows]))
    simulated = bool((m["source"] == "SIMULATED").mean() > 0.5)
    ver = f"fc-v{(db.scalar('SELECT COUNT(*) FROM models WHERE kind=?', ('forecast',), 0) or 0) + 1}"
    path = os.path.join(db.MODEL_DIR, ver + ".pkl")
    joblib.dump(bundle, path)
    metrics_j = dict(groups=rows, skill=skill, deployed_skill=deployed, horizon=horizon,
                     winners={k: sum(1 for r in rows if r["best"] == k) for k in ("Seasonal naive", "Random Forest", "Gradient Boosting")})
    db.ex("UPDATE models SET active=0 WHERE kind='forecast'")
    db.ex("""INSERT INTO models(version,kind,name,created,active,simulated,n_train,n_val,n_test,metrics,params,path)
             VALUES(?,?,?,?,1,?,?,?,?,?,?,?)""",
          (ver, "forecast", "Per-node hourly forecaster", time.time(), int(simulated), 0, 0, 0, json.dumps(metrics_j),
           json.dumps(dict(horizon=horizon, metrics=metrics)), path))
    _cache["fc"] = None
    db.bump()
    db.audit("train_forecast", ver, f"{len(rows)} node/metric series; RMSE ratio vs naive RF={skill['Random Forest']:.2f} GB={skill['Gradient Boosting']:.2f}")
    return dict(version=ver, metrics=metrics_j, simulated=simulated)


def active_forecast():
    row = db.one("SELECT * FROM models WHERE kind='forecast' AND active=1 ORDER BY id DESC LIMIT 1")
    if not row:
        return None, None
    if _cache["fc"] and _cache["fc"][0] == row["version"]:
        return row, _cache["fc"][1]
    try:
        b = joblib.load(row["path"])
    except Exception:
        return row, None
    _cache["fc"] = (row["version"], b)
    return row, b


_fc_memo: dict = {}


def forecast(node: str, key: str, horizon: int | None = None, hist_h: int = 72, m: pd.DataFrame | None = None) -> dict:
    row, b = active_forecast()
    if not b or f"{node}|{key}" not in b["groups"]:
        return {"ok": False, "error": "No trained forecast for this node/metric yet."}
    H = int(horizon or b["horizon"])
    if m is None:
        m, _ = F.load_raw(since=time.time() - 24 * 3600 * 14)
    col = FORECAST_METRICS[key][1]
    s = hourly_series(m, node, col)
    if len(s) < 24:
        return {"ok": False, "error": "Not enough recent data."}
    memo_key = (node, key, H, int(s.index[-1]), row["version"])
    if memo_key in _fc_memo:
        return _fc_memo[memo_key]
    g = b["groups"][f"{node}|{key}"]
    y = s.to_numpy(float); t0 = float(s.index[0]); tz = b["tz"]
    kind = "naive" if g["model"] == "Seasonal naive" else "est"
    pr = recursive(g["est"], y, t0, tz, H, kind)
    last = float(s.index[-1])
    band = 1.64 * g["resid"]
    out = dict(ok=True, node=node, metric=key, label=FORECAST_METRICS[key][0], model=g["model"], version=row["version"],
               history=[[float(t), float(v)] for t, v in zip(s.index[-hist_h:], y[-hist_h:])],
               forecast=[[last + 3600 * (i + 1), float(v), float(v - band), float(v + band)] for i, v in enumerate(pr)],
               rmse=g["resid"], simulated=bool(row["simulated"]))
    _fc_memo.clear() if len(_fc_memo) > 200 else None
    _fc_memo[memo_key] = out
    return out


def predicted_degradation(st: dict, nodes: list[str]) -> list[dict]:
    """Forecast hours that cross the degradation thresholds (next horizon)."""
    thr = {"rssi_dbm": ("low", st["thr_rssi_dbm"]), "latency_ms_mean": ("high", st["thr_latency_ms"]),
           "packet_loss_pct": ("high", st["thr_loss_pct"]), "throughput_local_mbps": ("low", st["thr_local_mbps"]),
           "throughput_internet_mbps": ("low", st["thr_inet_mbps"])}
    hb = int(time.time() // 3600)
    mk = ("pd", hb, tuple(nodes), tuple(t for _, t in thr.values()), (active_forecast()[0] or {}).get("version"))
    if mk in _fc_memo:
        return _fc_memo[mk]
    m, _ = F.load_raw(since=time.time() - 24 * 3600 * 14)
    out = []
    for nid in nodes:
        for key, (side, t) in thr.items():
            f = forecast(nid, key, m=m)
            if not f.get("ok"):
                continue
            hrs = [x for x in f["forecast"] if (x[1] < t if side == "low" else x[1] > t)]
            if hrs:
                out.append(dict(node=nid, metric=key, label=f["label"], threshold=t, side=side, first=hrs[0][0],
                                hours=len(hrs), worst=(min if side == "low" else max)(x[1] for x in hrs), model=f["model"]))
    res = sorted(out, key=lambda r: r["first"])
    _fc_memo[mk] = res
    return res
