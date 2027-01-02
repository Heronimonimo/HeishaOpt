"""settings.yaml and tuning.yaml: the refactor changed no value, the parser is strict and deterministic, and no entry is dead.

SNAPSHOT was generated from the code before the move to settings.yaml (dev 3eb46dc): the module constants, the
dataclass defaults, the setting definitions and the initial model parameters, by importing that code.
LIFTED holds the literals that were lifted out of function bodies, each extracted from the dev source text by a
pattern (all its occurrences had to agree); the key is the expression that reads it in the new code.
Values are compared with their types (int stays int, tuple stays tuple)."""
import dataclasses, importlib, inspect, os, re, sys, types

sys.path.insert(0, os.path.dirname(__file__))
import ha_stub
ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "modelbuild", "hw")]; sys.modules["wpo"] = pkg
WHERE = {'activity': 'ha.activity', 'alt_offset': 'models.alt_offset', 'capacity': 'models.capacity', 'thermostat': 'plan.thermostat', 'check_control': 'heatpump.check_control', 'climate': 'history.climate', 'controller': 'heatpump.controller', 'defrost': 'models.defrost', 'defrost_guard': 'heatpump.defrost_guard', 'discovery': 'ha.discovery', 'entity': 'ha.entity', 'errors': 'heatpump.errors', 'fit': 'models.fit', 'fit_run': 'history.fit_run', 'forecast': 'plan.forecast', 'frequency_control': 'heatpump.frequency_control', 'frequency_limits': 'models.frequency_limits', 'frequency_report': 'heatpump.frequency_report', 'heat_curve': 'models.heat_curve', 'heater_control': 'heatpump.heater_control', 'heishamon_link': 'heatpump.heishamon_link', 'heishamon_rules': 'heatpump.heishamon_rules', 'heishamon_web': 'heatpump.heishamon_web', 'house_model': 'models.house_model', 'inputs': 'plan.inputs', 'linalg': 'models.linalg', 'live': 'heatpump.live', 'measured_history': 'history.measured_history', 'recorder': 'history.recorder', 'model_report': 'ha.model_report', 'model_support': 'models.model_support', 'observer': 'models.observer', 'open_meteo': 'plan.open_meteo', 'optimizer': 'plan.optimizer', 'plan_types': 'plan.plan_types', 'state_space': 'plan.state_space', 'step_physics': 'plan.step_physics', 'other_heat': 'models.other_heat', 'other_heat_live': 'history.other_heat_live', 'panel': 'ha.panel', 'physics': 'models.physics', 'power_limit': 'heatpump.power_limit', 'power_limit_schedule': 'heatpump.power_limit_schedule', 'power_units': 'models.power_units', 'price_forecast': 'plan.price_forecast', 'pump_live': 'heatpump.pump_live', 'pump_model': 'models.pump_model', 'replan': 'plan.replan', 'rules_delivery': 'heatpump.rules_delivery', 'saving': 'history.saving', 'settings_migrate': 'ha.settings_migrate', 'states': 'ha.states', 'steering': 'heatpump.steering', 'tariff': 'plan.tariff', 'test_mode': 'heatpump.test_mode', 'unit_live': 'heatpump.unit_live', 'unit_map': 'models.catalogue', 'unit_view': 'models.unit_view', 'water_target': 'heatpump.water_target', 'weather_history': 'history.weather_history'}   # module name -> its place in the package
M = lambda n: importlib.import_module("wpo." + WHERE.get(n, n))

