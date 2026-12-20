"""Reproducible validation run for WiMon-CSUCC.

Rebuilds the database from scratch with a fixed random seed, trains every model, runs the coverage and
placement study, and writes the four algorithm comparisons to JSON and Markdown.  The numbers reported in
the paper come from exactly this script, so the dashboard and the paper agree.

    python tools/run_experiment.py                      # 12 weeks, default settings
    python tools/run_experiment.py --days 84 --seed 7
    python tools/run_experiment.py --db wimon.db        # overwrite the dashboard database with the run

Why this exists: the dashboard's demo bootstrap also keeps a live simulation running (Settings ->
auto_sim_s), which appends new rounds every few seconds.  That is useful for a demo but it changes the
dataset continuously, so metrics read off the Machine Learning page drift away from any figure quoted in
a document.  This script freezes the dataset and turns the live simulation off.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=84, help="days of history (84 = 12 weeks)")
    ap.add_argument("--seed", type=int, default=7, help="simulator seed")
    ap.add_argument("--survey", type=int, default=70, help="simulated survey points")
    ap.add_argument("--db", default="experiment.db", help="database file to build")
    ap.add_argument("--out", default="experiment_results", help="output basename (.json and .md)")
    ap.add_argument("--end", default="2026-10-26T00:00:00+08:00",
                    help="pin the last timestamp (ISO 8601) so the run is byte-for-byte "
                         "reproducible; pass 'now' to end at the current time instead")
    a = ap.parse_args()

    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    db_path = a.db if os.path.isabs(a.db) else os.path.join(base, a.db)
    os.environ["WIMON_DB"] = db_path
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db_path + suffix):
            os.remove(db_path + suffix)

    from wimon import db, ml, pipeline, radio, simulator

    t0 = time.time()
    print(f"building {db_path}: {a.days} days, seed {a.seed}")
    db.init()
    radio.seed_floors()
    end_ts = None
    if a.end and a.end.lower() != "now":
        from datetime import datetime
        end_ts = datetime.fromisoformat(a.end).timestamp()
        print(f"  anchored to {a.end} (pinned for reproducibility)")
    simulator.backfill(a.days, seed=a.seed, end_ts=end_ts)
    print(f"  {db.scalar('SELECT COUNT(*) FROM measurements')} records  "
          f"{db.scalar('SELECT COUNT(*) FROM gateway_tests')} wired tests  "
          f"{db.scalar('SELECT COUNT(*) FROM sim_events')} injected events")
    ml.train_anomaly()
    pipeline.scan_alerts(reset_unverified=True)
    ml.train_forecast()
    fid = db.q("SELECT id FROM floors")[0]["id"]
    radio.simulate_survey(fid, a.survey)
    # freeze the dataset: no live simulation, so the dashboard keeps showing these exact numbers
    db.set_setting("auto_sim_s", 0)
    db.set_setting("demo_data", 1)
    db.audit("experiment", "validation", f"{a.days} days, seed {a.seed}, frozen (auto_sim off)")

    anomaly = json.loads(db.one("SELECT * FROM models WHERE kind='anomaly'")["metrics"])
    forecast = json.loads(db.one("SELECT * FROM models WHERE kind='forecast'")["metrics"])
    estimators = radio.compare_estimators(fid)
    placement = radio.optimize(fid)
    coverage = radio.coverage_map(fid)

    res = dict(
        config=dict(days=a.days, seed=a.seed, survey_points=a.survey, end=a.end,
                    generated=time.time()),
        dataset=dict(records=db.scalar("SELECT COUNT(*) FROM measurements"),
                     wired_tests=db.scalar("SELECT COUNT(*) FROM gateway_tests"),
                     injected_events=db.scalar("SELECT COUNT(*) FROM sim_events"),
                     alerts=db.scalar("SELECT COUNT(*) FROM alerts"),
                     split=anomaly["split"], events=anomaly["events"]),
        anomaly=anomaly, forecast=forecast, estimators=estimators, placement=placement,
        coverage=dict(baseline=coverage["coverage"], tau=coverage["tau"],
                      mean_rssi=coverage["mean_rssi"], p10=coverage["p10"]),
    )
    out_json = os.path.join(base, a.out + ".json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=float)

    lines = ["# WiMon-CSUCC validation run", "",
             f"{a.days} days, seed {a.seed}, {a.survey} survey points. "
             f"SIMULATED data: this characterises the implementation, not the CSUCC network.", "",
             f"Dataset: {res['dataset']['records']} records, {res['dataset']['wired_tests']} wired tests, "
             f"{res['dataset']['injected_events']} injected events.",
             f"Windows: {anomaly['split']['train']} train / {anomaly['split']['val']} val / "
             f"{anomaly['split']['test']} test; anomalous {anomaly['events']['train']} / "
             f"{anomaly['events']['val']} / {anomaly['events']['test']}.", "",
             "## Anomaly detection", "",
             "| Detector | Val F1 | Test P | Test R | Test F1 | TP | FP | FN |",
             "|---|---|---|---|---|---|---|---|"]
    for r in anomaly["comparison"]:
        v, t = r["val"], r["test"]
        lines.append("| %s | %.3f | %.3f | %.3f | %.3f | %d | %d | %d |"
                     % (r["model"], v["f1"], t["precision"], t["recall"], t["f1"], t["tp"], t["fp"], t["fn"]))
    lines += ["", "Recall by fault type:", "",
              "| Fault type | n | Isolation Forest | Fixed thresholds |", "|---|---|---|---|"]
    for k, v in anomaly["per_type"].items():
        lines.append("| %s | %d | %.3f | %.3f |" % (k, v["n"], v["iforest"], v["fixed"]))

    import numpy as np
    agg: dict = {}
    for g in forecast["groups"]:
        for k, v in g["test"].items():
            agg.setdefault(k, []).append(v)
    lines += ["", "## Degradation forecasting", "",
              f"{len(forecast['groups'])} node-metric series; wins {forecast['winners']}.", "",
              "| Model | MAE 1 h | RMSE 1 h | MAE 24 h | RMSE 24 h |", "|---|---|---|---|---|"]
    for k, vs in agg.items():
        lines.append("| %s | %.3f | %.3f | %.3f | %.3f |"
                     % (k, np.mean([x["mae1"] for x in vs]), np.mean([x["rmse1"] for x in vs]),
                        np.mean([x["maeH"] for x in vs]), np.mean([x["rmseH"] for x in vs])))

    lines += ["", "## Signal estimation (5-fold CV)", "",
              "| Estimator | RMSE (dB) | MAE (dB) | Bias (dB) |", "|---|---|---|---|"]
    for r in estimators["table"]:
        lines.append("| %s | %.2f | %.2f | %+.2f |" % (r["model"], r["rmse"], r["mae"], r["bias"]))

    lines += ["", "## Access point placement", "",
              f"tau {placement['tau']} dBm, lambda {placement['lam']}, kmax {placement['kmax']}, "
              f"{len(placement['candidates'])} candidates, {placement['cells']} cells.", "",
              "| Algorithm | F(A) | Coverage | Runtime (s) | APs added |", "|---|---|---|---|---|"]
    for k in ("none", "random", "greedy", "ga", "exhaustive"):
        if k not in placement["results"]:
            continue
        r = placement["results"][k]
        lines.append("| %s | %.4f | %.1f%% | %.3f | %d |" % (k, r["F"], r["cov"] * 100, r["seconds"], len(r["sel"])))
    if placement.get("truth_check"):
        lines.append("")
        lines.append("Ground-truth coverage check: " +
                     ", ".join("%s %.1f%%" % (k, v * 100) for k, v in placement["truth_check"].items()))

    out_md = os.path.join(base, a.out + ".md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"\ndone in {time.time() - t0:.0f}s")
    print("  database :", db_path)
    print("  results  :", out_json)
    print("            ", out_md)
    print("\nTo show these numbers in the dashboard, point it at this database "
          "(rename it to wimon.db next to app.py) and start with run.bat.")


if __name__ == "__main__":
    main()
