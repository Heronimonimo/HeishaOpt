## ADR-0005 prototype (J): three-part formulation, ice driver b

runtime 291 s; data: {"159": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 693381, "defrosts_train": 1840, "defrosts_test": 506}, "548": {"first": "2025-01-02", "last": "2026-12-08", "minutes": 568134, "defrosts_train": 587, "defrosts_test": 139}, "607": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 705930, "defrosts_train": 210, "defrosts_test": 27}, "731": {"first": "2025-10-01", "last": "2026-12-08", "minutes": 379306, "defrosts_train": 451, "defrosts_test": 80}}

params: {"driver": "b", "series": {"k_ice": 0.44459, "G": 0.72636, "e0": 0.25913, "a_qs": 8.0, "tau_qs": 1.14647, "a_ps": -0.06121, "tau_ps": 120.0, "a_qd": 3.30101, "tau_qd": 1.712, "a_pd": -0.18533, "tau_pd": 120.0, "b_stop": 0.94339, "tau_stop": 1.60957, "dte_trig": 0.0}, "norm": 0.68419, "norm_is": "gamma", "P_def_kw": 0.3978, "duration_min": [5.576, 0.205], "heat_factor": {"159": 0.9971, "548": 0.9822, "607": 0.9015}, "frost_factor": {"159": 2.3015, "548": 1.8743, "607": 0.2318}}

at bounds: ["a_qs=8 [0.0, 8.0]", "tau_ps=120 [10.0, 120.0]", "tau_pd=120 [5.0, 120.0]"]
n: {"rows": 5978, "defrosts": 2616, "stops": 2033, "intervals": 1294, "table_points_fitted": 55}
train rms: {"rows": 2.162, "events": 2.298, "stops": 3.254, "intervals": 3.366, "tables": 2.149}
held-out unit local: {"rows": 598, "defrosts": 415, "intervals": 415, "hf": 1.0175, "ff": 0.0821}

### Silver (full train factors)

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.5 / -2.8 | 10.9 / -8.7 | 6.4 / +5.2 | 12.2 / -12.0 | 8.1 / +0.9 | 10.0 / +7.5 | 5.2 / -4.3 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.0 / -5.6 | 22.4 / -23.9 | 3.4 / +0.9 | 29.8 / -29.2 | 5.8 / +3.3 | 24.2 / +24.1 | 3.1 / -1.0 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.6 / -3.5 | 11.6 / -9.8 | 5.2 / +3.4 | 13.8 / -13.9 | 7.5 / +1.6 | 10.8 / +8.6 | 4.3 / -3.0 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 10.3 / +0.6 | 10.3 / -6.7 | 10.5 / +6.0 | 11.3 / -10.4 | 9.1 / -1.8 | 9.3 / +5.7 | 9.4 / -5.4 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.0 / -1.2 | 21.1 / -22.4 | 6.3 / +3.0 | 22.5 / -22.3 | 6.1 / +0.1 | 22.8 / +22.8 | 5.1 / -2.5 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.3 / +0.1 | 10.9 / -8.1 | 9.0 / +4.8 | 12.7 / -12.2 | 8.2 / -1.1 | 10.2 / +7.1 | 7.8 / -4.2 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Silver, local factors from 2026-04-10:2026-05-01 only

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 10.3 / -0.1 | 8.7 / -6.7 | 8.3 / +7.3 | 9.4 / -8.9 | 8.3 / -1.4 | 7.7 / +5.3 | 6.5 / -6.0 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.1 / -3.0 | 20.4 / -21.5 | 5.2 / +3.5 | 27.7 / -27.1 | 6.5 / +0.9 | 21.4 / +21.0 | 4.5 / -3.2 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.5 / -0.8 | 9.3 / -7.8 | 7.1 / +5.8 | 11.1 / -10.9 | 7.9 / -0.8 | 8.5 / +6.3 | 5.7 / -4.9 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 10.4 / +1.4 | 8.6 / -5.8 | 10.8 / +5.7 | 9.3 / -8.2 | 8.9 / -2.5 | 7.7 / +4.6 | 9.3 / -5.4 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.6 / +1.5 | 19.1 / -20.0 | 8.2 / +5.8 | 21.1 / -20.0 | 7.1 / -2.2 | 20.0 / +19.8 | 6.4 / -4.8 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.9 / +1.4 | 9.3 / -7.0 | 9.8 / +5.7 | 10.8 / -10.1 | 8.4 / -2.4 | 8.5 / +5.8 | 8.2 / -5.1 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Silver, local factors from 2026-01-05:2026-01-26 only

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.9 / -4.2 | 11.3 / -9.9 | 6.3 / +5.2 | 13.1 / -13.2 | 7.8 / +2.0 | 10.5 / +8.7 | 5.1 / -4.3 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.7 / -4.6 | 21.9 / -22.4 | 4.0 / +1.2 | 28.8 / -28.2 | 6.4 / +2.5 | 23.4 / +22.4 | 3.6 / -1.2 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.3 / -4.3 | 11.9 / -10.8 | 5.4 / +3.5 | 14.5 / -14.8 | 7.4 / +2.1 | 11.2 / +9.6 | 4.5 / -3.1 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 10.0 / -0.2 | 10.5 / -7.8 | 10.4 / +5.8 | 12.0 / -11.4 | 8.9 / -1.1 | 9.7 / +6.8 | 9.2 / -5.3 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.1 / -1.1 | 20.4 / -21.1 | 6.2 / +2.5 | 21.7 / -21.6 | 6.1 / +0.1 | 22.0 / +21.5 | 5.1 / -2.1 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.1 / -0.5 | 11.2 / -9.0 | 8.9 / +4.5 | 13.3 / -13.0 | 8.1 / -0.7 | 10.5 / +7.9 | 7.7 / -4.0 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |

### Defrost interval (test): predicted / observed

- 159: {"n": 400, "obs_median_min": 42.0, "pred_median_min": 127.0, "median_ratio": 2.323, "mean_abs_log": 0.846, "censored_share": 0.1, "defrost_plan_median_ratio": 1.193, "defrost_plan_mean_abs_log": 0.389}
- 159|-2..2: {"n": 248, "obs_median_min": 39.0, "pred_median_min": 122.0, "median_ratio": 2.65, "mean_abs_log": 0.898, "censored_share": 0.077, "defrost_plan_median_ratio": 1.215, "defrost_plan_mean_abs_log": 0.291}
- 159|2..5: {"n": 65, "obs_median_min": 62, "pred_median_min": 180, "median_ratio": 2.611, "mean_abs_log": 1.005, "censored_share": 0.215, "defrost_plan_median_ratio": 1.993, "defrost_plan_mean_abs_log": 0.926}
- 159|<-2: {"n": 72, "obs_median_min": 46.0, "pred_median_min": 83.5, "median_ratio": 1.586, "mean_abs_log": 0.501, "censored_share": 0.014, "defrost_plan_median_ratio": 0.925, "defrost_plan_mean_abs_log": 0.148}
- 159|>=5: {"n": 15, "obs_median_min": 359, "pred_median_min": 381.0, "median_ratio": 2.184, "mean_abs_log": 0.939, "censored_share": 0.4, "defrost_plan_median_ratio": 1.653, "defrost_plan_mean_abs_log": 0.834}
- 548: {"n": 127, "obs_median_min": 100, "pred_median_min": 180, "median_ratio": 1.672, "mean_abs_log": 0.627, "censored_share": 0.213, "defrost_plan_median_ratio": 1.192, "defrost_plan_mean_abs_log": 0.801}
- 548|-2..2: {"n": 63, "obs_median_min": 96, "pred_median_min": 164, "median_ratio": 1.043, "mean_abs_log": 0.561, "censored_share": 0.111, "defrost_plan_median_ratio": 0.741, "defrost_plan_mean_abs_log": 0.737}
- 548|2..5: {"n": 30, "obs_median_min": 112.5, "pred_median_min": 180.0, "median_ratio": 1.883, "mean_abs_log": 0.671, "censored_share": 0.233, "defrost_plan_median_ratio": 1.763, "defrost_plan_mean_abs_log": 0.776}
- 548|<-2: {"n": 14, "obs_median_min": 64.0, "pred_median_min": 89.0, "median_ratio": 1.062, "mean_abs_log": 0.349, "censored_share": 0.0, "defrost_plan_median_ratio": 0.794, "defrost_plan_mean_abs_log": 0.467}
- 548|>=5: {"n": 20, "obs_median_min": 174.0, "pred_median_min": 550.0, "median_ratio": 3.164, "mean_abs_log": 0.964, "censored_share": 0.65, "defrost_plan_median_ratio": 3.349, "defrost_plan_mean_abs_log": 1.274}
- 607: {"n": 12, "obs_median_min": 144.5, "pred_median_min": 180.0, "median_ratio": 1.235, "mean_abs_log": 0.695, "censored_share": 0.0, "defrost_plan_median_ratio": 0.956, "defrost_plan_mean_abs_log": 0.582}
- 607|-2..2: {"n": 5, "obs_median_min": 159, "pred_median_min": 180, "median_ratio": 1.124, "mean_abs_log": 0.459, "censored_share": 0.0, "defrost_plan_median_ratio": 0.947, "defrost_plan_mean_abs_log": 0.515}
- 731: {"n": 65, "obs_median_min": 85, "pred_median_min": 180, "median_ratio": 2.289, "mean_abs_log": 0.869, "censored_share": 0.215, "defrost_plan_median_ratio": 1.355, "defrost_plan_mean_abs_log": 0.52}
- 731|-2..2: {"n": 24, "obs_median_min": 59.0, "pred_median_min": 180.0, "median_ratio": 2.756, "mean_abs_log": 0.993, "censored_share": 0.167, "defrost_plan_median_ratio": 1.157, "defrost_plan_mean_abs_log": 0.444}
- 731|2..5: {"n": 28, "obs_median_min": 127.0, "pred_median_min": 180.0, "median_ratio": 1.388, "mean_abs_log": 0.643, "censored_share": 0.107, "defrost_plan_median_ratio": 1.517, "defrost_plan_mean_abs_log": 0.651}
- 731|<-2: {"n": 8, "obs_median_min": 39.5, "pred_median_min": 178.5, "median_ratio": 3.808, "mean_abs_log": 1.241, "censored_share": 0.625, "defrost_plan_median_ratio": 1.257, "defrost_plan_mean_abs_log": 0.235}
- 731|>=5: {"n": 5, "obs_median_min": 305, "pred_median_min": 786, "median_ratio": 3.067, "mean_abs_log": 0.944, "censored_share": 0.4, "defrost_plan_median_ratio": 1.937, "defrost_plan_mean_abs_log": 0.617}
- all: {"n": 604, "obs_median_min": 48.5, "pred_median_min": 159.5, "median_ratio": 2.147, "mean_abs_log": 0.799, "censored_share": 0.134, "defrost_plan_median_ratio": 1.195, "defrost_plan_mean_abs_log": 0.494}
- all|-2..2: {"n": 340, "obs_median_min": 42.0, "pred_median_min": 137.0, "median_ratio": 2.476, "mean_abs_log": 0.836, "censored_share": 0.088, "defrost_plan_median_ratio": 1.203, "defrost_plan_mean_abs_log": 0.388}
- all|-2..2|80-90: {"n": 96, "obs_median_min": 54.0, "pred_median_min": 151.5, "median_ratio": 2.031, "mean_abs_log": 0.758, "censored_share": 0.094, "defrost_plan_median_ratio": 1.278, "defrost_plan_mean_abs_log": 0.519}
- all|-2..2|<80: {"n": 21, "obs_median_min": 111, "pred_median_min": 180, "median_ratio": 1.284, "mean_abs_log": 0.705, "censored_share": 0.238, "defrost_plan_median_ratio": 1.302, "defrost_plan_mean_abs_log": 0.7}
- all|-2..2|>=90: {"n": 223, "obs_median_min": 39, "pred_median_min": 123, "median_ratio": 2.681, "mean_abs_log": 0.882, "censored_share": 0.072, "defrost_plan_median_ratio": 1.196, "defrost_plan_mean_abs_log": 0.302}
- all|2..5: {"n": 124, "obs_median_min": 94.0, "pred_median_min": 180.0, "median_ratio": 1.969, "mean_abs_log": 0.843, "censored_share": 0.194, "defrost_plan_median_ratio": 1.802, "defrost_plan_mean_abs_log": 0.821}
- all|2..5|80-90: {"n": 41, "obs_median_min": 105, "pred_median_min": 180, "median_ratio": 1.743, "mean_abs_log": 0.728, "censored_share": 0.195, "defrost_plan_median_ratio": 1.674, "defrost_plan_mean_abs_log": 0.786}
- all|2..5|<80: {"n": 21, "obs_median_min": 234, "pred_median_min": 180, "median_ratio": 0.812, "mean_abs_log": 0.837, "censored_share": 0.095, "defrost_plan_median_ratio": 1.179, "defrost_plan_mean_abs_log": 0.85}
- all|2..5|>=90: {"n": 62, "obs_median_min": 62.5, "pred_median_min": 180.0, "median_ratio": 2.78, "mean_abs_log": 0.922, "censored_share": 0.226, "defrost_plan_median_ratio": 1.984, "defrost_plan_mean_abs_log": 0.834}
- all|<-2: {"n": 98, "obs_median_min": 48.0, "pred_median_min": 91.5, "median_ratio": 1.627, "mean_abs_log": 0.545, "censored_share": 0.061, "defrost_plan_median_ratio": 0.932, "defrost_plan_mean_abs_log": 0.219}
- all|<-2|>=90: {"n": 94, "obs_median_min": 47.5, "pred_median_min": 92.5, "median_ratio": 1.726, "mean_abs_log": 0.555, "censored_share": 0.064, "defrost_plan_median_ratio": 0.941, "defrost_plan_mean_abs_log": 0.196}
- all|>=5: {"n": 42, "obs_median_min": 216.5, "pred_median_min": 457.5, "median_ratio": 3.085, "mean_abs_log": 0.963, "censored_share": 0.5, "defrost_plan_median_ratio": 2.694, "defrost_plan_mean_abs_log": 1.025}
- all|>=5|80-90: {"n": 14, "obs_median_min": 216.5, "pred_median_min": 679.5, "median_ratio": 3.117, "mean_abs_log": 0.961, "censored_share": 0.643, "defrost_plan_median_ratio": 2.694, "defrost_plan_mean_abs_log": 0.884}
- all|>=5|<80: {"n": 21, "obs_median_min": 200, "pred_median_min": 249.0, "median_ratio": 2.527, "mean_abs_log": 0.936, "censored_share": 0.381, "defrost_plan_median_ratio": 2.905, "defrost_plan_mean_abs_log": 1.219}
- all|>=5|>=90: {"n": 7, "obs_median_min": 537, "pred_median_min": 381.0, "median_ratio": 3.067, "mean_abs_log": 1.046, "censored_share": 0.571, "defrost_plan_median_ratio": 1.115, "defrost_plan_mean_abs_log": 0.724}

