"""The heat pump from the fitted model (models/fitted_unit.py, ADR-0013): few rounds give the
answers of many; every Model in the manifest is in it; the lowest frequency, the current limit, heat() and by_heat() as each other's inverse, arrays as single numbers, glycol; the
live part loads it without a download; the plan's COP tables in one lookup."""
import asyncio, importlib, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")
FU, MF, PH, SP, M, O = (importlib.import_module("wpo." + m) for m in (
    "models.fitted_unit", "models.unit_map", "models.physics", "plan.step_physics", "models.house_model",
    "plan.optimizer"))

# ---- the few rounds of a plan against many: the same answers
rng = np.random.default_rng(3)
rounds, off_kw, off_hz = FU.STEPS, [], []
for entry in MF.models():
    u, n = FU.FittedUnit(entry), 300
    hz, air, ret, rh, lpm = (rng.uniform(a, b, n) for a, b in (u.range, (-20, 20), (22, 50), (50, 100), (9, 30)))
    q = u.heat(hz, air, ret + 5, rh, lpm)
    e, f = u.solve(q, air, ret, rh, lpm)
    FU.STEPS = 60
    e60, f60 = u.solve(q, air, ret, rh, lpm)
    FU.STEPS = rounds
    off_kw += list(abs(e / e60 - 1)); off_hz += list(abs(f - f60))
assert np.mean(off_kw) < 5e-4 and max(off_kw) < 0.02 and np.mean(off_hz) < 0.05, (
    np.mean(off_kw), max(off_kw), np.mean(off_hz), max(off_hz))

# ---- every supported Model, over all conditions
for entry in MF.models():
    u, n = FU.FittedUnit(entry, pump_kw=lambda _l: 0.03), 400
    low, high = u.range
    hz, air, out, rh, lpm = (rng.uniform(a, b, n) for a, b in ((low, high), (-20, 20), (25, 55), (50, 100), (9, 30)))
    q = u.heat(hz, air, out, rh, lpm)
    f, e = u.by_heat(q, air, out, rh, lpm=lpm)
    free = e - 0.03 < 0.999 * (u.most_kw or 99)
    # each other's inverse; at most 1 Hz off where the coil just starts to ice (by_heat's rounds are few there)
    off = abs(f - hz)[free]
    assert free.mean() > 0.2 and off.mean() < 0.02 and off.max() < 1.0, (entry["code"], off.mean(), off.max())
    assert (q > 0).all() and (f >= low).all() and np.isfinite(e).all(), entry["code"]
    more, most = u.by_heat(3 * q, air, out, rh, lpm=lpm)
    assert not u.most_kw or (most <= u.most_kw + 0.03 + 1e-9).all(), entry["code"]                       # the current limit
    f, e = u.by_heat(0.3 * u.heat(low, air, out, rh, lpm), air, out, rh, lpm=lpm)
    assert np.allclose(f, low), entry["code"]                                 # below the lowest frequency: held (#67)

# ---- the COP (owner, 27 Dec 2026): up with warmer air, down with warmer water, always; down with the frequency from
# 33 Hz on (below that the electronics and the compressor's fixed losses weigh more: best at about 25 Hz)
for entry in MF.models():
    u = FU.FittedUnit(entry)
    air, hz, out = np.meshgrid(np.arange(-20, 21, 4.0), np.linspace(*u.range, 6), np.arange(25, 56, 5.0), indexing="ij")
    power, q = u.solve_hz(hz, air, out, 85.0, u.lpm)
    assert (np.diff(q / power, axis=0) > 0).all() and (np.diff(q / power, axis=2) < 0).all(), entry["code"]
    if u.range[1] > 35:
        air, hz, out = np.meshgrid(np.arange(-20, 21, 4.0), np.linspace(33, u.range[1], 6), (30.0, 45.0), indexing="ij")
        power, q = u.solve_hz(hz, air, out, 85.0, u.lpm)
        assert (np.diff(q / power, axis=1) < 0).all(), entry["code"]

u = FU.FittedUnit(MF.entry_for("MDC05J3E5"), lpm=14.0, pump_kw=lambda _l: 0.02)
assert u.range == (19.5, 68.5) and u.most_kw == 2.3742 and u.key() == ("fitted model", FU.VERSION, "MDC05J3E5")
one = [u.by_heat(q, a, 35.0) for q, a in ((3.0, 5.0), (1.0, 5.0), (9.0, -10.0))]
many = u.by_heat(np.array([3.0, 1.0, 9.0]), np.array([5.0, 5.0, -10.0]), 35.0)
assert all(isinstance(x, float) for x in one[0]) and np.allclose(np.array(one).T, many)
assert one[1][0] == 19.5 and abs(one[2][1] - 2.3942) < 1e-9 and u.heat(0, 5.0) == 0.0 and u.pump_kw(5) == 0.02
view = u.bound([{"outdoor_c": 20, "max_hz": 40.0, "min_hz": 22.0}], [(None, 45.0)], 20.0)
assert (view.max_hz(0.0), view.min_hz(0.0), view.lpm, u.lpm) == (45.0, 22.0, 20.0, 14.0) and view.h1 is u.h1
assert view.qmin(5.0) < view.qmax(5.0) and 2 < u.cop(3.0, 5.0, 35.0) < 8
PH.set_liquid(0.93)
glycol = u.by_heat(3.0, 5.0, 35.0)[1]
PH.set_liquid(1.0)
assert 1e-6 < glycol - one[0][1] < 0.01                # less heat per litre: a slightly warmer condenser
try:
    FU.FittedUnit({"code": "NOPE"}); raise SystemExit("a Model that is not in it")
except ValueError as err:
    assert "NOPE" in str(err)

# ---- the plan's COP tables in one lookup: as one by one
steps = [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=0.3, t_out=k - 5.0, rh=(None, 80.0)[k % 2], hz_lim=60.0,
                wind=0.0, irr=0.0, tmin=20, target=21, tmax=22, hmin=19, hmax=23) for k in range(12)]
for flows in ((), ((9.0, 0.02), (15.0, 0.05))):
    p = M.Params(heat_loss=0.2, thermal_mass=20.0, emitter_u=0.2, emitter_n=1.2, unit=u)
    s, memo = O.Settings(flow_max=45, pump_flows=flows), {}
    SP.cop_tables(p, s, steps, memo)
    assert len(memo) == len(steps)
    for st in steps:
        a, b = SP.StepPhysics(p, s, 0.0, st, None, memo), SP.StepPhysics(p, s, 0.0, st, None)
        assert np.allclose(a.cop, b.cop, rtol=1e-9) and len(memo) == len(steps)


# ---- the live part: from the package, no download, the old maps' folder gone
async def live(tmp):
    hass, c = T.setup(T.fc)
    part = c.unit_map
    del part.async_load_unit, part.unit_model                              # the smoke test's stand-ins
    hass.config.path = lambda *x: os.path.join(tmp, *x)
    old = hass.config.path(".storage", "wp_optimizer_maps")
    os.makedirs(old); open(os.path.join(old, "x.map.gz"), "w").close()
    c.local_fit.model_code = "MDC05J3E5"
    assert part.unit_model() is None and await part.async_load_unit()
    mu = part.unit_model()
    assert mu.code == "MDC05J3E5" and not os.path.exists(old) and part.hz_range() == (19.5, 68.5)
    assert part.aux_loads().electronics_kw == 0.01 and FU.VERSION in part.unit_note
    c.local_fit.model_code = "NOPE"
    assert part.unit_model() is None and not await part.async_load_unit() and part.unit is None

import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as folder:
    asyncio.run(live(folder))
print("fitted unit tests ok")
