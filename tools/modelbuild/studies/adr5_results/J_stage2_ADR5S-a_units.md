## ADR-0005 prototype (J): three-part formulation, ice driver a

runtime 22 s; data: {"159": {"first": "2026-11-01", "last": "2026-12-10", "minutes": 56702, "defrosts_train": 164, "defrosts_test": 249}, "731": {"first": "2026-11-01", "last": "2026-12-10", "minutes": 51459, "defrosts_train": 43, "defrosts_test": 24}}

params: {"driver": "a", "series": {"k_ice": 0.48887, "G": 0.7878, "e0": 0.22916, "a_qs": 4.0, "tau_qs": 3.80286, "a_ps": -0.01458, "tau_ps": 16.11819, "a_qd": 3.47461, "tau_qd": 3.88431, "a_pd": -0.37747, "tau_pd": 16.42561, "b_stop": 0.1, "tau_stop": 3.0}, "norm": 1.76481, "norm_is": "frost-mass driver at ice 1 (kg before beta)", "P_def_kw": 0.3838, "duration_min": [5.035, 0.561], "heat_factor": {"159": 1.0191}, "frost_factor": {"159": 1.7238}}

at bounds: ["a_qs=4 [0.0, 4.0]"]
n: {"rows": 149, "defrosts": 164, "stops": 30, "intervals": 60, "table_points_fitted": 65}
train rms: {"rows": 1.318, "events": 1.288, "stops": 3.165, "intervals": 3.511, "tables": 2.676}
held-out unit local: {"rows": 80, "defrosts": 43, "intervals": 39, "hf": 1.037, "ff": 0.1805}

### Silver (full train factors)

**running|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.7 / -4.3 | 7.6 / -7.5 | 6.3 / +5.7 | 8.1 / -8.1 | 5.9 / +2.3 | 7.4 / +7.1 | 5.0 / -4.1 |
| A | 8.4 / -0.7 | 7.8 / -2.8 | 6.5 / +6.2 | 7.9 / -4.5 | 8.3 / -0.5 | 8.5 / +2.9 | 5.1 / -4.7 |
| A0_no_defrost_term | 12.9 / -15.6 | 21.7 / -21.6 | 5.4 / +4.5 | 22.7 / -22.5 | 12.9 / +12.4 | 22.1 / +21.2 | 4.2 / -3.3 |

**running|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 4.9 / -5.0 | - | 3.1 / -1.0 | 26.4 / -25.3 | 5.3 / +3.7 | - | 3.1 / +0.4 |
| A | 5.9 / -3.7 | - | 3.4 / -0.8 | 28.7 / -27.5 | 6.3 / +2.2 | - | 3.1 / -0.1 |
| A0_no_defrost_term | 5.1 / -6.8 | - | 2.5 / -2.0 | 31.8 / -30.1 | 5.7 / +5.0 | - | 2.4 / +0.9 |

**running|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.8 / -4.6 | 7.6 / -7.5 | 3.8 / +0.3 | 11.1 / -11.1 | 5.6 / +3.0 | 7.4 / +7.1 | 3.5 / -0.6 |
| A | 7.1 / -2.0 | 7.8 / -2.8 | 4.0 / +0.5 | 11.4 / -8.5 | 7.3 / +0.8 | 8.5 / +2.9 | 3.5 / -1.1 |
| A0_no_defrost_term | 9.0 / -11.8 | 21.7 / -21.6 | 3.1 / -0.8 | 24.2 / -23.8 | 9.3 / +8.9 | 22.1 / +21.2 | 2.7 / +0.0 |

