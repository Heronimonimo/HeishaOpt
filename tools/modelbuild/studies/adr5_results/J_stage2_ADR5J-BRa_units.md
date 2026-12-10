## ADR-0005 prototype (J): three-part formulation, ice driver a + J as Bronze

runtime 258 s; data: {"159": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 693381, "defrosts_train": 1840, "defrosts_test": 506}, "548": {"first": "2025-01-02", "last": "2026-12-08", "minutes": 568134, "defrosts_train": 587, "defrosts_test": 139}, "607": {"first": "2024-10-01", "last": "2026-12-08", "minutes": 705930, "defrosts_train": 210, "defrosts_test": 27}, "731": {"first": "2025-10-01", "last": "2026-12-08", "minutes": 379306, "defrosts_train": 451, "defrosts_test": 80}}

donor params: {"driver": "a", "series": {"k_ice": 0.46824, "G": 0.18816, "e0": 0.30211, "a_qs": 0.56233, "tau_qs": 14.87439, "a_ps": 0.21018, "tau_ps": 120.0, "a_qd": 1.26069, "tau_qd": 3.37725, "a_pd": 0.30426, "tau_pd": 120.0, "b_stop": 0.26268, "tau_stop": 4.39398, "dte_trig": 0.0}, "norm": 2.30549, "norm_is": "frost-mass driver at ice 1 (kg before beta)", "P_def_kw": 0.801, "duration_min": [39.59, -14.607], "heat_factor": {"405": 1.2631, "644": 1.1802, "648": 1.0305}, "frost_factor": {"405": 1.6641, "644": 1.6002, "648": 0.3755}}
donor at bounds: ["tau_ps=120 [10.0, 120.0]", "tau_pd=120 [5.0, 120.0]"]
transfer: {"airflow_ratio_J_over_donor": 0.7425, "power_ratio_45Hz": 0.8939, "heat_ratio_45Hz": 1.0181, "rate_table": "L", "note": "k_ice, beta/gamma, a_p, tau, b_stop as the donor; P_def x power ratio; d1 / power ratio; e0, M_ice x airflow ratio; a_q x heat ratio; (b) clock with the DONOR's rate table"}
today table fit: {"seconds": 25, "free": ["coil_ua_kw_per_k", "compressor_efficiency", "discharge_pressure_drop_coefficient", "efficiency_ratio_slope", "efficiency_speed_curvature", "plate_hex_water_ua_kw_per_k"], "at_bounds": ["compressor_efficiency", "efficiency_speed_curvature"], "common_holdout_pooled": {"all": {"n": 45, "n_common": 45, "fit_abs_pct": 7.95, "raw_abs_pct": 7.3, "start_abs_pct": 9.45, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}, "warm": {"n": 12, "n_common": 12, "fit_abs_pct": 6.51, "raw_abs_pct": 5.16, "start_abs_pct": 9.31, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}, "cold": {"n": 33, "n_common": 33, "fit_abs_pct": 8.47, "raw_abs_pct": 8.08, "start_abs_pct": 9.5, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}}, "params_free": {"coil_ua_kw_per_k": 1.288205, "compressor_efficiency": 0.98, "discharge_pressure_drop_coefficient": 274.249545, "efficiency_ratio_slope": 0.203527, "efficiency_speed_curvature": 0.0, "plate_hex_water_ua_kw_per_k": 6.173109}}
ADR table fit: {"seconds": 14, "params_free": {"compressor_efficiency": 0.98, "efficiency_ratio_slope": 0.20353, "efficiency_speed_curvature": 0.0, "coil_ua_kw_per_k": 1.28821, "plate_hex_water_ua_kw_per_k": 6.17311}, "at_bounds": ["compressor_efficiency", "efficiency_speed_curvature"]}

