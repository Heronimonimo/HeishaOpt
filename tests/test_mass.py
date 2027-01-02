"""Building-mass node: the model, the fit (recovers a two-node house), the plan (exact forward pass, nominal mass in
the backward pass) and the live state; and the off-step electricity (water pump)."""
from dataclasses import replace
import importlib, math, os, random, sys, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
from parts_stub import flat  # noqa: E402
from comfort import comfort_cost  # noqa: E402
M = importlib.import_module("wpo.models.house_model")
F = importlib.import_module("wpo.models.fit")
O = importlib.import_module("wpo.plan.optimizer")
SP = importlib.import_module("wpo.plan.step_physics")
PT = importlib.import_module("wpo.plan.plan_types")
SS = importlib.import_module("wpo.plan.state_space")
SL = importlib.import_module("wpo.plan.step_limits")
PL = importlib.import_module("wpo.plan.replan")
FI = importlib.import_module("wpo.history.fit_run")

# ---- model: no mass state (or Hm 0) is the one-node step; the mass pulls the room toward it
p1 = M.Params(heat_loss=0.2, thermal_mass=20.0, internal_heat_gain=0.5, sun_heat_gain=0.0, sun_heat_gain_slow=0.0, mass_coupling=0.0)
p2 = M.Params(**{**p1.as_dict(), "mass_coupling": 3.0})
a = M.room_step(p1, 20.0, 2.0, 5.0, 10.0, 0.0, 0.25)
assert M.room_step(p2, 20.0, 2.0, 5.0, 10.0, 0.0, 0.25) == a == M.room_step(p2, 20.0, 2.0, 5.0, 10.0, 0.0, 0.25, t_mass=20.0)
assert M.room_step(p2, 20.0, 2.0, 5.0, 10.0, 0.0, 0.25, t_mass=21.0) > a > M.room_step(p2, 20.0, 2.0, 5.0, 10.0, 0.0, 0.25, t_mass=19.0)
assert abs(M.mass_step(20.0, 21.0, M.MASS_TAU_H) - (20.0 + (1 - math.exp(-1)))) < 1e-12 and M.mass_step(None, 21.0, 1.0) == 21.0
tm = M.mass_rows([{"ts": 0, "room": 20.0}, {"ts": 3600, "room": None}, {"ts": 7200, "room": 22.0}])
assert tm[0] == 20.0 == tm[1] and abs(tm[2] - (20.0 + (1 - math.exp(-2 / M.MASS_TAU_H)) * 2.0)) < 1e-12

# ---- fit: hourly data from a two-node house (the mass is the 12 h EMA of the room, as the model has it)
true = dict(heat_loss=0.2, heat_loss_wind=0.002, thermal_mass=20.0, mass_coupling=3.0, internal_heat_gain=0.6,
            sun_heat_gain=0.0, sun_heat_gain_slow=0.0)
pt = M.Params(**{**M.Params().as_dict(), **true})
random.seed(4)
rows, T, Tm, ts = [], 20.5, 20.5, 1_700_000_000 // 86400 * 86400
on = False
for h in range(24 * 80):
    out = 6 + 5 * math.sin(h / 24 * 2 * math.pi) + 3 * math.sin(h / 170)
    if h % 3 == 0:
        on = T < 20.6 + 0.4 * math.sin(h / 50) or random.random() < 0.2
    q = random.uniform(2.0, 5.0) if on else 0.0
    wind = random.uniform(0, 30)
    rows.append({"ts": ts + h * 3600, "room": T + random.gauss(0, 0.005), "out": out, "wind": wind, "irr": 0.0, "q": q,
                 "pel": q / 4 if q else 0.0, "dhw": 0.0,
                 "flow": T + (q / 0.104) ** (1 / 1.4) if q else None})   # the flow the radiators need for q (emitter law)
    T2 = M.room_step(pt, T, q, out, wind, 0.0, 1.0, None, Tm)
    Tm, T = M.mass_step(Tm, T2, 1.0), T2
res = F.fit_all(rows, M.Params(), heat_days=60)
fp = res.params
print(f"fit: H {fp['heat_loss']:.3f} (0.2), C {fp['thermal_mass']:.1f} (20), Hm {fp['mass_coupling']:.2f} (3), "
      f"q0 {fp['internal_heat_gain']:.2f} (0.6); 24 h simulation {res.house_rmse_24h:.3f} K")
assert abs(fp["heat_loss"] - 0.2) < 0.03 and abs(fp["thermal_mass"] - 20) < 3 and abs(fp["mass_coupling"] - 3) < 0.6
assert res.house_rmse_24h < 0.05
# without a mass in the data the fit falls back to one node (or finds a small coupling), never a negative one
p0 = M.Params(**{**pt.as_dict(), "mass_coupling": 0.0})
T, rows1 = 20.5, []
for r in rows:
    rows1.append({**r, "room": T + random.gauss(0, 0.005)})
    T = M.room_step(p0, T, r["q"], r["out"], r["wind"], 0.0, 1.0)
r1 = F.fit_all(rows1, M.Params(), heat_days=60)
assert r1.params["mass_coupling"] >= 0 and r1.params["heat_loss"] > 0, r1.params

