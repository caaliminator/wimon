"""Per-metric, overall and per-series relative MAE (model MAE / seasonal-naive MAE) from STORED results; no model runs.

    python supplementary_analysis/revision/relmae.py <repo_root> <out.json> [<seed_results_dir>]

<seed_results_dir> holds seedN.json for N in 7, 11, 23, 42, 101 (default: supplementary_analysis/results).
"""
import json, sys, numpy as np
P = sys.argv[1]
SEEDS = sys.argv[3] if len(sys.argv) > 3 else P + '/supplementary_analysis/results'
M = ['Seasonal naive', 'Random Forest', 'Gradient Boosting']
METRICS = ['rssi_dbm', 'lat_ms', 'loss_pct', 'thr_local', 'thr_inet']
def load(p): return json.load(open(p))['forecast']['groups']
def gm(x): return float(np.exp(np.mean(np.log(x))))
def summarize(groups, label):
    out = {}
    mets = sorted({g['metric'] for g in groups}, key=lambda m: [i for i, k in enumerate(METRICS) if m.startswith(k[:4])] or [9])
    for met in mets + ['ALL']:
        gs = [g for g in groups if met == 'ALL' or g['metric'] == met]
        row = dict(n=len(gs), naive_mae1=float(np.mean([g['test'][M[0]]['mae1'] for g in gs])),
                   naive_maeH=float(np.mean([g['test'][M[0]]['maeH'] for g in gs])))
        for m in M[1:]:
            for h in ('mae1', 'maeH'):
                r = [g['test'][m][h] / g['test'][M[0]][h] for g in gs]
                row[f'{m}|{h}'] = gm(r); row[f'{m}|{h}|worse'] = int(sum(x > 1 for x in r))
        out[met] = row
    return out
prim = summarize(load(P + '/results/experiment_results.json'), 'primary')
print('metrics:', list(prim))
for k, v in prim.items():
    print(f"{k:12s} n={v['n']:2d} naiveMAE1={v['naive_mae1']:.3f} naiveMAEH={v['naive_maeH']:.3f} | "
          + ' '.join(f"{m.split()[0][:2]}{h[-1]}={v[f'{m}|{h}']:.3f}(w{v[f'{m}|{h}|worse']})" for m in M[1:] for h in ('mae1','maeH')))
seeds = {}
for s in (7, 11, 23, 42, 101):
    seeds[s] = summarize(load(f'{SEEDS}/seed{s}.json'), str(s))
print('\nfive-seed (supplementary seedN.json; seed 7 = sklearn 1.9.1 rerun):')
for k in prim:
    for m in M[1:]:
        for h in ('mae1', 'maeH'):
            v = np.array([seeds[s][k][f'{m}|{h}'] for s in seeds]); w = sum(seeds[s][k][f'{m}|{h}|worse'] for s in seeds)
            print(f"  {k:12s} {m:18s} {h}: {v.mean():.3f} ± {v.std(ddof=1):.3f}  per-seed {np.round(v,3).tolist()}  worse-series {w}")
def per_series(groups):
    out = []
    for g in groups:
        t = g['test']; nv = t[M[0]]
        out.append(dict(node=g['node'], metric=g['metric'], naive_mae1=nv['mae1'], naive_maeH=nv['maeH'],
                        **{f'{m}|{h}': t[m][h] / nv[h] for m in M[1:] for h in ('mae1', 'maeH')}))
    return out
json.dump(dict(primary=prim, seeds={str(s): v for s, v in seeds.items()},
               primary_per_series=per_series(load(P + '/results/experiment_results.json'))), open(sys.argv[2], 'w'), indent=1)