### Bronze, local factors 2026-04-10:2026-05-01

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 10.0 / +7.3 | 14.9 / +13.2 | 5.5 / -3.8 | 16.6 / +16.4 | 8.1 / -3.5 | 11.6 / -9.9 | 4.9 / +3.5 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |
| today_bronze_tablefit+defrost_plan | 20.4 / +15.4 | 29.4 / +19.3 | 11.8 / +11.6 | 12.7 / +1.9 | 11.9 / -7.1 | 11.3 / -2.4 | 10.3 / -10.0 |
| today_bronze_tablefit_no_defrost | 9.6 / -8.5 | 16.7 / -16.4 | 4.7 / +3.5 | 20.6 / -20.0 | 9.4 / +6.0 | 17.2 / +15.5 | 3.9 / -3.1 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.3 / -1.9 | 9.5 / -0.4 | 3.7 / -1.3 | 13.8 / -6.6 | 4.6 / +1.7 | 7.7 / +0.7 | 3.2 / +1.2 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |
| today_bronze_tablefit+defrost_plan | 7.6 / +0.2 | 14.9 / -11.3 | 4.9 / +3.7 | 24.2 / -23.0 | 7.0 / -1.4 | 14.8 / +10.1 | 4.2 / -3.5 |
| today_bronze_tablefit_no_defrost | 6.2 / -3.4 | 19.8 / -20.6 | 4.0 / +2.5 | 30.2 / -29.2 | 5.8 / +1.2 | 19.6 / +18.4 | 3.4 / -2.5 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.8 / +5.1 | 14.6 / +12.2 | 4.8 / -2.8 | 16.4 / +13.9 | 7.2 / -2.1 | 11.4 / -9.2 | 4.3 / +2.6 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |
| today_bronze_tablefit+defrost_plan | 17.0 / +11.8 | 28.6 / +17.2 | 9.1 / +8.4 | 13.7 / -0.9 | 10.6 / -5.5 | 11.6 / -1.5 | 7.9 / -7.4 |
| today_bronze_tablefit_no_defrost | 8.7 / -7.3 | 16.9 / -16.7 | 4.4 / +3.1 | 21.5 / -21.0 | 8.5 / +4.7 | 17.4 / +15.7 | 3.7 / -2.8 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.1 / +6.2 | 13.5 / +11.8 | 7.8 / +1.9 | 16.4 / +15.3 | 7.1 / -3.3 | 10.5 / -8.9 | 6.0 / -0.7 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |
| today_bronze_tablefit+defrost_plan | 20.6 / +15.4 | 43.2 / +33.4 | 13.3 / +2.3 | 28.5 / +16.3 | 12.0 / -3.8 | 11.8 / -3.4 | 11.5 / -2.2 |
| today_bronze_tablefit_no_defrost | 11.5 / -6.7 | 15.7 / -14.6 | 11.3 / -1.6 | 19.8 / -19.1 | 10.6 / +5.2 | 15.8 / +13.9 | 9.9 / +1.6 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.9 / +6.5 | 9.4 / +1.8 | 10.2 / +8.8 | 15.5 / +2.1 | 7.3 / -4.6 | 7.5 / -0.9 | 7.4 / -6.0 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |
| today_bronze_tablefit+defrost_plan | 6.6 / +2.0 | 15.2 / -11.0 | 5.6 / +4.0 | 18.1 / -16.8 | 5.7 / -2.2 | 15.1 / +9.9 | 4.5 / -3.2 |
| today_bronze_tablefit_no_defrost | 6.0 / -0.2 | 19.7 / -19.9 | 5.1 / +3.2 | 22.8 / -22.5 | 5.1 / -0.7 | 19.6 / +17.8 | 4.1 / -2.6 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 9.3 / +6.3 | 13.2 / +10.9 | 8.7 / +4.7 | 16.3 / +13.3 | 7.2 / -3.7 | 10.3 / -8.2 | 6.5 / -2.9 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |
| today_bronze_tablefit+defrost_plan | 16.6 / +11.4 | 41.4 / +29.4 | 10.5 / +3.0 | 27.2 / +11.3 | 10.1 / -3.2 | 12.1 / -2.1 | 9.0 / -2.6 |
| today_bronze_tablefit_no_defrost | 9.9 / -4.8 | 16.0 / -15.1 | 9.1 / +0.4 | 20.1 / -19.6 | 9.0 / +3.4 | 16.1 / +14.2 | 7.8 / -0.2 |

intervals: {"n": 604, "obs_median_min": 48.0, "pred_median_min": 69.5, "median_ratio": 1.14, "mean_abs_log": 0.464, "censored_share": 0.093, "defrost_plan_median_ratio": 1.139, "defrost_plan_mean_abs_log": 0.639}

### Bronze, local factors 2026-01-05:2026-01-26