**all_hours|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.4 / -4.8 | 9.0 / -9.6 | 7.7 / +7.1 | 8.8 / -9.2 | 7.4 / +3.0 | 9.0 / +9.4 | 5.8 / -5.2 |
| A | 7.8 / -3.0 | 7.8 / -6.4 | 6.0 / +5.9 | 8.6 / -7.0 | 7.6 / +1.7 | 8.4 / +6.6 | 4.8 / -4.6 |
| A0_no_defrost_term | 13.7 / -16.3 | 23.7 / -23.4 | 4.7 / +4.2 | 23.4 / -23.3 | 13.2 / +12.8 | 23.9 / +22.9 | 3.6 / -3.2 |

**all_hours|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.4 / -2.3 | - | 6.1 / +4.9 | 24.8 / -24.6 | 6.8 / +0.9 | - | 4.9 / -4.0 |
| A | 5.5 / -4.0 | - | 2.9 / +0.6 | 26.1 / -26.0 | 5.5 / +2.5 | - | 2.5 / -0.7 |
| A0_no_defrost_term | 5.3 / -6.6 | - | 2.6 / -0.2 | 30.2 / -29.9 | 5.3 / +4.5 | - | 2.2 / +0.1 |

**all_hours|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.9 / -3.7 | 9.0 / -9.6 | 6.5 / +5.3 | 11.5 / -11.9 | 7.1 / +2.0 | 9.0 / +9.4 | 5.1 / -4.3 |
| A | 6.7 / -3.4 | 7.8 / -6.4 | 3.6 / +1.7 | 11.6 / -10.2 | 6.5 / +2.1 | 8.4 / +6.6 | 3.0 / -1.6 |
| A0_no_defrost_term | 9.5 / -12.2 | 23.7 / -23.4 | 3.1 / +0.7 | 24.6 / -24.4 | 9.3 / +9.0 | 23.9 / +22.9 | 2.5 / -0.7 |

### Silver, local factors from 2026-11-01:2026-11-20 only

**running|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 6.5 / -3.5 | 6.7 / -6.6 | 6.5 / +5.8 | 7.2 / -7.2 | 5.6 / +1.6 | 6.6 / +6.2 | 5.0 / -4.2 |
| A | 8.4 / -0.7 | 7.8 / -2.8 | 6.5 / +6.2 | 7.9 / -4.5 | 8.3 / -0.5 | 8.5 / +2.9 | 5.1 / -4.7 |
| A0_no_defrost_term | 12.9 / -15.6 | 21.7 / -21.6 | 5.4 / +4.5 | 22.7 / -22.5 | 12.9 / +12.4 | 22.1 / +21.2 | 4.2 / -3.3 |

**running|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.2 / -4.5 | - | 3.8 / -0.3 | 25.9 / -24.9 | 5.5 / +3.1 | - | 3.6 / -0.2 |
| A | 5.9 / -3.7 | - | 3.4 / -0.8 | 28.7 / -27.5 | 6.3 / +2.2 | - | 3.1 / -0.1 |
| A0_no_defrost_term | 5.1 / -6.8 | - | 2.5 / -2.0 | 31.8 / -30.1 | 5.7 / +5.0 | - | 2.4 / +0.9 |

**running|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.8 / -3.9 | 6.7 / -6.6 | 4.3 / +0.9 | 10.3 / -10.3 | 5.6 / +2.3 | 6.6 / +6.2 | 3.9 / -1.1 |
| A | 7.1 / -2.0 | 7.8 / -2.8 | 4.0 / +0.5 | 11.4 / -8.5 | 7.3 / +0.8 | 8.5 / +2.9 | 3.5 / -1.1 |
| A0_no_defrost_term | 9.0 / -11.8 | 21.7 / -21.6 | 3.1 / -0.8 | 24.2 / -23.8 | 9.3 / +8.9 | 22.1 / +21.2 | 2.7 / +0.0 |

