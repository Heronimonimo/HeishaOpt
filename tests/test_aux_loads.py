"""The Auxiliary loads at runtime (models/aux_loads.py, ADR-0010): the Unit heaters by outdoor temperature, compressor
and HeishaMon setting (TOP109 Anti_Freeze_Mode, TOP114 External_Pad_Heater), a null power never counted as zero, and
the passive pump fit on 5-minute rows (pump running, compressor off, the Electronics and the vessel heater out)."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
AX = importlib.import_module("wpo.models.aux_loads")

TC = {"electronics_kw": 0.009, "unit_heaters": {
    "expansion_vessel": {"power_kw": 0.03, "on_below_c": 3, "off_above_c": 4, "runs": "always", "enabled_by": "TOP109"},
    "base_pan": {"power_kw": None, "enabled_by": "TOP114", "modes": {
        "A": {"on_below_c": 3, "off_above_c": 6, "runs": "defrost"},
        "B": {"on_below_c": 5, "off_above_c": 7, "runs": "heating"}}},
    "crankcase": {"power_kw": None, "on_below_c": 4, "off_above_c": 6, "runs": "compressor_off"}}}

# the vessel heater: below 3 C, compressor on or off, while TOP109 is on; not read: counted and said
a = AX.AuxLoads(TC, "on", "0")
assert a.heaters_kw(2.0, True).kw == 0.03 and a.heaters_kw(2.0, False).kw == 0.03 and a.heaters_kw(3.5, True).kw == 0.0
assert AX.AuxLoads(TC, "off", "0").heaters_kw(-5.0, True).kw == 0.0
u = AX.AuxLoads(TC, None, "0").heaters_kw(-5.0, True)
assert u.kw == 0.03 and u.assumed and "TOP109" in u.assumed[0]
# the crankcase heater: compressor off below 4 C, power unknown: missing, not zero
off = a.heaters_kw(0.0, False)
assert off.kw == 0.03 and off.missing == ["crankcase"]
assert a.heaters_kw(0.0, True).missing == []                                   # the pad heater disabled
# the base pan: type B heats below 5 C with the compressor running; type A around defrosts; not read: missing
assert AX.AuxLoads(TC, "on", "2").heaters_kw(4.0, True).missing == ["base_pan"]
assert AX.AuxLoads(TC, "on", "2").heaters_kw(6.0, True).missing == []
assert AX.AuxLoads(TC, "on", "1").heaters_kw(2.0, True).missing == ["base_pan"]
assert AX.AuxLoads(TC, "on", None).heaters_kw(4.5, True).missing == ["base_pan (TOP114 not read)"]
assert AX.AuxLoads(TC, "on", None).heaters_kw(8.0, True).missing == []
assert AX.pad_mode("Type-B") == "B" and AX.pad_mode("Disabled") == "off" and AX.pad_mode("x") is None
assert AX.anti_freeze("on") is True and AX.anti_freeze("0") is False and AX.anti_freeze(None) is None
# no map: nothing counted
assert AX.AuxLoads(None).heaters_kw(-10.0, True).kw == 0.0 and AX.AuxLoads(None).electronics_kw == 0.0
info = a.info(2.0)
assert info["now"]["running_kw"] == 0.03 and info["now"]["missing"] == ["crankcase"]
print("unit heaters ok")

# the passive pump fit: watts = 5 + 16·(lpm/25)³ (the measured 5J pump) on rows with the compressor off
J = {"electronics_kw": 0.010, "unit_heaters": {"expansion_vessel": TC["unit_heaters"]["expansion_vessel"]}}
aj = AX.AuxLoads(J, "on", None)
rows = []
for i in range(30):
    lpm = 10.0 + i * 0.5
    out = 0.0 if i % 2 else 8.0                                                # the vessel heater on in half of them
    w = 5.0 + 16.0 * (lpm / 25.0) ** 3
    pel = (w + 10.0 + (30.0 if out < 3 else 0.0)) / 1000.0
    rows.append({"pel": pel, "lpm": lpm, "fmax": 0.0, "dhw": 0.0, "out": out})
rows += [{"pel": 1.2, "lpm": 15.0, "fmax": 40.0, "dhw": 0.0, "out": 5.0},     # compressor running: out
         {"pel": 0.5, "lpm": 15.0, "fmax": 0.0, "dhw": 2.0, "out": 5.0},      # hot water: out
         {"pel": 0.02, "lpm": 0.0, "fmax": 0.0, "dhw": 0.0, "out": 5.0}]      # pump off: out
f = AX.fit_passive_pump(rows, aj, 1.0)
assert f is not None and f.n == 30 and abs(f.p0_w - 5.0) < 0.01 and abs(f.watts_at(25.0) - 21.0) < 0.01, f
assert f.rmse_w < 0.01 and f.lpm_range == (10.0, 24.5)
assert AX.fit_passive_pump(rows[:5], aj) is None                               # too few rows: no fit
one = [{"pel": 0.032, "lpm": 15.0, "fmax": 0.0, "dhw": 0.0, "out": 8.0}] * 20  # one flow: the median, no slope
g = AX.fit_passive_pump(one, aj)
assert g.k_w == 0.0 and abs(g.p0_w - 22.0) < 1e-6
print("passive pump fit ok")
