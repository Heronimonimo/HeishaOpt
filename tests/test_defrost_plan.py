"""The plan's defrost cost for the clean-coil (series) model: the rate by weather, the heat pump's part, the heater part
only when the heater may run and the manual's condition holds, and the unit's own rate level."""
import importlib, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "modelbuild", "hw")]; sys.modules["wpo"] = pkg
DP = importlib.import_module("wpo.defrost_plan")

# the rate: highest around 0 °C, humid air more, almost none above 6 °C; linear between bands, flat beyond the ends
assert DP.rate("J", 0.0, 95) > DP.rate("J", 0.0, 70) > DP.rate("J", 6.0, 95)
assert abs(DP.rate("J", 1.0, 95) - 0.87) < 1e-9 and abs(DP.rate("J", 2.0, 95) - 0.5 * (0.87 + 0.31)) < 1e-9
assert DP.rate("J", -30, 95) == DP.rate("J", -7, 95) and DP.rate("J", 30, 95) == DP.rate("J", 11, 95)
assert DP.rate("J", 1.0, None) == DP.rate("J", 1.0, 85) and DP.rate("X", 0, 90) == 0.0
for s in DP.RATE:
    for hb in DP.RH_BANDS:
        assert len(DP.RATE[s][hb]) == len(DP.AIR_CENTERS)

# the heat pump's part; the heater part only when enabled, below its switch-on temperature and the manual's condition
hp, h = DP.kwh_per_run_hour("J", 1.0, 95)
assert abs(hp - 0.87 * DP.HP_KWH["J"]) < 1e-9 and h == 0.0
off = DP.HeaterSetting(enabled=False, on_below=5.0)
on = DP.HeaterSetting(enabled=True, on_below=5.0, kw=3.0)
assert DP.kwh_per_run_hour("J", 1.0, 95, heater=off, inlet=25.0)[1] == 0.0
assert DP.kwh_per_run_hour("J", 1.0, 95, heater=on, inlet=25.0)[1] > 0            # inlet < 27 °C: the J deice heater
assert DP.kwh_per_run_hour("J", 1.0, 95, heater=on, inlet=30.0, outlet=34.0)[1] == 0.0   # warm water: no heater
assert DP.kwh_per_run_hour("J", 6.0, 95, heater=DP.HeaterSetting(True, 5.0), inlet=25.0)[1] == 0.0  # above switch-on
six = DP.kwh_per_run_hour("J", 1.0, 95, heater=DP.HeaterSetting(True, 5.0, kw=6.0), inlet=25.0)[1]
assert abs(six - 2 * DP.kwh_per_run_hour("J", 1.0, 95, heater=on, inlet=25.0)[1]) < 1e-12
assert DP.heater_condition("L", 30, 30, -5, 15) is False and DP.heater_condition("L", 30, 6, -5, 15) is True
assert DP.heater_condition("TC", 30, 8, 0, 15) is True and DP.heater_condition("TC", 30, 8, 0, 25) is False
# the level scales the whole term
assert abs(DP.kwh_per_run_hour("J", 1.0, 95, level=0.5)[0] - 0.5 * hp) < 1e-12

# the unit's level: 1 with nothing counted yet, then towards its own rate (here half the series')
L = DP.DefrostLevel("J")
assert L.level == 1.0
random.seed(3)
exp = 0.0
for k in range(200 * 60):                               # 200 running hours at 0 °C, 92 %: a defrost at half the rate
    L.run_minutes(1.0, 0.0, 92)
    exp += DP.rate("J", 0.0, 92) / 60
    if random.random() < 0.5 * DP.rate("J", 0.0, 92) / 60:
        L.defrost()
print(f"level after 200 h: {L.level:.2f} (true 0.5), {L.counted} defrosts counted, {exp:.0f} expected")
assert 0.4 < L.level < 0.65
print("defrost plan ok")
