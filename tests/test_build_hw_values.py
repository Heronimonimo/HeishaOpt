"""The model build's hardware values come from the Model files (ADR-0004, owner's rule of 11 Dec 2026: the Model file
is the single source): the J's current limit, maximum input, cooling table and fan, EN 14511 A2/W35 declaration,
KEYMARK corrections and the electronics level; no hardware dictionaries in the build code."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import build_maps as B
from tools.modelbuild.simple import model as M

for name in ("PMAX", "COOL", "COOL_FAN", "ILIM_A", "CERT_A2W35", "KM_FIX"):
    assert not hasattr(M, name), f"simple.model.{name}: a hardware table in code (move it to the Model file)"
assert not hasattr(B, "ELECTRONICS_KW")
assert [M.current_limit_a(m) for m in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5")] == [11.0, 15.0, 15.0]
assert M._hv("MDC05J3E5", "max_input_kw") == 2.59 and M.cert_a2w35("MDC09J3E5") == (7.45, 3.13)
assert len(M.cooling_points("MDC07J3E5")) == 12 and M.cooling_points("MDC05J3E5")[0] == (16, 7, 5180, 820)
assert abs(M.cool_fan_ratio("MDC05J3E5") - 650 / 520) < 1e-9 and M.cool_fan_ratio("NOPE") == 1.25
assert M.km_fix("MDC05J3E5", 2, 55) == 2.46 and M.km_fix("MDC05J3E5", 2, 35) is None and M.km_fix("MDC07J3E5", 2, 55) is None
assert M.current_limit_a("NOPE") is None and M.cert_a2w35("NOPE") is None and M.cooling_points("NOPE") == []
mf = B.read_yaml(os.path.join(B.HW, "models", "MDC05J3E5.yaml"))
assert B.electronics_kw(mf) == 0.01                                   # KEYMARK P_SB 10 W
print("build hardware values from the Model files ok")

# the map's electricity holds the Model file's electronics level, the one its header records (not the fits' fixed term)
mfl = B.read_yaml(os.path.join(B.HW, "models", "WDG05LE5.yaml"))
assert B.electronics_kw(mfl) == 0.009 != M.ELECTRONICS_KW                 # KEYMARK P_SB 9 W
M.apply_series(M.series_of(["WDG05LE5"]))
B._init(os.path.join(ROOT, "tools/modelbuild/simple/params/svp3_l_a.json"), [])
q9, e9 = B.point("WDG05LE5", 40.0, 2.0, 30.0, 85.0, 15.0, 0.009)
q10, e10 = B.point("WDG05LE5", 40.0, 2.0, 30.0, 85.0, 15.0, M.ELECTRONICS_KW)
assert q9 > 0 and q9 == q10 and abs((e10 - e9) - (M.ELECTRONICS_KW - 0.009)) < 1e-9, (q9, e9, q10, e10)
print("map electronics level ok")