**running|fitted_units** (n 1216) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.0 / +0.3 | 7.7 / +5.2 | 7.1 / -6.5 | 8.0 / +6.3 | 7.2 / +1.7 | 6.4 / -3.9 | 6.7 / +6.0 |
| A | 8.3 / +1.3 | 10.0 / -0.3 | 4.2 / +2.4 | 8.7 / -5.0 | 8.4 / -2.1 | 11.1 / -0.3 | 3.6 / -2.4 |
| A0_no_defrost_term | 9.8 / -11.5 | 18.6 / -19.3 | 3.3 / +0.5 | 23.3 / -22.9 | 10.1 / +8.9 | 20.1 / +19.1 | 2.9 / -0.6 |
| today_bronze_tablefit+defrost_plan | 7.5 / -0.1 | 10.2 / -1.1 | 3.1 / +0.3 | 9.2 / -6.0 | 7.8 / -0.6 | 11.2 / +0.8 | 2.8 / -0.4 |
| today_bronze_tablefit_no_defrost | 10.2 / -12.9 | 19.6 / -20.2 | 3.1 / -1.6 | 24.4 / -23.8 | 10.5 / +10.3 | 20.8 / +19.8 | 2.8 / +1.4 |

**running|holdout_unit** (n 430) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.1 / -6.8 | 8.6 / -4.5 | 7.3 / -6.9 | 14.2 / -10.6 | 7.5 / +6.2 | 7.7 / +4.0 | 6.8 / +6.4 |
| A | 5.0 / -4.6 | 16.5 / -15.7 | 2.2 / -1.1 | 28.2 / -27.1 | 5.4 / +3.1 | 18.3 / +15.7 | 2.1 / +0.8 |
| A0_no_defrost_term | 5.7 / -8.7 | 24.4 / -26.3 | 2.5 / -2.5 | 35.0 / -34.3 | 5.9 / +6.2 | 26.4 / +26.1 | 2.3 / +1.9 |
| today_bronze_tablefit+defrost_plan | 5.2 / -4.9 | 15.4 / -13.6 | 2.6 / -2.6 | 26.9 / -25.6 | 5.2 / +3.4 | 16.4 / +12.9 | 2.4 / +2.1 |
| today_bronze_tablefit_no_defrost | 6.6 / -9.7 | 24.0 / -25.8 | 3.8 / -4.2 | 34.8 / -33.8 | 6.4 / +6.9 | 24.8 / +24.4 | 3.4 / +3.4 |

**running|all_units** (n 1646) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.0 / -1.4 | 7.8 / +4.5 | 7.2 / -6.7 | 8.6 / +4.5 | 7.3 / +2.9 | 6.4 / -3.4 | 6.7 / +6.2 |
| A | 7.5 / -0.1 | 10.3 / -1.4 | 3.4 / +1.0 | 10.4 / -7.4 | 7.6 / -0.8 | 11.5 / +0.7 | 3.0 / -1.1 |
| A0_no_defrost_term | 8.7 / -10.8 | 18.9 / -19.8 | 3.0 / -0.7 | 24.4 / -24.2 | 9.0 / +8.2 | 20.4 / +19.6 | 2.6 / +0.4 |
| today_bronze_tablefit+defrost_plan | 6.9 / -1.2 | 10.5 / -2.0 | 2.9 / -0.9 | 10.8 / -8.1 | 7.1 / +0.4 | 11.5 / +1.5 | 2.6 / +0.6 |
| today_bronze_tablefit_no_defrost | 9.3 / -12.1 | 19.8 / -20.6 | 3.4 / -2.7 | 25.3 / -24.9 | 9.4 / +9.5 | 21.0 / +20.1 | 3.1 / +2.2 |

**all_hours|fitted_units** (n 3023) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.6 / +1.0 | 8.8 / +6.0 | 8.6 / -1.8 | 9.4 / +6.9 | 7.3 / +0.6 | 7.1 / -4.5 | 7.2 / +2.2 |
| A | 10.3 / -0.6 | 10.5 / +0.2 | 10.4 / -2.3 | 9.6 / -5.4 | 9.7 / +0.1 | 11.5 / -0.8 | 9.1 / +1.8 |
| A0_no_defrost_term | 11.2 / -9.0 | 17.3 / -17.6 | 10.3 / -3.3 | 22.5 / -22.1 | 10.7 / +7.3 | 18.5 / +17.4 | 9.1 / +2.8 |
| today_bronze_tablefit+defrost_plan | 10.4 / -1.3 | 10.9 / -0.0 | 10.8 / -3.3 | 10.1 / -6.0 | 9.8 / +1.3 | 11.4 / -0.3 | 9.7 / +3.3 |
| today_bronze_tablefit_no_defrost | 12.0 / -10.0 | 18.2 / -18.3 | 11.2 / -4.4 | 23.4 / -22.9 | 11.4 / +8.5 | 18.9 / +17.9 | 10.0 / +4.3 |

