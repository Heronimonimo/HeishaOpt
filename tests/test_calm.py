"""Calm plan: with fixed heat levels the plan alternated neighbouring levels every step (e.g.
2.74/3.19/3.64 kW); blocks of equal-ish price now get their average heat, at (almost) no cost."""
import importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.model")
O = importlib.import_module("wpo.optimizer")
HT = importlib.import_module("wpo.hp_tables")

# a real afternoon's plan inputs (price, outdoor, comfort band) and fitted parameters
PRICE = [0.4375, 0.4666, 0.4194, 0.4387, 0.4557, 0.4642, 0.4496, 0.4545, 0.4508, 0.4412, 0.4351, 0.4133, 0.3952, 0.4133, 0.4133, 0.3976, 0.4012, 0.4133, 0.4012, 0.3891, 0.3891, 0.3903, 0.3928, 0.3891, 0.3879, 0.3734, 0.3782, 0.3625, 0.3589, 0.3601, 0.3577, 0.3553, 0.3444, 0.3395, 0.3516, 0.3528, 0.3613, 0.3565, 0.3746, 0.3698, 0.3577, 0.3613, 0.3565, 0.3613, 0.3613, 0.3565, 0.3601, 0.3601, 0.3565, 0.3528, 0.3577, 0.3565, 0.3565, 0.3589, 0.3516, 0.3504, 0.3637, 0.3698, 0.3734, 0.3758, 0.3734, 0.394, 0.3819, 0.3831, 0.3891, 0.3964, 0.3855, 0.3891, 0.4024, 0.4254, 0.4206, 0.4218, 0.417, 0.417, 0.4218, 0.4061, 0.3831, 0.3831, 0.3867, 0.3843, 0.3807, 0.3819, 0.3795, 0.3807, 0.3795, 0.3795, 0.394, 0.3903, 0.3964, 0.3952, 0.3952, 0.4133, 0.4254, 0.4363, 0.4242, 0.4424]
T_OUT = [6.1, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 5.9, 5.6, 5.4, 5.1, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.1, 5.4, 5.6, 5.9, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0]
T_MIN = [21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 20.5, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0]
TARGET = [21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.0, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5, 21.5]
Q_MAX = [5.92, 5.91, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.88, 5.85, 5.81, 5.77, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.75, 5.77, 5.81, 5.85, 5.88, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9, 5.9]
Q_MAX_OFF = [4.22, 4.21, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.18, 4.14, 4.11, 4.07, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.05, 4.07, 4.11, 4.14, 4.18, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2, 4.2]
p = M.Params(heat_loss=0.22541, heat_loss_wind=0.00195, thermal_mass=36.83, sun_gain=0.03472, sun_gain_slow=-0.03605,
             internal_gain=1.2325 + 0.309, emitter_u=0.10342, emitter_n=1.4, cop_part=0.112, hz_kw0=0.1097, hz_kw1=0.0048,
             qmin=2.247, qmin_out=0.0806)
s = O.Settings(table=HT.TABLES["MDC05J3E5"], cop_from_table=True, capacity_learned=True,
               min_on_steps=1, min_off_steps=1)
# soft edge 0.2 K above the hard minimum (the old 0.2 K planning margin is the same shape)
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=PRICE[k], t_out=T_OUT[k], wind=4.0, irr=0.0, tmin=T_MIN[k] + 0.2,
                hmin=T_MIN[k], target=TARGET[k], tmax=TARGET[k] + 0.5, qmax=Q_MAX[k], qmax_off=Q_MAX_OFF[k]) for k in range(len(PRICE))]

def changes(plan):
    """level changes while running (on/off switches are the min on / min off times' business)"""
    q = [x["q_set"] for x in plan.steps]
    return sum(1 for a, b in zip(q, q[1:]) if a > 0 and b > 0 and abs(a - b) > 1e-6)


calm = O.optimise(p, s, steps, 21.25, True)
O.CALM_EUR, keep = -1.0, O.CALM_EUR                     # never accept the calm plan: the raw one
raw = O.optimise(p, s, steps, 21.25, True)
O.CALM_EUR = keep
print(f"raw: {changes(raw)} changes, €{raw.cost:.3f}; calm: {changes(calm)} changes, €{calm.cost:.3f}")
assert calm.ok and changes(calm) <= changes(raw) / 2, (changes(raw), changes(calm))
assert calm.cost <= raw.cost + 0.01 and abs(calm.energy_heat - raw.energy_heat) < 1.0
assert min(x["t_room"] for x in calm.steps) >= 21.2 - 0.02

# the block average: equal-ish prices averaged, a price jump or an off step ends a block
st = [O.Step(ts=k, dt_h=0.25, price=pr, t_out=6, wind=0, irr=0, tmin=21, target=21.5, tmax=22)
      for k, pr in enumerate([0.40, 0.40, 0.40, 0.40, 0.50, 0.50, 0.40, 0.40])]
q = O._calm(st, [2.7, 3.6, 2.7, 3.6, 3.6, 2.7, 0.0, 3.0])
assert [round(x, 6) for x in q] == [3.15] * 6 + [0.0, 3.0], q
print("calm plan tests ok")

# a reading just inside the soft zone (room 21.17, soft edge 21.2, hard 21.0) is no reason for a burst at full power
low = O.optimise(p, s, steps, 21.17, True)
first = [x["q_set"] for x in low.steps[:4]]
print("from 21.17:", first)
assert max(first) < 4.0, first

# the soft zone itself: free inside the band, quadratic to the full slope at the hard edge, linear beyond
st = O.Step(ts=0, dt_h=1.0, price=0.3, t_out=5, wind=0, irr=0, tmin=21.2, target=21.2, tmax=21.8, hmin=21.0, hmax=22.0)
pen = lambda t: O._comfort(O.Settings(below_min_penalty=5.0), st, t, 0.0)
assert pen(21.5) == 0.0 and pen(21.2) == 0.0 and pen(21.8) == 0.0
assert abs(pen(21.15) - 5 * 0.05 ** 2 / 0.4) < 1e-9                         # 0.05 K into the zone: 0.03 €/h
assert abs(pen(21.0) - 5 * 0.1) < 1e-9 and abs(pen(20.9) - 5 * 0.2) < 1e-9   # full slope from the hard edge
assert abs(pen(21.85) - pen(21.15)) < 1e-9                                  # the same above
d = 1e-4
assert abs((pen(21.0 + d) - pen(21.0 - d)) / (2 * d) + 5.0) < 1e-3           # smooth: slope 5 €/K·h at the hard edge
st0 = O.Step(ts=0, dt_h=1.0, price=0.3, t_out=5, wind=0, irr=0, tmin=21.0, target=21.0, tmax=22.0)   # no hard limits given
assert abs(O._comfort(O.Settings(below_min_penalty=5.0), st0, 20.9, 0.0) - 0.5) < 1e-9
print("comfort band tests ok")