SNAPSHOT = {'fit_run.FIT_FETCH_DAYS': 400,
 'live.OUTLET_WINDOW_S': 60,
 'live.OUTLET_KNOWN_S': 30,
 'live.CLOCK_SETTLE_MIN': 5,
 'replan.ROOM_SETTLE_S': 180,
 'forecast.MIN_FETCH_S': 60,
 'live.REFINE_S': 15,
 'replan.TICK_MIN': 5,
 'coordinator.FIT_FALLBACK_H': 36,
 'capacity.LEARN_MAX_READING': 15,
 'measured_history.KEEP_DAYS': 180,
 'measured_history.COUNTER_MAX_GAP_S': 600,
 'house_model.RH_RATED': 85.0,
 'house_model.SUN_TAU_H': 3.0,
 'fit.HEAT_DAY_MIN_H': 1,
 'fit.HEAT_HOUR_KW': 0.3,
 'fit.HZ_SPREAD_MIN': 8.0,
 'fit.HZ_C_RANGE': (-1.0, 2.0),
 'fit.QMIN_TOL_KW': 0.3,
 'frequency_control.CHANGE_HZ_MIN': 6.0,
 'frequency_control.EARLY_MAX_S': 180.0,
 'water_target.HOLD_KEEP': 1.75,
 'check_control.PERIOD_S': 59.9,
 'check_control.EXEC_S': 6.0,
 'check_control.LEAD_S': 14.0,
 'check_control.LATEST_S': 7.0,
 'check_control.AFTER_S': 12.0,
 'check_control.FIND_S': 75.0,
 'check_control.FAST_GAP': 3.75,
 'check_control.FAR_HZ': 10.0,
 'check_control.FAR_UP_K': 3.25,
 'check_control.MAX_UP': 3.0,
 'check_control.MAX_DOWN': 3.0,
 'check_control.FORGET_S': 10800.0,
 'check_control.REVERSE_S': 180.0,
 'check_control.REVERSE_BAND': 4.0,
 'check_control.SPREAD_MAX': 0.5,
 'check_control.UP_STEPS': ((1.0, 0.0),
                       (1.25, 0.5),
                       (1.5, 1.0),
                       (1.75, 2.0),
                       (2.0, 3.0),
                       (2.25, 6.0),
                       (2.5, 7.0),
                       (3.0, 7.0),
                       (3.5, 7.5)),
 'check_control.DOWN_STEPS': ((-1.25, 0.0),
                         (-1.5, -2.5),
                         (-1.75, -3.0),
                         (-2.0, -3.0),
                         (-2.25, -5.0),
                         (-2.5, -7.0),
                         (-3.0, -8.0)),
 'observer.FILTER_STEP_H': 0.25,
 'observer.FILTER_MAX_GAP_H': 2.0,
 'state_space.GRID_STEP': 0.05,
 'step_physics.TIE_BREAK': 0.0001,
 'state_space.TERMINAL_HOURS': 6,
 'optimizer.CALM_STEPS': 8,
 'optimizer.CALM_PRICE': 0.03,
 'optimizer.CALM_EUR': 0.005,
 'inputs.PLAN_LEAD_S': 60,
 'capacity.AltState.HYST': 1.0,
 'frequency_control.MoveLog.AFTER_S': 60.0,
 'controller.ControlSettings()': {'t_low': 20.0,
                               'flow_max': 45.0,
                               'alt_min_dwell_s': 900.0,
                               'defrost_gap_s': 2700.0,
                               'override_pause_s': 3600.0,
                               'echo_s': 300.0,
                               'lost_wait_s': 1800.0,
                               'fallback_target': 35.0,
                               'items': ('target', 'alt', 'defrost')},
 'water_target.TargetSettings()': {'start_boost': 5.0,
                             'soft_below': 1.5,
                             'step_down': 3.0,
                             'step_down_hz': 2.0,
                             'pulse_s': 120.0,
                             'rest_s': 60.0,
                             'minload_margin': 0.2,
                             't_low': 20.0,
                             't_high': 55.0,
                             'control': 'water_temperature',
                             'hz_band': 2.0},
 'plan_types.Settings()': {'below_min_penalty': 5.0,
                          'terminal_below': 0.0,
                          'flow_min': 22.0,
                          'flow_max': 45.0,
                          'min_on_steps': 2,
                          'min_off_steps': 1,
                          'start_penalty': 0.05,
                          'levels': 8,
                          'table': None,
                          'capacity_learned': False,
                          'alt_above_kw': None,
                          'cop_from_table': False,
                          'ramp': None,
                          'lowload': True,
                          'minload_margin': 0.2},
 'frequency_control.FreqEstimator()': {'q_per_s': 0.02,
                             'r_meas': 0.35,
                             'min_interval_s': 4.0,
                             'x': None,
                             'p': 25.0,
                             't': None,
                             't_meas': None,
                             'rate': 0.0},
 'defrost.DeltaTOffset()': {'offset': 0.0, 'hours': 0.0, 'tau_h': 6.0, '_last': None, '_since': None},
 'observer.BiasObserver()': {'bias_kw': 0.0,
                             'last_error': None,
                             'history': [],
                             '_t0': None,
                             '_room0': None,
                             '_heat_kwh': 0.0,
                             '_out_sum': 0.0,
                             '_out_n': 0,
                             '_last_sample': None,
                             '_gap': False},
 'observer.RoomFilter()': {'value': None,
                           'raw': None,
                           '_ts': None,
                           '_heat_kwh': 0.0,
                           '_out_sum': 0.0,
                           '_out_n': 0,
                           '_last_sample': None,
                           '_gap': False},
 'frequency_control.HzCorrection()': {'value': 1.0, 'tau_s': 1800.0, 'lo': 0.8, 'hi': 1.25},
 'frequency_control.MoveLog().keep': 50,
 'power_units.EnergyRate()': {'min_s': 60.0, 'max_s': 1800.0},
 'const.NUMBERS': [{'key': 'horizon_h',
                    'name': 'Max planning horizon (the plan also ends at the forecast)',
                    'min': 6,
                    'max': 48,
                    'step': 1,
                    'unit': 'h',
                    'default': 48,
                    'icon': 'mdi:timeline-clock'},
                   {'key': 'replan_min',
                    'name': 'Replan interval',
                    'min': 5,
                    'max': 60,
                    'step': 5,
                    'unit': 'min',
                    'default': 15,
                    'icon': 'mdi:refresh'},
                   {'key': 'plan_stale_min',
                    'name': 'Plan counts as stale after',
                    'min': 30,
                    'max': 360,
                    'step': 15,
                    'unit': 'min',
                    'default': 60,
                    'icon': 'mdi:clock-alert-outline'},
                   {'key': 'target_temp',
                    'name': 'Comfort target',
                    'min': 15,
                    'max': 26,
                    'step': 0.01,
                    'unit': '°C',
                    'default': 21.5,
                    'icon': 'mdi:thermometer'},
                   {'key': 'night_reduction',
                    'name': 'Night reduction (lower side)',
                    'min': 0,
                    'max': 5,
                    'step': 0.1,
                    'unit': 'K',
                    'default': 0.5,
                    'icon': 'mdi:weather-night'},
                   {'key': 'night_transition_min',
                    'name': 'Day/night transition (centred on the start times)',
                    'min': 0,
                    'max': 240,
                    'step': 15,
                    'unit': 'min',
                    'default': 0,
                    'icon': 'mdi:transition'},
                   {'key': 'soft_band',
                    'name': 'Free band around the target (±)',
                    'min': 0,
                    'max': 3,
                    'step': 0.01,
                    'unit': 'K',
                    'default': 0.3,
                    'icon': 'mdi:arrow-expand-horizontal'},
                   {'key': 'hard_band',
                    'name': 'Hard limits around the target (±)',
                    'min': 0.1,
                    'max': 5,
                    'step': 0.01,
                    'unit': 'K',
                    'default': 0.5,
                    'icon': 'mdi:arrow-collapse-horizontal'},
                   {'key': 'below_min_penalty',
                    'name': 'Penalty slope at and beyond the hard limits',
                    'min': 0.5,
                    'max': 50,
                    'step': 0.5,
                    'unit': '€/K·h',
                    'default': 5,
                    'icon': 'mdi:alert-octagon'},
                   {'key': 'room_filter',
                    'name': 'Room temperature filter (share of the reading per 15 min; 1 = raw)',
                    'min': 0.05,
                    'max': 1,
                    'step': 0.05,
                    'unit': None,
                    'default': 0.5,
                    'icon': 'mdi:filter-variant'},
                   {'key': 'terminal_below',
                    'name': 'End of horizon allowed below target',
                    'min': 0,
                    'max': 2,
                    'step': 0.1,
                    'unit': 'K',
                    'default': 0.0,
                    'icon': 'mdi:flag-checkered'},
                   {'key': 'flow_min',
                    'name': 'Min flow temperature',
                    'min': 15,
                    'max': 40,
                    'step': 0.5,
                    'unit': '°C',
                    'default': 22,
                    'icon': 'mdi:thermometer-water'},
                   {'key': 'flow_max',
                    'name': 'Max flow temperature',
                    'min': 25,
                    'max': 60,
                    'step': 0.5,
                    'unit': '°C',
                    'default': 45,
                    'icon': 'mdi:thermometer-water'},
                   {'key': 'alt_above_kw',
                    'name': 'Alternative outdoor sensor on above',
                    'min': 0,
                    'max': 15,
                    'step': 0.1,
                    'unit': 'kW',
                    'default': 4.0,
                    'icon': 'mdi:thermometer-chevron-down'},
                   {'key': 'fallback_target',
                    'name': 'Fallback water target (mode on, no valid plan)',
                    'min': 20,
                    'max': 55,
                    'step': 1,
                    'unit': '°C',
                    'default': 35,
                    'icon': 'mdi:thermometer-alert'},
                   {'key': 'min_on',
                    'name': 'Min on time',
                    'min': 0,
                    'max': 240,
                    'step': 5,
                    'unit': 'min',
                    'default': 15,
                    'icon': 'mdi:timer-play'},
                   {'key': 'min_off',
                    'name': 'Min off time',
                    'min': 0,
                    'max': 120,
                    'step': 5,
                    'unit': 'min',
                    'default': 15,
                    'icon': 'mdi:timer-stop'},
                   {'key': 'start_penalty',
                    'name': 'Cost per compressor start',
                    'min': 0,
                    'max': 1,
                    'step': 0.01,
                    'unit': '€',
                    'default': 0.05,
                    'icon': 'mdi:counter'},
                   {'key': 'levels',
                    'name': 'Heat output levels',
                    'min': 2,
                    'max': 16,
                    'step': 1,
                    'unit': None,
                    'default': 8,
                    'icon': 'mdi:stairs'},
                   {'key': 'start_ramp_min',
                    'name': 'Start-up ramp (linear profile)',
                    'min': 0,
                    'max': 60,
                    'step': 5,
                    'unit': 'min',
                    'default': 10,
                    'icon': 'mdi:chart-line-variant'},
                   {'key': 'start_boost',
                    'name': 'Start: target above outlet',
                    'min': 0,
                    'max': 10,
                    'step': 0.5,
                    'unit': 'K',
                    'default': 5,
                    'icon': 'mdi:arrow-up-bold'},
                   {'key': 'test_target',
                    'name': 'Test mode: water target to send',
                    'min': 20,
                    'max': 55,
                    'step': 1,
                    'unit': '°C',
                    'default': 30,
                    'icon': 'mdi:test-tube'},
                   {'key': 'test_max_min',
                    'name': 'Test mode: switch off after',
                    'min': 5,
                    'max': 240,
                    'step': 5,
                    'unit': 'min',
                    'default': 60,
                    'icon': 'mdi:timer-off-outline'},
                   {'key': 'test_freq',
                    'name': 'Test mode: frequency to steer to (0: send the test water target)',
                    'min': 0,
                    'max': 70,
                    'step': 0.5,
                    'unit': 'Hz',
                    'default': 0,
                    'icon': 'mdi:sine-wave'},
                   {'key': 'soft_below',
                    'name': 'Hold: target below outlet',
                    'min': 0.5,
                    'max': 1.9,
                    'step': 0.1,
                    'unit': 'K',
                    'default': 1.5,
                    'icon': 'mdi:arrow-down-bold'},
                   {'key': 'step_down',
                    'name': 'Step down: max below the outlet (above the minimum frequency)',
                    'min': 1,
                    'max': 8,
                    'step': 0.5,
                    'unit': 'K',
                    'default': 3.0,
                    'icon': 'mdi:arrow-down-bold-box'},
                   {'key': 'soft_freq',
                    'name': 'Soft start ends at frequency (0 = learned minimum)',
                    'min': 0,
                    'max': 60,
                    'step': 1,
                    'unit': 'Hz',
                    'default': 0,
                    'icon': 'mdi:sine-wave'},
                   {'key': 'minload_margin',
                    'name': 'Minimum-load margin',
                    'min': 0,
                    'max': 1,
                    'step': 0.05,
                    'unit': 'kW',
                    'default': 0.2,
                    'icon': 'mdi:fire'},
                   {'key': 'target_low',
                    'name': 'Lowest water target',
                    'min': 20,
                    'max': 30,
                    'step': 1,
                    'unit': '°C',
                    'default': 20,
                    'icon': 'mdi:thermometer-low'},
                   {'key': 'p_qmax0',
                    'name': 'Max heat output at 0 °C',
                    'min': 1,
                    'max': 30,
                    'step': 0.1,
                    'unit': 'kW',
                    'default': 5.0,
                    'icon': 'mdi:fire'},
                   {'key': 'p_qmax1',
                    'name': 'Max heat output change per K outdoor',
                    'min': -1,
                    'max': 1,
                    'step': 0.01,
                    'unit': 'kW/K',
                    'default': 0.08,
                    'icon': 'mdi:fire'},
                   {'key': 'markup',
                    'name': 'Supplier markup',
                    'min': 0,
                    'max': 0.5,
                    'step': 0.001,
                    'unit': '€/kWh',
                    'default': 0.02,
                    'icon': 'mdi:cash-plus'},
                   {'key': 'energy_tax',
                    'name': 'Energy tax',
                    'min': 0,
                    'max': 0.5,
                    'step': 0.0001,
                    'unit': '€/kWh',
                    'default': 0.088,
                    'icon': 'mdi:bank'},
                   {'key': 'vat',
                    'name': 'VAT',
                    'min': 0,
                    'max': 30,
                    'step': 1,
                    'unit': '%',
                    'default': 21,
                    'icon': 'mdi:percent'},
                   {'key': 'bias_gain',
                    'name': 'Bias correction gain (0 = off)',
                    'min': 0,
                    'max': 1,
                    'step': 0.01,
                    'unit': None,
                    'default': 0.05,
                    'icon': 'mdi:tune-variant'},
                   {'key': 'bias_max',
                    'name': 'Bias correction limit',
                    'min': 0,
                    'max': 3,
                    'step': 0.1,
                    'unit': 'kW',
                    'default': 1.0,
                    'icon': 'mdi:arrow-expand-vertical'},
                   {'key': 'bias_window_min',
                    'name': 'Bias correction window',
                    'min': 30,
                    'max': 240,
                    'step': 15,
                    'unit': 'min',
                    'default': 120,
                    'icon': 'mdi:timer-outline'},
                   {'key': 'fit_days',
                    'name': 'Fit window: the last ... heating days (house and water loop)',
                    'min': 14,
                    'max': 365,
                    'step': 1,
                    'unit': 'd',
                    'default': 60,
                    'icon': 'mdi:calendar-range'},
                   {'key': 'fit_max_rmse',
                    'name': 'Max fit error (24 h simulation)',
                    'min': 0.05,
                    'max': 2,
                    'step': 0.05,
                    'unit': 'K',
                    'default': 0.4,
                    'icon': 'mdi:check-decagram'},
                   {'key': 'p_heat_loss',
                    'name': 'Model heat loss',
                    'min': 0.01,
                    'max': 1,
                    'step': 0.001,
                    'unit': 'kW/K',
                    'default': 0.15,
                    'icon': 'mdi:home-thermometer'},
                   {'key': 'p_heat_loss_wind',
                    'name': 'Model extra heat loss per km/h wind',
                    'min': 0,
                    'max': 0.05,
                    'step': 0.0001,
                    'unit': 'kW/K/(km/h)',
                    'default': 0.002,
                    'icon': 'mdi:weather-windy'},
                   {'key': 'p_thermal_mass',
                    'name': 'Model thermal mass',
                    'min': 0.5,
                    'max': 100,
                    'step': 0.1,
                    'unit': 'kWh/K',
                    'default': 6.0,
                    'icon': 'mdi:weight'},
                   {'key': 'p_sun_heat_gain',
                    'name': 'Model sun gain',
                    'min': 0,
                    'max': 0.2,
                    'step': 0.0001,
                    'unit': 'kW/(W/m²)',
                    'default': 0.004,
                    'icon': 'mdi:white-balance-sunny'},
                   {'key': 'p_sun_heat_gain_slow',
                    'name': 'Model delayed sun gain (3 h smoothed)',
                    'min': -0.2,
                    'max': 0.2,
                    'step': 0.0001,
                    'unit': 'kW/(W/m²)',
                    'default': 0.0,
                    'icon': 'mdi:weather-sunset-down'},
                   {'key': 'p_internal_heat_gain',
                    'name': 'Model internal gain',
                    'min': -2,
                    'max': 2,
                    'step': 0.01,
                    'unit': 'kW',
                    'default': 0.3,
                    'icon': 'mdi:account-group'},
                   {'key': 'p_cop_k',
                    'name': 'Model COP Carnot fraction',
                    'min': 0.05,
                    'max': 1,
                    'step': 0.001,
                    'unit': None,
                    'default': 0.45,
                    'icon': 'mdi:heat-pump'},
                   {'key': 'p_cop_defrost',
                    'name': 'Model COP change below +1 °C (frost zone)',
                    'min': -3,
                    'max': 1,
                    'step': 0.01,
                    'unit': None,
                    'default': -0.4,
                    'icon': 'mdi:snowflake-melt'},
                   {'key': 'p_cop_m',
                    'name': 'Model COP offset',
                    'min': -5,
                    'max': 8,
                    'step': 0.01,
                    'unit': None,
                    'default': 0.3,
                    'icon': 'mdi:heat-pump'},
                   {'key': 'p_cop_part',
                    'name': 'Table COP gain at low output (below the smallest table point)',
                    'min': 0,
                    'max': 0.5,
                    'step': 0.001,
                    'unit': None,
                    'default': 0.12,
                    'icon': 'mdi:leaf'},
                   {'key': 'p_hz_kw0',
                    'name': 'Heat per Hz at 0 °C (compressor speed estimate)',
                    'min': 0.03,
                    'max': 0.5,
                    'step': 0.0001,
                    'unit': 'kW/Hz',
                    'default': 0.14,
                    'icon': 'mdi:sine-wave'},
                   {'key': 'p_hz_kw1',
                    'name': 'Heat per Hz change per K outdoor',
                    'min': -0.05,
                    'max': 0.05,
                    'step': 0.0001,
                    'unit': 'kW/Hz/K',
                    'default': 0.0046,
                    'icon': 'mdi:sine-wave'},
                   {'key': 'p_hz_c',
                    'name': 'Heat offset of the heat-per-Hz line',
                    'min': -1,
                    'max': 2,
                    'step': 0.001,
                    'unit': 'kW',
                    'default': 0.0,
                    'icon': 'mdi:sine-wave'},
                   {'key': 'p_emitter_u',
                    'name': 'Water loop model: emitter coefficient',
                    'min': 0.01,
                    'max': 5,
                    'step': 0.001,
                    'unit': 'kW/K^n',
                    'default': 0.35,
                    'icon': 'mdi:radiator'},
                   {'key': 'p_emitter_n',
                    'name': 'Water loop model: emitter exponent (set, not fitted)',
                    'min': 0.9,
                    'max': 1.6,
                    'step': 0.01,
                    'unit': None,
                    'default': 1.3,
                    'icon': 'mdi:radiator'},
                   {'key': 'p_qmin',
                    'name': 'Model min heat output (0 °C outdoor)',
                    'min': 0.2,
                    'max': 10,
                    'step': 0.01,
                    'unit': 'kW',
                    'default': 1.2,
                    'icon': 'mdi:fire'},
                   {'key': 'p_qmin_out',
                    'name': 'Model min heat output change per K outdoor',
                    'min': -0.5,
                    'max': 0.5,
                    'step': 0.001,
                    'unit': 'kW/K',
                    'default': 0.0,
                    'icon': 'mdi:fire'}],
 'const.SELECTS': {'mode': ('Mode (shadow: advice and what it would send; on: steers the heat pump)',
                            ['off', 'shadow', 'on'],
                            'shadow',
                            'mdi:state-machine'),
                   'step_min': ('Step size', ['15', '30', '60'], '15', 'mdi:timer-outline'),
                   'hp_model': ('Heat pump model (capacity table)',
                                ['auto',
                                 'none',
                                 'MDC05J3E5',
                                 'MDC07J3E5',
                                 'MDC09J3E5',
                                 'UD03JE5',
                                 'UD05JE5',
                                 'UD07JE5',
                                 'UD09JE5'],
                                'auto',
                                'mdi:heat-pump'),
                   'cop_source': ('COP source (table: service manual × learned low-load factor)',
                                  ['model', 'table'],
                                  'model',
                                  'mdi:chart-scatter-plot'),
                   'heat_source': ('Heat measurement for the fit',
                                   ['auto', 'heishamon', 'net'],
                                   'auto',
                                   'mdi:water-thermometer'),
                   'control_by': ('Control by (frequency: steers the compressor to the planned frequency)',
                                  ['water_temperature', 'frequency'],
                                  'frequency',
                                  'mdi:tune-vertical'),
                   'forecast_source': ('Forecast source (open_meteo: fetched for your home location)',
                                       ['weather', 'open_meteo'],
                                       'weather',
                                       'mdi:weather-partly-cloudy')},
 'const.SWITCHES': {'price_incl': ('Price already includes tax and VAT', False, 'mdi:cash-check'),
                    'price_forecast': ('Plan past the last known price with a price forecast (EpexPredictor)',
                                       False,
                                       'mdi:crystal-ball'),
                    'fit_auto_apply': ('Apply fit automatically', True, 'mdi:auto-fix'),
                    'lowload': ('Low-load mode (minimum frequency, soft-start target)', True, 'mdi:leaf'),
                    'control_target': ('Steer the water target (mode on)', True, 'mdi:thermometer-water'),
                    'use_alt': ('Use the alternative outdoor sensor (wired to the heat pump, see README)',
                                False,
                                'mdi:thermometer-chevron-down'),
                    'control_alt': ('Steer the alternative outdoor sensor (mode on)',
                                    True,
                                    'mdi:thermometer-chevron-down'),
                    'control_defrost': ("Steer defrosts: the manual's deice rule at the real outdoor temperature "
                                        '(mode on)',
                                        True,
                                        'mdi:snowflake-melt'),
                    'test_mode': ('Test mode: ignore the plan, send the test water target (mode on)',
                                  False,
                                  'mdi:test-tube')},
 'const.TIMES': {'night_start': ('Night start', '22:00'), 'day_start': ('Day start', '06:00')},
 'const.EXPERT': ['below_min_penalty',
                  'bias_gain',
                  'bias_max',
                  'bias_window_min',
                  'cop_source',
                  'fit_days',
                  'fit_max_rmse',
                  'flow_min',
                  'heat_source',
                  'horizon_h',
                  'hp_model',
                  'levels',
                  'lowload',
                  'min_off',
                  'min_on',
                  'minload_margin',
                  'plan_stale_min',
                  'replan_min',
                  'room_filter',
                  'soft_below',
                  'soft_freq',
                  'start_boost',
                  'start_penalty',
                  'start_ramp_min',
                  'step_down',
                  'step_min',
                  'target_low',
                  'terminal_below',
                  'test_freq',
                  'test_max_min',
                  'test_mode',
                  'test_target'],
 'const.NO_REPLAN': ['test_freq', 'test_max_min', 'test_mode', 'test_target'],
 'house_model.Params()': {'heat_loss': 0.15,
                    'heat_loss_wind': 0.002,
                    'thermal_mass': 6.0,
                    'sun_heat_gain': 0.004,
                    'sun_heat_gain_slow': 0.0,
                    'internal_heat_gain': 0.3,
                    'cop_k': 0.45,
                    'cop_defrost': -0.4,
                    'cop_m': 0.3,
                    'emitter_u': 0.35,
                    'emitter_n': 1.3,
                    'qmin': 1.2,
                    'qmin_out': 0.0,
                    'qmax0': 5.0,
                    'qmax1': 0.08,
                    'cop_part': 0.12,
                    'hz_kw0': 0.14,
                    'hz_kw1': 0.0046,
                    'hz_c': 0.0}}

