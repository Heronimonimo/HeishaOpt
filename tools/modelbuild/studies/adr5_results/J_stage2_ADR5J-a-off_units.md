## ADR-0005 prototype (J): three-part formulation, ice driver a

runtime 456 s; data: {"159": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 693381, "defrosts_train": 1840, "defrosts_test": 506}, "548": {"first": "2025-01-02", "last": "2026-12-08", "minutes": 568134, "defrosts_train": 587, "defrosts_test": 139}, "607": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 705930, "defrosts_train": 210, "defrosts_test": 27}, "731": {"first": "2025-10-01", "last": "2026-12-08", "minutes": 379306, "defrosts_train": 451, "defrosts_test": 80}}

params: {"driver": "a", "series": {"k_ice": 0.49652, "G": 1.88452, "e0": 0.13182, "a_qs": 8.0, "tau_qs": 1.14024, "a_ps": -0.0699, "tau_ps": 120.0, "a_qd": 3.3561, "tau_qd": 1.36845, "a_pd": -0.1755, "tau_pd": 120.0, "b_stop": 0.94158, "tau_stop": 1.61187, "dte_trig": -0.002}, "norm": 1.20227, "norm_is": "frost-mass driver at ice 1 (kg before beta)", "P_def_kw": 0.3978, "duration_min": [5.348, 0.18], "heat_factor": {"159": 0.9886, "548": 0.9752, "607": 0.9014}, "frost_factor": {"159": 1.1979, "548": 1.1388, "607": 0.7331}}

at bounds: ["a_qs=8 [0.0, 8.0]", "tau_ps=120 [10.0, 120.0]", "tau_pd=120 [5.0, 120.0]"]
n: {"rows": 5978, "defrosts": 2616, "stops": 2033, "intervals": 1294, "table_points_fitted": 55}
train rms: {"rows": 2.098, "events": 2.079, "stops": 3.254, "intervals": 3.206, "tables": 2.041}
held-out unit local: {"rows": 598, "defrosts": 415, "intervals": 415, "hf": 1.0321, "ff": 0.9774}

