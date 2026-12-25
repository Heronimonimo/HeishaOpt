"""Tested EN 14511 points and the Electronics stand-in (ADR-0010 amendment, 17 Dec 2026): a Model no KEYMARK
certificate lists (the H monobloc 5/7/9 kW, the H split 7/9 kW) gets its tested points from hw/data/tested and a low-confidence standby stand-in;
a Model with a certificate keeps the certificate's P_SB; a Model with neither is still refused."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tools.modelbuild import core  # noqa: E402

HC = core.load_module("hardware_config")
from tools.modelbuild import aux_loads as AUX  # noqa: E402

models = HC.load_models()
for code in ("MDC05H3E5", "MDC07H3E5", "MDC09H3E5", "UD07HE5", "UD09HE5"):
    tp = models[code]["table_points"]
    tested = [s for s in tp["sources"] if s["kind"] == "tested"]
    pts = [p for p in tp["points"] if p["src"] == "tested"]
    assert len(tested) == 1 and len(pts) == 5, (code, len(tested), len(pts))
    assert sum(p["part_load"] for p in pts) == 1                        # the A2/W35 part-load declaration
    assert not any(p["outdoor_c"] == -15 or (p["water_c"] == 55 and p["outdoor_c"] < 7) for p in pts)   # factory values out
    s = tested[0]
    a7 = next(p for p in pts if (p["outdoor_c"], p["water_c"], p["part_load"]) == (7, 35, False))
    assert s["rated_w35_heat_kw"] == a7["heat_kw"] and s["rated_w55_heat_kw"] > 0
    assert AUX.standby_kw(code) == 0.012                                # the H generation's P_SB, a stand-in
    assert AUX.pump_share_kw(code) > 0
# 25 Dec 2026: the H splits 3/5 kW (every catalogue value differs from the table, so all are kept), the 3-phase split 9 kW,
# and the T-CAP H monobloc 16 kW (two part-load points of the BAFA list only; the catalogue's are the G generation's)
for code, n, part in (("UD03HE5", 7, 0), ("UD05HE5", 8, 1), ("UD09HE8", 5, 1), ("MXC16H9E8", 2, 2)):
    pts = [p for p in models[code]["table_points"]["points"] if p["src"] == "tested"]
    assert (len(pts), sum(p["part_load"] for p in pts)) == (n, part), (code, len(pts))
    assert AUX.standby_kw(code) == 0.012 and AUX.pump_share_kw(code) > 0
assert AUX.standby_kw("MDC05J3E5") == 0.01                              # a certificate's P_SB is unchanged

# the fit reads them as rated points (electricity fitted) at the fixed A7/W35 flow
from tools.modelbuild.cycle_model import model as M  # noqa: E402
CY = M.v9
p, _ = CY.read_model("MDC07H3E5")
t = [x for x in p if x.get("tested")]
assert len(t) == 5 and all(x["src"] == "kmod" for x in t)

assert HC.validate() == [], HC.validate()[:5]
# a Model with neither KEYMARK nor a stand-in is refused, not defaulted (since 25 Dec 2026 every Model has one of them)
no_sb = [c for c, mm in models.items() if mm.get("standby_power_w") is None
         and not any(s.get("kind") == "keymark" for s in (mm.get("table_points") or {}).get("sources") or [])]
assert no_sb == [], no_sb
_resolved = AUX.resolved
AUX.resolved = lambda c: {k: v for k, v in models[c].items() if k != "standby_power_w"}
try:
    AUX.standby_kw("MDC05H3E5")
    raise AssertionError("refused expected")
except ValueError as e:
    assert "refused, not defaulted" in str(e)
finally:
    AUX.resolved = _resolved
print("tested points ok")
