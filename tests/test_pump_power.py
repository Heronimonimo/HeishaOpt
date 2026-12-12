"""The pump's electricity and the off steps' (heatpump/pump_live.Pump, 11 Dec): no pump constants — the calibrated curve
(less standby: it measures the whole unit), the user's duty when not steered, the Model's KEYMARK declaration without
a calibration; standby from the manifest's P_SB; pump steering refused without a calibration."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: F401  stand-in HA, the package as "wpo"
PM = importlib.import_module("wpo.heatpump.pump_live"); P = importlib.import_module("wpo.models.pump_model")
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

    def manifest_entry(self):
        return {"standby": self._standby} if self._standby else {}

    def _usual_lpm(self):
        return 18.0


cur = P.PumpCurve.fit(PTS, 1.0)
# no calibration: KEYMARK thermostat-off − standby (34 W), standby 10 W
n = C(None, True)
assert abs(n.pump_kw_at(18.0) - 0.034) < 1e-9 and n.pump_kw_at(0.0) == 0.0
assert abs(n.standby_kw() - 0.010) < 1e-9 and abs(n.off_step_kw(True) - 0.010) < 1e-9
assert abs(n.off_step_kw(False) - 0.044) < 1e-9 and not n.pump_steered()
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
# a Model without KEYMARK standby: the settings' fallbacks
f = C(None, False, standby=None)
assert abs(f.standby_kw() - PM.OFF_KW_STOPPED) < 1e-9 and abs(f.off_step_kw(False) - PM.OFF_KW) < 1e-9
print("pump power ok")