### Silver (full train factors)

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.8 / -2.5 | 9.0 / -7.2 | 6.1 / +5.0 | 10.1 / -9.8 | 6.8 / +0.7 | 8.5 / +6.0 | 5.0 / -4.2 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.0 / -5.0 | 20.2 / -20.5 | 3.4 / -0.2 | 26.5 / -26.1 | 5.7 / +3.1 | 21.5 / +20.4 | 3.1 / +0.0 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.3 / -3.1 | 9.6 / -8.2 | 5.0 / +2.9 | 11.6 / -11.6 | 6.5 / +1.3 | 9.2 / +6.9 | 4.2 / -2.5 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.4 / +0.7 | 8.9 / -5.6 | 10.2 / +5.6 | 9.8 / -8.6 | 8.4 / -1.7 | 8.3 / +4.6 | 9.1 / -5.1 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.4 / -2.1 | 19.2 / -19.9 | 5.5 / +0.9 | 20.2 / -20.5 | 5.7 / +1.0 | 20.7 / +20.2 | 4.7 / -0.8 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.6 / -0.1 | 9.6 / -6.8 | 8.5 / +3.7 | 11.1 / -10.5 | 7.6 / -0.8 | 9.1 / +5.8 | 7.5 / -3.3 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Silver, local factors from 2026-04-10:2026-05-01 only

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.3 / -0.8 | 8.1 / -5.9 | 7.9 / +7.2 | 8.8 / -8.3 | 7.1 / -0.8 | 7.5 / +4.6 | 6.3 / -5.9 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.4 / -2.1 | 19.6 / -20.2 | 5.5 / +3.9 | 26.9 / -26.3 | 6.7 / +0.2 | 20.2 / +19.3 | 4.6 / -3.5 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.1 / -1.1 | 8.7 / -6.9 | 7.0 / +5.8 | 10.4 / -10.3 | 7.0 / -0.5 | 8.2 / +5.5 | 5.7 / -4.9 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.6 / +1.1 | 8.0 / -4.6 | 10.6 / +5.5 | 8.7 / -7.3 | 8.3 / -2.2 | 7.3 / +3.6 | 9.1 / -5.2 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.5 / +1.7 | 18.6 / -19.2 | 8.0 / +5.6 | 20.3 / -19.8 | 7.0 / -2.4 | 19.3 / +18.6 | 6.3 / -4.6 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.2 / +1.3 | 8.7 / -5.9 | 9.7 / +5.5 | 10.2 / -9.2 | 7.9 / -2.2 | 8.1 / +4.8 | 8.1 / -5.0 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Silver, local factors from 2026-01-05:2026-01-26 only

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.8 / -4.5 | 10.8 / -9.3 | 5.0 / +3.4 | 12.4 / -12.4 | 7.1 / +2.6 | 10.4 / +8.2 | 4.2 / -2.9 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.0 / -4.3 | 19.9 / -20.1 | 3.5 / +0.5 | 26.2 / -25.8 | 5.7 / +2.5 | 21.0 / +19.8 | 3.2 / -0.6 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.4 / -4.5 | 11.3 / -10.1 | 4.4 / +2.2 | 13.7 / -13.8 | 6.7 / +2.6 | 11.0 / +8.9 | 3.8 / -2.0 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.1 / -1.0 | 10.2 / -7.2 | 9.5 / +4.0 | 11.5 / -10.6 | 8.3 / -0.2 | 9.7 / +6.3 | 8.5 / -3.8 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.6 / -1.4 | 18.8 / -19.5 | 5.8 / +1.7 | 19.9 / -20.1 | 5.7 / +0.4 | 20.2 / +19.6 | 4.8 / -1.5 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.4 / -1.1 | 10.8 / -8.3 | 8.1 / +3.1 | 12.6 / -12.1 | 7.5 / -0.0 | 10.4 / +7.3 | 7.2 / -2.8 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Defrost interval (test): predicted / observed