LIFTED = {'fit.HEATING_KW': 0.3,
 'fit.DHW_MAX_KW': 0.05,
 'capacity.DHW_MAX_KW': 0.05,
 'fit.HOUSE_MIN_HOURS': 72,
 'fit.VALIDATE_RESET_H': 24,
 'fit.COP_MIN_HOURS': 48,
 'fit.COP_MIN_ELEC_KW': 0.1,
 'fit.COP_PLAUSIBLE': (0.8, 10),
 'fit.EMITTER_MIN_HOURS': 48,
 'fit.EMITTER_MIN_DT': 1,
 'fit.CT_MIN_HOURS': 24,
 'fit.CT_MIN_FMIN_HZ': 15,
 'fit.CT_MIN_HEAT_KW': 1.0,
 'fit.CT_MIN_ELEC_KW': 0.2,
 'fit.HZ_SPREAD_PCT': (0.1, 0.9),
 'fit.HZ_KW_MIN': 0.03,
 'fit.COP_PART_MAX': 0.4,
 'fit.QMIN_TOL_HZ': 2.0,
 'fit.QMIN_LOW_PCT': 0.02,
 'fit.START_BINS': 9,
 'fit.START_STEADY': (9, 12),
 'fit.START_AFTER_DEFROST_S': 1800,
 'fit.START_MIN_ELEC_KW': 0.05,
 'fit.START_MAX_FRACTION': 1.5,
 'fit.START_MIN_STARTS': 3,
 'house_model.FROST_ZONE': (1.0, 7.0),
 'house_model.QMIN_FLOOR_KW': 0.2,
 'fit_run.CAP_FETCH_DAYS': 1100,
 'live.OUTLET_KNOWN_N': 6,
 'live.STARTED_RUNNING_S': 120,
 'states.RUNNING_HZ': 1,
 'states.RUNNING_HEAT_KW': 0.2,
 'coordinator.FREQ_AVG_S': 30.0,
 'live.STEADY_MIN': 10,
 'live.STEADY_HZ_TOL': 1.5,
 'fit_run.RAMP_TRIM': (0.03, 0.05),
 'live.COP_WINDOW_S': 900,
 '(live.COP_MIN_SAMPLES, live.COP_MIN_SPAN_S, live.COP_MIN_ELEC_KW)': (5, 300, 0.15),
 'live.COP_MAX': 10.0,
 'test_mode.TEST_ROOM_MARGIN': 0.3,
 'test_mode.TEST_STOP_S': 120,
 'test_mode.TEST_DEEP': (2.0, 1.5),
 'coordinator.TICK_SECOND': 30,
 'coordinator.FIRST_RUN_S': 60,
 'coordinator.REPLAN_DELAY_S': 2,
 'replan.REPLAN_CATCHUP_S': 60,
 'coordinator.STORE_SAVE_S': 60,
 'fit_run.STORE_SAVE_FIT_S': 5,
 'coordinator.HISTORY_SAVE_S': 3600,
 'forecast.HTTP_TIMEOUT_S': 20,
 'forecast.PRICE_FC_KEEP_S': 86400,
 'forecast.PRICE_FC_FETCH_S': 10800,
 'forecast.PRICE_FC_RETRY_S': 1800,
 'forecast.RATE_FETCH_S': 86400,
 'forecast.RATE_KEEP_S': 604800,
 'replan.MIN_PLAN_STEPS': 4,
 'replan.QMIN_FALLBACK_T_OUT': 5.0,
 'observer.BIAS_KEEP_H': 12,
 'observer.HISTORY_KEEP': 48,
 'observer.HISTORY_KEEP ': 48,
 'observer.WINDOW_MAX_FACTOR': 3,
 'frequency_control.ONSET_VAR': 9.0,
 'water_target.MIN_AIM_HZ': 0.5,
 'water_target.MIN_AIM_HZ ': 0.5,
 'frequency_control.HZ_CORR_RANGE': (0.8, 1.25),
 'frequency_control.HZ_CORR_RANGE ': (0.8, 1.25),
 'defrost.OFFSET_MIN_H': 0.5,
 'defrost.OFFSET_MIN_H ': 0.5,
 'water_target.STEPDOWN_END_HZ': 1.0,
 'water_target.UP_BAND_MAX': 1.5,
 'frequency_control.HZ_BAND': 2.0,
 "frequency_control._T['hz_corr_min_kw']": 0.5,
 "frequency_control._T['hz_corr_max_dt_s']": 300.0,
 'check_control.DEAD_UP': 1.0,
 'check_control.DEAD_DOWN': 1.25,
 'check_control.OVERSHOOT_WEIGHT': 0.25,
 'check_control.WORSE_MAX_HZ': 1.0,
 '(check_control.OBSERVE_GAIN, check_control.OBSERVE_MAX_S)': (0.5, 8.0),
 'check_control.LEVEL_READINGS': 3,
 'check_control.STEP_MIN_HZ': 2.0,
 'check_control.ONSET_GAP_S': 45.0,
 'check_control.MISS_GRACE_S': 8.0,
 'check_control.LIMIT_HZ': 1.0,
 'check_control.CLEAR_PUSH_K': 1.75,
 'check_control.MISSES_FORGET': 2,
 'check_control.FLOOR_MARGIN_HZ': 0.5,
 'check_control.FLOOR_EXTRA_HZ': 1.0,
 'check_control.KEEP_BAND_HZ': 0.5,
 'check_control.FIND_MAX_DOWN': 2.25,
 '(check_control.UP_BAND, check_control.DOWN_BAND)': (1.5, 2.0),
 '(frequency_control.VAR_UNKNOWN, frequency_control.VAR_RESET)': (25.0, 1.0),
 'frequency_control.READING_SPREAD': 0.5,
 'state_space.GRID_BELOW': 1.5,
 'state_space.GRID_ABOVE': 1.0,
 'state_space.GRID_START': 0.5,
 'thermostat.BACKOFF': 0.25,
 'defrost.IDLE_MIN_FLOW': 3,
 'defrost.IDLE_MAX_DT': 1.5,
 'defrost.IDLE_SETTLE_S': 120,
 'defrost.OFFSET_MAX_DT_S': 300.0,
 "sig(defrost._mostly_running, 'f_run')": 10.0,
 "sig(defrost.defrost_hours, 'drop_k')": 3.0,
 "(sig(capacity.learn_steps, 'min_hours'), sig(capacity.learn_steps, 'floor_hz'), sig(capacity.learn_steps, 'keep_hz'))": (2,
                                                                                                                           30.0,
                                                                                                                           3.0),
 'capacity.LEARN_TOL_HZ': 1,
 'capacity.LEARN_MIN_BANDS': 2,
 "(sig(capacity.fit_capacity, 'min_hours'), sig(capacity.fit_capacity, 'tol_hz'))": (8, 3.0),
 'capacity.FIT_MIN_HEAT_KW': 0.5,
 'capacity.FIT_ABOVE_HZ': 1,
 'capacity.SLOPE_MIN_TEMPS': 3,
 'capacity.SLOPE_RANGE': (0.0, 0.4),
 'measured_history.COVER_S': 150.0,
 'recorder.FIVE_MIN_DAYS': 10,
 'recorder.HEATER_MIN_H': 0.01,
 "open_meteo.query(52.1234, 5.1789)['latitude']": 52.1,
 "open_meteo.query(0.0, 0.0)['forecast_days']": 4}