# ---- plan: one node when Hm is 0 or no mass state; with the mass the forward pass carries it exactly
def steps(n=96, price=lambda k: 0.25 + 0.1 * math.sin(k / 8)):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=price(k), t_out=4.0, wind=10.0, irr=0.0, tmin=20.5, target=21.0,
                   tmax=21.5, hmin=20.0, hmax=22.0) for k in range(n)]


s = O.Settings(min_on_steps=2, min_off_steps=1)
pa = M.Params(**{**pt.as_dict(), "emitter_u": 0.35, "unit": DefaultUnit(qmin=1.5, qmin_out=0.0, qmax0=6.0, qmax1=0.0)})
plan0 = O.optimise(M.Params(**{**pa.as_dict(), "mass_coupling": 0.0}), s, steps(), 20.8, False, 20.0)
plan_none = O.optimise(pa, s, steps(), 20.8, False, None)
assert plan0.ok and plan_none.ok and all(st["t_mass"] is None for st in plan0.steps + plan_none.steps)
t0 = time.time()
plan = O.optimise(pa, s, steps(), 20.8, False, 20.0)                  # first plan: two passes (target path, its own)
dt = time.time() - t0
assert plan.ok and all(st["t_mass"] is not None for st in plan.steps)
T, Tm, X = 20.8, 20.0, 2.0                           # the plan's room path is the model's, with the mass carried exactly
for st, step in zip(plan.steps, steps()):                # (the room heat through the water node, as the plan and the fit)
    X, e = M.water_step(pa, X, st["q"], step.dt_h)
    T = M.room_step(pa, T, e, step.t_out, step.wind, step.irr, step.dt_h, None, Tm)
    Tm = M.mass_step(Tm, T, step.dt_h)
    assert abs(T - st["t_room"]) < 0.01 and abs(Tm - st["t_mass"]) < 0.01, (T, st["t_room"], Tm, st["t_mass"])
# a cold structure costs heat: the plan from a mass 1 K below the room needs more heat than from one at the room
warm = O.optimise(pa, s, steps(), 20.8, False, 20.8)
assert plan.energy_heat > warm.energy_heat
print(f"plan with mass: {dt:.2f} s, heat {plan.energy_heat:.1f} kWh (structure 0.8 K colder) vs {warm.energy_heat:.1f} kWh")


def objective(pl, stp):
    """Exact total: electricity, comfort, starts, the horizon-end shortfall and the heat the house then holds, at its
    worth (as the optimiser counts them)."""
    tot = sum(st["cost"] + comfort_cost(s, step, st["t_room"], st["q"]) for st, step in zip(pl.steps, stp))
    end = stp[-1].target - pl.steps[-1]["t_room"]
    worth = SL.with_heat_value(pa, s, SL.with_limits(pa, s, stp))[0].heat_eur
    held = pa.thermal_mass * -end + pa.mass_coupling * M.MASS_TAU_H * (pl.steps[-1]["t_mass"] - 21.0)
    return tot + s.below_min_penalty * max(0.0, end) * SS.TERMINAL_HOURS - worth * held


# the nominal path changes only the backward pass: since heat in the walls has its worth, a plan from the target path
# alone is about as good (before it was clearly worse); from a plan's own path (the previous plan's) good, and stable
mass_off, O.MASS_OFF = O.MASS_OFF, 99.0                          # one pass: any building mass will do
only_target = O.optimise(pa, s, steps(), 20.8, False, 20.0)
O.MASS_OFF = mass_off
o_t, o_1 = objective(only_target, steps()), objective(plan, steps())
assert o_1 < 1.01 * o_t
# one start says little: 21 starts gave replans from 3 % cheaper to 14 % dearer than the plan before, on average 0.4 %, the
# same with the heat in levels of 0.1 to 0.5 kW (1 Jan 2027)
first, again = [], []
for room, mass in [(room, mass) for room in (20.3, 20.5, 20.8, 21.1) for mass in (19.8, 20.4, 21.0)]:
    before, st2 = O.optimise(pa, s, steps(), room, False, mass), steps()
    for st, prev in zip(st2, before.steps):
        st.t_nom = prev["t_room"]
    plan_n = O.optimise(pa, s, st2, room, False, mass)
    assert before.ok and plan_n.ok
    first.append(objective(before, steps()))
    again.append(objective(plan_n, st2))
print(f"objective: target path €{o_t:.2f}, first plan (two passes) €{o_1:.2f}; "
      f"{len(first)} starts: €{sum(first):.2f}, from the previous plan €{sum(again):.2f}")