- 159: {"n": 400, "obs_median_min": 42.0, "pred_median_min": 117.5, "median_ratio": 1.979, "mean_abs_log": 0.755, "censored_share": 0.072, "defrost_plan_median_ratio": 1.193, "defrost_plan_mean_abs_log": 0.389}
- 159|-2..2: {"n": 248, "obs_median_min": 39.0, "pred_median_min": 107.5, "median_ratio": 2.021, "mean_abs_log": 0.787, "censored_share": 0.052, "defrost_plan_median_ratio": 1.215, "defrost_plan_mean_abs_log": 0.291}
- 159|2..5: {"n": 65, "obs_median_min": 62, "pred_median_min": 180, "median_ratio": 1.907, "mean_abs_log": 0.878, "censored_share": 0.123, "defrost_plan_median_ratio": 1.993, "defrost_plan_mean_abs_log": 0.926}
- 159|<-2: {"n": 72, "obs_median_min": 46.0, "pred_median_min": 82.5, "median_ratio": 1.574, "mean_abs_log": 0.494, "censored_share": 0.028, "defrost_plan_median_ratio": 0.925, "defrost_plan_mean_abs_log": 0.148}
- 159|>=5: {"n": 15, "obs_median_min": 359, "pred_median_min": 381.0, "median_ratio": 2.184, "mean_abs_log": 0.939, "censored_share": 0.4, "defrost_plan_median_ratio": 1.653, "defrost_plan_mean_abs_log": 0.834}
- 548: {"n": 127, "obs_median_min": 100, "pred_median_min": 180, "median_ratio": 1.806, "mean_abs_log": 0.606, "censored_share": 0.213, "defrost_plan_median_ratio": 1.192, "defrost_plan_mean_abs_log": 0.801}
- 548|-2..2: {"n": 63, "obs_median_min": 96, "pred_median_min": 180, "median_ratio": 1.506, "mean_abs_log": 0.543, "censored_share": 0.111, "defrost_plan_median_ratio": 0.741, "defrost_plan_mean_abs_log": 0.737}
- 548|2..5: {"n": 30, "obs_median_min": 112.5, "pred_median_min": 180.0, "median_ratio": 1.729, "mean_abs_log": 0.641, "censored_share": 0.233, "defrost_plan_median_ratio": 1.763, "defrost_plan_mean_abs_log": 0.776}
- 548|<-2: {"n": 14, "obs_median_min": 64.0, "pred_median_min": 104.5, "median_ratio": 1.067, "mean_abs_log": 0.298, "censored_share": 0.0, "defrost_plan_median_ratio": 0.794, "defrost_plan_mean_abs_log": 0.467}
- 548|>=5: {"n": 20, "obs_median_min": 174.0, "pred_median_min": 550.0, "median_ratio": 3.164, "mean_abs_log": 0.964, "censored_share": 0.65, "defrost_plan_median_ratio": 3.349, "defrost_plan_mean_abs_log": 1.274}
- 607: {"n": 12, "obs_median_min": 144.5, "pred_median_min": 180.0, "median_ratio": 1.235, "mean_abs_log": 0.695, "censored_share": 0.0, "defrost_plan_median_ratio": 0.956, "defrost_plan_mean_abs_log": 0.582}
- 607|-2..2: {"n": 5, "obs_median_min": 159, "pred_median_min": 180, "median_ratio": 1.124, "mean_abs_log": 0.459, "censored_share": 0.0, "defrost_plan_median_ratio": 0.947, "defrost_plan_mean_abs_log": 0.515}
- 731: {"n": 65, "obs_median_min": 85, "pred_median_min": 180, "median_ratio": 1.816, "mean_abs_log": 0.7, "censored_share": 0.077, "defrost_plan_median_ratio": 1.355, "defrost_plan_mean_abs_log": 0.52}
- 731|-2..2: {"n": 24, "obs_median_min": 59.0, "pred_median_min": 164.5, "median_ratio": 2.41, "mean_abs_log": 0.835, "censored_share": 0.0, "defrost_plan_median_ratio": 1.157, "defrost_plan_mean_abs_log": 0.444}
- 731|2..5: {"n": 28, "obs_median_min": 127.0, "pred_median_min": 180.0, "median_ratio": 1.251, "mean_abs_log": 0.573, "censored_share": 0.107, "defrost_plan_median_ratio": 1.517, "defrost_plan_mean_abs_log": 0.651}
- 731|<-2: {"n": 8, "obs_median_min": 39.5, "pred_median_min": 85.0, "median_ratio": 1.78, "mean_abs_log": 0.583, "censored_share": 0.0, "defrost_plan_median_ratio": 1.257, "defrost_plan_mean_abs_log": 0.235}
- 731|>=5: {"n": 5, "obs_median_min": 305, "pred_median_min": 786, "median_ratio": 3.067, "mean_abs_log": 0.944, "censored_share": 0.4, "defrost_plan_median_ratio": 1.937, "defrost_plan_mean_abs_log": 0.617}
- all: {"n": 604, "obs_median_min": 48.5, "pred_median_min": 132.0, "median_ratio": 1.957, "mean_abs_log": 0.716, "censored_share": 0.101, "defrost_plan_median_ratio": 1.195, "defrost_plan_mean_abs_log": 0.494}
- all|-2..2: {"n": 340, "obs_median_min": 42.0, "pred_median_min": 118.0, "median_ratio": 1.979, "mean_abs_log": 0.741, "censored_share": 0.059, "defrost_plan_median_ratio": 1.203, "defrost_plan_mean_abs_log": 0.388}
- all|-2..2|80-90: {"n": 96, "obs_median_min": 54.0, "pred_median_min": 171.5, "median_ratio": 2.0, "mean_abs_log": 0.737, "censored_share": 0.062, "defrost_plan_median_ratio": 1.278, "defrost_plan_mean_abs_log": 0.519}
- all|-2..2|<80: {"n": 21, "obs_median_min": 111, "pred_median_min": 180, "median_ratio": 1.284, "mean_abs_log": 0.714, "censored_share": 0.238, "defrost_plan_median_ratio": 1.302, "defrost_plan_mean_abs_log": 0.7}
- all|-2..2|>=90: {"n": 223, "obs_median_min": 39, "pred_median_min": 105, "median_ratio": 1.98, "mean_abs_log": 0.744, "censored_share": 0.04, "defrost_plan_median_ratio": 1.196, "defrost_plan_mean_abs_log": 0.302}
- all|2..5: {"n": 124, "obs_median_min": 94.0, "pred_median_min": 180.0, "median_ratio": 1.608, "mean_abs_log": 0.754, "censored_share": 0.145, "defrost_plan_median_ratio": 1.802, "defrost_plan_mean_abs_log": 0.821}
- all|2..5|80-90: {"n": 41, "obs_median_min": 105, "pred_median_min": 180, "median_ratio": 1.652, "mean_abs_log": 0.669, "censored_share": 0.195, "defrost_plan_median_ratio": 1.674, "defrost_plan_mean_abs_log": 0.786}
- all|2..5|<80: {"n": 21, "obs_median_min": 234, "pred_median_min": 180, "median_ratio": 0.812, "mean_abs_log": 0.837, "censored_share": 0.095, "defrost_plan_median_ratio": 1.179, "defrost_plan_mean_abs_log": 0.85}
- all|2..5|>=90: {"n": 62, "obs_median_min": 62.5, "pred_median_min": 180.0, "median_ratio": 1.926, "mean_abs_log": 0.782, "censored_share": 0.129, "defrost_plan_median_ratio": 1.984, "defrost_plan_mean_abs_log": 0.834}
- all|<-2: {"n": 98, "obs_median_min": 48.0, "pred_median_min": 87.0, "median_ratio": 1.556, "mean_abs_log": 0.479, "censored_share": 0.02, "defrost_plan_median_ratio": 0.932, "defrost_plan_mean_abs_log": 0.219}
- all|<-2|>=90: {"n": 94, "obs_median_min": 47.5, "pred_median_min": 85.5, "median_ratio": 1.574, "mean_abs_log": 0.497, "censored_share": 0.021, "defrost_plan_median_ratio": 0.941, "defrost_plan_mean_abs_log": 0.196}
- all|>=5: {"n": 42, "obs_median_min": 216.5, "pred_median_min": 457.5, "median_ratio": 3.085, "mean_abs_log": 0.963, "censored_share": 0.5, "defrost_plan_median_ratio": 2.694, "defrost_plan_mean_abs_log": 1.025}
- all|>=5|80-90: {"n": 14, "obs_median_min": 216.5, "pred_median_min": 679.5, "median_ratio": 3.117, "mean_abs_log": 0.961, "censored_share": 0.643, "defrost_plan_median_ratio": 2.694, "defrost_plan_mean_abs_log": 0.884}
- all|>=5|<80: {"n": 21, "obs_median_min": 200, "pred_median_min": 249.0, "median_ratio": 2.527, "mean_abs_log": 0.936, "censored_share": 0.381, "defrost_plan_median_ratio": 2.905, "defrost_plan_mean_abs_log": 1.219}
- all|>=5|>=90: {"n": 7, "obs_median_min": 537, "pred_median_min": 381.0, "median_ratio": 3.067, "mean_abs_log": 1.046, "censored_share": 0.571, "defrost_plan_median_ratio": 1.115, "defrost_plan_mean_abs_log": 0.724}

