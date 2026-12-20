"""Event-level detection and equal threshold tuning on the five regenerated seed databases.

    python supplementary_analysis/revision/detect_extra.py <runs_dir_with_seedN.db> <out.json>

Detectors are rebuilt exactly as wimon.ml.train_anomaly does; nothing is written to models/ or the DBs."""
import json, os, sys, importlib
import numpy as np
RUNS, OUT = os.path.abspath(sys.argv[1]), sys.argv[2]
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from sklearn.ensemble import IsolationForest
WIN = 900
res = {}
for s in (7, 11, 23, 42, 101):
    os.environ["WIMON_DB"] = os.path.join(RUNS, f"seed{s}.db")
    from wimon import db, features as F, ml
    for mod in (db, F, ml):
        importlib.reload(mod)
    st = db.settings(); wsec = int(st["window_min"]) * 60; tz = float(st["tz_offset_h"])
    assert wsec == WIN
    m, g = F.load_raw()
    w0 = F.make_windows(m, g, wsec, tz); tr0, _, _ = ml._split(w0)
    w = F.make_windows(m, g, wsec, tz, F.fit_baseline(tr0)); w = w[w["n"] >= 1].reset_index(drop=True)
    w["y"] = w["label"].astype(str) != ""
    tr, va, te = ml._split(w)
    feats = [f for f in ml.ANOM_FEATS_DEFAULT if f in F.FEATS]
    iso = IsolationForest(n_estimators=300, contamination=0.03, random_state=42, n_jobs=1).fit(tr[feats])
    s_tr, s_va, s_te = (-iso.score_samples(d[feats]) for d in (tr, va, te))
    thr_def = float(np.quantile(s_tr, 0.97))
    best = (-1, thr_def)
    for t in np.unique(np.quantile(s_va, np.linspace(0.80, 0.995, 40))):
        f1 = ml.prf(va["y"], s_va >= t)["f1"]
        if f1 > best[0]: best = (f1, float(t))
    ref = {c: float(max(tr[c].std(), 1e-6)) for c in ["d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet"]}
    # equal tuning for the z-score rule: cut-off chosen by validation F1, as for Isolation Forest
    zgrid = np.round(np.arange(2.0, 6.01, 0.25), 2)
    zval = {float(z): ml.prf(va["y"], ml._zscore_flag(va, ref, z))["f1"] for z in zgrid}
    zbest = max(zval, key=lambda z: (zval[z], -abs(z - 3.5)))
    flags = {"fixed": F.fixed_threshold_flag(te, st).to_numpy(bool) if hasattr(F.fixed_threshold_flag(te, st), "to_numpy") else np.asarray(F.fixed_threshold_flag(te, st), bool),
             "zscore": np.asarray(ml._zscore_flag(te, ref), bool),
             "iforest": np.asarray(s_te >= best[1], bool)}
    window = {k: ml.prf(te["y"], v) for k, v in flags.items()}
    extra = dict(iforest_untuned_test=ml.prf(te["y"], s_te >= thr_def), zscore_tuned_cut=zbest,
                 zscore_tuned_test=ml.prf(te["y"], ml._zscore_flag(te, ref, zbest)), zscore_val_f1_at_3_5=zval[3.5],
                 zscore_val_f1_best=zval[zbest])
    # ---- event level
    t0, t1 = float(te["win"].min()), float(te["win"].max()) + WIN
    ev = db.q("SELECT node_id, type, ts_start, ts_end FROM sim_events WHERE ts_start >= ? AND ts_start < ?", (t0, t1))
    days = (t1 - t0) / 86400.0; nodes = sorted(te["node_id"].unique())
    tev = te[["node_id", "win"]].to_numpy()
    evres = {}
    for k, fl in flags.items():
        det, delays = [], []
        overl = np.zeros(len(te), bool)
        for e in ev:
            mk = (tev[:, 0] == e["node_id"]) & (tev[:, 1].astype(float) < e["ts_end"]) & (tev[:, 1].astype(float) + WIN > e["ts_start"])
            overl |= mk
            hit = mk & fl
            det.append(bool(hit.any()))
            if hit.any():
                delays.append(max(0.0, float(tev[hit, 1].astype(float).min()) + WIN - e["ts_start"]) / 60)
        # false-alarm episodes: flagged windows that overlap no event, consecutive windows merged per node
        fa = 0
        for n in nodes:
            ws = np.sort(tev[(tev[:, 0] == n) & fl & ~overl, 1].astype(float))
            fa += int(len(ws) > 0) + int(np.sum(np.diff(ws) > WIN)) if len(ws) else 0
        bytype = {}
        for e, d in zip(ev, det):
            bytype.setdefault(e["type"], []).append(d)
        evres[k] = dict(events=len(ev), detected=int(sum(det)), median_delay_min=float(np.median(delays)) if delays else None,
                        fa_episodes=fa, fa_per_node_day=fa / (days * len(nodes)), by_type={t: [sum(v), len(v)] for t, v in bytype.items()})
    res[s] = dict(window={k: dict(f1=v["f1"], p=v["precision"], r=v["recall"]) for k, v in window.items()},
                  extra={k: (v if not isinstance(v, dict) else dict(f1=v["f1"], p=v["precision"], r=v["recall"])) for k, v in extra.items()},
                  event=evres, test_days=days)
    print(s, {k: round(v["f1"], 4) for k, v in window.items()}, "| zcut", zbest, round(extra["zscore_tuned_test"]["f1"], 3),
          "| IF untuned", round(extra["iforest_untuned_test"]["f1"], 3), "|", {k: (v["detected"], v["events"], v["fa_episodes"]) for k, v in evres.items()})
json.dump(res, open(OUT, "w"), indent=1, default=float)
