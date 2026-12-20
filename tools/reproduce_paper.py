"""Reproduce the numbers reported in the paper, from scratch, with one command.

    python tools/reproduce_paper.py           # everything: five seeds, repetitions, revision analyses, figures
    python tools/reproduce_paper.py --quick   # primary run only (seed 7), a few minutes

Everything is regenerated from fixed seeds and a pinned end timestamp. Intermediate databases go to
supplementary_analysis/runs/ and summaries to reproduced/ (both ignored by git). The shipped dataset in
data/ is only read, never modified.

Library versions matter: with the versions in requirements.txt the detection, estimation and placement results
match the paper exactly, while the ensemble forecast errors differ slightly from the published run (see README).
Table III's primary-run columns are computed from the stored published run in results/; runtimes depend on the machine.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, "supplementary_analysis", "runs")
OUT = os.path.join(ROOT, "reproduced")
REV = os.path.join(ROOT, "supplementary_analysis", "revision")
SEEDS = [7, 11, 23, 42, 101]
PY = sys.executable


def run(args, capture=None, env=None):
    print("  $", " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args[1:]), flush=True)
    env = {**os.environ, **(env or {}), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}   # Windows pipes default to cp1252
    res = subprocess.run(args, cwd=ROOT, env=env, text=True, encoding="utf-8",
                         stdout=subprocess.PIPE if capture else None)
    if res.returncode:
        sys.exit(f"step failed (exit code {res.returncode})")
    if capture:
        with open(capture, "w", encoding="utf-8") as f:
            f.write(res.stdout)
    return res


def f1s(path):
    d = json.load(open(path, encoding="utf-8"))
    return {c["model"]: round(c["test"]["f1"], 3) for c in d["anomaly"]["comparison"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="primary run (seed 7) only")
    ap.add_argument("--no-figures", action="store_true", help="skip the figures (needs matplotlib)")
    a = ap.parse_args()
    os.makedirs(RUNS, exist_ok=True); os.makedirs(OUT, exist_ok=True)

    seeds = [7] if a.quick else SEEDS
    print(f"1) Synthetic datasets and models for simulator seeds {seeds}")
    for s in seeds:
        run([PY, "tools/run_experiment.py", "--seed", str(s), "--db", os.path.join(RUNS, f"seed{s}.db"),
             "--out", os.path.join(RUNS, f"seed{s}")])
    got, ref = f1s(os.path.join(RUNS, "seed7.json")), f1s(os.path.join(ROOT, "results", "experiment_results.json"))
    print("   seed 7 test F1:", got)
    print("   matches the paper (Table I):", got == ref)

    if not a.quick:
        print("2) Five-seed and five-survey repetitions, runtimes and random baseline (Tables I, II, IV and V)")
        for s in SEEDS:
            run([PY, "supplementary_analysis/analysis.py", "zscore", os.path.join(RUNS, f"seed{s}.db")],
                capture=os.path.join(RUNS, f"z_seed{s}.json"))
        run([PY, "supplementary_analysis/analysis.py", "survey", os.path.join(RUNS, "seed7.db"), "5", "11", "23", "42", "101"],
            capture=os.path.join(RUNS, "survey.json"))
        run([PY, "supplementary_analysis/analysis.py", "timing", os.path.join(RUNS, "seed7.db"), "15"],
            capture=os.path.join(RUNS, "timing.json"))          # Table V runtimes (machine dependent)
        run([PY, "supplementary_analysis/analysis.py", "random", os.path.join(RUNS, "seed7.db")],
            capture=os.path.join(RUNS, "random.json"))          # Table V random-subset row
        run([PY, "supplementary_analysis/aggregate.py"], capture=os.path.join(OUT, "aggregate_summary.txt"))

        print("3) Revision analyses (Table III, Table IV room-wise folds, event-level detection, tied optimal placements)")
        run([PY, os.path.join(REV, "relmae.py"), ROOT, os.path.join(OUT, "relmae.json"), RUNS])
        work = os.path.join(RUNS, "spatial_work.db")
        shutil.copyfile(os.path.join(ROOT, "data", "experiment.db"), work)
        run([PY, os.path.join(REV, "spatial_cv.py"), work, os.path.join(OUT, "spatial_cv.json")])
        run([PY, os.path.join(REV, "detect_extra.py"), RUNS, os.path.join(OUT, "detect_extra.json")])
        work = os.path.join(RUNS, "ties_work.db")
        shutil.copyfile(os.path.join(ROOT, "data", "experiment.db"), work)
        run([PY, os.path.join(REV, "placement_ties.py"), work, os.path.join(OUT, "placement_ties.json")])

    if not a.no_figures:
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            print("4) Figures skipped: install matplotlib (pip install -r requirements.txt)")
        else:
            print("4) Figures 1-3 -> figures/")
            work = os.path.join(RUNS, "figures_work.db")
            shutil.copyfile(os.path.join(ROOT, "data", "experiment.db"), work)
            run([PY, "tools/make_figures.py", os.path.join(ROOT, "figures")], env={**os.environ, "WIMON_DB": work})
    print("Done. Summaries are in reproduced/ and supplementary_analysis/runs/.")


if __name__ == "__main__":
    main()