### Held-out tables

{"all": {"n": 41, "adr_pct_mape": 6.4, "today_plan_pct_mape": 14.64, "today_steady_pct_mape": 9.18, "adr_pct_bias": 4.21, "today_plan_pct_bias": 14.57, "today_steady_pct_bias": 8.09}, "<=-10": {"n": 12, "adr_pct_mape": 4.79, "today_plan_pct_mape": 10.25, "today_steady_pct_mape": 6.11, "adr_pct_bias": -0.63, "today_plan_pct_bias": 10.03, "today_steady_pct_bias": 5.22}, "-7..2": {"n": 18, "adr_pct_mape": 5.82, "today_plan_pct_mape": 16.85, "today_steady_pct_mape": 7.55, "adr_pct_bias": 4.46, "today_plan_pct_bias": 16.85, "today_steady_pct_bias": 5.65}, "A2": {"n": 12, "adr_pct_mape": 7.11, "today_plan_pct_mape": 18.6, "today_steady_pct_mape": 8.55, "adr_pct_bias": 5.78, "today_plan_pct_bias": 18.6, "today_steady_pct_bias": 5.85}, "A-7": {"n": 6, "adr_pct_mape": 3.24, "today_plan_pct_mape": 13.35, "today_steady_pct_mape": 5.54, "adr_pct_bias": 1.8, "today_plan_pct_bias": 13.35, "today_steady_pct_bias": 5.25}, ">2": {"n": 11, "adr_pct_mape": 9.11, "today_plan_pct_mape": 15.8, "today_steady_pct_mape": 15.21, "adr_pct_bias": 9.11, "today_plan_pct_bias": 15.8, "today_steady_pct_bias": 15.21}}