def same(a, b, path="") -> list[str]:
    """Differences between a and b, types included (bool is not int, tuple is not list)."""
    if type(a) is not type(b):
        return [f"{path}: type {type(a).__name__} != {type(b).__name__} ({a!r} / {b!r})"]
    if isinstance(a, dict):
        if set(a) != set(b):
            return [f"{path}: keys {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in same(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in same(x, y, f"{path}[{i}]")]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


# ---------------------------------------------------------------- 1. the values are unchanged
names = {n: M(n) for n in ("capacity", "check_control", "config", "const", "controller", "coordinator", "defrost", "fit",
                           "fit_run", "forecast", "frequency_control", "measured_history", "recorder", "inputs", "live", "house_model",
                           "observer", "open_meteo", "optimizer", "plan_types", "state_space", "step_physics", "replan", "power_units", "price_forecast", "steering", "thermostat", "water_target",
                           "test_mode", "states")}
c = names["const"]
# 0.26: the COP is always the table's when there is one (no COP source choice)
SNAPSHOT["plan_types.Settings()"].pop("cop_from_table", None)
SNAPSHOT["const.SELECTS"].pop("cop_source", None)
SNAPSHOT["const.EXPERT"] = [k for k in SNAPSHOT["const.EXPERT"] if k != "cop_source"]
# 0.26: the calm averaging is gone (continuous heat)
for _k in ("optimizer.CALM_STEPS", "optimizer.CALM_PRICE", "optimizer.CALM_EUR"):
    SNAPSHOT.pop(_k, None)
# 0.28: the hourly emitter fit is gone (one Water loop model fit, fit_water_loop)
for _k in ("fit.EMITTER_MIN_HOURS", "fit.EMITTER_MIN_DT"):
    LIFTED.pop(_k, None)

# step 7: constants of the removed local fits (COP, table, Q_min tolerance, power model, fitted alt reading)
for _k in [k for k in SNAPSHOT if k.startswith(("fit.COP_", "fit.CT_", "fit.HZ_", "powermodel.", "fit.AIR_MIN_ON"))
           or k in ("fit.QMIN_TOL_KW", "live.PRESSURE_PER_HZ_KPA")]:
    del SNAPSHOT[_k]
# no unit level factors (ADR-0009): the live heat-per-Hz correction and its learning are gone
for _k in ("frequency_control.HzCorrection()", "frequency_control._T['hz_corr_min_kw']", "frequency_control._T['hz_corr_max_dt_s']",
           "live.STEADY_MIN", "live.STEADY_HZ_TOL", "frequency_control.HZ_CORR_RANGE", "frequency_control.HZ_CORR_RANGE "):
    assert SNAPSHOT.pop(_k, None) is not None or LIFTED.pop(_k, None) is not None, _k
# maps only (ADR-0009): the capacity learning, the reference tables and the table COP, the frost zone, the fitted model
# and its fitted-model grid, the default unit and the support levels are gone; the Model list comes from the catalogue
_GONE = ["capacity.LEARN_MAX_READING", "house_model.RH_RATED", "measured_history.KEEP_DAYS", "measured_history.COVER_S"]
for _k in _GONE:
    assert SNAPSHOT.pop(_k, None) is not None or LIFTED.pop(_k, None) is not None, _k
for _k in ("table", "capacity_learned"):
    SNAPSHOT["plan_types.Settings()"].pop(_k)
SNAPSHOT["plan_types.Settings()"]["pump_flows"] = ()   # pump flow in the plan (from the pump curve)
SNAPSHOT["const.SELECTS"]["hp_model"] = ("Heat pump model", ["auto", "none"] + c._model_codes(),
                                         *SNAPSHOT["const.SELECTS"]["hp_model"][2:])
# architecture #1 (12 Dec 2026): the steering's own state and bookkeeping moved to heatpump/steering.py
for _old in ("coordinator.FREQ_AVG_S", "live.OUTLET_WINDOW_S", "live.OUTLET_KNOWN_S", "live.OUTLET_KNOWN_N",
             "live.REFINE_S"):
    for _d in (SNAPSHOT, LIFTED):
        if _old in _d:
            _d["steering." + _old.split(".")[1]] = _d.pop(_old)
now = {}
for key in SNAPSHOT:
    if key.endswith("()"):
        mod, cls = key[:-2].split(".")
        if cls == "Params":
            now[key] = dataclasses.asdict(names[mod].Params())
        elif cls == "EnergyRate":
            o = names[mod].EnergyRate()
            now[key] = {"min_s": o.min_s, "max_s": o.max_s}
        else:
            C = getattr(names[mod], cls)
            now[key] = {f.name: getattr(C(), f.name) for f in dataclasses.fields(C)}
    elif key == "const.NUMBERS":
        now[key] = [dataclasses.asdict(n) for n in c.NUMBERS]
    elif key in ("const.EXPERT", "const.NO_REPLAN"):
        now[key] = sorted(getattr(c, key.split(".")[1]))
    elif key == "frequency_control.MoveLog().keep":
        now[key] = names["frequency_control"].MoveLog().keep
    else:
        obj = names[key.split(".")[0]]
        for part in key.split(".")[1:]:
            obj = getattr(obj, part)
        now[key] = obj


# ---- intended changes since the snapshot (0.26: building-mass node, sun / wind COP factor)
def _num(key, name, lo, hi, step, unit, default, icon):
    return {"key": key, "name": name, "min": lo, "max": hi, "step": step, "unit": unit, "default": default, "icon": icon}


def _insert_before(lst, key, item):
    i = next(i for i, n in enumerate(lst) if n["key"] == key)
    lst.insert(i, item)


_nums = SNAPSHOT["const.NUMBERS"]
next(n for n in _nums if n["key"] == "p_thermal_mass")["name"] = "House model: thermal mass (room air and furnishings)"
_insert_before(_nums, "p_internal_heat_gain", _num("p_mass_coupling", "House model: building-mass coupling", 0, 20, 0.001, "kW/K", 0.0, "mdi:wall"))
for _k, _n, _lo, _hi, _ic in (("p_air_offset", "Air at the outdoor unit: offset to the station", -5, 5, "mdi:home-thermometer-outline"),
                              ("p_air_sun", "Air at the outdoor unit: change per 100 W/m² sun", -3, 3, "mdi:weather-sunny"),
                              ("p_air_wind", "Air at the outdoor unit: change per 10 km/h wind", -3, 3, "mdi:weather-windy"),
                              ("p_alt_offset", "Alternative sensor reading: offset to the station", -15, 5, "mdi:thermometer-chevron-down"),
                              ("p_alt_sun", "Alternative sensor reading: change per 100 W/m² sun", -3, 3, "mdi:weather-sunny"),
                              ("p_alt_wind", "Alternative sensor reading: change per 10 km/h wind", -3, 3, "mdi:weather-windy")):
    _insert_before(_nums, "p_emitter_u", _num(_k, _n, _lo, _hi, 0.01, "K", {"p_alt_offset": -5.0}.get(_k, 0.0), _ic))
SNAPSHOT["house_model.Params()"].update(mass_coupling=0.0, air_offset=0.0, air_sun=0.0, air_wind=0.0, alt_offset=-5.0, alt_sun=0.0, alt_wind=0.0)
# 0.26: pump duty steering and calibration
_insert_before(_nums, "fallback_target", _num("pump_min_flow", "Pump: minimum flow while running (steer pump duty)", 5, 30, 0.5,
                                              "L/min", 10, "mdi:pump"))
_insert_before(_nums, "fallback_target", _num("pump_dt_k", "Pump: ΔT to aim for without a usable power curve (steer pump duty)",
                                              2, 8, 0.1, "K", 3.2, "mdi:pump"))
SNAPSHOT["controller.ControlSettings()"]["pump_min_s"] = 300
SNAPSHOT["controller.ControlSettings()"]["hp_min_dwell_s"] = 60.0
SNAPSHOT["plan_types.Settings()"]["off_kw"] = 0.028
# 0.26: the alternative sensor is steered by the wanted frequency against the frequency limit (no kW threshold)
del SNAPSHOT["plan_types.Settings()"]["alt_above_kw"]
_nums[:] = [n for n in _nums if n["key"] != "alt_above_kw"]

_sw = list(SNAPSHOT["const.SWITCHES"].items())
_i = next(i for i, (k, _) in enumerate(_sw) if k == "test_mode")
_sw.insert(_i, ("control_hp_off", ("Stop the heat pump and its pump in planned off steps (mode on; not with a hot-water tank)",
                                    True, "mdi:power-sleep")))
_sw.insert(_i + 1, ("control_pump", ("Steer the pump duty (mode on; needs a pump calibration)", True, "mdi:pump")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["pump_dt_k", "pump_min_flow"])
SNAPSHOT["const.NO_REPLAN"] = sorted(SNAPSHOT["const.NO_REPLAN"] + ["control_pump", "pump_dt_k", "pump_min_flow"])

# 0.26: hybrid with a gas boiler
for _k, _n, _lo, _hi, _st, _u, _d, _ic in (
        ("hybrid_gas_price", "Hybrid: gas price", 0, 10, 0.001, "€/m³", 1.40, "mdi:fire"),
        ("hybrid_gas_kwh_m3", "Hybrid: gas calorific value", 5, 15, 0.01, "kWh/m³", 9.77, "mdi:fire"),
        ("hybrid_boiler_eff", "Hybrid: boiler efficiency", 50, 110, 1, "%", 90, "mdi:fire-circle"),
        ("hybrid_boiler_min_kw", "Hybrid: boiler minimum output", 0, 50, 0.1, "kW", 4.0, "mdi:fire-circle"),
        ("hybrid_boiler_max_kw", "Hybrid: boiler maximum output", 0, 60, 0.1, "kW", 20.0, "mdi:fire-circle"),
        ("hybrid_boiler_flow_max", "Hybrid: highest boiler water temperature", 30, 85, 1, "°C", 60, "mdi:thermometer-high")):
    _insert_before(_nums, "pump_min_flow", _num(_k, _n, _lo, _hi, _st, _u, _d, _ic))
_sw = list(SNAPSHOT["const.SWITCHES"].items())
_i = next(i for i, (k, _) in enumerate(_sw) if k == "control_hp_off")
for _j, _e in enumerate((("hybrid", ("Hybrid: a gas boiler as a second heat source", False, "mdi:fire")),
                         ("hybrid_parallel", ("Hybrid: heat pump and boiler may run at the same time", False, "mdi:call-merge")),
                         ("hybrid_modulating", ("Hybrid: the boiler takes a water temperature (off: on/off only, at its maximum)", True,
                                                "mdi:tune-vertical")))):
    _sw.insert(_i + _j, _e)
SNAPSHOT["const.SWITCHES"] = dict(_sw)
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["hybrid_gas_kwh_m3"])
SNAPSHOT["plan_types.Settings()"].update(hybrid=False, hybrid_parallel=False, boiler_modulating=True, gas_eur_kwh=0.0, gas_kwh_m3=9.77,
                                        boiler_eff=0.9, boiler_min_kw=4.0, boiler_max_kw=20.0, boiler_flow_max=60.0)

# 0.26: the drop after the heat stops
_insert_before(_nums, "p_internal_heat_gain", _num("p_off_drop", "Water loop model: drop after the heat stops", 0, 1, 0.01, "K", 0.0,
                                              "mdi:thermometer-minus"))
SNAPSHOT["house_model.Params()"]["off_drop"] = 0.0
SNAPSHOT["observer.BiasObserver()"]["_delta0"] = 0.0
SNAPSHOT["observer.RoomFilter()"]["_delta_prev"] = 0.0

# 0.26: no cost per compressor start (Min on / Min off time do that job)
_nums[:] = [n for n in _nums if n["key"] != "start_penalty"]
SNAPSHOT["const.EXPERT"] = [k for k in SNAPSHOT["const.EXPERT"] if k != "start_penalty"]
SNAPSHOT["plan_types.Settings()"].pop("start_penalty", None)

# 0.26: continuous heat and the heating water in the plan (no output levels, no calm averaging)
_nums[:] = [n for n in _nums if n["key"] != "levels"]
SNAPSHOT["const.EXPERT"] = [k for k in SNAPSHOT["const.EXPERT"] if k != "levels"]
SNAPSHOT["plan_types.Settings()"].pop("levels", None)
SNAPSHOT["house_model.Params()"]["water_mass"] = 0.0
_insert_before(_nums, "p_off_drop", _num("p_water_mass", "Water loop model: water heat capacity", 0, 2, 0.01, "kWh/K", 0.0,
                                         "mdi:water-thermometer"))

# 0.26: the internal gains' daily profile (house fit)
for _k, _lab in (("c1", "24 h cos"), ("s1", "24 h sin"), ("c2", "12 h cos"), ("s2", "12 h sin")):
    SNAPSHOT["house_model.Params()"]["gain_" + _k] = 0.0
    _insert_before(_nums, "p_water_mass", _num("p_gain_" + _k, f"Model internal gains, daily profile ({_lab})", -3, 3, 0.001,
                                               "kW", 0.0, "mdi:home-clock"))

# 0.28: the heating water as the loop's mean: the heat pump's ΔT per heat (not a setting; made with each plan)
SNAPSHOT["house_model.Params()"]["loop_dt"] = None
# 0.28: fit window 40 heating days (with complete data)
next(n for n in _nums if n["key"] == "fit_days")["default"] = 40
# 0.28: the hybrid's second heat source generalised (gas boiler, electric element, pellet stove, airco)
for _k, _n, _lo, _u in (("hybrid_gas_price", "Hybrid: fuel price (gas per m³, pellets per kg)", None, "€"),
                        ("hybrid_gas_kwh_m3", "Hybrid: kWh per unit of fuel (gas 9.77 per m³, pellets about 4.8 per kg)", 1, "kWh"),
                        ("hybrid_boiler_eff", "Hybrid: efficiency of a fuel source (boiler, pellet stove)", None, None),
                        ("hybrid_boiler_min_kw", "Hybrid: second heat source minimum output", None, None),
                        ("hybrid_boiler_max_kw", "Hybrid: second heat source maximum output", None, None),
                        ("hybrid_boiler_flow_max", "Hybrid: highest water temperature (a source in the water circuit)", None, None)):
    _e = next(n for n in _nums if n["key"] == _k)
    _e["name"] = _n
    if _lo is not None:
        _e["min"] = _lo
    if _u is not None:
        _e["unit"] = _u
for _k, _n, _lo, _hi, _st, _u, _d, _ic in (
        ("hybrid_cop_7", "Hybrid: COP of an electric source at +7 °C (element 1, airco e.g. 4)", 1, 8, 0.05, "", 1.0, "mdi:flash"),
        ("hybrid_cop_m7", "Hybrid: COP of an electric source at −7 °C (element 1, airco e.g. 2.5)", 1, 8, 0.05, "", 1.0, "mdi:flash"),
        ("hybrid_min_on", "Hybrid: second heat source minimum on time (0: as the heat pump)", 0, 240, 5, "min", 0, "mdi:timer-play-outline"),
        ("hybrid_min_off", "Hybrid: second heat source minimum off time (0: as the heat pump)", 0, 240, 5, "min", 0,
         "mdi:timer-pause-outline")):
    _insert_before(_nums, "pump_min_flow", _num(_k, _n, _lo, _hi, _st, _u, _d, _ic))
SNAPSHOT["const.SWITCHES"]["hybrid"] = ("Hybrid: a second heat source (gas boiler, electric element, pellet stove, airco)", False, "mdi:fire")
SNAPSHOT["const.SWITCHES"]["hybrid_parallel"] = (
    "Hybrid: heat pump and a water-circuit source may run at the same time (a room source always may)", False, "mdi:call-merge")
SNAPSHOT["const.SWITCHES"]["hybrid_modulating"] = (
    "Hybrid: the second heat source takes a level or water temperature (off: on/off only, at its maximum)", True, "mdi:tune-vertical")
_sel = list(SNAPSHOT["const.SELECTS"].items())
_sel.insert(next(i for i, (k, _) in enumerate(_sel) if k == "forecast_source"),
            ("hybrid_source", ("Hybrid: the second heat source", ["gas_boiler", "electric_element", "pellet_stove", "airco"],
                               "gas_boiler", "mdi:fire")))
SNAPSHOT["const.SELECTS"] = dict(_sel)
SNAPSHOT["plan_types.Settings()"].update(source_room=False, source_elec=False, src_cop7=1.0, src_copm7=1.0,
                                        src_min_on_steps=None, src_min_off_steps=None)

# 0.28: Control by removed (always frequency; the water rules only without a frequency source); the second source's
# availability now
SNAPSHOT["const.SELECTS"].pop("control_by", None)
_sw = list(SNAPSHOT["const.SWITCHES"].items())
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "hybrid_modulating"),
           ("hybrid_available", ("Hybrid: second heat source available now (off: the plan leaves it off; for an automation, e.g. "
                                 "home or away)", True, "mdi:account-check")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)
