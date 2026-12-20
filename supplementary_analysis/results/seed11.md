# WiMon-CSUCC validation run

84 days, seed 11, 70 survey points. SIMULATED data: this characterises the implementation, not the CSUCC network.

Dataset: 72576 records, 24192 wired tests, 105 injected events.
Windows: 16935 train / 3630 val / 3627 test; anomalous 455 / 94 / 115.

## Anomaly detection

| Detector | Val F1 | Test P | Test R | Test F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| Fixed thresholds (baseline) | 0.795 | 0.955 | 0.557 | 0.703 | 64 | 3 | 51 |
| Z-score of deviations (baseline) | 0.926 | 1.000 | 0.843 | 0.915 | 97 | 0 | 18 |
| Isolation Forest | 0.814 | 0.873 | 0.774 | 0.820 | 89 | 13 | 26 |

Recall by fault type:

| Fault type | n | Isolation Forest | Fixed thresholds |
|---|---|---|---|
| AP_OFF | 6 | 1.000 | 1.000 |
| CONGESTION | 14 | 1.000 | 1.000 |
| INTERFERENCE | 11 | 1.000 | 1.000 |
| UPSTREAM | 84 | 0.690 | 0.393 |

## Degradation forecasting

15 node-metric series; wins {'Seasonal naive': 3, 'Random Forest': 6, 'Gradient Boosting': 6}.

| Model | MAE 1 h | RMSE 1 h | MAE 24 h | RMSE 24 h |
|---|---|---|---|---|
| Seasonal naive | 0.886 | 1.965 | 0.879 | 1.946 |
| Random Forest | 0.644 | 1.231 | 0.739 | 1.370 |
| Gradient Boosting | 0.633 | 1.289 | 0.685 | 1.435 |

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
| greedy | 0.9600 | 100.0% | 0.003 | 2 |
| ga | 0.9600 | 100.0% | 0.337 | 2 |
| exhaustive | 0.9600 | 100.0% | 0.060 | 2 |

Ground-truth coverage check: none 82.1%, greedy 99.1%, ga 99.1%