A2/A-7 (Panasonic): [{"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 2.8, "today_plan_pct": 5.28, "today_steady_pct": -3.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": -4.1, "today_plan_pct": 4.89, "today_steady_pct": -2.26}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": -3.65, "today_plan_pct": 5.08, "today_steady_pct": -0.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": -0.8, "today_plan_pct": 9.67, "today_steady_pct": 4.9}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 1.87, "today_plan_pct": 14.64, "today_steady_pct": 9.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 2.48, "today_plan_pct": 3.19, "today_steady_pct": -7.37}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": 0.89, "today_plan_pct": 4.02, "today_steady_pct": -4.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -0.89, "today_plan_pct": 2.4, "today_steady_pct": -4.08}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": 2.06, "today_plan_pct": 6.66, "today_steady_pct": 1.33}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -1.68, "today_plan_pct": 5.44, "today_steady_pct": 0.55}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 4.21, "today_plan_pct": 8.09, "today_steady_pct": 1.87}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": 6.47, "today_plan_pct": 13.67, "today_steady_pct": 8.35}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": 0.11, "today_plan_pct": 8.93, "today_steady_pct": 4.36}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 2.5, "today_plan_pct": 11.06, "today_steady_pct": 7.26}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 0.8, "today_plan_pct": 13.49, "today_steady_pct": 8.82}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 6.77, "today_plan_pct": 5.49, "today_steady_pct": -1.58}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": 3.87, "today_plan_pct": 7.67, "today_steady_pct": 1.98}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -0.18, "today_plan_pct": 6.85, "today_steady_pct": 2.16}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": -0.11, "today_plan_pct": 3.23, "today_steady_pct": -0.79}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -3.08, "today_plan_pct": 5.26, "today_steady_pct": 0.37}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": -4.38, "today_plan_pct": 1.52, "today_steady_pct": -3.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": -2.62, "today_plan_pct": 7.39, "today_steady_pct": 2.87}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": -0.67, "today_plan_pct": 7.22, "today_steady_pct": 3.4}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": -1.38, "today_plan_pct": 7.83, "today_steady_pct": 4.52}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 3.33, "today_plan_pct": 15.07, "today_steady_pct": 11.56}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 0.52, "today_plan_pct": 2.38, "today_steady_pct": -3.82}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": -6.33, "today_plan_pct": -0.23, "today_steady_pct": -5.15}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -10.13, "today_plan_pct": -4.63, "today_steady_pct": -8.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": -1.44, "today_plan_pct": 2.17, "today_steady_pct": -1.39}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -3.25, "today_plan_pct": 5.6, "today_steady_pct": 1.29}]
