## ADR-0005 prototype (J): three-part formulation, ice driver a + J as Bronze

runtime 39 s; data: {"159": {"first": "2026-11-01", "last": "2026-12-10", "minutes": 56702, "defrosts_train": 164, "defrosts_test": 249}, "731": {"first": "2026-11-01", "last": "2026-12-10", "minutes": 51459, "defrosts_train": 43, "defrosts_test": 24}}

donor params: {"driver": "a", "series": {"k_ice": 0.463, "G": 0.26978, "e0": 0.24988, "a_qs": 0.47404, "tau_qs": 15.0, "a_ps": -0.13663, "tau_ps": 120.0, "a_qd": 1.83751, "tau_qd": 1.50708, "a_pd": 0.18856, "tau_pd": 22.9889, "b_stop": 0.04071, "tau_stop": 6.20441}, "norm": 1.26581, "norm_is": "frost-mass driver at ice 1 (kg before beta)", "P_def_kw": 0.8133, "duration_min": [54.572, -12.201], "heat_factor": {"644": 1.0492}, "frost_factor": {"644": 0.6903}}
donor at bounds: ["tau_qs=15 [1.0, 15.0]", "tau_ps=120 [10.0, 120.0]"]
transfer: {"airflow_ratio_J_over_donor": 0.7425, "power_ratio_45Hz": 0.8865, "heat_ratio_45Hz": 1.0103, "rate_table": "L", "note": "k_ice, beta/gamma, a_p, tau, b_stop as the donor; P_def x power ratio; d1 / power ratio; e0, M_ice x airflow ratio; a_q x heat ratio; (b) clock with the DONOR's rate table"}
today table fit: {"seconds": 6, "free": ["coil_ua_kw_per_k", "compressor_efficiency", "discharge_pressure_drop_coefficient", "efficiency_ratio_slope", "efficiency_speed_curvature", "plate_hex_water_ua_kw_per_k"], "at_bounds": ["compressor_efficiency", "efficiency_speed_curvature"], "common_holdout_pooled": {"all": {"n": 38, "n_common": 38, "fit_abs_pct": 7.65, "raw_abs_pct": 6.46, "start_abs_pct": 8.78, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}, "warm": {"n": 10, "n_common": 10, "fit_abs_pct": 6.29, "raw_abs_pct": 5.22, "start_abs_pct": 10.08, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}, "cold": {"n": 28, "n_common": 28, "fit_abs_pct": 8.13, "raw_abs_pct": 6.9, "start_abs_pct": 8.32, "fit_unsolved": 0, "raw_unsolved": 0, "start_unsolved": 0}}, "params_free": {"coil_ua_kw_per_k": 1.065088, "compressor_efficiency": 0.98, "discharge_pressure_drop_coefficient": 262.957125, "efficiency_ratio_slope": 0.17, "efficiency_speed_curvature": 0.0, "plate_hex_water_ua_kw_per_k": 6.173109}}
ADR table fit: {"seconds": 16, "params_free": {"compressor_efficiency": 0.98, "efficiency_ratio_slope": 0.17, "efficiency_speed_curvature": 0.0, "coil_ua_kw_per_k": 1.06509, "plate_hex_water_ua_kw_per_k": 6.17311}, "at_bounds": ["compressor_efficiency", "efficiency_speed_curvature"]}

### Bronze, local factors 2026-11-01:2026-11-20

**running|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.0 / +4.3 | 6.9 / +6.7 | 4.9 / -2.4 | 6.4 / +6.0 | 4.0 / -2.6 | 5.2 / -5.0 | 4.3 / +2.3 |
| A | 11.6 / -13.2 | 14.6 / -14.3 | 10.8 / -10.2 | 15.7 / -15.7 | 13.2 / +13.3 | 17.5 / +16.4 | 10.5 / +9.7 |
| A0_no_defrost_term | 24.1 / -28.1 | 33.2 / -33.1 | 12.6 / -11.9 | 33.9 / -33.6 | 26.0 / +27.0 | 37.1 / +36.0 | 12.1 / +11.2 |
| today_bronze_tablefit+defrost_plan | 7.9 / -0.9 | 7.8 / -2.9 | 5.4 / +4.8 | 7.8 / -4.3 | 7.8 / -0.2 | 8.5 / +3.0 | 4.3 / -3.7 |
| today_bronze_tablefit_no_defrost | 12.7 / -15.8 | 21.8 / -21.6 | 4.3 / +3.2 | 22.6 / -22.3 | 12.6 / +12.5 | 22.0 / +21.1 | 3.4 / -2.3 |

