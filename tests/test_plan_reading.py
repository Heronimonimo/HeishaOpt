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
opt = importlib.import_module("wpo.plan.optimizer"); SP = importlib.import_module("wpo.plan.step_physics")
LIM = importlib.import_module("wpo.plan.step_limits")
cap = importlib.import_module("wpo.models.capacity")
FLM = importlib.import_module("wpo.models.frequency_limits")
from parts_stub import flat
from unit_fixture import DefaultUnit

STEPS = [(-5, 50.0), (2, 40.0), (None, 30.0)]      # reading <= -5: 50 Hz, <= 2: 40 Hz, warmer: 30 Hz


class Unit:                                        # heat 0.15 kW/Hz at any air and outlet
    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        return 0.15 * hz + 0.0 * air

    def qmin(self, air, flow=None, reading=None, rh=None):
        return self.heat(18.0, air)


def stub(p, alt=False, boost=True):
    class C:
        _set_frequency_limits = F.LocalFit._set_frequency_limits
        _set_readings, _alt_boost = F.LocalFit._set_readings, F.LocalFit._alt_boost
        sources = {F.SRC_OUT_HP: "sensor.hp_out", **({F.SRC_ALT: "switch.alt"} if alt else {})}

        def freq_steps(self):
            return STEPS

        def params(self):
            return p

        def alt_boost(self):                       # live.alt_boost: the sensor reads with an offset
            return boost

        def alt_expect(self, t):                   # live.alt_expect: T − 6 − 0.16·T
            return cap.alt_reading(t, -6.0, -0.16)
    return flat(C())


def limited(st, p, **kw):
    """The step with the frequency limits the coordinator gives it and the heat the plan looks up at them."""
    stub(p, **kw)._set_frequency_limits([st])
    return LIM.with_limits(p, opt.Settings(flow_max=45.0), [st])[0]


def step(t_out=4.0):
    return opt.Step(ts=0.0, dt_h=0.25, price=0.3, t_out=t_out, wind=M.WIND_REF, irr=0.0, target=20.5, tmin=20.0, tmax=21.0)


def params(offset=0.0):
    p = M.Params()
    p.unit, p.emitter_u, p.emitter_n, p.loop_dt = Unit(), 0.0, 1.2, []
    p.air_offset = offset
    return p


# 1. no local shift: the reading is the forecast, the limit as before (4 °C + 0.5 margin -> warmest step, 30 Hz)
st = step()
st = limited(st, params(0.0))
assert st.t_reading == 4.0 and st.t_reading_alt is None, (st.t_reading, st.t_reading_alt)
assert st.hz_lim == 30.0 and abs(st.qmax - 0.15 * 30) < 1e-9 and st.qmax_off is None, (st.hz_lim, st.qmax)

# 2. the heat pump's reading 5 K below the forecast: it sees −1 °C, so the 40 Hz step (the plan counts on it)
st = step()
st = limited(st, params(-5.0))
assert st.t_reading == -1.0 and st.hz_lim == 40.0 and abs(st.qmax - 0.15 * 40) < 1e-9, (st.t_reading, st.hz_lim)
# ... and 3 K above: still the warmest step
st = step(1.0)
st = limited(st, params(3.0))
assert st.t_reading == 4.0 and st.hz_lim == 30.0, (st.t_reading, st.hz_lim)

# 3. the alternative sensor: off the shifted reading, on its own reading; qmax_off from the reading without it
st = step()
st = limited(st, params(0.0), alt=True)
assert abs(st.t_reading_alt - (4.0 - 6.0 - 0.64)) < 1e-9, st.t_reading_alt
assert st.hz_lim_off == 30.0 and st.hz_lim == 40.0, (st.hz_lim_off, st.hz_lim)
assert abs(st.qmax_off - 4.5) < 1e-9 and abs(st.qmax - 6.0) < 1e-9 and SP.alt_needed(opt.Settings(), st, 5.0) is True
st = step()                                         # a normal outdoor sensor (no offset seen, #118): nothing to gain
st = limited(st, params(0.0), alt=True, boost=False)
assert st.t_reading_alt is None and st.hz_lim == 30.0 and st.qmax_off is None, (st.t_reading_alt, st.hz_lim)
st = step()                                         # with the shift the reading off is already in the 40 Hz step
st = limited(st, params(-5.0), alt=True)
assert st.hz_lim_off == 40.0 and st.qmax_off == st.qmax and SP.alt_needed(opt.Settings(), st, 5.0) is False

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
    assert abs(SP.qmax_step(p, s, st) - max(want_min, want_max)) < 1e-9, (t_out, rd)
    assert abs(SP.StepPhysics(p, s, 1.0, st, None).qlo - want_min) < 1e-9, (t_out, rd, SP.StepPhysics(p, s, 1.0, st, None).qs)
    assert abs(M.qmin_at(p, t_out, None, None, rd) - want_min) < 1e-9
    assert abs(M.qmax(p, t_out, 45.0, rd) - max(want_min, want_max)) < 1e-9
# the reading colder than the air: a higher maximum and minimum than at the air
st = step(4.0)
st.t_reading = -3.0
assert SP.qmax_step(p, s, st) > SP.qmax_at(p, s, 4.0) and SP.StepPhysics(p, s, 1.0, st, None).qlo > M.qmin_at(p, 4.0)
# no reading (None) or a reading equal to the air: identical to before
for t_out in (-8.0, 0.0, 4.0, 12.0):
    st = step(t_out)
    a = SP.qmax_step(p, s, st)
    st.t_reading = t_out
    assert SP.qmax_step(p, s, st) == a == SP.qmax_at(p, s, t_out)
    assert SP.StepPhysics(p, s, 1.0, st, None).qs == SP.StepPhysics(p, s, 1.0, step(t_out), None).qs

