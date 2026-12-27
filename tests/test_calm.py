"""The plan's heat is continuous (0.26): with fixed levels it alternated neighbouring levels every step (e.g.
2.74/3.19/3.64 kW) and needed averaging afterwards; now the heat in between is chosen directly. And the comfort band."""
import importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
from comfort import comfort_cost  # noqa: E402
M = importlib.import_module("wpo.models.house_model")
O = importlib.import_module("wpo.plan.optimizer")
SP = importlib.import_module("wpo.plan.step_physics")

# a real afternoon's plan inputs (price, outdoor, comfort band) and fitted parameters
PRICE = [0.4375, 0.4666, 0.4194, 0.4387, 0.4557, 0.4642, 0.4496, 0.4545, 0.4508, 0.4412, 0.4351, 0.4133, 0.3952, 0.4133, 0.4133, 0.3976, 0.4012, 0.4133, 0.4012, 0.3891, 0.3891, 0.3903, 0.3928, 0.3891, 0.3879, 0.3734, 0.3782, 0.3625, 0.3589, 0.3601, 0.3577, 0.3553, 0.3444, 0.3395, 0.3516, 0.3528, 0.3613, 0.3565, 0.3746, 0.3698, 0.3577, 0.3613, 0.3565, 0.3613, 0.3613, 0.3565, 0.3601, 0.3601, 0.3565, 0.3528, 0.3577, 0.3565, 0.3565, 0.3589, 0.3516, 0.3504, 0.3637, 0.3698, 0.3734, 0.3758, 0.3734, 0.394, 0.3819, 0.3831, 0.3891, 0.3964, 0.3855, 0.3891, 0.4024, 0.4254, 0.4206, 0.4218, 0.417, 0.417, 0.4218, 0.4061, 0.3831, 0.3831, 0.3867, 0.3843, 0.3807, 0.3819, 0.3795, 0.3807, 0.3795, 0.3795, 0.394, 0.3903, 0.3964, 0.3952, 0.3952, 0.4133, 0.4254, 0.4363, 0.4242, 0.4424]
T_OUT = [6.1, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 5.9, 5.6, 5.4, 5.1, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.1, 5.4, 5.6, 5.9, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0]
T_MIN = [21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0]
TARGET = [21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5]
Q_MAX = [5.92, 5.91, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.88, 5.85, 5.81, 5.77, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.77, 5.81, 5.85, 5.88, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9]
Q_MAX_OFF = [4.22, 4.21, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.18, 4.14, 4.11, 4.07, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.07, 4.11, 4.14, 4.18, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2]
p = M.Params(heat_loss=0.22541, heat_loss_wind=0.00195, thermal_mass=36.83, sun_heat_gain=0.03472, sun_heat_gain_slow=-0.03605, internal_heat_gain=1.2325 + 0.309, emitter_u=0.10342, emitter_n=1.4, unit=DefaultUnit(cop_part=0.112, hz_kw0=0.1097, hz_kw1=0.0048, qmin=2.247, qmin_out=0.0806))
s = O.Settings(min_on_steps=1, min_off_steps=1)
# soft edge 0.2 K above the hard minimum (the old 0.2 K planning margin is the same shape)
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=PRICE[k], t_out=T_OUT[k], wind=4.0, irr=0.0, tmin=T_MIN[k] + 0.2,
                hmin=T_MIN[k], target=TARGET[k], tmax=TARGET[k] + 0.5, qmax=Q_MAX[k], qmax_off=Q_MAX_OFF[k]) for k in range(len(PRICE))]

def changes(plan, kw=0.3):
    """level changes of more than kw while running"""
    q = [x["q_set"] for x in plan.steps]
    return sum(1 for a, b in zip(q, q[1:]) if a > 0 and b > 0 and abs(a - b) > kw)


# continuous heat: no alternating between neighbouring levels, so no averaging afterwards (0.26)
plan = O.optimise(p, s, steps, 21.25, True)
print(f"continuous plan: {changes(plan)} changes > 0.3 kW while on, €{plan.cost:.3f}, heat {plan.energy_heat:.1f} kWh")
assert plan.ok and changes(plan) <= 6, [x["q_set"] for x in plan.steps]
assert min(x["t_room"] for x in plan.steps) >= 21.2 - 0.03
# the heat is not tied to levels: in-between values occur
qs = sorted({round(x["q_set"], 2) for x in plan.steps if x["q_set"] > 0})
assert len(qs) > 5, qs   # (> 8 before the start tie-breaker: a steadier plan at minimum load now)
print("continuous plan tests ok")

# a reading just inside the soft zone (room 21.17, soft edge 21.2, hard 21.0) is no reason for a burst at full power
low = O.optimise(p, s, steps, 21.17, True)
first = [x["q_set"] for x in low.steps[:4]]
print("from 21.17:", first)
assert max(first) < 4.0, first

# the soft zone itself: free inside the band, quadratic to the full slope at the hard edge, linear beyond
st = O.Step(ts=0, dt_h=1.0, price=0.3, t_out=5, wind=0, irr=0, tmin=21.2, target=21.2, tmax=21.8, hmin=21.0, hmax=22.0)
pen = lambda t: comfort_cost(O.Settings(below_min_penalty=5.0), st, t, 0.0)
assert pen(21.5) == 0.0 and pen(21.2) == 0.0 and pen(21.8) == 0.0
assert abs(pen(21.15) - 5 * 0.05 ** 2 / 0.4) < 1e-9                         # 0.05 K into the zone: 0.03 €/h
assert abs(pen(21.0) - 5 * 0.1) < 1e-9 and abs(pen(20.9) - 5 * 0.2) < 1e-9   # full slope from the hard edge
assert abs(pen(21.85) - pen(21.15)) < 1e-9                                  # the same above
d = 1e-4
assert abs((pen(21.0 + d) - pen(21.0 - d)) / (2 * d) + 5.0) < 1e-3           # smooth: slope 5 €/K·h at the hard edge
st0 = O.Step(ts=0, dt_h=1.0, price=0.3, t_out=5, wind=0, irr=0, tmin=21.0, target=21.0, tmax=22.0)   # no hard limits given
assert abs(comfort_cost(O.Settings(below_min_penalty=5.0), st0, 20.9, 0.0) - 0.5) < 1e-9
print("comfort band tests ok")