**all_hours|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.3 / -3.9 | 8.1 / -8.7 | 7.9 / +7.4 | 7.9 / -8.3 | 7.2 / +2.3 | 8.1 / +8.5 | 6.0 / -5.4 |
| A | 7.8 / -3.0 | 7.8 / -6.4 | 6.0 / +5.9 | 8.6 / -7.0 | 7.6 / +1.7 | 8.4 / +6.6 | 4.8 / -4.6 |
| A0_no_defrost_term | 13.7 / -16.3 | 23.7 / -23.4 | 4.7 / +4.2 | 23.4 / -23.3 | 13.2 / +12.8 | 23.9 / +22.9 | 3.6 / -3.2 |

**all_hours|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.9 / -1.6 | - | 6.8 / +5.6 | 24.3 / -24.1 | 7.1 / +0.3 | - | 5.5 / -4.6 |
| A | 5.5 / -4.0 | - | 2.9 / +0.6 | 26.1 / -26.0 | 5.5 / +2.5 | - | 2.5 / -0.7 |
| A0_no_defrost_term | 5.3 / -6.6 | - | 2.6 / -0.2 | 30.2 / -29.9 | 5.3 / +4.5 | - | 2.2 / +0.1 |

**all_hours|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.1 / -2.9 | 8.1 / -8.7 | 7.0 / +6.0 | 10.7 / -11.0 | 7.2 / +1.4 | 8.1 / +8.5 | 5.6 / -4.8 |
| A | 6.7 / -3.4 | 7.8 / -6.4 | 3.6 / +1.7 | 11.6 / -10.2 | 6.5 / +2.1 | 8.4 / +6.6 | 3.0 / -1.6 |
| A0_no_defrost_term | 9.5 / -12.2 | 23.7 / -23.4 | 3.1 / +0.7 | 24.6 / -24.4 | 9.3 / +9.0 | 23.9 / +22.9 | 2.5 / -0.7 |

### Defrost interval (test): predicted / observed