SNAPSHOT["plan_types.Settings()"]["source_available"] = True

# 0.28: load balancing, a live cap on the heat pump's electricity
_insert_before(_nums, "fallback_target", _num("power_limit", "Power limit now (0: none)", 0, 20000, 50, "W", 0,
                                              "mdi:transmission-tower"))
SNAPSHOT["const.NO_REPLAN"] = sorted(SNAPSHOT["const.NO_REPLAN"] + ["power_limit"])
# 0.28: a power limit for the whole planning horizon (a change replans)
_insert_before(_nums, "fallback_target", _num("power_limit_plan", "Power limit for the plan (0: none)", 0, 20000, 50, "W", 0,
                                              "mdi:transmission-tower-export"))
# 0.28: Steer the backup heater (HeishaMon SET45 blocked / free)
_insert_before(_nums, "fallback_target", _num("heater_kw", "Backup heater power (0: the capacity set on the heat pump, HeishaMon TOP147, else the Model's, e.g. WH-MDC05J3E5: 3 kW)",
                                              0, 12, 0.5, "kW", 0, "mdi:heating-coil"))
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["heater_kw"])
_sw = list(SNAPSHOT["const.SWITCHES"].items())
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "hybrid"),
           ("control_heater", ("Steer the backup heater (mode on): free only when the heat pump cannot keep up, within the "
                               "power limit", False, "mdi:heating-coil")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)
