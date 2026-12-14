"""The plan's frequency limits per step go by the heat pump's own outdoor reading expected in that step (owner, 14 Dec
2026: "the forecasted outdoor sensor temperature including offset or alternative sensor sets the frequency limit per
plan period"), not by the forecast air itself; the map's heat stays at the air (t_out). Reading, alternative sensor
off: forecast + model.local_air (learned from the heat pump's own reading); on: T + offset + slope·T (live.alt_expect)."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
F = importlib.import_module("wpo.history.fit_run")
M = importlib.import_module("wpo.models.house_model")
opt = importlib.import_module("wpo.plan.optimizer")
cap = importlib.import_module("wpo.models.capacity")
from parts_stub import flat
from unit_fixture import DefaultUnit

STEPS = [(-5, 50.0), (2, 40.0), (None, 30.0)]      # reading <= -5: 50 Hz, <= 2: 40 Hz, warmer: 30 Hz


class Unit:                                        # heat 0.15 kW/Hz at any air and outlet
    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        return 0.15 * hz


def stub(p, alt=False):
    class C:
        _set_capacity = F.LocalFit._set_capacity
        _set_readings = F.LocalFit._set_readings
        sources = {F.SRC_OUT_HP: "sensor.hp_out", **({F.SRC_ALT: "switch.alt"} if alt else {})}
        settings = {"flow_max": 45.0, "flow_min": 22.0}

        def freq_steps(self):
            return STEPS

        def params(self):
            return p

        def alt_expect(self, t):                   # live.alt_expect: T − 6 − 0.16·T
            return cap.alt_reading(t, -6.0, -0.16)
    return flat(C())


def step(t_out=4.0):
    return opt.Step(ts=0.0, dt_h=0.25, price=0.3, t_out=t_out, wind=M.WIND_REF, irr=0.0, target=20.5, tmin=20.0, tmax=21.0)


def params(offset=0.0):
    p = M.Params()
    p.unit, p.emitter_u, p.emitter_n, p.loop_dt = Unit(), 0.0, 1.2, []
    p.air_offset = offset
    return p


# 1. no local shift: the reading is the forecast, the limit as before (4 °C + 0.5 margin -> warmest step, 30 Hz)
st = step()
stub(params(0.0))._set_capacity([st])
assert st.t_reading == 4.0 and st.t_reading_alt is None, (st.t_reading, st.t_reading_alt)
assert st.hz_lim == 30.0 and abs(st.qmax - 0.15 * 30) < 1e-9 and st.qmax_off is None, (st.hz_lim, st.qmax)

# 2. the heat pump's reading 5 K below the forecast: it sees −1 °C, so the 40 Hz step (the plan counts on it)
st = step()
stub(params(-5.0))._set_capacity([st])
assert st.t_reading == -1.0 and st.hz_lim == 40.0 and abs(st.qmax - 0.15 * 40) < 1e-9, (st.t_reading, st.hz_lim)
# ... and 3 K above: still the warmest step
st = step(1.0)
stub(params(3.0))._set_capacity([st])
assert st.t_reading == 4.0 and st.hz_lim == 30.0, (st.t_reading, st.hz_lim)

# 3. the alternative sensor: off the shifted reading, on its own reading; qmax_off from the reading without it
st = step()
stub(params(0.0), alt=True)._set_capacity([st])
assert abs(st.t_reading_alt - (4.0 - 6.0 - 0.64)) < 1e-9, st.t_reading_alt
assert st.hz_lim_off == 30.0 and st.hz_lim == 40.0, (st.hz_lim_off, st.hz_lim)
assert abs(st.qmax_off - 4.5) < 1e-9 and abs(st.qmax - 6.0) < 1e-9 and opt.alt_needed(opt.Settings(), st, 5.0) is True
st = step()                                         # with the shift the reading off is already in the 40 Hz step
stub(params(-5.0), alt=True)._set_capacity([st])
assert st.hz_lim_off == 40.0 and st.qmax_off == st.qmax and opt.alt_needed(opt.Settings(), st, 5.0) is False

# 4. the fallback without learned steps (qmax_at / qmin_at): the limit rows at the reading, the heat at the air
rows = [{"outdoor_c": -5, "min_hz": 16, "min_stable_hz": 24, "max_hz": 60},
        {"outdoor_c": 2, "min_hz": 16, "min_stable_hz": 20, "max_hz": 50},
        {"outdoor_c": 20, "min_hz": 16, "min_stable_hz": 18, "max_hz": 40}]
u = DefaultUnit(limits=rows)
p = params(0.0)
p.unit = u
s = opt.Settings(flow_max=45)
for t_out, rd in ((4.0, -3.0), (4.0, 3.0), (-3.0, 4.0)):
    st = step(t_out)
    st.t_reading = rd
    want_max = u.heat(u.max_hz(rd), t_out, 45.0)
    want_min = max(M.QMIN_FLOOR_KW, u.heat(u.min_hz(rd), t_out))
    assert abs(opt.qmax_step(p, s, st) - max(want_min, want_max)) < 1e-9, (t_out, rd)
    assert abs(opt._actions(p, s, st)[1] - want_min) < 1e-9, (t_out, rd, opt._actions(p, s, st))
    assert abs(M.qmin_at(p, t_out, None, None, rd) - want_min) < 1e-9
    assert abs(M.qmax(p, t_out, 45.0, rd) - max(want_min, want_max)) < 1e-9
# the reading colder than the air: a higher maximum and minimum than at the air
st = step(4.0)
st.t_reading = -3.0
assert opt.qmax_step(p, s, st) > opt.qmax_at(p, s, 4.0) and opt._actions(p, s, st)[1] > M.qmin_at(p, 4.0)
# no reading (None) or a reading equal to the air: identical to before
for t_out in (-8.0, 0.0, 4.0, 12.0):
    st = step(t_out)
    a = opt.qmax_step(p, s, st)
    st.t_reading = t_out
    assert opt.qmax_step(p, s, st) == a == opt.qmax_at(p, s, t_out)
    assert opt._actions(p, s, st) == opt._actions(p, s, step(t_out))
print("plan limits at the expected heat-pump reading ok")
