"""The Auxiliary loads and the current limit of a Model (tools/modelbuild/aux_loads.py, ADR-0010) come from its Model and
Series files (ADR-0004: the Model file is the single source)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import aux_loads as AUX
from tools.modelbuild.fitted import data

assert AUX.standby_kw("MDC05J3E5") == 0.01 and AUX.standby_kw("WDG05LE5") == 0.009      # KEYMARK P_SB
try:
    AUX.standby_kw("NOPE")
    raise AssertionError("a Model without a file accepted")
except ValueError:
    pass
share = {}                                              # W: the pump's part of the published electricity (EN 14511-3)
for code in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "MXC09J3E8", "MXC12J9E8", "WDG05LE5", "WDG07LE5", "WDG09LE5"):
    u = data.units()[code]
    share[code] = round(AUX.internal_pump_kw(u["rf"], u["rf"], u["dp"]) * 1000)
assert share == {"MDC05J3E5": 19, "MDC07J3E5": 36, "MDC09J3E5": 53, "MXC09J3E8": 56, "MXC12J9E8": 92,
                 "WDG05LE5": 26, "WDG07LE5": 39, "WDG09LE5": 45}, share                   # ADR-0010's table
u = data.units()["MDC09J3E5"]
assert AUX.internal_pump_kw(12.9, u["rf"], u["dp"]) < share["MDC09J3E5"] / 4000            # q³: half the flow, 1/8
h = AUX.heaters("MXC12J9E8")
assert h["crankcase"]["power_kw"] is None and h["base_pan"]["modes"]["B"]["runs"] == "heating"
assert AUX.current_limit(data.models()["MDC05J3E5"]) == 2.3742
print("auxiliary loads ok")
