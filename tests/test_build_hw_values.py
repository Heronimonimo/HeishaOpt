"""The model build's hardware values come from the Model files (ADR-0004, owner's rule of 11 Dec 2026: the Model file
is the single source): the J's current limit, maximum input, cooling table and fan, EN 14511 A2/W35 declaration,
KEYMARK corrections and the electronics level; no hardware dictionaries in the build code."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import build_maps as B
from tools.modelbuild.cycle_model import model as M

for name in ("PMAX", "COOL", "COOL_FAN", "ILIM_A", "CERT_A2W35", "KM_FIX"):
    assert not hasattr(M, name), f"cycle_model.model.{name}: a hardware table in code (move it to the Model file)"
assert not hasattr(B, "ELECTRONICS_KW")
assert [M.current_limit_a(m) for m in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5")] == [11.0, 15.0, 15.0]
assert M._hv("MDC05J3E5", "max_input_kw") == 2.59 and M.cert_a2w35("MDC09J3E5") == (7.45, 3.13)
assert len(M.cooling_points("MDC07J3E5")) == 12 and M.cooling_points("MDC05J3E5")[0] == (16, 7, 5180, 820)
assert abs(M.cool_fan_ratio("MDC05J3E5") - 650 / 520) < 1e-9 and M.cool_fan_ratio("NOPE") == 1.25
assert M.km_fix("MDC05J3E5", 2, 55) == 2.46 and M.km_fix("MDC05J3E5", 2, 35) is None and M.km_fix("MDC07J3E5", 2, 55) is None
assert M.current_limit_a("NOPE") is None and M.cert_a2w35("NOPE") is None and M.cooling_points("NOPE") == []
print("build hardware values from the Model files ok")

# ---- the Auxiliary loads (aux_loads.py, ADR-0010): from the Model and Series files and config/aux_loads.yaml
from tools.modelbuild import aux_loads as AUX
assert not hasattr(B, "electronics_kw") and not hasattr(M, "ELECTRONICS_KW")
assert AUX.standby_kw("MDC05J3E5") == 0.01 and AUX.standby_kw("WDG05LE5") == 0.009      # KEYMARK P_SB
try:
    AUX.standby_kw("NOPE")
    raise AssertionError("a Model without a file accepted")
except ValueError:
    pass
share = {c: round(AUX.pump_share_kw(c) * 1000) for c in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "MXC09J3E8",
                                                          "MXC12J9E8", "WDG05LE5", "WDG07LE5", "WDG09LE5")}
assert share == {"MDC05J3E5": 19, "MDC07J3E5": 36, "MDC09J3E5": 53, "MXC09J3E8": 56, "MXC12J9E8": 92,
                 "WDG05LE5": 26, "WDG07LE5": 39, "WDG09LE5": 45}, share                   # the ADR's table
assert AUX.pump_share_kw("MDC09J3E5", 12.9) < AUX.pump_share_kw("MDC09J3E5") / 4         # q³: half the flow, 1/8
# the vessel heater (J, TC; taken as on during KEYMARK, owner) below 3 C only; the L has none (its vessel is indoors)
assert AUX.keymark_heaters_kw("MDC05J3E5", -7) == 0.03 and AUX.keymark_heaters_kw("MDC05J3E5", 2) == 0.03
assert AUX.keymark_heaters_kw("MDC05J3E5", 7) == 0.0 and AUX.keymark_heaters_kw("WDG05LE5", -7) == 0.0
assert abs(AUX.keymark_aux_kw("MDC05J3E5", -7) - (0.01 + AUX.pump_share_kw("MDC05J3E5") + 0.03)) < 1e-12
h = AUX.header("MXC12J9E8")
assert h["electronics_kw"] == 0.009 and h["pump"]["motor_input_w"] == 173 and h["unit_heaters"]["crankcase"]["power_kw"] is None
assert h["unit_heaters"]["base_pan"]["modes"]["B"]["runs"] == "heating"
print("auxiliary loads ok")

# ---- the fit's KEYMARK points are cleaned of them; the 9J's average-climate W55 rows are left out (Model file)
M.OPT.clear(); M.OPT.update({'pmax': False, 'skip_low': False, 'dedupe': True})
pts = M.load_points(["MDC05J3E5", "MDC07J3E5", "MDC09J3E5"])
km = [x for x in pts if x["src"] in ("kmod", "kmin")]
assert km and all(abs(x["p_printed"] - x["p"] - x["aux_kw"]) < 1e-12 for x in km)
assert all(x["aux_kw"] == AUX.keymark_aux_kw(x["model"], x["ta"]) for x in km)
assert not [x for x in pts if x["model"] == "MDC09J3E5" and x.get("climate") == "average" and x.get("application") == "W55"]
assert all("p_clean" in x and x["p"] == x["p_printed"] for x in pts if x["src"] == "pan" and not x.get("rated") and not x.get("cert"))
print("KEYMARK points cleaned ok")

# the map's electricity is the Map electricity: no Electronics, whatever the Model
M.apply_series(M.series_of(["WDG05LE5"]))
B._init(os.path.join(ROOT, "tools/modelbuild/studies/params/svp3_l_a.json"), [])
import inspect
q9, e9 = B.point("WDG05LE5", 40.0, 2.0, 30.0, 85.0, 15.0)
assert q9 > 0 and e9 > 0 and list(inspect.signature(B.point).parameters) == ["model", "hz", "air", "ret", "rh", "lpm"]
assert inspect.signature(M.power).parameters["electronics_kw"].default is None                 # None: 0 kW added
print("map electricity ok")
