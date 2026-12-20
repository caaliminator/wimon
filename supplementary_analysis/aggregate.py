import json, os
import numpy as np

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
seeds = [7, 11, 23, 42, 101]
ms = lambda v: f"{np.mean(v):.3f} ± {np.std(v, ddof=1):.3f}  [{min(v):.3f}–{max(v):.3f}]"
out = {}

print("=== ANOMALY (test split), mean ± SD over simulator seeds", seeds)
det = {}
per = {}
for s in seeds:
    j = json.load(open(f"{R}/seed{s}.json"))
    z = json.load(open(f"{R}/z_seed{s}.json"))[f"seed{s}.db"]
    for c in j["anomaly"]["comparison"]:
        for k in ("precision", "recall", "f1"):
            det.setdefault(c["model"], {}).setdefault(k, []).append(c["test"][k])
        det[c["model"]].setdefault("val_f1", []).append(c["val"]["f1"])
    for typ, v in j["anomaly"]["per_type"].items():
        per.setdefault(typ, {}).setdefault("iforest", []).append(v["iforest"])
        per[typ].setdefault("fixed", []).append(v["fixed"])
        per[typ].setdefault("n", []).append(v["n"])
    for typ, v in z["per_type"].items():
        per.setdefault(typ, {}).setdefault("zscore", []).append(v["zscore"])
    print(f"seed {s}: test labels {z['label_mix']['test']}  F1 " +
          ", ".join(f"{c['model'].split(' (')[0]}={c['test']['f1']:.3f}" for c in j["anomaly"]["comparison"]))
for m, d in det.items():
    print(f"{m:35s} F1 {ms(d['f1'])} | P {ms(d['precision'])} | R {ms(d['recall'])}")
best = [max(det, key=lambda m: det[m]["f1"][i]) for i in range(len(seeds))]
print("best-F1 detector per seed:", best)
for typ, d in per.items():
    print(f"{typ:12s} seeds={len(d['iforest'])} n={d['n']}  IF {ms(d['iforest'])}  fixed {ms(d['fixed'])}  z {ms(d.get('zscore', [np.nan]))}")
out["anomaly"] = dict(det={m: {k: [float(x) for x in v] for k, v in d.items()} for m, d in det.items()},
                      per_type={t: {k: [float(x) for x in v] for k, v in d.items()} for t, d in per.items()})

print("\n=== FORECAST, mean ± SD over seeds")
fc = {}
wins = {}
for s in seeds:
    j = json.load(open(f"{R}/seed{s}.json"))["forecast"]
    for k, v in j["winners"].items():
        wins.setdefault(k, []).append(v)
    for g in j["groups"]:
        for model, met in g["test"].items():
            for key in ("mae1", "rmse1", "maeH", "rmseH"):
                fc.setdefault(model, {}).setdefault(key, {}).setdefault(s, []).append(met[key])
for model, d in fc.items():
    row = {k: [np.mean(d[k][s]) for s in seeds] for k in d}
    print(f"{model:18s} " + "  ".join(f"{k} {ms(v)}" for k, v in row.items()) + f"  wins {wins.get(model)}")
naive = {k: np.array([np.mean(fc['Seasonal naive'][k][s]) for s in seeds]) for k in ("mae1", "maeH")}
for model in ("Random Forest", "Gradient Boosting"):
    for k in ("mae1", "maeH"):
        red = 1 - np.array([np.mean(fc[model][k][s]) for s in seeds]) / naive[k]
        print(f"  {model} {k} reduction vs naive: {ms(red)}")
out["forecast_wins"] = wins
json.dump(out, open(f"{R}/aggregate.json", "w"), indent=1)

print("\n=== SURVEY variance (survey seeds)")
sv = json.load(open(f"{R}/survey.json"))
est = {}
for s, v in sv.items():
    for m, r in v["rmse"].items():
        est.setdefault(m, []).append(r)
for m, v in est.items():
    print(f"{m:28s} RMSE {ms(v)}")
gain = [v["rmse"]["Log-distance (no walls)"] - v["rmse"]["Plan-aware log-distance"] for v in sv.values()]
print("wall-term gain (dB):", ms(gain))
print("greedy==exhaustive:", [v["greedy_eq_exh"] for v in sv.values()], " ga==exhaustive:", [v["ga_eq_exh"] for v in sv.values()])
print("baseline cov:", [round(v["cov"]["none"], 3) for v in sv.values()], " greedy cov:", [round(v["cov"]["greedy"], 3) for v in sv.values()])
print("truth greedy:", [round(v["truth"]["greedy"], 3) for v in sv.values()], " truth ga:", [round(v["truth"]["ga"], 3) for v in sv.values()])
print("params n:", [round(v["params"]["n"], 2) for v in sv.values()], " k:", [round(v["params"]["wall_scale"], 2) for v in sv.values()])
