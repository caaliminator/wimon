"""Random, leave-one-room-out and block cross-validation of the four signal estimators over five survey seeds.

    python supplementary_analysis/revision/spatial_cv.py <copy_of_experiment.db> <out.json>
"""
import json, os, sys
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# argv[1]: a COPY of data/experiment.db (the script re-simulates the survey inside it)
os.environ["WIMON_DB"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, ROOT)
from wimon import db, radio

fid = db.q("SELECT id FROM floors")[0]["id"]
f = radio.floor_row(fid)
ZONES = radio.ATHE_ZONES

def room_of(x, y):
    for key, _, x1, y1, x2, y2 in ZONES:
        if x1 <= x <= x2 and y1 <= y <= y2:
            return key
    return "CORRIDOR"

def run_groups(px, py, rs, groups):
    errs = {}
    for gval in sorted(set(groups)):
        te = np.array([g == gval for g in groups]); tr = ~te
        preds, _ = radio.estimator_predictors(f, px[tr], py[tr], rs[tr], 1)
        for name, fn in preds.items():
            errs.setdefault(name, []).extend((fn(px[te], py[te]) - rs[te]).tolist())
    return {k: float(np.sqrt(np.mean(np.square(v)))) for k, v in errs.items()}

out = {}
for s in (5, 11, 23, 42, 101):
    radio.simulate_survey(fid, 70, seed=s)
    _, px, py, rs = radio.survey(fid)
    rnd = {r["model"]: r["rmse"] for r in radio.compare_estimators(fid)["table"]}
    rooms = [room_of(x, y) for x, y in zip(px, py)]
    blocks = [f"{int(x // 8)}-{int(y // 7)}" for x, y in zip(px, py)]
    out[s] = dict(random5=rnd, loro=run_groups(px, py, rs, rooms), block=run_groups(px, py, rs, blocks),
                  room_counts={k: rooms.count(k) for k in sorted(set(rooms))})
    print(s, {k: round(v, 2) for k, v in out[s]["loro"].items()}, out[s]["room_counts"])
print()
for scheme in ("random5", "loro", "block"):
    for m in out[5][scheme]:
        v = np.array([out[s][scheme][m] for s in out])
        rank1 = sum(min(out[s][scheme], key=out[s][scheme].get) == m for s in out)
        print(f"{scheme:7s} {m:26s} primary {v[0]:.2f}  mean {v.mean():.2f} ± {v.std(ddof=1):.2f}  best-in {rank1}/5")
json.dump(out, open(sys.argv[2], "w"), indent=1)
