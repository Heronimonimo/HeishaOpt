"""The pump's electricity and the off steps' (heatpump/pump_live.Pump, ADR-0010): no pump constants — the calibrated
curve (less the Electronics: it measures the whole unit), the user's duty when not steered, else the passive fit on the
history, else none (said so: pump_basis); the Electronics from the catalogue's P_SB; pump steering
refused without a calibration."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: F401  stand-in HA, the package as "wpo"
PM = importlib.import_module("wpo.heatpump.pump_live"); P = importlib.import_module("wpo.models.pump_model")
AX = importlib.import_module("wpo.models.aux_loads")
from test_pump import PTS
from parts_stub import flat



class C(PM.Pump):
    def __init__(self, curve, steer, base=96, supported=True):
        self.hass = self.entry = None
        self.settings = {}
        self.off_lpm = None                        # not learned yet: the usual flow
        super().__init__(flat(self))
        self.pump_curve, self.pump_base = curve, base
        self.settings = {"control_pump": steer, "pump_min_flow": 12.0}
        self._supported = supported

    def aux_loads(self):
        return AX.AuxLoads({"electronics_kw": 0.010} if self._supported else None)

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
# the heat pump slows its pump down with the compressor off (#164): the off steps at that flow, learned from the rows
FR = importlib.import_module("wpo.history.fit_run")
rows = ([{"lpm": 20.0, "f": 30.0, "fmax": 31.0}] * 40 + [{"lpm": 10.0, "f": 0.0, "fmax": 0.0}] * 30
        + [{"lpm": 0.0, "f": 0.0, "fmax": 0.0}] * 50                       # the pump stopped
        + [{"lpm": 19.0, "f": 5.0, "fmax": 30.0}] * 50                     # the compressor stopped within the slot
        + [{"lpm": 25.0, "f": 0.0, "fmax": 0.0, "dhw": 2.0}] * 50 + [{"lpm": 21.0}] * 50)
assert FR.usual_flows(rows, 15.0) == (20.0, 10.0) and FR.usual_flows(rows[:45], 15.0) == (20.0, None)
n.off_lpm = 10.0
assert abs(n.off_step_kw(False) - (0.010 + n.pump_passive.watts_at(10.0) / 1000)) < 1e-9
assert abs(n.off_step_kw(True) - 0.010) < 1e-9
o = C(cur, False); o.off_lpm = 13.0                                        # calibrated: the curve at that flow
assert abs(o.off_step_kw(False) - cur.watts_at_flow(13.0) / 1000.0) < 1e-9
assert o.off_step_kw(False) < o.standby_kw() + o.pump_kw_at(13.0) - 0.005          # less than at the user's duty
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
assert len(s.pump_flows()) > 1 and min(s.pump_flows()) >= 11.95
# calibrated with a Unit heater on (here 5 W besides the 10 W Electronics): taken off the measured watts too
hc = P.PumpCurve.from_dict({**cur.to_dict(), "aux_w": 15.0})
assert P.PumpCurve.from_dict(hc.to_dict()).aux_w == 15.0 and P.PumpCurve.from_dict(cur.to_dict()).aux_w is None
h = C(hc, False)
assert abs(h.pump_kw_at(12.0) - (cur.watts(96) / 1000.0 - 0.015)) < 1e-9
assert abs(h.pump_kw_at(12.0) - (u.pump_kw_at(12.0) - 0.005)) < 1e-9
h.settings["control_pump"] = True
assert abs(h.off_step_kw(False) - (0.010 + cur.watts(d_off) / 1000.0 - 0.015)) < 1e-9   # the Electronics + the pump
# an unsupported Model (no Auxiliary loads known): the fallback
f = C(None, False, supported=False)
assert abs(f.standby_kw() - PM.OFF_KW_STOPPED) < 1e-9 and abs(f.off_step_kw(False) - PM.OFF_KW_STOPPED) < 1e-9
print("pump power ok")
