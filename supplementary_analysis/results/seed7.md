# WiMon-CSUCC validation run

84 days, seed 7, 70 survey points. SIMULATED data: this characterises the implementation, not the CSUCC network.

Dataset: 72576 records, 24192 wired tests, 99 injected events.
Windows: 16935 train / 3630 val / 3627 test; anomalous 467 / 113 / 72.

## Anomaly detection

| Detector | Val F1 | Test P | Test R | Test F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| Fixed thresholds (baseline) | 0.906 | 0.981 | 0.722 | 0.832 | 52 | 1 | 20 |
| Z-score of deviations (baseline) | 0.968 | 1.000 | 0.958 | 0.979 | 69 | 0 | 3 |
| Isolation Forest | 0.919 | 0.831 | 0.819 | 0.825 | 59 | 12 | 13 |

Recall by fault type:

| Fault type | n | Isolation Forest | Fixed thresholds |
|---|---|---|---|
| AP_OFF | 18 | 1.000 | 1.000 |
| CONGESTION | 33 | 0.667 | 0.909 |
| UPSTREAM | 21 | 0.905 | 0.190 |

## Degradation forecasting

15 node-metric series; wins {'Seasonal naive': 2, 'Random Forest': 4, 'Gradient Boosting': 9}.

| Model | MAE 1 h | RMSE 1 h | MAE 24 h | RMSE 24 h |
|---|---|---|---|---|
| Seasonal naive | 0.802 | 1.622 | 0.812 | 1.657 |
| Random Forest | 0.613 | 1.107 | 0.677 | 1.314 |
| Gradient Boosting | 0.608 | 1.143 | 0.659 | 1.284 |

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
| ga | 0.9600 | 100.0% | 0.404 | 2 |
| exhaustive | 0.9600 | 100.0% | 0.089 | 2 |

Ground-truth coverage check: none 82.1%, greedy 99.1%, ga 99.1%