**running|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.3 / +0.1 | - | 2.8 / +1.4 | 17.0 / -8.9 | 4.0 / -0.7 | - | 2.4 / -0.9 |
| A | 15.5 / -17.9 | - | 14.3 / -15.8 | 38.6 / -37.4 | 15.7 / +16.2 | - | 14.2 / +14.8 |
| A0_no_defrost_term | 18.6 / -21.1 | - | 15.5 / -17.0 | 41.7 / -40.0 | 17.7 / +18.1 | - | 15.4 / +16.0 |
| today_bronze_tablefit+defrost_plan | 6.0 / -3.0 | - | 3.4 / -0.1 | 27.6 / -26.0 | 6.2 / +1.5 | - | 3.0 / -0.9 |
| today_bronze_tablefit_no_defrost | 5.0 / -6.1 | - | 2.5 / -1.3 | 30.7 / -28.7 | 5.4 / +4.2 | - | 2.2 / +0.1 |

**running|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.2 / +2.5 | 6.9 / +6.7 | 3.3 / +0.7 | 8.2 / +3.4 | 4.0 / -1.7 | 5.2 / -5.0 | 2.8 / -0.2 |
| A | 13.6 / -15.2 | 14.6 / -14.3 | 13.6 / -14.7 | 19.5 / -19.5 | 14.4 / +14.7 | 17.5 / +16.4 | 13.5 / +13.7 |
| A0_no_defrost_term | 21.3 / -25.1 | 33.2 / -33.1 | 14.9 / -16.0 | 35.2 / -34.8 | 21.9 / +22.9 | 37.1 / +36.0 | 14.7 / +14.9 |
| today_bronze_tablefit+defrost_plan | 6.9 / -1.8 | 7.8 / -2.9 | 3.9 / +0.9 | 11.1 / -8.1 | 7.0 / +0.6 | 8.5 / +3.0 | 3.3 / -1.5 |
| today_bronze_tablefit_no_defrost | 8.8 / -11.7 | 21.8 / -21.6 | 2.9 / -0.4 | 23.9 / -23.4 | 9.0 / +8.6 | 22.0 / +21.1 | 2.5 / -0.4 |

**all_hours|fitted_units** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.8 / +3.3 | 6.1 / +4.8 | 5.4 / -2.8 | 5.5 / +4.7 | 4.6 / -1.8 | 4.8 / -3.7 | 4.6 / +2.5 |
| A | 13.7 / -15.4 | 17.6 / -17.6 | 11.9 / -10.6 | 18.2 / -18.2 | 14.9 / +15.5 | 20.8 / +20.0 | 11.2 / +9.8 |
| A0_no_defrost_term | 24.5 / -28.8 | 35.0 / -34.7 | 13.5 / -12.3 | 34.6 / -34.5 | 25.9 / +27.4 | 38.7 / +37.4 | 12.7 / +11.3 |
| today_bronze_tablefit+defrost_plan | 7.5 / -3.3 | 7.9 / -6.5 | 5.4 / +4.4 | 8.6 / -6.9 | 7.3 / +2.1 | 8.5 / +6.6 | 4.4 / -3.6 |
| today_bronze_tablefit_no_defrost | 13.6 / -16.7 | 23.8 / -23.5 | 4.4 / +2.7 | 23.4 / -23.2 | 13.1 / +13.1 | 23.8 / +22.7 | 3.6 / -2.2 |

