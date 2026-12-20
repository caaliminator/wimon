"""Supplementary analyses (five-seed and five-survey repetitions). Normally run through tools/reproduce_paper.py.

    py analysis.py zscore   <db> [<db> ...]   per-fault recall for z-score / fixed / test label mix
    py analysis.py timing   <db> <reps>       repeated placement runs -> runtime distribution
    py analysis.py random   <db>              random baseline with F and coverage on the SAME draws
    py analysis.py survey   <db> <seed> ...   signal estimation + placement under different survey seeds
"""
import json, os, shutil, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))   # repository root, where wimon/ lives


def use_db(path):
    os.environ["WIMON_DB"] = path
    from wimon import db
    db.DB_PATH = path if hasattr(db, "DB_PATH") else None
    return db


def zscore(paths):
    out = {}
    for p in paths:
        use_db(p)
        import importlib
        from wimon import db, features as F, ml
        for mod in (db, F, ml):
            importlib.reload(mod)
        st = db.settings()
        wsec = int(st["window_min"]) * 60; tz = float(st["tz_offset_h"])
        m, g = F.load_raw()
        w0 = F.make_windows(m, g, wsec, tz)
        tr0, _, _ = ml._split(w0)
        base = F.fit_baseline(tr0)
        w = F.make_windows(m, g, wsec, tz, base)
        w = w[w["n"] >= 1].reset_index(drop=True)
        w["y"] = w["label"].astype(str) != ""
        tr, va, te = ml._split(w)
        ref_std = {c: float(max(tr[c].std(), 1e-6)) for c in ["d_rssi", "d_lat", "d_loss", "d_thr_local", "d_thr_inet"]}
        zs = ml._zscore_flag(te, ref_std)
        fx = F.fixed_threshold_flag(te, st)
        per = {}
        for typ in sorted(set(te.loc[te["y"], "label"])):
            mk = (te["label"] == typ).to_numpy()
            per[typ] = dict(n=int(mk.sum()), zscore=float(zs[mk].mean()), fixed=float(fx[mk].mean()))
        out[os.path.basename(p)] = dict(per_type=per, test_pos=int(te["y"].sum()),
                                        label_mix={s: {k: int(v) for k, v in d.loc[d["y"], "label"].value_counts().items()}
                                                   for s, d in (("train", tr), ("val", va), ("test", te))})
    print(json.dumps(out, indent=1))


def _floor(db):
    return db.q("SELECT id FROM floors")[0]["id"]


def timing(path, reps):
    use_db(path)
    from wimon import db, radio
    fid = _floor(db)
    rows = []
    for _ in range(reps):
        r = radio.optimize(fid)["results"]
        rows.append({k: r[k]["seconds"] for k in ("greedy", "ga", "exhaustive")})
    res = {}
    for k in rows[0]:
        v = np.array([r[k] for r in rows])
        res[k] = dict(median=float(np.median(v)), q1=float(np.percentile(v, 25)), q3=float(np.percentile(v, 75)),
                      min=float(v.min()), max=float(v.max()))
    res["ratio_ga_greedy_median"] = res["ga"]["median"] / res["greedy"]["median"]
    res["ratio_exh_greedy_median"] = res["exhaustive"]["median"] / res["greedy"]["median"]
    res["reps"] = reps
    print(json.dumps(res, indent=1))


def random_matched(path, draws=200, seed=0):
    use_db(path)
    from wimon import db, radio
    fid = _floor(db); st = db.settings()
    tau = float(st["coverage_tau_dbm"]); lam = float(st["place_lambda"]); kmax = int(st["place_kmax"])
    f = radio.floor_row(fid)
    _, px, py, rs = radio.survey(fid)
    params, _ = radio._fit_params_for_floor(f, px, py, rs)
    _, _, gx, gy = radio.grid_points(f["width_m"], f["height_m"])
    cands = f["candidates"] or radio.candidate_grid(f["width_m"], f["height_m"])
    base = radio.best_server(gx, gy, f["aps"], f["walls"], params)
    R = np.stack([radio.rssi_from_ap(gx, gy, dict(x=c["x"], y=c["y"], tx=20.0), f["walls"], params) for c in cands])
    rng = np.random.default_rng(seed)
    covs = []
    for _ in range(draws):
        sel = list(rng.choice(len(cands), kmax, replace=False))
        covs.append(float(np.mean(np.maximum(base, R[sel].max(axis=0)) >= tau)))
    covs = np.array(covs); Fs = covs - lam * kmax
    print(json.dumps(dict(draws=draws, aps=kmax, mean_cov=float(covs.mean()), mean_F=float(Fs.mean()),
                          sd_cov=float(covs.std(ddof=1))), indent=1))


def survey(path, seeds):
    work = os.path.join(HERE, "runs", "survey_work.db")
    for sfx in ("", "-wal", "-shm"):
        if os.path.exists(work + sfx):
            os.remove(work + sfx)
    shutil.copy(path, work)
    use_db(work)
    from wimon import db, radio
    fid = _floor(db)
    out = {}
    for s in seeds:
        radio.simulate_survey(fid, 70, seed=s)
        est = radio.compare_estimators(fid)
        pl = radio.optimize(fid)
        r = pl["results"]
        out[s] = dict(rmse={t["model"]: t["rmse"] for t in est["table"]},
                      params=est["params"]["aware"],
                      F={k: r[k]["F"] for k in ("none", "random", "greedy", "ga", "exhaustive")},
                      cov={k: r[k]["cov"] for k in ("none", "greedy", "ga", "exhaustive")},
                      added={k: len(r[k]["sel"]) for k in ("greedy", "ga", "exhaustive")},
                      greedy_eq_exh=abs(r["greedy"]["F"] - r["exhaustive"]["F"]) < 1e-9,
                      ga_eq_exh=abs(r["ga"]["F"] - r["exhaustive"]["F"]) < 1e-9,
                      truth=pl["truth_check"])
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == "zscore":
        zscore(args)
    elif mode == "timing":
        timing(args[0], int(args[1]))
    elif mode == "random":
        random_matched(args[0])
    elif mode == "survey":
        survey(args[0], [int(a) for a in args[1:]])