- 159: {"n": 244, "obs_median_min": 40.0, "pred_median_min": 97.0, "median_ratio": 1.973, "mean_abs_log": 0.712, "censored_share": 0.061, "defrost_plan_median_ratio": 1.216, "defrost_plan_mean_abs_log": 0.377}
- 159|-2..2: {"n": 132, "obs_median_min": 38.0, "pred_median_min": 90.0, "median_ratio": 1.979, "mean_abs_log": 0.711, "censored_share": 0.053, "defrost_plan_median_ratio": 1.264, "defrost_plan_mean_abs_log": 0.312}
- 159|2..5: {"n": 39, "obs_median_min": 45, "pred_median_min": 156, "median_ratio": 2.391, "mean_abs_log": 0.959, "censored_share": 0.103, "defrost_plan_median_ratio": 2.171, "defrost_plan_mean_abs_log": 1.029}
- 159|<-2: {"n": 72, "obs_median_min": 45.5, "pred_median_min": 88.0, "median_ratio": 1.853, "mean_abs_log": 0.581, "censored_share": 0.056, "defrost_plan_median_ratio": 0.98, "defrost_plan_mean_abs_log": 0.141}
- 731: {"n": 22, "obs_median_min": 160.0, "pred_median_min": 180.0, "median_ratio": 1.121, "mean_abs_log": 0.456, "censored_share": 0.0, "defrost_plan_median_ratio": 1.611, "defrost_plan_mean_abs_log": 0.616}
- 731|2..5: {"n": 19, "obs_median_min": 134, "pred_median_min": 180, "median_ratio": 1.319, "mean_abs_log": 0.505, "censored_share": 0.0, "defrost_plan_median_ratio": 1.681, "defrost_plan_mean_abs_log": 0.633}
- all: {"n": 266, "obs_median_min": 42.0, "pred_median_min": 114.5, "median_ratio": 1.954, "mean_abs_log": 0.691, "censored_share": 0.056, "defrost_plan_median_ratio": 1.217, "defrost_plan_mean_abs_log": 0.397}
- all|-2..2: {"n": 134, "obs_median_min": 38.0, "pred_median_min": 90.0, "median_ratio": 1.97, "mean_abs_log": 0.701, "censored_share": 0.052, "defrost_plan_median_ratio": 1.256, "defrost_plan_mean_abs_log": 0.313}
- all|-2..2|80-90: {"n": 19, "obs_median_min": 42, "pred_median_min": 88, "median_ratio": 1.88, "mean_abs_log": 0.597, "censored_share": 0.053, "defrost_plan_median_ratio": 1.381, "defrost_plan_mean_abs_log": 0.417}
- all|-2..2|<80: {"n": 5, "obs_median_min": 111, "pred_median_min": 180, "median_ratio": 1.414, "mean_abs_log": 0.368, "censored_share": 0.0, "defrost_plan_median_ratio": 1.373, "defrost_plan_mean_abs_log": 0.474}
- all|-2..2|>=90: {"n": 110, "obs_median_min": 37.5, "pred_median_min": 90.5, "median_ratio": 1.99, "mean_abs_log": 0.734, "censored_share": 0.055, "defrost_plan_median_ratio": 1.24, "defrost_plan_mean_abs_log": 0.288}
- all|2..5: {"n": 58, "obs_median_min": 80.5, "pred_median_min": 180.0, "median_ratio": 1.946, "mean_abs_log": 0.811, "censored_share": 0.069, "defrost_plan_median_ratio": 2.015, "defrost_plan_mean_abs_log": 0.899}
- all|2..5|80-90: {"n": 14, "obs_median_min": 104.5, "pred_median_min": 180.0, "median_ratio": 1.677, "mean_abs_log": 0.649, "censored_share": 0.071, "defrost_plan_median_ratio": 1.939, "defrost_plan_mean_abs_log": 0.818}
- all|2..5|<80: {"n": 14, "obs_median_min": 279.5, "pred_median_min": 180.0, "median_ratio": 0.662, "mean_abs_log": 0.822, "censored_share": 0.0, "defrost_plan_median_ratio": 1.148, "defrost_plan_mean_abs_log": 0.747}
- all|2..5|>=90: {"n": 30, "obs_median_min": 43.0, "pred_median_min": 134.0, "median_ratio": 2.284, "mean_abs_log": 0.881, "censored_share": 0.1, "defrost_plan_median_ratio": 2.188, "defrost_plan_mean_abs_log": 1.009}
- all|<-2: {"n": 72, "obs_median_min": 45.5, "pred_median_min": 88.0, "median_ratio": 1.853, "mean_abs_log": 0.581, "censored_share": 0.056, "defrost_plan_median_ratio": 0.98, "defrost_plan_mean_abs_log": 0.141}
- all|<-2|>=90: {"n": 72, "obs_median_min": 45.5, "pred_median_min": 88.0, "median_ratio": 1.853, "mean_abs_log": 0.581, "censored_share": 0.056, "defrost_plan_median_ratio": 0.98, "defrost_plan_mean_abs_log": 0.141}

### Held-out tables

{"all": {"n": 35, "adr_pct_mape": 10.27, "today_plan_pct_mape": 13.2, "today_steady_pct_mape": 8.52, "adr_pct_bias": 10.03, "today_plan_pct_bias": 13.12, "today_steady_pct_bias": 7.32}, "<=-10": {"n": 11, "adr_pct_mape": 7.01, "today_plan_pct_mape": 9.18, "today_steady_pct_mape": 5.13, "adr_pct_bias": 6.23, "today_plan_pct_bias": 8.95, "today_steady_pct_bias": 4.16}, "-7..2": {"n": 15, "adr_pct_mape": 10.16, "today_plan_pct_mape": 14.4, "today_steady_pct_mape": 6.8, "adr_pct_bias": 10.16, "today_plan_pct_bias": 14.4, "today_steady_pct_bias": 4.69}, "A2": {"n": 10, "adr_pct_mape": 11.36, "today_plan_pct_mape": 16.01, "today_steady_pct_mape": 7.96, "adr_pct_bias": 11.36, "today_plan_pct_bias": 16.01, "today_steady_pct_bias": 4.97}, "A-7": {"n": 5, "adr_pct_mape": 7.75, "today_plan_pct_mape": 11.18, "today_steady_pct_mape": 4.48, "adr_pct_bias": 7.75, "today_plan_pct_bias": 11.18, "today_steady_pct_bias": 4.13}, ">2": {"n": 9, "adr_pct_mape": 14.44, "today_plan_pct_mape": 16.09, "today_steady_pct_mape": 15.54, "adr_pct_bias": 14.44, "today_plan_pct_bias": 16.09, "today_steady_pct_bias": 15.54}}

