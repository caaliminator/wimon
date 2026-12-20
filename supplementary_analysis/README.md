# Supplementary analyses

Repetitions behind the "mean ± SD" statistics in the paper, and the analyses added during revision. The easiest way
to run all of them is `python tools/reproduce_paper.py` from the repository root; the commands below are what it runs.
They were run with the versions in `requirements.txt` (Python 3.14).

## Five-seed and five-survey repetitions

| Run | What changes | Settings |
|---|---|---|
| Simulator seeds | dataset and fault schedule | 7, 11, 23, 42, 101 |
| Survey seeds | the 70-point simulated survey, on the seed-7 dataset | 5 (the primary survey), 11, 23, 42, 101 |
| Runtimes | repeated placement runs on the seed-7 dataset | median of 15 (machine dependent) |
| Random baseline | F(A) and coverage on the same draws | 200 random 3-subsets |

```
mkdir supplementary_analysis/runs
python tools/run_experiment.py --seed 11 --db supplementary_analysis/runs/seed11.db --out supplementary_analysis/runs/seed11
python supplementary_analysis/analysis.py zscore supplementary_analysis/runs/seed11.db  > supplementary_analysis/runs/z_seed11.json
python supplementary_analysis/analysis.py survey supplementary_analysis/runs/seed7.db 5 11 23 42 101 > supplementary_analysis/runs/survey.json
python supplementary_analysis/analysis.py timing supplementary_analysis/runs/seed7.db 15 > supplementary_analysis/runs/timing.json
python supplementary_analysis/analysis.py random supplementary_analysis/runs/seed7.db > supplementary_analysis/runs/random.json
python supplementary_analysis/aggregate.py
```

(Repeat the second and third lines for every simulator seed. On Windows, set `PYTHONUTF8=1` first so the redirected output is written as UTF-8.) `aggregate.py` reads `supplementary_analysis/runs/` and prints
the tables used in the paper; the stored outputs are in `results/` (`aggregate_summary.txt`, `seedN.json`,
`z_seedN.json`, `survey.json`, `timing.json`, `random.json`).

## Revision analyses (`revision/`)

| Script | What it computes | Stored output |
|---|---|---|
| `relmae.py <repo_root> <out.json> [<seed_results_dir>]` | relative MAE (model MAE / seasonal-naive MAE) per series, per metric and overall (geometric means), from stored per-series errors (no retraining) | `revision/results/relmae.json` |
| `placement_ties.py <copy_of_experiment.db> <out.json>` | number of AP subsets that reach the optimal F(A), per survey seed (exhaustive enumeration) | `revision/results/placement_ties.json` |
| `spatial_cv.py <copy_of_experiment.db> <out.json>` | random 5-fold, leave-one-room-out and 8 x 7 m block cross-validation of the four estimators over survey seeds 5, 11, 23, 42, 101 | `revision/results/spatial_cv.json` |
| `detect_extra.py <runs_dir> <out.json>` | event-level detection (events detected, false-alarm episodes, delays), z-score cut-off tuned on validation F1, Isolation Forest at its untuned prior | `revision/results/detect_extra.json` |

`spatial_cv.py` and `placement_ties.py` re-simulate the survey inside the database they are given, so always pass a
**copy** of `data/experiment.db`. `detect_extra.py` needs `seedN.db` for N in 7, 11, 23, 42, 101 in `<runs_dir>`.

Checks: the random-fold column reproduces Table IV exactly (3.82 / 5.41 / 6.38 / 6.55 dB), and the window-level F1
scores rebuilt by `detect_extra.py` match Table I for every seed.
