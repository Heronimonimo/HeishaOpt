"""The T-CAP's subcooler with its bypass EEV (cycle_model: subcooler_present, a Series constant) and the parameter
groups of the model build (set_group: "name@group" shared by several Series, below the Series' own entries).
Without a subcooler (J, L) the cycle is bit-identical whatever the subcooler parameters are; with one and no bypass
it is bit-identical too; a bypass makes the suction gas wetter (less superheat), the discharge cooler and the heat
lower at the same frequency, more so in the cold; the suction mix is bounded."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
HC.register_all()

assert HC.validate() == [], HC.validate()
base = RF.defaults()
SC = {"subcooler_bypass_share": 0.15, "subcooler_bypass_cold_rise": 0.1, "subcooler_effectiveness": 0.6}

# J and L: no subcooler, the subcooler parameters change nothing (bit-identical)
for hw in ("J", "L", "WDG09LE5"):
    assert RF.for_hw(base, hw).get("subcooler_present", 0.0) == 0.0, hw
    for hz, t_air in ((30, 7.0), (55, -7.0)):
        a = RF.heating(RF.for_hw(base, hw), hz, 30.0, 15.0, t_air, 85.0)
        b = RF.heating(RF.for_hw({**base, **SC}, hw), hz, 30.0, 15.0, t_air, 85.0)
        assert a == b, (hw, hz, a, b)
print("no subcooler: bit-identical")

# the T-CAP: the subcooler is in its Series file
q0 = RF.for_hw({**base, "subcooler_bypass_share": 0.0, "subcooler_bypass_cold_rise": 0.0}, "TC")
assert q0["subcooler_present"] == 1
q_off = {**q0, "subcooler_present": 0.0}
for hz, t_air in ((30, 7.0), (55, -7.0)):
    assert RF.heating(q0, hz, 30.0, 15.0, t_air, 85.0) == RF.heating(q_off, hz, 30.0, 15.0, t_air, 85.0)
print("subcooler without bypass: bit-identical")

q1 = RF.for_hw({**base, **SC}, "TC")
assert abs(RF.subcooler_bypass(q1, 7.0) - 0.15) < 1e-12 and abs(RF.subcooler_bypass(q1, -3.0) - 0.25) < 1e-12
assert RF.subcooler_bypass(q1, -20.0) == 0.3                     # capped
for hz, t_air in ((30, 7.0), (55, -7.0)):
    a, b = RF.heating(q0, hz, 30.0, 15.0, t_air, 85.0), RF.heating(q1, hz, 30.0, 15.0, t_air, 85.0)
    assert b.t_dis < a.t_dis and b.heat_kw < a.heat_kw, (hz, t_air, a, b)
    print(f"{hz} Hz {t_air:+.0f} °C: heat {a.heat_kw:.3f} → {b.heat_kw:.3f} kW, discharge {a.t_dis:.1f} → {b.t_dis:.1f} °C")
d7 = RF.heating(q0, 30, 30.0, 15.0, 7.0, 85.0).heat_kw - RF.heating(q1, 30, 30.0, 15.0, 7.0, 85.0).heat_kw
dm7 = RF.heating(q0, 55, 30.0, 15.0, -7.0, 85.0).heat_kw - RF.heating(q1, 55, 30.0, 15.0, -7.0, 85.0).heat_kw
assert dm7 > d7 > 0                                                 # the cold rise: more bypass, more loss
print("bypass: wetter suction, cooler discharge, less heat; more in the cold")

# the suction mix: an effectiveness of 1 and a small bypass evaporates all of it (superheat stays ≥ 0)
qs = {**q1, "subcooler_bypass_share": 0.02, "subcooler_bypass_cold_rise": 0.0, "subcooler_effectiveness": 1.0}
RF.use_fluid("R32")
sh = RF._subcooler_sh(qs, 5.0, -5.0, 30.0, 7.0)
assert 0.0 <= sh < 5.0, sh
assert RF._subcooler_sh({**qs, "subcooler_bypass_share": 0.1, "subcooler_effectiveness": 0.0}, 5.0, -5.0, 30.0, 7.0) < 0.0   # no exchange: wet
print("suction mix ok")

# parameter groups: "name@group" between the shared value and the Series' own; a Series outside keeps the shared
p = {**base, "compressor_efficiency": 0.7, "compressor_efficiency@JD": 0.8, "compressor_efficiency@L": 0.85}
RF.set_group("TC", "JD"); RF.set_group("L", "JD")
try:
    assert RF.for_hw(p, "TC")["compressor_efficiency"] == 0.8
    assert RF.for_hw(p, "L")["compressor_efficiency"] == 0.85           # the Series' own entry wins
    assert RF.for_hw(p, "WDG09LE5")["compressor_efficiency"] == 0.85    # a Model of L: its Series' group and entry
    assert RF.for_hw(p, "J")["compressor_efficiency"] == 0.7
    p2 = {**p}; del p2["compressor_efficiency@L"]
    assert RF.for_hw(p2, "WDG09LE5")["compressor_efficiency"] == 0.8
finally:
    RF.set_group("TC", None); RF.set_group("L", None)
assert RF.for_hw(p, "TC")["compressor_efficiency"] == 0.7
print("parameter groups ok")

# the volumetric pin (ADR-0002): with pin_volumetric_to_rated the leak share follows from the datasheet's
# volumetric efficiency at P-JIS (J 0.857, T-CAP 0.89), whatever the fitted leak; off: the fitted leak as before
import math
for hw, target in (("J", 0.857), ("TC", 0.89)):
    for kv, klx in ((0.03, 1.0), (0.05, 0.6)):
        pp = {**base, "volumetric_loss": kv, "compressor_leakage_speed_exponent": klx, "compressor_leakage_share": 0.3,
              "pin_volumetric_to_rated": 1.0}
        q = RF.for_hw(pp, hw)
        ve, _ = RF.comp_eff(q, RF.RATED["rps"], RF.RATED["te"], RF.RATED["tc"], 15.0)
        assert abs(ve - target) < 1e-9, (hw, kv, klx, ve)
    assert RF.for_hw({**base, "compressor_leakage_share": 0.3}, hw)["compressor_leakage_share"] == 0.3
assert RF.for_hw({**base, "pin_volumetric_to_rated": 1.0, "compressor_leakage_share": 0.3}, "L")["compressor_leakage_share"] == 0.3
print("volumetric pin ok")
# a volumetric loss that alone is below the rated value: no leak (never a negative one)
assert RF.for_hw({**base, "volumetric_loss": 0.1, "pin_volumetric_to_rated": 1.0}, "J")["compressor_leakage_share"] == 0.0
print("volumetric pin clamp ok")

# the optional parameters are pinned in the table (the integration's local fits never free them; a fit round does)
assert all(RF.PARAMS[k][1] == RF.PARAMS[k][2] for k in RF.OPTIONAL_PARAMS)
print("optional parameters pinned")