### Held-out tables

{"all": {"n": 40, "adr_pct_mape": 7.53, "today_plan_pct_mape": 14.91, "today_steady_pct_mape": 9.4, "adr_pct_bias": 5.31, "today_plan_pct_bias": 14.85, "today_steady_pct_bias": 8.3}, "<=-10": {"n": 11, "adr_pct_mape": 6.28, "today_plan_pct_mape": 10.85, "today_steady_pct_mape": 6.62, "adr_pct_bias": 4.87, "today_plan_pct_bias": 10.61, "today_steady_pct_bias": 5.74}, "-7..2": {"n": 18, "adr_pct_mape": 7.36, "today_plan_pct_mape": 16.85, "today_steady_pct_mape": 7.55, "adr_pct_bias": 3.27, "today_plan_pct_bias": 16.85, "today_steady_pct_bias": 5.65}, "A2": {"n": 12, "adr_pct_mape": 8.98, "today_plan_pct_mape": 18.6, "today_steady_pct_mape": 8.55, "adr_pct_bias": 3.45, "today_plan_pct_bias": 18.6, "today_steady_pct_bias": 5.85}, "A-7": {"n": 6, "adr_pct_mape": 4.11, "today_plan_pct_mape": 13.35, "today_steady_pct_mape": 5.54, "adr_pct_bias": 2.9, "today_plan_pct_bias": 13.35, "today_steady_pct_bias": 5.25}, ">2": {"n": 11, "adr_pct_mape": 9.08, "today_plan_pct_mape": 15.8, "today_steady_pct_mape": 15.21, "adr_pct_bias": 9.08, "today_plan_pct_bias": 15.8, "today_steady_pct_bias": 15.21}}