# 0.28: the refrigerant model (experimental, shadow), off by default
_sw = list(SNAPSHOT["const.SWITCHES"].items())
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "test_mode"),
           ("correct_water_temps", ("Correct the water temperatures for the sensors' offset (the models; the steering keeps "
                                    "the heat pump's readings)", True, "mdi:thermometer-check")))
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "test_mode"),
           ("series_shadow", ("Series model (shadow): compare the fitted model (scaled by the Unit heat factor) with the "
                              "measured electricity live; steers nothing", True, "mdi:heat-pump")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)      # (the refrigerant model's switch and local fit are gone: unit factors)
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["correct_water_temps", "series_shadow"])
SNAPSHOT["const.NO_REPLAN"] = sorted(SNAPSHOT["const.NO_REPLAN"] + ["series_shadow"])

# 0.28: one Water loop model fit (fit_water_loop): the emitter exponent fitted there (or the emitter type's), the
# water's capacity defaults to 0.16 kWh/K (the House model's room heat always from the water node)
next(n for n in _nums if n["key"] == "p_emitter_n")["name"] = (
    "Water loop model: emitter exponent (1.5 in every house once the water and the house are fitted together)")
next(n for n in _nums if n["key"] == "p_water_mass")["default"] = 0.16
SNAPSHOT["const.SELECTS"] = {"emitter_type": (
    "Emitter type (auto: fitted by the Water loop model; a type pins the emitter exponent: radiators 1.3, underfloor 1.1, "
    "fancoil 1.0)", ["auto", "radiators", "underfloor", "fancoil"], "auto", "mdi:radiator"),
    **SNAPSHOT["const.SELECTS"]}
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["emitter_type"])
SNAPSHOT["house_model.Params()"]["water_mass"] = 0.16

# ---- step 7 (0.29): no defrost steering, the heartbeat for the HeishaMon fallback rules, the alternative sensor expert
_cs = SNAPSHOT["controller.ControlSettings()"]
_cs.pop("defrost_gap_s", None)
_cs["items"] = ("target", "alt")
_cs.update(heartbeat_s=7200.0, fallback_quiet_s=10200.0, user_pump=None)
SNAPSHOT["const.SWITCHES"].pop("control_defrost", None)
SNAPSHOT["const.SWITCHES"]["use_alt"] = (
    "Use the alternative outdoor sensor to boost capacity (expert: risk of late defrosts without the HeishaMon fallback "
    "rules, see README)", False, "mdi:thermometer-chevron-down")
SNAPSHOT["const.SWITCHES"]["control_alt"] = ("Steer the alternative outdoor sensor (mode on; expert, see README)", False,
                                             "mdi:thermometer-chevron-down")
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["use_alt", "control_alt"])
SNAPSHOT["const.SELECTS"]["forecast_source"] = (*SNAPSHOT["const.SELECTS"]["forecast_source"][:2], "open_meteo",
                                                *SNAPSHOT["const.SELECTS"]["forecast_source"][3:])
SNAPSHOT["water_target.TargetSettings()"]["hz_band"] = 2.5            # write reduction: wider bands (up_band_max 2.5)
_i = next(i for i, n in enumerate(_nums) if n["key"] == "fallback_target") + 1
_nums[_i:_i] = [_num("alt_offset_k", "Alternative sensor: reading offset at 0 °C (reading = T + offset + slope × T)", -15, 5,
                     0.1, "K", 0.0, "mdi:thermometer-chevron-down"),        # (0: a normal sensor until an offset is seen, #118)
                _num("alt_slope", "Alternative sensor: slope of the offset per K outdoor", -1, 1, 0.01, "K/K", 0.0,
                     "mdi:thermometer-chevron-down")]
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["alt_offset_k", "alt_slope"])

_sw = list(SNAPSHOT["const.SWITCHES"].items())
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "control_target"),
           ("control_curve", ("Set the heat pump's heating curve from the House model after each fit (mode on)", True,
                              "mdi:chart-bell-curve-cumulative")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)
SNAPSHOT["const.NO_REPLAN"] = sorted(SNAPSHOT["const.NO_REPLAN"] + ["control_curve"])

# step 7 option B: the heat pump's numbers from models/unit_view.py (the fitted model's grid, the table, the defaults)
_nums[:] = [n for n in _nums if n["key"] not in ("p_cop_k", "p_cop_defrost", "p_cop_m", "p_cop_part", "p_hz_kw0", "p_hz_kw1",
                                                "p_hz_c", "p_qmin", "p_qmin_out", "p_qmax0", "p_qmax1")]
for _k in ("cop_k", "cop_defrost", "cop_m", "cop_part", "hz_kw0", "hz_kw1", "hz_c", "qmin", "qmin_out", "qmax0", "qmax1"):
    SNAPSHOT["house_model.Params()"].pop(_k, None)
SNAPSHOT["house_model.Params()"]["unit"] = None
# step 7 (after step 4): one House model fit; no local COP / table / Q_min / power-model fits, no fitted alt reading
_nums[:] = [n for n in _nums if n["key"] not in ("p_alt_offset", "p_alt_sun", "p_alt_wind")]
for _k in ("alt_offset", "alt_sun", "alt_wind"):
    SNAPSHOT["house_model.Params()"].pop(_k, None)

# step 7 settings cleanup: settings fixed as internal values (internal_settings: the same values as the entities'
# defaults, so the dataclass defaults are unchanged) or removed, and the test mode's four entities (test_run service)
_gone = {"horizon_h", "replan_min", "plan_stale_min", "room_filter", "below_min_penalty", "terminal_below",
         "start_ramp_min", "start_boost", "soft_below", "step_down", "soft_freq", "minload_margin", "bias_gain",
         "bias_max", "bias_window_min", "fit_max_rmse", "test_target", "test_max_min", "test_freq",
         "forecast_source", "step_min", "heat_source", "emitter_type", "series_shadow", "lowload", "test_mode"}
_internal = {n["key"]: n["default"] for n in _nums if n["key"] in _gone}
_internal.update({k: v[2] for k, v in SNAPSHOT["const.SELECTS"].items() if k in _gone})
_internal.update({k: v[1] for k, v in SNAPSHOT["const.SWITCHES"].items() if k in _gone})
_internal["step_min"] = int(_internal["step_min"])                 # the select's "15", as the number it is read as
_internal["simple_model"] = True                                   # ADR-0008: a new internal value, never an entity
for _k, _v in c.INTERNAL_SETTINGS.items():
    assert _k in _internal and _internal[_k] == _v and type(_internal[_k]) is type(_v), (_k, _v, _internal.get(_k))
assert set(_internal) - set(c.INTERNAL_SETTINGS) == {"test_target", "test_max_min", "test_freq", "test_mode",
                                                     "forecast_source", "heat_source", "emitter_type",
                                                     "series_shadow", "simple_model", "terminal_below", "soft_freq", "lowload",                      # (maps only: both gone)
                                                     "fit_max_rmse"}, _internal                            # (no error limit any more)
_nums[:] = [n for n in _nums if n["key"] not in _gone]
for _sec in ("const.SELECTS", "const.SWITCHES"):
    SNAPSHOT[_sec] = {k: v for k, v in SNAPSHOT[_sec].items() if k not in _gone}
for _sec in ("const.EXPERT", "const.NO_REPLAN"):
    SNAPSHOT[_sec] = [k for k in SNAPSHOT[_sec] if k not in _gone]
assert {("number", "horizon_h"), ("switch", "test_mode"), ("select", "forecast_source")} <= set(c.REMOVED_ENTITIES)
assert all((p, k) in c.REMOVED_ENTITIES for p, k in c.STEP7_SETTINGS) and len(c.STEP7_SETTINGS) == len(_gone)

# the tariff (fixed / two-rate, plan/tariff.py): setup settings in the config entry (place "setup"), no entities
_i = next(i for i, n in enumerate(_nums) if n["key"] == "vat") + 1
_nums[_i:_i] = [_num("tariff_price", "Electricity price (fixed tariff; the normal / peak price of a two-rate tariff)", 0, 2,
                     0.0001, "€/kWh", 0.25, "mdi:cash"),
                _num("tariff_offpeak_price", "Off-peak price (two-rate tariff)", 0, 2, 0.0001, "€/kWh", 0.22,
                     "mdi:cash-clock")]
