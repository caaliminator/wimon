# WiMon-CSUCC validation run

84 days, seed 23, 70 survey points. SIMULATED data: this characterises the implementation, not the CSUCC network.

Dataset: 72576 records, 24192 wired tests, 104 injected events.
Windows: 16935 train / 3630 val / 3627 test; anomalous 451 / 131 / 117.

## Anomaly detection

| Detector | Val F1 | Test P | Test R | Test F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| Fixed thresholds (baseline) | 0.774 | 0.977 | 0.718 | 0.828 | 84 | 2 | 33 |
| Z-score of deviations (baseline) | 0.944 | 1.000 | 0.897 | 0.946 | 105 | 0 | 12 |
| Isolation Forest | 0.896 | 0.852 | 0.932 | 0.890 | 109 | 19 | 8 |

Recall by fault type:

| Fault type | n | Isolation Forest | Fixed thresholds |
|---|---|---|---|
| AP_OFF | 18 | 1.000 | 1.000 |
| CONGESTION | 8 | 0.875 | 0.875 |
| INTERFERENCE | 40 | 0.975 | 1.000 |
| UPSTREAM | 51 | 0.882 | 0.373 |

## Degradation forecasting

15 node-metric series; wins {'Seasonal naive': 4, 'Random Forest': 6, 'Gradient Boosting': 5}.

| Model | MAE 1 h | RMSE 1 h | MAE 24 h | RMSE 24 h |
|---|---|---|---|---|
| Seasonal naive | 0.910 | 2.050 | 0.923 | 2.096 |
| Random Forest | 0.690 | 1.407 | 0.827 | 1.784 |
| Gradient Boosting | 0.687 | 1.421 | 0.818 | 1.823 |

## Signal estimation (5-fold CV)

| Estimator | RMSE (dB) | MAE (dB) | Bias (dB) |
|---|---|---|---|
| Plan-aware log-distance | 3.82 | 3.16 | +0.06 |
| Random Forest | 5.41 | 4.23 | +0.23 |
| Log-distance (no walls) | 6.38 | 4.46 | -0.01 |
| IDW (k=8, p=2) | 6.55 | 5.09 | -0.03 |

## Access point placement

tau -70.0 dBm, lambda 0.02, kmax 3, 24 candidates, 112 cells.

| Algorithm | F(A) | Coverage | Runtime (s) | APs added |
|---|---|---|---|---|
| none | 0.8214 | 82.1% | 0.000 | 0 |
| random | 0.9109 | 96.3% | 0.000 | 0 |
| greedy | 0.9600 | 100.0% | 0.002 | 2 |
| ga | 0.9600 | 100.0% | 0.478 | 2 |
| exhaustive | 0.9600 | 100.0% | 0.116 | 2 |

Ground-truth coverage check: none 82.1%, greedy 99.1%, ga 99.1%