**all_hours|holdout_unit** (n 1228) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 7.5 / +0.3 | 8.0 / -2.9 | 7.1 / +1.9 | 13.7 / -2.9 | 6.2 / +0.2 | 7.1 / +2.8 | 5.8 / -0.9 |
| A | 5.0 / -3.5 | 16.9 / -15.7 | 4.0 / -1.6 | 22.0 / -21.8 | 4.7 / +2.2 | 18.9 / +15.8 | 3.4 / +1.0 |
| A0_no_defrost_term | 5.4 / -6.0 | 24.3 / -25.9 | 4.1 / -2.4 | 27.9 / -28.3 | 5.0 / +4.1 | 26.7 / +25.9 | 3.5 / +1.7 |
| today_bronze_tablefit+defrost_plan | 5.3 / -3.8 | 15.8 / -13.4 | 4.4 / -2.5 | 20.8 / -20.0 | 4.9 / +2.8 | 16.8 / +12.8 | 3.9 / +2.1 |
| today_bronze_tablefit_no_defrost | 6.1 / -6.7 | 23.8 / -25.1 | 5.0 / -3.4 | 27.5 / -27.5 | 5.6 / +4.8 | 24.7 / +23.8 | 4.4 / +2.9 |

**all_hours|all_units** (n 4251) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 8.3 / +0.8 | 8.8 / +5.2 | 8.1 / -0.3 | 10.0 / +5.4 | 7.0 / +0.5 | 7.1 / -3.9 | 6.7 / +0.9 |
| A | 8.7 / -1.4 | 10.9 / -1.2 | 8.1 / -2.0 | 11.1 / -7.9 | 8.2 / +0.8 | 12.0 / +0.5 | 7.1 / +1.5 |
| A0_no_defrost_term | 9.5 / -8.1 | 17.8 / -18.4 | 8.1 / -3.0 | 23.2 / -23.1 | 9.1 / +6.3 | 19.0 / +18.1 | 7.1 / +2.3 |
| today_bronze_tablefit+defrost_plan | 8.9 / -2.0 | 11.2 / -1.2 | 8.5 / -3.0 | 11.4 / -8.1 | 8.4 / +1.8 | 11.7 / +0.7 | 7.6 / +2.8 |
| today_bronze_tablefit_no_defrost | 10.3 / -9.0 | 18.5 / -18.9 | 8.9 / -4.0 | 23.9 / -23.6 | 9.7 / +7.3 | 19.3 / +18.3 | 8.0 / +3.7 |

intervals: {"n": 604, "obs_median_min": 48.0, "pred_median_min": 155.0, "median_ratio": 2.043, "mean_abs_log": 0.783, "censored_share": 0.113, "defrost_plan_median_ratio": 1.177, "defrost_plan_mean_abs_log": 0.476}

### Held-out tables (Bronze)

{"all": {"n": 45, "adr_pct_mape": 15.62, "today_plan_pct_mape": 7.95, "today_steady_pct_mape": 8.99, "adr_pct_bias": 15.62, "today_plan_pct_bias": 1.34, "today_steady_pct_bias": -4.85}, "<=-10": {"n": 15, "adr_pct_mape": 15.94, "today_plan_pct_mape": 7.38, "today_steady_pct_mape": 9.72, "adr_pct_bias": 15.94, "today_plan_pct_bias": -0.88, "today_steady_pct_bias": -5.55}, "-7..2": {"n": 18, "adr_pct_mape": 17.61, "today_plan_pct_mape": 9.39, "today_steady_pct_mape": 10.03, "adr_pct_bias": 17.61, "today_plan_pct_bias": 2.17, "today_steady_pct_bias": -9.03}, "A2": {"n": 12, "adr_pct_mape": 18.61, "today_plan_pct_mape": 12.34, "today_steady_pct_mape": 11.17, "adr_pct_bias": 18.61, "today_plan_pct_bias": 3.08, "today_steady_pct_bias": -9.67}, "A-7": {"n": 6, "adr_pct_mape": 15.62, "today_plan_pct_mape": 3.49, "today_steady_pct_mape": 7.76, "adr_pct_bias": 15.62, "today_plan_pct_bias": 0.35, "today_steady_pct_bias": -7.76}, ">2": {"n": 12, "adr_pct_mape": 12.23, "today_plan_pct_mape": 6.51, "today_steady_pct_mape": 6.51, "adr_pct_bias": 12.23, "today_plan_pct_bias": 2.86, "today_steady_pct_bias": 2.29}}