A2/A-7 (Panasonic): [{"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 5.26, "today_plan_pct": 5.28, "today_steady_pct": -3.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": -4.38, "today_plan_pct": 4.89, "today_steady_pct": -2.26}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": -2.96, "today_plan_pct": 5.08, "today_steady_pct": -0.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 1.24, "today_plan_pct": 9.67, "today_steady_pct": 4.9}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 5.23, "today_plan_pct": 14.64, "today_steady_pct": 9.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": -6.85, "today_plan_pct": 3.19, "today_steady_pct": -7.37}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": -5.2, "today_plan_pct": 4.02, "today_steady_pct": -4.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -6.39, "today_plan_pct": 2.4, "today_steady_pct": -4.08}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": -2.17, "today_plan_pct": 6.66, "today_steady_pct": 1.33}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -3.54, "today_plan_pct": 5.44, "today_steady_pct": 0.55}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 4.24, "today_plan_pct": 8.09, "today_steady_pct": 1.87}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": 6.98, "today_plan_pct": 13.67, "today_steady_pct": 8.35}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": -0.01, "today_plan_pct": 8.93, "today_steady_pct": 4.36}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 3.21, "today_plan_pct": 11.06, "today_steady_pct": 7.26}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 3.99, "today_plan_pct": 13.49, "today_steady_pct": 8.82}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": -3.75, "today_plan_pct": 5.49, "today_steady_pct": -1.58}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": -1.27, "today_plan_pct": 7.67, "today_steady_pct": 1.98}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -1.71, "today_plan_pct": 6.85, "today_steady_pct": 2.16}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": -4.77, "today_plan_pct": 3.23, "today_steady_pct": -0.79}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -3.99, "today_plan_pct": 5.26, "today_steady_pct": 0.37}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": -4.38, "today_plan_pct": 1.52, "today_steady_pct": -3.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": -2.21, "today_plan_pct": 7.39, "today_steady_pct": 2.87}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": -0.66, "today_plan_pct": 7.22, "today_steady_pct": 3.4}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": -0.22, "today_plan_pct": 7.83, "today_steady_pct": 4.52}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 6.16, "today_plan_pct": 15.07, "today_steady_pct": 11.56}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": -6.46, "today_plan_pct": 2.38, "today_steady_pct": -3.82}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": -9.15, "today_plan_pct": -0.23, "today_steady_pct": -5.15}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -12.85, "today_plan_pct": -4.63, "today_steady_pct": -8.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": -6.51, "today_plan_pct": 2.17, "today_steady_pct": -1.39}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": -3.48, "today_plan_pct": 5.6, "today_steady_pct": 1.29}]
