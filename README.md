# WiMon-CSUCC

Code and synthetic dataset for the paper

> R. B. Sevilla, J. A. Caalim, and F. M. Griño, "WiMon: Client-Side IoT Sensing and Machine Learning for Campus Wi-Fi Monitoring and Planning," in *Proc. 3rd Int. Conf. Emerging Technologies and Innovation for Sustainability (EmergIN 2027)*.

WiMon-CSUCC is a low-cost framework for the university library (Atheneum) of Caraga State University, Cabadbaran Campus. Three ESP32-C5 nodes act as ordinary Wi-Fi clients and report signal strength, latency, loss and throughput to a wired analysis server, with no separate gateway. The server:

- detects abnormal Wi-Fi performance (fixed thresholds, a z-score rule and Isolation Forest);
- forecasts degradation (seasonal naive, Random Forest and Gradient Boosting);
- estimates signal coverage from a floor-plan-aware propagation model;
- recommends access point positions (greedy, genetic and exhaustive search).

> **All results are synthetic.** The nodes are not yet deployed. Every number in the paper comes from the 12-week synthetic testbed in this repository (`wimon/simulator.py`). The floor dimensions, wall losses and existing AP position are estimates, and the node firmware has not yet been compiled or field-tested. No real network or user data is included.

## Reproduce the paper

Requires Python 3.12 or later (3.14 was used; see *Versions* below).

```
python -m venv .venv
.venv\Scripts\activate            (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
python tools/reproduce_paper.py --quick     # primary run (seed 7), a few minutes
python tools/reproduce_paper.py             # everything
```

`reproduce_paper.py` regenerates every dataset from fixed seeds and a pinned end timestamp, then recomputes the results:

| Step | Produces | Paper |
|---|---|---|
| 1. `tools/run_experiment.py` for simulator seeds 7, 11, 23, 42 and 101 | datasets, models, `seedN.json` | Tables I and V; primary run |
| 2. `supplementary_analysis/analysis.py` and `aggregate.py` | five-seed and five-survey statistics, placement runtimes and random baseline, `reproduced/aggregate_summary.txt` | five-seed columns of Tables I, II and IV; Table V; Sec. VI |
| 3. `supplementary_analysis/revision/*.py` | relative MAE per metric and per series, room-wise and block cross-validation, event-level detection and equal threshold tuning, number of tied optimal AP placements | Tables III and IV; Sec. VI-A, VI-C and VI-D |
| 4. `tools/make_figures.py` | `figures/fig1_architecture.pdf`, `fig2_atheneum_plan.pdf` and `fig3_coverage.pdf` | Figs. 1–3 |

The script compares the regenerated seed-7 detection results with the published run (`results/experiment_results.json`) and prints whether they match. The stored outputs of all analyses are also in `supplementary_analysis/results/` and `supplementary_analysis/revision/results/`, so you can check the numbers without rerunning anything.

### Versions

The repetitions and revision analyses were run with the versions pinned in `requirements.txt`. With those versions:

- detection, signal estimation and placement results reproduce **exactly**;
- the published primary run (`results/`) was made with an earlier library stack, so the Random Forest and Gradient Boosting forecast errors differ slightly when regenerated: the overall relative MAE is 0.75, 0.77, 0.88 and 0.87 (1 h RF, 1 h GB, 24 h RF, 24 h GB) instead of the published 0.76, 0.77, 0.88 and 0.92. The paper states this. Table III's primary-run columns are therefore computed from the stored published run;
- runtimes (Table V) depend on the machine.

## Dataset

`data/experiment.db` is the primary synthetic run (simulator seed 7, 12 weeks, survey seed 5) used for Tables I–V of the paper. It is an SQLite database with 72,576 node records, 24,192 wired reference tests, 99 labelled fault events and a 70-point simulated signal survey. Every row is tagged `SIMULATED`. See [`data/README.md`](data/README.md) for the tables and columns. Its records, fault events and survey are regenerated exactly by `python tools/run_experiment.py --seed 7 --db <new path>`. Use a new path: the script deletes and rebuilds the database it is given, so never point `--db` at `data/experiment.db`.

## Run the dashboard

```
pip install -r requirements.txt
python app.py                    # then open http://127.0.0.1:5000
```

On Windows you can double-click `run.bat` instead. On first start the dashboard builds its own simulated database (`wimon.db`). To show the paper's run with locally trained models, build it with `python tools/run_experiment.py --seed 7 --db wimon.db` before starting the dashboard. Map tiles and fonts load from the internet.

## Repository layout

```
wimon/                      framework: simulator, features, detectors, forecasters, propagation and placement, storage
  simulator.py              synthetic node telemetry and labelled fault events
  radio.py                  floor plan, hidden propagation model, survey, estimators, placement search
tools/
  run_experiment.py         one pinned run: dataset, models, all comparisons -> JSON/Markdown
  reproduce_paper.py        every number in the paper, end to end
  make_figures.py           Figs. 1-3 (needs matplotlib)
  node_simulator.py         posts simulated uplinks through the real HTTP API
  gateway_agent.py          legacy Raspberry Pi gateway agent (superseded by wimon/probe.py; not used in the paper)
supplementary_analysis/     five-seed / five-survey repetitions (analysis.py, aggregate.py, results/)
  revision/                 analyses added in revision (relmae.py, spatial_cv.py, detect_extra.py, results/)
data/experiment.db          primary synthetic dataset (SQLite)
results/                    primary-run outputs as reported in the paper
figures/                    output of tools/make_figures.py
models/                     trained models, created at run time
app.py, templates/, static/ dashboard (Flask)
firmware/                   ESP32-C5 node firmware (ESP-IDF starter; not yet compiled or field-tested)
```

## Firmware

`firmware/main/wimon_config.h` holds placeholder Wi-Fi and server settings; replace them before building with ESP-IDF 5.5 or later (`idf.py set-target esp32c5 && idf.py build flash monitor`). Each node records only its own link: serving-AP RSSI, channel and BSSID; latency and loss to the server, and latency to a public host; capped download rates. From its scans it keeps only the number of access points and the strongest RSSI. It stores no neighbor identifiers, client addresses or user traffic. Deploying it on a campus network requires the network office's approval.

## License and citation

Code and data are released under the MIT License (see `LICENSE`). If you use them, please cite the paper above (see also `CITATION.cff`).
