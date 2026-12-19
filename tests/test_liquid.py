"""The heating liquid (history/liquid.py, models/physics.py glycol): the glycol table, the liquid factor on every flow × ΔT
(the live heat, a heat meter's computed heat, the water's rise in the plan), water or glycol from the setting or HeishaMon
TOP107, the factor's changes kept and the own house heat recorded before a change brought to the factor now, and TOP107
discovered from HeishaMon."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
PH = importlib.import_module("wpo.models.physics")
LQ = importlib.import_module("wpo.history.liquid")
DF = importlib.import_module("wpo.models.defrost")
HM = importlib.import_module("wpo.history.heat_meter")
HC = importlib.import_module("wpo.models.heat_curve")
D = importlib.import_module("wpo.ha.discovery")

close = lambda a, b, tol=1e-9: abs(a - b) <= tol

# the glycol table: water at 0 %, 30 % about 5 % less heat per litre, linear between the points, clamped at the ends
assert PH.glycol_ratio(0) == 1.0 and close(PH.glycol_ratio(30), 0.95) and close(PH.glycol_ratio(25), 0.96)
assert close(PH.glycol_ratio(-5), 1.0) and close(PH.glycol_ratio(80), PH.glycol_ratio(60))
assert all(PH.glycol_ratio(p) > PH.glycol_ratio(p + 10) for p in range(0, 60, 10))

# water or glycol: the setting first, auto from HeishaMon's reading (any case), else water
assert LQ.kind_from("water", "Glycol") == ("water", "setting") and LQ.kind_from("glycol", None) == ("glycol", "setting")
assert LQ.kind_from("auto", "Glycol") == ("glycol", "heishamon") and LQ.kind_from(None, "water") == ("water", "heishamon")
assert LQ.kind_from("auto", "unavailable") == ("water", "default") and LQ.kind_from("auto", None) == ("water", "default")

# the factor on every flow × ΔT
heat_w = DF.heat_power_kw(12.0, 35.0, 30.0)
meter_w = HM.heat_kw(12.0, 35.0, 30.0)
lq = LQ.Liquid()
assert lq.k == 1.0 and lq.info()["kind"] == "water"
assert lq.apply(1000.0, "auto", 30, "Water") == 1.0 and not lq.changes      # water from the start: no change noted
k = lq.apply(2000.0, "auto", 30, "Glycol")
assert close(k, 0.95) and lq.changes == [(2000.0, k)] and PH.liquid_k() == k and close(PH.cw(), PH.CW * k)
assert close(DF.heat_power_kw(12.0, 35.0, 30.0), heat_w * k) and close(HM.heat_kw(12.0, 35.0, 30.0), meter_w * k)
assert close(meter_w, heat_w)                           # the meter's computed heat and the live heat: one formula
info = lq.info()
assert info["kind"] == "glycol" and info["from"] == "heishamon" and info["glycol_pct"] == 30.0 and info["since"] == 2000.0
lq.apply(2100.0, "auto", 30, "Glycol")
assert len(lq.changes) == 1                             # the same factor: no new change

# the own house heat (q_house) recorded before the change: water's value, brought to glycol's; after it left alone;
# HeishaMon's own heat (no q_house) left alone
rows = [{"ts": 1500.0, "q": 2.0, "q_house": True}, {"ts": 2500.0, "q": 2.0, "q_house": True},
        {"ts": 1500.0, "q": 2.0}, {"ts": 1600.0, "q": None, "q_house": True}]
assert lq.rescale_rows(rows) == 1
assert close(rows[0]["q"], 2.0 * k) and rows[1]["q"] == 2.0 and rows[2]["q"] == 2.0 and rows[3]["q"] is None

# a second change (40 %): each row by the factor of its own time
k40 = lq.apply(3000.0, "glycol", 40, None)
assert close(k40, 0.92) and lq.info()["from"] == "setting"
rows = [{"ts": 1500.0, "q": 1.0, "q_house": True}, {"ts": 2500.0, "q": 1.0, "q_house": True},
        {"ts": 3500.0, "q": 1.0, "q_house": True}]
lq.rescale_rows(rows)
assert close(rows[0]["q"], k40) and close(rows[1]["q"], k40 / k) and rows[2]["q"] == 1.0

# stored and loaded (the coordinator's store): the factor is set again at the start
d = lq.to_dict()
PH.set_liquid(1.0)
lq2 = LQ.Liquid(); lq2.load(d)
assert lq2.changes == lq.changes and close(PH.liquid_k(), k40)
lq2.load("rubbish")
assert lq2.changes == [] and PH.liquid_k() == 1.0

# the plan's water rise for a heat: larger with glycol (heat_curve: q / (cw · flow))
PH.set_liquid(1.0)
src = open(os.path.join(PKG, "models", "heat_curve.py"), encoding="utf-8").read()
assert "q / (cw() * lpm)" in src and "CW *" not in src
PH.set_liquid(1.0)

# TOP107 discovered from HeishaMon (by topic id or by name), a sensor or a select
E = D.Ent
src, notes = D.discover([E("sensor.aquarea_liquid_type", "aquarea", "entry-TOP107")])
assert src.get("liquid_type") == "sensor.aquarea_liquid_type", src
src, _ = D.discover([E("select.panasonic_heat_pump_main_liquid_type", "aquarea", "x1")])
assert src.get("liquid_type") == "select.panasonic_heat_pump_main_liquid_type", src
src, notes = D.discover([])
assert "liquid_type" not in src and notes["liquid_type"] == "not found in HeishaMon", notes
print("liquid ok")