# 5. one rule for every plan limit (capacity.plan_reading: 0.5 K warmer, whole degrees): the learned steps
#    (plan_limit) and the fallback (unit_view.max_hz / min_hz on the steps or the rows) agree at every reading
ub = DefaultUnit(limits=rows).bound(rows, STEPS)
for k in range(-100, 101):
    r = k / 10.0
    assert ub.max_hz(r) == cap.plan_limit(STEPS, r), (r, ub.max_hz(r), cap.plan_limit(STEPS, r))
    j = cap.plan_reading(r)
    assert u.min_hz(r) == next(x["min_stable_hz"] for x in rows if x["outdoor_c"] >= j or x is rows[-1]), r
# the margin: a step up to 1.7 °C is not counted on at a reading of 1.5 (judged 2), the raw value would be
odd = [(1.7, 40.0), (None, 30.0)]
uo = DefaultUnit(limits=rows).bound(rows, odd)
assert FLM.step_at(odd, 1.5) == 40.0 and uo.max_hz(1.5) == 30.0 == cap.plan_limit(odd, 1.5)
assert uo.max_hz(0.9) == 40.0 == cap.plan_limit(odd, 0.9)
# rows: a grid point at 1.7 °C, the reading 1.5 judged 2 takes the next warmer row
rows_odd = [{"outdoor_c": 1.7, "min_hz": 16, "min_stable_hz": 22, "max_hz": 55}, rows[2]]
ur = DefaultUnit(limits=rows_odd)
assert ur.max_hz(1.5) == 40.0 and ur.min_hz(1.5) == 18.0 and ur.max_hz(0.9) == 55.0 and ur.min_hz(0.9) == 22.0
assert ur.max_hz(None) is None and ur.min_hz(None) == 18.0

# 6. the fitted model at the air at the outdoor unit (Step.t_air_unit = forecast + local shift), the house at t_out
st = step(4.0)
st = limited(st, params(1.0))
assert st.t_air_unit == 5.0 == st.t_reading and M.unit_air(st) == 5.0
assert M.unit_air({"t_out": 4.0}) == 4.0 and M.unit_air({"t_out": 4.0, "t_air_unit": None}) == 4.0
assert M.unit_air({"t_out": 4.0, "t_air_unit": 5.0}) == 5.0 and M.unit_air(step(4.0)) == 4.0
ua = DefaultUnit(limits=rows)                       # heat per Hz rises with the air
p = params(1.0)
p.unit = ua
st = step(4.0)
st.t_air_unit = st.t_reading = 5.0
want = ua.heat(ua.max_hz(5.0), 5.0, 45.0)
assert abs(SP.qmax_step(p, s, st) - want) < 1e-9 and want > ua.heat(ua.max_hz(5.0), 4.0, 45.0)
assert SP.max_rows(p, s, [st])[0]["hz_max"] == round(M.hz_at(p, SP.qmax_step(p, s, st), 5.0))
assert SP.cop_at(p, s, 3.0, 35.0, 5.0) > SP.cop_at(p, s, 3.0, 35.0, 4.0)   # warmer air at the unit: higher COP


# 7. a whole plan: no shift (t_air_unit = t_reading = t_out, or unset) is the plan before, to the cent
def plan_of(shift, clear=False):
    pp = M.Params(heat_loss=0.18, heat_loss_wind=0.002, thermal_mass=8.0, internal_heat_gain=0.25, emitter_u=0.4,
                  emitter_n=1.3, unit=DefaultUnit(limits=rows))
    pp.air_offset = shift or 0.0
    sts = [opt.Step(ts=i * 900.0, dt_h=0.25, price=0.2 + 0.1 * (i % 8 > 4), t_out=2.0 - 0.1 * i, wind=M.WIND_REF, irr=0.0,
                    target=20.5, tmin=20.0, tmax=21.0) for i in range(24)]
    if shift is not None:
        stub(pp)._set_frequency_limits(sts)
    for st_ in sts if clear else []:              # as a plan before the readings: unit air and reading None
        st_.t_air_unit = st_.t_reading = None
    return opt.optimise(pp, opt.Settings(flow_max=45), sts, 20.3, False, 20.3)


a, b, c1 = plan_of(0.0, clear=True), plan_of(0.0), plan_of(1.0)
assert a.ok and b.ok and c1.ok
assert abs(a.cost - b.cost) < 1e-9 and [x["q_set"] for x in a.steps] == [x["q_set"] for x in b.steps]
assert [x["cop"] for x in a.steps] == [x["cop"] for x in b.steps] and b.steps[0]["t_air_unit"] == b.steps[0]["t_out"]
assert [x["hz_max"] for x in a.steps] == [x["hz_max"] for x in b.steps] and a.steps[0]["t_air_unit"] is None
assert c1.steps[0]["t_air_unit"] == round(c1.steps[0]["t_out"] + 1.0, 2)
assert c1.energy_el < b.energy_el * 1.001, (c1.energy_el, b.energy_el)         # 1 K warmer at the unit: not more electricity
print(f"plan limits at the expected heat-pump reading ok (+1 K at the unit: {b.energy_el:.3f} -> {c1.energy_el:.3f} kWh, "
      f"cost {b.cost:.3f} -> {c1.cost:.3f})")