SNAPSHOT["const.SELECTS"]["tariff"] = ("Tariff (dynamic: a price sensor; fixed: one price; two_rate: peak and off-peak by the "
                                       "clock)", ["dynamic", "fixed", "two_rate"], "dynamic", "mdi:cash-multiple")
SNAPSHOT["const.SWITCHES"]["tariff_offpeak_weekend"] = ("Two-rate tariff: Saturday and Sunday off-peak all day", True,
                                                        "mdi:calendar-weekend")
SNAPSHOT["const.SWITCHES"]["tariff_offpeak_holidays"] = ("Two-rate tariff: public holidays off-peak all day", False,
                                                         "mdi:calendar-star")
# 23 Dec 2026: the hot-water hours (#87)
SNAPSHOT["const.TIMES"].update(dhw_from=("Hot water from (planned Tank runs only in these hours; the same time as until: any "
                                         "hour)", "00:00"), dhw_until=("Hot water until", "00:00"))
SNAPSHOT["const.TIMES"].update(tariff_offpeak_start=("Two-rate tariff: off-peak from", "23:00"),
                               tariff_offpeak_end=("Two-rate tariff: off-peak until", "07:00"),
                               tariff_offpeak2_start=("Two-rate tariff: second off-peak window from (the same time as "
                                                      "until: none)", "00:00"),
                               tariff_offpeak2_end=("Two-rate tariff: second off-peak window until", "00:00"))
# 2026.12: the price forecast's zone (EpexPredictor)
SNAPSHOT["const.SELECTS"]["price_zone"] = (
    "Price zone (auto: from Home Assistant's country)",
    ["auto", "nl", "de", "at", "be", "fr", "es", "pt", "dk1", "dk2", "se1", "se2", "se3", "se4"], "auto",
    "mdi:map-marker-radius")
# 30 Dec 2026: the dynamic prices from EpexPredictor, without a price sensor
SNAPSHOT["const.SELECTS"]["price_source"] = (
    "Dynamic prices from (market: the day-ahead prices from EpexPredictor; sensor: your own price sensor)",
    ["market", "sensor"], "sensor", "mdi:transmission-tower")
SNAPSHOT["const.SWITCHES"]["price_hourly"] = ("Billed per hour (the average of its four quarter hours)", False, "mdi:clock-outline")
TARIFF_KEYS = {"tariff", "tariff_price", "tariff_offpeak_price", "tariff_offpeak_weekend", "tariff_offpeak_holidays",
               "tariff_offpeak_start", "tariff_offpeak_end", "tariff_offpeak2_start", "tariff_offpeak2_end"}
# 30 Dec 2026: a target and a comfort style; no free band, hard limits, night reduction and day / night times
OLD_BANDS = ("night_reduction", "night_transition_min", "soft_band", "hard_band")
_nums[:] = [n for n in _nums if n["key"] not in OLD_BANDS]
_at = next(i for i, n in enumerate(_nums) if n["key"] == "target_temp") + 1
_nums[_at:_at] = [_num("room_below", "Lowest room temperature: this far below the target", 0.3, 5, 0.1, "°C", 1.0, "mdi:thermometer-low"),
                  _num("comfort_range", "Temperature may vary by ± (with the comfort style Own value)", 0.1, 1.0, 0.1,
                       "°C", 0.3, "mdi:tune")]
for _k in ("night_start", "day_start"):
    del SNAPSHOT["const.TIMES"][_k]
SNAPSHOT["const.SELECTS"]["comfort_style"] = ("Comfort style", ["comfort", "balanced", "flexible", "own"], "balanced", "mdi:sofa")
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["room_below", "comfort_range"])
SNAPSHOT["plan_types.Settings()"]["comfort_weight"] = 0.0
# 31 Dec 2026: comfort hours (the target counts only in part of the day; off by default)
SNAPSHOT["const.TIMES"].update(comfort_from=("Comfort hours from (the target counts only in these hours; the same time as "
                                             "until: all day)", "00:00"), comfort_until=("Comfort hours until", "00:00"))
assert {*(("number", k) for k in OLD_BANDS), ("time", "night_start"), ("time", "day_start")} <= set(c.REMOVED_ENTITIES)
# 26 Dec 2026: the lowest flow temperature and the lowest water target are one fixed 20 °C (target.t_low)
_nums[:] = [n for n in _nums if n["key"] not in ("flow_min", "target_low")]
SNAPSHOT["const.EXPERT"] = [k for k in SNAPSHOT["const.EXPERT"] if k not in ("flow_min", "target_low")]
SNAPSHOT["plan_types.Settings()"]["flow_min"] = 20.0
assert {("number", "flow_min"), ("number", "target_low")} <= set(c.REMOVED_ENTITIES)

# the config entry holds the setup and Configure settings (step 8); the tariff is part of the setup
assert TARIFF_KEYS <= c.ENTRY_SETTING_KEYS == set(c.SETUP_KEYS) | set(c.OPTION_KEYS), c.ENTRY_SETTING_KEYS
assert TARIFF_KEYS <= set(c.SETUP_KEYS) and c.NEVER_ENTITIES == TARIFF_KEYS | {"room_below", "comfort_range", "comfort_from", "comfort_until", "dhw_from", "dhw_until", "control_dhw_only", "frost_valve_guard", "price_zone", "price_source", "price_hourly"}

# 11 Dec 2026: the glossary's "heat gain" in full (sun heat gain, internal heat gain and its daily profile)
for _k in ("c1", "c2", "s1", "s2"):
    SNAPSHOT["house_model.Params()"]["internal_heat_gain_" + _k] = SNAPSHOT["house_model.Params()"].pop("gain_" + _k)
for _n in _nums:
    if _n["key"].startswith("p_gain_"):
        _n["key"] = "p_internal_heat_gain_" + _n["key"][len("p_gain_"):]
    _n["name"] = (_n["name"].replace("sun gain", "sun heat gain").replace("internal gains", "internal heat gains")
                  .replace("internal gain", "internal heat gain"))
for _k in ("internal_heat_gain_c2", "internal_heat_gain_s2"):        # 26 Dec 2026: the fit has one wave a day
    del SNAPSHOT["house_model.Params()"][_k]
    _nums[:] = [n for n in _nums if n["key"] != "p_" + _k]
# 11 Dec 2026: pump steering off by default (on only after a calibration; a restored state is kept)
_n, _d, _ic = SNAPSHOT["const.SWITCHES"]["control_pump"]
SNAPSHOT["const.SWITCHES"]["control_pump"] = (_n, False, _ic)
# 12 Dec 2026: labels follow the glossary (House model: / Water loop model:, second heat source, defrost guard)
import re as _re
def _gl(t):
    t = t.replace("risk of late defrosts without the HeishaMon fallback rules", "risk of late defrosts without the defrost guard")
    t = t.replace("Hybrid: the second source", "Hybrid: the second heat source").replace("Hybrid: second source", "Hybrid: second heat source")
    t = _re.sub(r"^Model (heating water heat capacity)", r"Water loop model: water heat capacity", t)
    t = _re.sub(r"^Model (drop after|emitter)", r"Water loop model: \1", t)
    return _re.sub(r"^Model (heat loss|extra heat loss|thermal mass|sun heat gain|delayed sun heat gain|building-mass coupling|"
                   r"internal heat gain)", r"House model: \1", t)
for _n in _nums:
    _n["name"] = _gl(_n["name"])
for _k, _v in SNAPSHOT["const.SWITCHES"].items():
    SNAPSHOT["const.SWITCHES"][_k] = (_gl(_v[0]),) + tuple(_v[1:])
# 18 Dec 2026: the hot-water tank in the plan (ADR-0012 stage 2): Tank floor, Normal tank target, Minimum run time
_after = next(i for i, n in enumerate(_nums) if n["key"] == "min_off") + 1
_nums[_after:_after] = [
    _num("tank_floor", "Tank floor (the plan never lets the tank fall below it)", 30, 55, 1, "°C", 40, "mdi:water-thermometer-outline"),
    _num("tank_target_normal", "Normal tank target (a Tank run heats the tank to it)", 40, 60, 1, "°C", 48, "mdi:water-thermometer"),
    _num("tank_target_max", "Maximum tank target (a planned Tank run may heat the tank this far, to store heat for expensive hours)",
         40, 60, 1, "°C", 53, "mdi:water-thermometer-outline"),
    _num("tank_min_run", "Minimum run time of a Tank run", 15, 120, 15, "min", 30, "mdi:timer-sand")]
# 18 Dec 2026: Plan hot water (ADR-0012 stage 4), an entity switch, off by default
_sw = list(SNAPSHOT["const.SWITCHES"].items())
# 23 Dec 2026: DHW only between runs (heatpump/dhw_only.py), off by default
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "control_hp_off") + 1,
           ("control_dhw_only", ("Stop the water pump between runs with a hot-water tank: DHW only in planned stops (mode on; needs "
                                 "HeishaOpt's rules on HeishaMon)", False, "mdi:water-pump-off")))
# 28 Dec 2026: the frost valve guard in the rules (#143), off by default
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "control_dhw_only") + 1,
           ("frost_valve_guard", ("Frost valve guard in HeishaOpt's rules on HeishaMon: short pump rounds when the water in the "
                                  "unit gets cold", False, "mdi:snowflake-alert")))
_sw.insert(next(i for i, (k, _) in enumerate(_sw) if k == "control_heater") + 1,
           ("plan_hot_water", ("Plan hot water (mode on): start the planned Tank runs with the Tank target and Force DHW",
                               False, "mdi:water-boiler-auto")))
SNAPSHOT["const.SWITCHES"] = dict(_sw)
# 19 Dec 2026: the Comfort target in steps of 0.1 °C (0.01 let the field show 21.19)
# 19 Dec 2026: the heating liquid (HeishaMon TOP107; glycol corrects the heat from flow × ΔT) and the glycol share
_insert_before(_nums, "hybrid_gas_price", _num("glycol_pct", "Glycol share of the heating liquid (propylene glycol, % by volume; used when the liquid is glycol)",
                                              10, 60, 5, "%", 30, "mdi:snowflake-thermometer"))
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["glycol_pct"])
next(n for n in _nums if n["key"] == "target_temp")["step"] = 0.1
# 21 Dec 2026 (#60): the pause after a change by someone else as a setting, 1 h by default (was 2 h in settings.yaml)
_i = next(i for i, n in enumerate(_nums) if n["key"] == "fallback_target") + 1
_nums.insert(_i, _num("override_pause_min", "Pause after a change by someone else (mode on: that value waits this long; "
                      "Resume steering ends it)", 5, 480, 5, "min", 60, "mdi:pause-circle-outline"))
