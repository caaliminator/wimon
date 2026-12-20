# WiMon-CSUCC validation run

84 days, seed 101, 70 survey points. SIMULATED data: this characterises the implementation, not the CSUCC network.

Dataset: 72576 records, 24192 wired tests, 90 injected events.
Windows: 16935 train / 3630 val / 3627 test; anomalous 438 / 99 / 120.

## Anomaly detection

| Detector | Val F1 | Test P | Test R | Test F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| Fixed thresholds (baseline) | 0.780 | 0.984 | 0.500 | 0.663 | 60 | 1 | 60 |
| Z-score of deviations (baseline) | 0.969 | 1.000 | 0.925 | 0.961 | 111 | 0 | 9 |
| Isolation Forest | 0.905 | 0.875 | 0.583 | 0.700 | 70 | 10 | 50 |

Recall by fault type:

| Fault type | n | Isolation Forest | Fixed thresholds |
|---|---|---|---|
| AP_OFF | 24 | 1.000 | 1.000 |
| CONGESTION | 27 | 0.630 | 0.889 |
| INTERFERENCE | 9 | 1.000 | 1.000 |
| UPSTREAM | 60 | 0.333 | 0.050 |

## Degradation forecasting

15 node-metric series; wins {'Seasonal naive': 0, 'Random Forest': 6, 'Gradient Boosting': 9}.

| Model | MAE 1 h | RMSE 1 h | MAE 24 h | RMSE 24 h |
|---|---|---|---|---|
| Seasonal naive | 0.928 | 2.165 | 0.932 | 2.189 |
| Random Forest | 0.650 | 1.382 | 0.728 | 1.597 |
| Gradient Boosting | 0.646 | 1.392 | 0.774 | 1.674 |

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
| greedy | 0.9600 | 100.0% | 0.006 | 2 |
| ga | 0.9600 | 100.0% | 0.641 | 2 |
| exhaustive | 0.9600 | 100.0% | 0.125 | 2 |

Ground-truth coverage check: none 82.1%, greedy 99.1%, ga 99.1%
