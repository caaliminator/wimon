"""Count how many AP subsets reach the optimal placement objective F(A), for each survey seed.

    python supplementary_analysis/revision/placement_ties.py <copy_of_experiment.db> <out.json>

Exhaustive enumeration over all subsets of at most k_max candidates, with the same fitted plan-aware model, tau and
lambda as the placement study. The script re-simulates the survey inside the database it is given: pass a COPY.
"""
import itertools
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["WIMON_DB"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, ROOT)
from wimon import db, radio  # noqa: E402

fid = db.q("SELECT id FROM floors")[0]["id"]
st = db.settings()
tau, lam, kmax = float(st["coverage_tau_dbm"]), float(st["place_lambda"]), int(st["place_kmax"])
out = {}
for seed in (5, 11, 23, 42, 101):
    radio.simulate_survey(fid, 70, seed=seed)
    f = radio.floor_row(fid)
    _, px, py, rs = radio.survey(fid)
    params, _ = radio._fit_params_for_floor(f, px, py, rs)
    _, _, gx, gy = radio.grid_points(f["width_m"], f["height_m"])
    cands = f["candidates"]
    base = radio.best_server(gx, gy, f["aps"], f["walls"], params)
    R = np.stack([radio.rssi_from_ap(gx, gy, dict(x=c["x"], y=c["y"], tx=20.0), f["walls"], params) for c in cands])

    def F(sel):
        cov = float(np.mean(np.maximum(base, R[list(sel)].max(axis=0)) >= tau)) if sel else float(np.mean(base >= tau))
        return cov - lam * len(sel)

    subsets = [s for k in range(0, kmax + 1) for s in itertools.combinations(range(len(cands)), k)]
    vals = np.array([F(s) for s in subsets])
    best = float(vals.max())
    ties = [[cands[j]["id"] for j in subsets[i]] for i in np.flatnonzero(np.abs(vals - best) < 1e-9)]
    out[seed] = dict(best_F=best, n_optimal_subsets=len(ties), optimal_subsets=ties)
    print(f"survey seed {seed}: best F = {best:.4f}, {len(ties)} optimal subsets")
json.dump(out, open(sys.argv[2], "w"), indent=1)