A2/A-7 (Panasonic): [{"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 10.25, "today_plan_pct": 5.28, "today_steady_pct": -3.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": 3.56, "today_plan_pct": 4.89, "today_steady_pct": -2.26}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": 2.63, "today_plan_pct": 5.08, "today_steady_pct": -0.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 6.4, "today_plan_pct": 9.67, "today_steady_pct": 4.9}, {"model": "MDC05J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 10.0, "today_plan_pct": 14.64, "today_steady_pct": 9.88}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 6.72, "today_plan_pct": 3.19, "today_steady_pct": -7.37}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": 7.04, "today_plan_pct": 4.02, "today_steady_pct": -4.36}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": 4.43, "today_plan_pct": 2.4, "today_steady_pct": -4.08}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": 6.86, "today_plan_pct": 6.66, "today_steady_pct": 1.33}, {"model": "MDC05J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": 4.02, "today_plan_pct": 5.44, "today_steady_pct": 0.55}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": 8.78, "today_plan_pct": 8.09, "today_steady_pct": 1.87}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": 11.1, "today_plan_pct": 13.67, "today_steady_pct": 8.35}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": 8.45, "today_plan_pct": 8.93, "today_steady_pct": 4.36}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 9.16, "today_plan_pct": 11.06, "today_steady_pct": 7.26}, {"model": "MDC07J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 8.85, "today_plan_pct": 13.49, "today_steady_pct": 8.82}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 8.68, "today_plan_pct": 5.49, "today_steady_pct": -1.58}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": 5.74, "today_plan_pct": 7.67, "today_steady_pct": 1.98}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": 5.95, "today_plan_pct": 6.85, "today_steady_pct": 2.16}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": 5.49, "today_plan_pct": 3.23, "today_steady_pct": -0.79}, {"model": "MDC07J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": 3.01, "today_plan_pct": 5.26, "today_steady_pct": 0.37}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 25.0, "adr_pct": -0.65, "today_plan_pct": 1.52, "today_steady_pct": -3.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 35.0, "adr_pct": 0.99, "today_plan_pct": 7.39, "today_steady_pct": 2.87}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 45.0, "adr_pct": 6.26, "today_plan_pct": 7.22, "today_steady_pct": 3.4}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 55.0, "adr_pct": 5.31, "today_plan_pct": 7.83, "today_steady_pct": 4.52}, {"model": "MDC09J3E5", "src": "panasonic", "out": -7.0, "water": 60.0, "adr_pct": 11.21, "today_plan_pct": 15.07, "today_steady_pct": 11.56}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 25.0, "adr_pct": 2.46, "today_plan_pct": 2.38, "today_steady_pct": -3.82}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 35.0, "adr_pct": -1.58, "today_plan_pct": -0.23, "today_steady_pct": -5.15}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 45.0, "adr_pct": -3.09, "today_plan_pct": -4.63, "today_steady_pct": -8.74}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 55.0, "adr_pct": 2.64, "today_plan_pct": 2.17, "today_steady_pct": -1.39}, {"model": "MDC09J3E5", "src": "panasonic", "out": 2.0, "water": 60.0, "adr_pct": 3.14, "today_plan_pct": 5.6, "today_steady_pct": 1.29}]