assert sum(again) < 1.02 * sum(first)                                 # from its own path: as good on average
# another wish than the previous plan's: worked out again along its own path, as good as from there straight away. (From
# the old path alone real houses' plans were up to 1.4 € a day dearer.)
cooler = [replace(st, tmin=st.tmin - 1, target=st.target - 1, tmax=st.tmax - 1, hmin=st.hmin - 1, hmax=st.hmax - 1) for st in steps()]
old = [replace(st, t_nom=prev["t_room"]) for st, prev in zip(cooler, plan.steps)]
moved = O.optimise(pa, s, old, 20.0, False, 20.0)
O.MASS_OFF = 99.0
stale = O.optimise(pa, s, old, 20.0, False, 20.0)
own = O.optimise(pa, s, [replace(st, t_nom=row["t_room"]) for st, row in zip(cooler, moved.steps)], 20.0, False, 20.0)
O.MASS_OFF = mass_off
o_m, o_s, o_o = (objective(x, cooler) for x in (moved, stale, own))
print(f"another wish: from the old path €{o_s:.2f}, with its own €{o_m:.2f}, from there €{o_o:.2f}")
assert moved.ok and o_m < o_s - 0.01 and o_m < 1.01 * o_o

# ---- passes that do not get the mass where it was read (#203: heating on above the target, dearer than stopping): the
# other first step is tried too, and the cheapest counts
one_go, tried = O._passes, []


def recorded(p, work_out, along, m0, first_on, tank):
    found = one_go(p, work_out, along, m0, first_on, tank)
    tried.append((first_on, found))
    return found


def tries(settings, on, **more):
    """The plan with passes that never settle, and what was tried for it."""
    tried.clear()
    return O.optimise(pa, settings, steps(), 20.8, on, 20.8, **more), list(tried)


O._passes, mass_off, O.MASS_OFF = recorded, O.MASS_OFF, -1.0
for on in (True, False):
    got, (one, other) = tries(s, on)
    assert one[0] is None and other[0] == (not one[1].chosen[0].option.heat_pump_on)
    cheapest = min(one[1], other[1], key=lambda found: found.cost)
    assert [row["q_set"] for row in got.steps] == [row["q_set"] for row in O.plan_from(cheapest.sp, cheapest.chosen).steps]
assert len(tries(s, True, hold_first=True)[1]) == 1                     # in a step that has begun: nothing else to try
got, made = tries(replace(s, min_on_steps=8), True, run0=2)             # the minimum times hold
assert all(row["q_set"] > 0 for row in got.steps[:6]) and made[1][1] == "the minimum times do not allow it"
O._passes, O.MASS_OFF = one_go, mass_off
tried.clear()
print("the other first step: tried when the passes do not settle, the cheapest counts")

# ---- a cooler room allowed at night is not used for its own sake: the heat that comes out of the walls has to go back
# in later (until 30 Dec 2026 the plan took it for free: a real house then paid 4 to 11 % more with 1 K less at night)
heavy = M.Params(**{**pa.as_dict(), "thermal_mass": 39.0, "mass_coupling": 11.0, "heat_loss": 0.16})


def night(drop):
    low = [replace(st, tmin=st.tmin - drop, target=st.target - drop, hmin=st.hmin - drop) if k % 96 < 40 else st
           for k, st in enumerate(steps(n=192, price=lambda k: 0.3))]
    return O.optimise(heavy, s, low, 20.55, True, 20.55)


without, allowed = night(0.0), night(1.0)
cooler_by = without.steps[116]["t_room"] - allowed.steps[116]["t_room"]        # the second night, 05:00
print(f"1 K less allowed at night: the room {cooler_by:.2f} K cooler")
assert without.ok and allowed.ok and cooler_by < 0.15                  # 0.07; without the heat's worth 0.22

# ---- off steps draw the water pump's OFF_KW (priced); on steps as before
hot = O.optimise(pa, s, steps(price=lambda k: 0.6 if k < 32 else 0.2), 21.4, False, 21.4)   # warm, dear first
off = [st for st in hot.steps if st["q"] == 0]
assert off and all(abs(st["p_el"] - PT.OFF_KW) < 1e-9 and st["cop"] is None for st in off)
assert abs(hot.energy_el - sum(st["p_el"] * 0.25 for st in hot.steps)) < 0.01
assert SP.heat_at(pa, s, 0.0, 21.0, 4.0) == (21.0, 0.0, PT.OFF_KW)


# ---- live state: seeded from the statistics unless a fresh seeded value exists; the reading carries it on
class Co(PL.Planner, FI.LocalFit):
    def __init__(self):
        flat(self)

    t_mass, mass_seeded = None, False


co = Co()


def seed_mass(rows):
    """As the fit does (LocalFit): only when there is none from the statistics yet, or it is too old."""
    if co.local_fit._mass_due():
        co.local_fit._seed_mass(co.local_fit._mass_last(rows))


assert co.planner.update_mass(None) is None
assert co.planner.update_mass(21.0) == 21.0 and co.mass_seeded is False       # a first guess from the reading ...
now = time.time()
hist = [{"ts": (now // 3600 - 30 + k) * 3600, "room": 20.0 if k < 20 else 20.5} for k in range(29)]
seed_mass(hist)                                                 # ... replaced by the statistics
assert co.mass_seeded and abs(co.t_mass[1] - M.mass_rows(hist)[-1]) < 1e-12
seed = co.t_mass
seed_mass([{"ts": hist[-1]["ts"], "room": 25.0}])               # fresh and seeded: kept
assert co.t_mass == seed
v = co.planner.update_mass(22.0)
assert seed[1] < v < 22.0
print("mass tests ok")