# 21 Dec 2026 (#66): a maximum pump flow while heating, against flow noise (0: no limit)
_i = next(i for i, n in enumerate(_nums) if n["key"] == "pump_dt_k")
_nums.insert(_i, _num("pump_max_flow", "Pump: maximum flow while heating (0: no limit; steer pump duty)", 0, 60, 0.5, "L/min", 0,
                      "mdi:pump"))
SNAPSHOT["const.EXPERT"] = sorted(SNAPSHOT["const.EXPERT"] + ["pump_max_flow"])
SNAPSHOT["const.NO_REPLAN"] = sorted(SNAPSHOT["const.NO_REPLAN"] + ["pump_max_flow"])
# 26 Dec 2026: no ΔT to aim for (the usual flow until one is measured), the heating liquid as HeishaMon reports it
# and the backup heater's power as HeishaMon or the Model gives it
for _k in ("pump_dt_k", "heater_kw"):
    _nums[:] = [n for n in _nums if n["key"] != _k]
    SNAPSHOT["const.EXPERT"].remove(_k)
    assert ("number", _k) in c.REMOVED_ENTITIES
SNAPSHOT["const.NO_REPLAN"].remove("pump_dt_k")
# ... and the numbers without effect: the old model of the heat pump's controller, three fixed switches, the 12 h wave
for _k in ("terminal_below", "lowload"):
    del SNAPSHOT["plan_types.Settings()"][_k]
# ... one value for the sun's heat, half of it at once and half over 3 h, as the fit gives it
_nums[:] = [n for n in _nums if n["key"] != "p_sun_heat_gain_slow"]
next(n for n in _nums if n["key"] == "p_sun_heat_gain")["default"] = 0.002
SNAPSHOT["frequency_control.FreqEstimator()"].pop("rate")
SNAPSHOT["water_target.TargetSettings()"]["t_high"] = 45.0           # Highest flow temperature's default
# 20 Dec 2026: a value we sent ourselves within own_recent_s is not "changed by someone else"
SNAPSHOT["controller.ControlSettings()"]["own_recent_s"] = 900.0
# 20 Dec 2026 (#48): a setting the heat pump does not take is tried give_up_n times, then once per give_up_s
SNAPSHOT["controller.ControlSettings()"]["give_up_n"] = 3
SNAPSHOT["controller.ControlSettings()"]["give_up_s"] = 86400.0
# 28 Dec 2026 (#95): a PanaProxy runs no rules, so nothing there takes over
SNAPSHOT["controller.ControlSettings()"]["rules"] = True
# 2026.12.0b50: the water and the house fitted together: the store may hold a floor, and the water's resistance to it
SNAPSHOT["house_model.Params()"]["water_resistance"] = 0.0
# 28 Dec 2026: the live water correction, on top of the fitted loop
SNAPSHOT["house_model.Params()"]["water_shift"] = 0.0
next(n for n in _nums if n["key"] == "p_water_mass")["max"] = 50
_insert_before(_nums, "p_off_drop", _num("p_water_resistance", "Water loop model: resistance between the water and its store", 0, 10,
                                         0.001, "K/kW", 0.0, "mdi:heating-coil"))
# 1 Jan 2027: the backup heater as the plan's second heat source
SNAPSHOT["plan_types.Settings()"]["source_heater"] = False
_name, *_rest = SNAPSHOT["const.SWITCHES"]["control_heater"]
SNAPSHOT["const.SWITCHES"]["control_heater"] = (
    _name.replace("free only when the heat pump cannot keep up", "the plan uses it when that is worth its cost"), *_rest)
diffs = [d for k in SNAPSHOT for d in same(SNAPSHOT[k], now[k], k)]
assert not diffs, "\n".join(diffs)


def sig(fn, arg):
    return inspect.signature(fn).parameters[arg].default


ns = {**names, "sig": sig}
# step 7: the removed local fits' literals
for _k in [k for k in LIFTED if k.startswith(("fit.COP_", "fit.CT_", "fit.HZ_", "powermodel.", "fit.AIR_MIN_ON"))
           or k in ("fit.QMIN_TOL_KW", "live.PRESSURE_PER_HZ_KPA")]:
    del LIFTED[_k]
# step 7 write reduction: wider frequency bands, the hold kept over a wider range of the outlet
LIFTED["water_target.UP_BAND_MAX"] = 2.5
LIFTED["frequency_control.HZ_BAND"] = 2.5
LIFTED["(check_control.UP_BAND, check_control.DOWN_BAND)"] = (2.5, 2.5)
LIFTED["(frequency_control.HOLD_DOWN, frequency_control.HOLD_UP)"] = (1.15, 0.9)
# maps only: the capacity learning and fit, the frost zone (the fitted model holds the frost)
for _e in ("capacity.DHW_MAX_KW", "house_model.FROST_ZONE", "fit_run.CAP_FETCH_DAYS", "capacity.LEARN_TOL_HZ", "capacity.LEARN_MIN_BANDS",
           "capacity.FIT_MIN_HEAT_KW", "capacity.FIT_ABOVE_HZ", "capacity.SLOPE_MIN_TEMPS", "capacity.SLOPE_RANGE",
           "(sig(capacity.learn_steps, 'min_hours'), sig(capacity.learn_steps, 'floor_hz'), sig(capacity.learn_steps, 'keep_hz'))",
           "(sig(capacity.fit_capacity, 'min_hours'), sig(capacity.fit_capacity, 'tol_hz'))"):
    del LIFTED[_e]
LIFTED["defrost.IDLE_MIN_FLOW"] = 3.0               # one value with the flow sensor's zero (flow_zero.max_lpm)
diffs = [d for expr, v in LIFTED.items() for d in same(v, eval(expr.strip(), ns), expr.strip())]
assert not diffs, "\n".join(diffs)
print(f"values: {len(SNAPSHOT)} snapshot entries ({len(c.NUMBERS)} numbers, {len(c.SELECTS)} selects, "
      f"{len(c.SWITCHES)} switches, {len(c.TIMES)} times) and {len(LIFTED)} lifted literals unchanged")

# ---------------------------------------------------------------- 2. the parser
cfg = names["config"]
texts = [open(path, encoding="utf-8").read() for path in cfg.PATHS]
read = [cfg.parse(t) for t in texts]
assert not same(read, [cfg.parse(t) for t in texts]), "parser not deterministic"
assert not same({k: v for part in read for k, v in part.items()}, cfg.CFG), "not what was loaded"
# settings.yaml: only what a user can change; tuning.yaml: all the rest
assert all(k.startswith("settings_") for k in read[0]) and not any(k.startswith("settings_") for k in read[1])
try:
    import yaml
except ImportError:
    yaml = None
if yaml is not None:                       # PyYAML must read exactly the same
    for t, part in zip(texts, read):
        assert not same(yaml.safe_load(t), part), same(yaml.safe_load(t), part)

good = '''# comment
a:
  b: 1                # int
  c: -2.5
  d: 1.0e-9
  e: "x # not a comment: \\\\ \\" ok"
  f: [1, [2.0, 3], "s", true, null]
  g:
    - 1
    - "two"
  h:
    - k: 1
      m: false
    - k: 2
      m: true
'''
assert cfg.parse(good) == {"a": {"b": 1, "c": -2.5, "d": 1e-9, "e": 'x # not a comment: \\ " ok', "f": [1, [2.0, 3], "s", True, None],
                                 "g": [1, "two"], "h": [{"k": 1, "m": False}, {"k": 2, "m": True}]}}, cfg.parse(good)
bad = {"unquoted on": "a: on\n", "yes": "a: yes\n", "on as a key": "on: 1\n", "1e-9 without a dot": "a: 1e-9\n",
       "exponent without a sign": "a: 1.0e9\n", "a tab": "a:\n\tb: 1\n", "a tab in a value": "a: 1\t\n",
       "unquoted string": "a: hello\n", "leading zero": "a: 010\n", ".5": "a: .5\n", "+1": "a: +1\n",
       "anchor": "a: &x 1\n", "alias": "a: *x\n", "single quotes": "a: 'x'\n", "multi-line string": 'a: "x\n  y"\n',
       "block scalar": "a: |\n  x\n", "flow mapping": "a: {b: 1}\n", "duplicate key": "a: 1\na: 2\n",
       "odd indentation": "a:\n   b: 1\n", "True": "a: True\n", "tilde": "a: ~\n", "bad escape": 'a: "\\n"\n',
       "comment without a space": "a: 1# x\n"}
for what, t in bad.items():
    try:
        cfg.parse(t)
    except cfg.ConfigError as err:
        assert "line" in str(err), err
    else:
        raise AssertionError(f"accepted: {what}")
print(f"parser: deterministic, {len(bad)} unsupported inputs rejected")

# ---------------------------------------------------------------- 3. no dead entries
code = {os.path.relpath(os.path.join(d, f), PKG): open(os.path.join(d, f), encoding="utf-8").read()
        for d, _, fs in os.walk(PKG) for f in fs if f.endswith(".py") and f != "config.py"}
allcode = "\n".join(code.values())
used = lambda name: re.search(r'["\']%s["\']' % re.escape(name), allcode) is not None
dead = []
for sec, body in cfg.CFG.items():
    if not used(sec):
        dead.append(sec)
    if sec.startswith("settings_"):            # every entry is read by const.py; every field must be
        fields = {f for e in body.values() for f in e}
        dead += [f"{sec}.*.{f}" for f in sorted(fields) if not re.search(r'["\']%s["\']' % f, code["const.py"])]
        continue

    def walk(d, path):
        for k, v in d.items():
            if not used(k):
                dead.append(f"{path}.{k}")
            if isinstance(v, dict):
                walk(v, f"{path}.{k}")
    walk(body, sec)
assert not dead, f"settings.yaml / tuning.yaml entries no code reads: {dead}"
n_leaves = sum(1 for sec, body in cfg.CFG.items() if not sec.startswith("settings_")
               for v in body.values() for _ in (v.values() if isinstance(v, dict) else [v]))
print(f"entries: all {n_leaves} tunables and the setting fields are read by the code")
print("settings ok")