**all_hours|holdout_unit** (n 60) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.8 / -2.0 | - | 4.5 / -2.8 | 12.5 / -7.9 | 4.9 / +1.8 | - | 3.9 / +2.4 |
| A | 16.3 / -18.2 | - | 14.9 / -14.6 | 36.5 / -36.4 | 16.6 / +16.9 | - | 14.3 / +13.8 |
| A0_no_defrost_term | 18.4 / -20.7 | - | 15.8 / -15.4 | 40.6 / -40.4 | 18.7 / +19.0 | - | 15.1 / +14.5 |
| today_bronze_tablefit+defrost_plan | 5.7 / -3.3 | - | 3.0 / +1.2 | 25.3 / -25.1 | 5.4 / +1.9 | - | 2.6 / -1.0 |
| today_bronze_tablefit_no_defrost | 5.3 / -5.8 | - | 2.6 / +0.4 | 29.4 / -29.1 | 5.1 / +3.9 | - | 2.2 / -0.3 |

**all_hours|all_units** (n 120) — MAPE % / energy bias %

| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |
|---|---|---|---|---|---|---|---|
| ADR5 | 5.8 / +1.1 | 6.1 / +4.8 | 4.7 / -2.8 | 6.7 / +2.5 | 4.8 / -0.1 | 4.8 / -3.7 | 4.0 / +2.4 |
| A | 15.0 / -16.6 | 17.6 / -17.6 | 14.2 / -13.8 | 21.3 / -21.3 | 15.8 / +16.2 | 20.8 / +20.0 | 13.6 / +12.8 |
| A0_no_defrost_term | 21.4 / -25.4 | 35.0 / -34.7 | 15.2 / -14.8 | 35.7 / -35.5 | 22.3 / +23.5 | 38.7 / +37.4 | 14.5 / +13.8 |
| today_bronze_tablefit+defrost_plan | 6.6 / -3.3 | 7.9 / -6.5 | 3.6 / +1.9 | 11.5 / -10.1 | 6.4 / +2.0 | 8.5 / +6.6 | 3.0 / -1.6 |
| today_bronze_tablefit_no_defrost | 9.5 / -12.1 | 23.8 / -23.5 | 3.1 / +0.8 | 24.5 / -24.2 | 9.1 / +8.8 | 23.8 / +22.7 | 2.5 / -0.7 |

intervals: {"n": 266, "obs_median_min": 42.0, "pred_median_min": 81.0, "median_ratio": 1.239, "mean_abs_log": 0.448, "censored_share": 0.015, "defrost_plan_median_ratio": 1.217, "defrost_plan_mean_abs_log": 0.397}

### Held-out tables (Bronze)

{"all": {"n": 37, "adr_pct_mape": 8.83, "today_plan_pct_mape": 7.6, "today_steady_pct_mape": 9.11, "adr_pct_bias": 6.28, "today_plan_pct_bias": -0.17, "today_steady_pct_bias": -5.76}, "<=-10": {"n": 12, "adr_pct_mape": 10.66, "today_plan_pct_mape": 6.6, "today_steady_pct_mape": 10.05, "adr_pct_bias": 5.29, "today_plan_pct_bias": -3.99, "today_steady_pct_bias": -8.67}, "-7..2": {"n": 15, "adr_pct_mape": 8.73, "today_plan_pct_mape": 9.27, "today_steady_pct_mape": 10.29, "adr_pct_bias": 8.32, "today_plan_pct_bias": 0.38, "today_steady_pct_bias": -9.34}, "A2": {"n": 10, "adr_pct_mape": 11.04, "today_plan_pct_mape": 12.3, "today_steady_pct_mape": 11.25, "adr_pct_bias": 11.04, "today_plan_pct_bias": 1.23, "today_steady_pct_bias": -9.81}, "A-7": {"n": 5, "adr_pct_mape": 4.1, "today_plan_pct_mape": 3.19, "today_steady_pct_mape": 8.38, "adr_pct_bias": 2.87, "today_plan_pct_bias": -1.33, "today_steady_pct_bias": -8.38}, ">2": {"n": 10, "adr_pct_mape": 6.77, "today_plan_pct_mape": 6.29, "today_steady_pct_mape": 6.21, "adr_pct_bias": 4.4, "today_plan_pct_bias": 3.6, "today_steady_pct_bias": 3.07}}
