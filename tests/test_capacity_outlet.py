"""The plan's maximum heat per step (plan/step_limits.py): the unit's heat at the frequency limit with the outlet
the emitters need for that heat at the room the plan aims for, not at flow_max (11 Dec 2026: the plan reached its
heat cap at 32 Hz while the limit was 34 Hz, the cap having been read with the outlet at the warmest allowed)."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
F = importlib.import_module("wpo.history.fit_run")
M = importlib.import_module("wpo.models.house_model")
opt = importlib.import_module("wpo.plan.optimizer")
LIM = importlib.import_module("wpo.plan.step_limits")
from parts_stub import flat


class Unit:                                     # heat: 0.15 kW/Hz, 0.06 kW less per K of outlet above 25 °C
    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        return 0.15 * hz - 0.06 * ((flow if flow is not None else 35.0) - 25.0) + 0.0 * air

    def qmin(self, air, flow=None, reading=None, rh=None):
        return self.heat(18.0, air, flow)


p = M.Params()
p.unit, p.emitter_u, p.emitter_n, p.loop_dt = Unit(), 0.35, 1.2, []
F.plan_limit = lambda fs, reading: 34.0          # the frequency limit at every reading


class C:
    _set_frequency_limits = F.LocalFit._set_frequency_limits
    _set_readings, _alt_boost = F.LocalFit._set_readings, F.LocalFit._alt_boost
    sources = {"outdoor_hp": "sensor.hp_out"}

    def freq_steps(self):
        return [1]

    def params(self):
        return p


st = opt.Step(ts=0.0, dt_h=0.25, price=0.3, t_out=6.0, wind=15.0, irr=0.0, target=20.5, tmin=20.0, tmax=21.0)
flat(C())._set_frequency_limits([st])
st = LIM.with_limits(p, opt.Settings(flow_max=45.0), [st])[0]
room = 21.0
f = M.flow_for(p, st.qmax, room)
assert abs(st.qmax - Unit().heat(34.0, 6.0, f)) < 0.01, (st.qmax, f)            # consistent: heat at the limit at its outlet
assert st.qmax > Unit().heat(34.0, 6.0, 45.0) + 0.3, st.qmax                     # above the cap at flow_max
assert st.hz_lim == 34.0
# an outlet above flow_max is taken at flow_max
st2 = opt.Step(ts=0.0, dt_h=0.25, price=0.3, t_out=6.0, wind=15.0, irr=0.0, target=20.5, tmin=20.0, tmax=21.0)
flat(C())._set_frequency_limits([st2])
st2 = LIM.with_limits(p, opt.Settings(flow_max=26.0), [st2])[0]
assert abs(st2.qmax - Unit().heat(34.0, 6.0, 26.0)) < 1e-6, st2.qmax
print(f"capacity at the needed outlet ok: {st.qmax:.2f} kW at {f:.1f} °C (at flow_max {Unit().heat(34.0, 6.0, 45.0):.2f})")
