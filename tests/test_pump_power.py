"""The pump's electricity and the off steps' (heatpump/pump_live.Pump, ADR-0010): no pump constants — the calibrated
curve (less the Electronics: it measures the whole unit), the user's duty when not steered, else the passive fit on the
history, else none (said so: pump_basis); the Electronics from the map header, else the manifest's P_SB; pump steering
refused without a calibration."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: F401  stand-in HA, the package as "wpo"
PM = importlib.import_module("wpo.heatpump.pump_live"); P = importlib.import_module("wpo.models.pump_model")
AX = importlib.import_module("wpo.models.aux_loads")
from test_pump import PTS
from parts_stub import flat

STANDBY = {"p_sb_kw": 0.010, "p_to_kw": 0.044, "p_off_kw": 0.002, "p_ck_kw": 0.010}


class C(PM.Pump):
    def __init__(self, curve, steer, base=96, standby=STANDBY):
        flat(self)
        self._pump_init()
        self.pump_curve, self.pump_base = curve, base
        self.settings = {"control_pump": steer, "pump_min_flow": 12.0}
        self._standby = standby

    def aux_loads(self):
        return AX.AuxLoads({"electronics_kw": 0.010} if self._standby else None)

    def manifest_entry(self):
        return {"standby": self._standby} if self._standby else {}

    def _usual_lpm(self):
        return 18.0


cur = P.PumpCurve.fit(PTS, 1.0)
# no calibration, no history fit: no pump counted, and said so; the Electronics 10 W (the header)
n = C(None, True)
assert n.pump_kw_at(18.0) == 0.0 and n.pump_kw_at(0.0) == 0.0 and n.pump_basis()["basis"] == "none"
assert abs(n.standby_kw() - 0.010) < 1e-9 and abs(n.off_step_kw(True) - 0.010) < 1e-9
assert abs(n.off_step_kw(False) - 0.010) < 1e-9 and not n.pump_steered()
# the passive fit on the history: its watts at the flow
n.pump_passive = AX.PassivePump(5.0, 16.0 / 25.0 ** 3, 40, 1.0, (10.0, 25.0))
assert abs(n.pump_kw_at(25.0) - 0.021) < 1e-9 and n.pump_basis()["basis"] == "history"
assert abs(n.off_step_kw(False) - (0.010 + n.pump_passive.watts_at(18.0) / 1000)) < 1e-9
assert AX.PassivePump.from_dict(n.pump_passive.to_dict()) == n.pump_passive
# calibrated, not steered: the user's duty whatever the flow asked
u = C(cur, False)
w96 = cur.watts(96) / 1000.0 - 0.010
assert abs(u.pump_kw_at(12.0) - w96) < 1e-9 and abs(u.pump_kw_at(25.0) - w96) < 1e-9
assert u.pump_flows() == ()
# calibrated and steered: the power at each flow, the off step at the lowest duty above the minimum flow
s = C(cur, True)
assert s.pump_steered() and s.pump_kw_at(25.0) > s.pump_kw_at(13.0) > 0
d_off = next(d for d in cur.duties() if cur.flow(d) >= 12.0)
assert abs(s.off_step_kw(False) - cur.watts(d_off) / 1000.0) < 1e-9
assert all(pk is not None and pk >= 0 for _, pk in s.pump_flows())
# calibrated below 3 C with anti-freeze on: the vessel heater (30 W) was in the measured watts too: taken off
hc = P.PumpCurve.from_dict({**cur.to_dict(), "aux_w": 40.0})
assert P.PumpCurve.from_dict(hc.to_dict()).aux_w == 40.0 and P.PumpCurve.from_dict(cur.to_dict()).aux_w is None
h = C(hc, False)
assert abs(h.pump_kw_at(12.0) - (cur.watts(96) / 1000.0 - 0.040)) < 1e-9
assert abs(h.pump_kw_at(12.0) - (u.pump_kw_at(12.0) - 0.030)) < 1e-9
h.settings["control_pump"] = True
assert abs(h.off_step_kw(False) - (0.010 + cur.watts(d_off) / 1000.0 - 0.040)) < 1e-9   # the Electronics + the pump
# a Model without KEYMARK standby: the settings' fallbacks
f = C(None, False, standby=None)
assert abs(f.standby_kw() - PM.OFF_KW_STOPPED) < 1e-9 and abs(f.off_step_kw(False) - PM.OFF_KW_STOPPED) < 1e-9
print("pump power ok")
