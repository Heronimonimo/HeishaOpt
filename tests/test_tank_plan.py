"""The hot-water tank in the plan (ADR-0012 stage 2; plan_types.TankIn, plan/tank_plan.py): a synthetic house and Tank
model whose afternoon is cheap and warm.

* The runs land in the cheap afternoon; the room is warmer just before a run than in the same plan without the tank
  (pre-heated); the tank never falls below the Tank floor; every run lasts the Minimum run time unless it ends at the
  Normal tank target (or the horizon); a power limit below the run's electricity blocks runs in its steps; a tank
  below the floor now is reheated at once.
* The backward pass equals the slow and simple reference (plan_reference.py) on the tank path: the learned run, the fitted-model run (electricity linear in the tank), drop levels, a power
  limit, a 45-minute Minimum run time (four run-timer states) and a second heat source.
* Without the tank the plans are bit for bit those of the planner before the tank (fingerprints of the rounded plan
  rows from commit b8c7a5a), and the replan gives the optimiser no tank without a tank source, without a usable model
  and in mode on (stage 2 only shows the runs).
* The hot-water hours (*Hot water from* / *Hot water until*, #87): runs only within them, also across midnight and with
  cheap electricity outside them; outside them only for a tank at its floor; the same time in both: the plan as without.
* The replan time with and without the tank on tests/test_coordinator_smoke's setup (printed)."""
import asyncio, hashlib, importlib, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
from comfort import comfort_cost  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
SP = importlib.import_module("wpo.plan.step_physics")
R = importlib.import_module("plan_reference")
M = importlib.import_module("wpo.models.house_model")
TM = importlib.import_module("wpo.models.tank_model")
TP = importlib.import_module("wpo.plan.tank_plan")
TF = importlib.import_module("wpo.plan.tariff")

FLOOR, TARGET = 40.0, 48.0
M.set_zone(None)                                               # the system's clock, as here
MIDNIGHT = time.mktime((2027, 1, 15, 0, 0, 0, 0, 0, -1))      # local midnight: the use profile's hours


def params(**kw):
    base = dict(heat_loss=0.23, thermal_mass=25.0, mass_coupling=0.0, internal_heat_gain=1.0, emitter_u=0.104,
                emitter_n=1.4, off_drop=0.0, unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004,
                                                              hz_c=0.49, cop_part=0.2))
    return M.Params(**{**base, **kw})


def tank_model(bands=(-2.5, 2.5, 7.5, 12.5, 17.5)):
    """A 215-litre tank (0.25 kWh/K) losing 0.15 K/h, used in the morning (7-9 h) and the evening (19-21 h); a run
    gives 3 kW (3 K per 15 minutes) for 1.2 kW of electricity at 0 °C outdoor, 0.75 kW at 15 °C, where learned."""
    use = [0.0] * 24
    use[7] = use[8] = 1.5
    use[19] = use[20] = 1.5
    run = lambda t: {"t_out": t, "heat_kw": 3.0, "elec_kw": 1.2 - 0.03 * (t or 0.0), "cop": None, "hz": 40.0,
                     "length_h": 0.75, "runs": 5}
    return TM.TankModel(ok=True, loss_k=0.15, use_h=use, capacity=0.25, run_bands=[run(t) for t in bands],
                        run_all={**run(None), "runs": 5 * len(bands)}, runs=5 * len(bands), days=12)


def day(n=96, cheap=(12, 17), warm=(11, 18), **kw):
    """n quarter hours from local midnight: dear (0.35) but cheap in the afternoon, cold (0 °C) but warm then (15 °C).
    A cheap window the house alone fills (it pre-heats there) takes the runs at its edges or before it: a run's lost
    house heat is made up in the cheap window at once (tried: 3 cheap hours at 12 °C put the run at 11:30)."""
    out = []
    for k in range(n):
        h = k / 4
        extra = {a: (v[k] if isinstance(v, list) else v) for a, v in kw.items()}
        out.append(O.Step(ts=MIDNIGHT + k * 900, dt_h=0.25, price=0.08 if cheap[0] <= h < cheap[1] else 0.35,
                          t_out=15.0 if warm[0] <= h < warm[1] else 0.0, wind=3.0, irr=0.0, tmin=20.5, target=21.0,
                          tmax=21.5, hmin=20.0, hmax=22.0, **extra))
    return out


def runs_of(plan):
    """[(first, last) step of each planned run]."""
    out, k, rows = [], 0, plan.steps
    while k < len(rows):
        if rows[k]["tank"]:
            j = k
            while j + 1 < len(rows) and rows[j + 1]["tank"]:
                j += 1
            out.append((k, j))
            k = j + 1
        else:
            k += 1
    return out


def check_runs(plan, tk, name):
    n = tk.min_run_steps
    for a, b in runs_of(plan):
        ends_at_target = plan.steps[b]["tank_temp"] >= tk.target - tk.below_k - 0.005       # (rounded rows)
        assert b - a + 1 >= n or ends_at_target or b == len(plan.steps) - 1, (name, a, b, plan.steps[b]["tank_temp"])
    low = min(r["tank_temp"] for r in plan.steps)
    assert low >= tk.floor - 1e-6, (name, "below the floor", low)


p, s = params(), O.Settings(flow_max=45, min_on_steps=2, min_off_steps=2)

# ---------------------------------------------------------------- 1. where the runs go, the room before them
st = day()
tk = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0)
assert tk is not None and tk.nodes == [39.0, 40.0, 42.0, 44.0, 46.0, 48.0, 49.0] and tk.min_run_steps == 2, tk
assert tk.pel1[0] == 0.0 and abs(tk.pel0[0] - 1.2) < 1e-12 and abs(tk.pel0[14 * 4] - 0.75) < 1e-12   # learned runs
assert abs(tk.gain[0] - 3.0) < 1e-12
t = time.perf_counter()
plain = O.optimise(p, s, st, 21.0, False)
t_plain = time.perf_counter() - t
t = time.perf_counter()
plan = O.optimise(p, s, st, 21.0, False, tank=tk)
t_tank = time.perf_counter() - t
assert plain.ok and plan.ok, (plain.message, plan.message)
runs = runs_of(plan)
hours = [plan.steps[k]["ts"] for a, b in runs for k in range(a, b + 1)]
hours = sorted({(ts - MIDNIGHT) / 3600 for ts in hours})
print(f"runs at {hours} h; tank {plan.steps[0]['tank_temp']} -> min {min(r['tank_temp'] for r in plan.steps)} -> "
      f"end {plan.steps[-1]['tank_temp']} °C; tank €{plan.tank_cost:.3f} ({plan.tank_el_kwh:.2f} kWh, "
      f"{plan.tank_heat_kwh:.2f} kWh heat, {plan.tank_runs} runs); plan €{plan.cost:.3f} (without the tank "
      f"€{plain.cost:.3f}); {t_plain:.2f} s -> {t_tank:.2f} s")
# every run in the warm afternoon, most of the runs' electricity in its cheap hours (a last top-up may follow them)
# but for a run in the horizon's last hour: it costs what the end value of a full tank is worth (a tie, also with water nodes
# every 0.25 K)
day_h = [h for h in hours if h < 23.0]
assert runs and day_h and all(11.0 <= h < 18.0 for h in day_h), hours
cheap_kwh = sum(r["tank_pel"] * 0.25 for r in plan.steps if r["tank"] and r["price"] < 0.1)
day_kwh = sum(r["tank_pel"] * 0.25 for r in plan.steps[:92] if r["tank"])
assert cheap_kwh >= 0.75 * day_kwh, (cheap_kwh, day_kwh)
check_runs(plan, tk, "afternoon")
assert all("tank" not in r for r in plain.steps)
assert plan.tank_runs == len(runs) and plan.tank_cost > 0 and plan.tank_heat_kwh > 0
# the tank's electricity is in the plan: its steps' electricity and cost
k0 = runs[0][0]
row = plan.steps[k0]
assert row["q_set"] == 0 and row["tank_pel"] > 0 and abs(row["p_el"] - row["tank_pel"]) < 1e-3, row
assert abs(sum(r["tank_pel"] * 0.25 for r in plan.steps if r["tank"]) - plan.tank_el_kwh) < 0.01
# pre-heated: the room just before the first run warmer than in the plan without the tank
before, without = plan.steps[k0 - 1]["t_room"], plain.steps[k0 - 1]["t_room"]
print(f"room before the first run {before} °C (without the tank {without} °C)")
assert before > without + 0.01, (before, without)       # a little: the target holds the room
print("runs in the cheap afternoon, the room pre-heated ok")
# the plan comparison (ADR-0012 stage 3): the heat pump's own reheat (a run once the tank is the reheat delta below the
# target) in the dear hours costs more than the planned runs; compared at the plan's end tank
rc = TP.reheat_cost(tk, st, 5.0, plan.steps[-1]["tank_temp"])
assert rc > plan.tank_cost > 0, (rc, plan.tank_cost)
assert TP.reheat_cost(tk, st, 5.0) >= rc - 1e-9                       # an empty end costs the shortfall
far = TP.reheat_cost(tk, st, 15.0, plan.steps[-1]["tank_temp"])          # a run only far below the target: later, fewer
print(f"the heat pump's own reheat: €{rc:.3f} (delta 5 K), €{far:.3f} (15 K); planned runs €{plan.tank_cost:.3f} ok")
# the Energy flows card's plan hours: a run's heat as the hot water's, the tank after the hour; none without the tank
EF = importlib.import_module("wpo.ha.energy_flow")
fr = EF.plan_frames(p, plan.steps, 21.0, None, True, hours=48)
fr0 = EF.plan_frames(p, plain.steps, 21.0, None, True, hours=48)
h_run = int((plan.steps[k0]["ts"] - plan.steps[0]["ts"]) // 3600)
hr = [r for r in plan.steps if int((r["ts"] - plan.steps[0]["ts"]) // 3600) == h_run]
assert fr[h_run]["dhw_kw"] > 0 and fr[h_run]["tank_temp"] == hr[-1]["tank_temp"], (fr[h_run], hr[-1])
assert abs(fr[h_run]["heat_kw"] - fr[h_run]["house_kw"] - fr[h_run]["dhw_kw"]) < 0.02, fr[h_run]
assert all(f["dhw_kw"] is None and "tank_temp" not in f for f in fr0)
print(f"energy flows: the run hour {h_run}: hot water {fr[h_run]['dhw_kw']} kW, tank {fr[h_run]['tank_temp']} °C ok")

# ---------------------------------------------------------------- 2. the Minimum run time, the floor, a cold tank
tk3 = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=45, t0=41.0)
assert tk3.min_run_steps == 3
pl3 = O.optimise(p, s, st, 21.0, False, tank=tk3)
check_runs(pl3, tk3, "45 min")
cold = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=37.0)
plc = O.optimise(p, s, st, 21.0, False, tank=cold)
assert plc.ok and plc.steps[0]["tank"] and plc.steps[1]["tank"], [r["tank"] for r in plc.steps[:4]]
print(f"45-min runs {runs_of(pl3)}; a tank at 37 °C runs at once: {[r['tank_temp'] for r in plc.steps[:4]]} ok")

# a room below its lowest temperature (#184): the steering holds runs back there, so the plan heats the house first and
# starts the cold tank's run as soon as the room is warm enough; a run in progress past its Minimum run time ends too
ROOM0 = 20.3                                                         # the lowest temperature is 20.5
for running in (False, True):
    tkr = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=37.0, running=running)
    plr = O.optimise(p, s, st, ROOM0, running, tank=tkr)
    a = runs_of(plr)[0][0]
    rooms = [ROOM0] + [r["t_room"] for r in plr.steps]                   # the room at the start of each step
    print(f"room {ROOM0} °C, tank 37 °C{', a run in progress' if running else ''}: the run at step {a}, room {rooms[a]}")
    assert plr.ok and a > 0 and all(r["q_set"] > 0 for r in plr.steps[:a]), (a, [r["q_set"] for r in plr.steps[:a]])
    assert all(rooms[x] >= 20.5 - 0.01 for x, _ in runs_of(plr)), [(x, rooms[x]) for x, _ in runs_of(plr)]
    assert all(y < 20.5 + 0.01 for y in rooms[:a]), rooms[:a + 1]        # at once when the room is warm enough

# ---------------------------------------------------------------- 3. a power limit below the run's electricity
blocked = [11 * 4 <= k < 18 * 4 for k in range(96)]                 # the whole warm afternoon: 0.7 kW < 0.75 kW
stl = day(p_limit=[0.7 if b else None for b in blocked])
tkl = TP.tank_input(tank_model(), stl, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0)
assert all((tkl.gain[k] == 0.0) == blocked[k] for k in range(96))
pll = O.optimise(p, s, stl, 21.0, False, tank=tkl)
assert pll.ok and pll.tank_runs > 0 and not any(r["tank"] for r, b in zip(pll.steps, blocked) if b), \
    [k for k, r in enumerate(pll.steps) if r["tank"]]
check_runs(pll, tkl, "power limit")
fits = TP.tank_input(tank_model(), day(p_limit=1.2), p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0)
assert all(g > 0 for g in fits.gain)                                    # exactly the run's electricity: fits
print(f"power limit 0.7 kW 11-18 h: runs at {[(a / 4, b / 4) for a, b in runs_of(pll)]} h ok")

# ---------------------------------------------------------------- 4. the tank input: the gate and the fitted model
assert TP.tank_input(None, st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0) is None
assert TP.tank_input(TM.TankModel(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0) is None
assert TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=None) is None
assert TP.tank_input(tank_model(), st, p, floor=48, target=48, min_run_min=30, t0=46.0) is None
um = TP.tank_input(tank_model(bands=(20.0,)), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0)
assert um.pel1[0] > 0 and um.pel0[0] > 0, (um.pel0[0], um.pel1[0])  # no run learned near 0 °C: the fitted model's COP
assert um.pel0[0] > um.pel0[14 * 4] > 0                              # warmer: a better COP
print(f"fitted-model run at 0 °C: {um.pel0[0]:.3f} kW at the target, {um.pel1[0]:.4f} kW/K ok")

# ---------------------------------------------------------------- 5. the same values as the slow and simple reference
def same_as_reference(name, p_, s_, st_, tk_, t0=21.0, on0=False, **kw):
    checked = R.Checked(O)
    a = checked.plan(p_, s_, st_, t0, on0, tank=tk_, **kw)
    assert a.ok, (name, a.message)
    print(f"{name:42s} {checked.sp.NS} states: max value diff {checked.diff:.1e}, {checked.only_one} possible in only one, "
          f"runs {runs_of(a)}")
    assert checked.diff <= 1e-9 and checked.only_one == 0, name
    return a


short = day(16, cheap=(1.5, 3.5), warm=(1, 4))                          # 4 h: the reference is slow
gas = dict(hybrid=True, gas_eur_kwh=0.2, gas_kwh_m3=9.77, boiler_eff=0.95, boiler_min_kw=7.0, boiler_max_kw=20.0,
           boiler_flow_max=60.0, hybrid_parallel=True)
args = dict(floor=FLOOR, target=TARGET, min_run_min=30)
same_as_reference("learned run", p, s, short, TP.tank_input(tank_model(), short, p, t0=43.0, **args))
same_as_reference("fitted-model run, a run in progress", p, s, short,
                  TP.tank_input(tank_model(bands=(20.0,)), short, p, t0=44.5, running=True, **args), on0=True)
same_as_reference("drop levels, 45-minute runs", params(off_drop=0.25), s, short[:12],
                  TP.tank_input(tank_model(), short[:12], p, t0=41.5, floor=FLOOR, target=TARGET, min_run_min=45),
                  d0=-0.1)
shl = day(16, cheap=(1.5, 3.5), warm=(1, 4), p_limit=[0.5 if 6 <= k < 10 else None for k in range(16)])
same_as_reference("a room below its lowest temperature", p, s, short,
                  TP.tank_input(tank_model(), short, p, t0=39.5, **args), t0=20.3)
same_as_reference("the same, a run in progress", params(off_drop=0.25), s, short[:12],
                  TP.tank_input(tank_model(), short[:12], p, t0=41.0, running=True, **args), t0=20.3, on0=True)
same_as_reference("power limit, below the floor", p, s, shl, TP.tank_input(tank_model(), shl, p, t0=39.5, **args))
same_as_reference("gas boiler in parallel", p, O.Settings(flow_max=45, min_on_steps=2, min_off_steps=2, **gas),
                  short[:12], TP.tank_input(tank_model(), short[:12], p, t0=40.2, **args), t0=20.4)
print("numpy backward pass = pure-Python reference on the tank path ok")

# ---------------------------------------------------------------- 6. without the tank: the plans as before it
# fingerprints of the rounded rows (q_set, q, t_room, p_el, cost per step) and the totals, from the planner before the
# tank (commit b8c7a5a); "drop" renewed on 23 Dec 2026, when the backward pass went from a search to heat levels, "mild"
# on 24 Dec 2026, when the COP was cut off at 12 instead of 8; both that day again for the closer water nodes
# and on 28 Dec 2026 for those below 3 K (0.5777 -> 0.5786 and 1.3191 -> 1.3227 EUR, as many starts); on 30 Dec 2026 for the comfort target, the heat
# left in the house and the cost of a change; "drop" on 31 Dec 2026, when that cost went from 10 to 5 %
GOLD = {"mild": "f66f743c35bf", "drop": "adfad00be135"}


def fingerprint(pl):
    rows = [(r["q_set"], r["q"], r["t_room"], r["p_el"], r["cost"]) for r in pl.steps]
    return hashlib.sha256(repr((rows, round(pl.cost, 6), pl.starts)).encode()).hexdigest()[:12]


sw = [0.10 if (k // 8) % 3 == 0 else 0.45 if (k // 8) % 3 == 1 else 0.25 for k in range(48)]


def steps48(t_out):
    return [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=sw[k], t_out=t_out, wind=10.0, irr=0.0, tmin=20.5,
                   target=21.0, tmax=21.5, hmin=20.0, hmax=22.0) for k in range(48)]


fp = {"mild": fingerprint(O.optimise(p, O.Settings(flow_max=45, min_on_steps=2, min_off_steps=2), steps48(9.0), 21.0, False)),
      "drop": fingerprint(O.optimise(params(off_drop=0.25), O.Settings(flow_max=45, min_on_steps=2, min_off_steps=2),
                                     steps48(4.0), 21.0, True, d0=-0.1))}
print("fingerprints without the tank", fp)
assert fp == GOLD, (fp, GOLD)


# ---------------------------------------------------------------- 7. Tank preloading (ADR-0012 decision 11)
# a Maximum tank target equal to the Normal tank target: the input and the plan exactly as without it
same_top = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0, top=TARGET)
assert same_top.nodes == tk.nodes and same_top.top == TARGET and not any(same_top.fall2) and not any(same_top.pel2)
pl_same = O.optimise(p, s, st, 21.0, False, tank=same_top)
assert pl_same.steps == plan.steps and pl_same.cost == plan.cost
# the axis goes on to the top at most 2 K apart; above the target the loss and a learned run's electricity rise
TOP = 53.0
pre_tk = TP.tank_input(tank_model(), st, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0, top=TOP)
assert [round(v, 6) for v in pre_tk.nodes] == [39.0, 40.0, 42.0, 44.0, 46.0, 48.0, 49.666667, 51.333333, 53.0, 54.0], pre_tk.nodes
assert abs(pre_tk.fall2[0] - 0.15 * 0.25 / (TARGET - 20.0)) < 1e-12           # 0.15 K/h at 48 °C, ∝ (tank − 20 °C)
assert pre_tk.pel1[0] == 0.0 and pre_tk.pel2[0] > 0 and pre_tk.pel0[0] == tk.pel0[0], (pre_tk.pel1[0], pre_tk.pel2[0])
# a day of dear hours after a cheap afternoon: the afternoon's run stores heat above the target, the dear day has
# fewer runs, the plan is as cheap as with the store capped at the target
two = day(192)
cap = O.optimise(p, s, two, 21.0, False, tank=TP.tank_input(tank_model(), two, p, floor=FLOOR, target=TARGET,
                                                             min_run_min=30, t0=46.0))
tk_two = TP.tank_input(tank_model(), two, p, floor=FLOOR, target=TARGET, min_run_min=30, t0=46.0, top=TOP)
pre = O.optimise(p, s, two, 21.0, False, tank=tk_two)
assert cap.ok and pre.ok
hi1 = max(r["tank_temp"] for r in pre.steps[:96])
dear = lambda pl: sum(r["tank_pel"] * 0.25 for r in pl.steps[96:] if r["tank"])
print(f"preload: day 1 tank up to {hi1} °C (capped {max(r['tank_temp'] for r in cap.steps[:96])}); day 2 run "
      f"electricity {dear(pre):.2f} kWh (capped {dear(cap):.2f}); plan €{pre.cost:.3f} (capped €{cap.cost:.3f})")
assert hi1 > TARGET + 1.0, hi1
# as cheap with the comfort counted, as the plan does (the electricity alone may be a few cents more for a warmer room): the two
# are a tie here, within 0.4 % on any machine and with the heat in levels of 0.1 to 0.5 kW (12 cases, 1 Jan 2027)
total = lambda pl: pl.cost + sum(comfort_cost(s, a, r["t_room"], 0.0) for a, r in zip(two, pl.steps))
assert dear(pre) < dear(cap) - 0.1 and total(pre) < 1.005 * total(cap), (dear(pre), dear(cap), total(pre), total(cap))
assert max(r["tank_temp"] for r in pre.steps) <= TOP + 1e-6
check_runs(pre, tk_two, "preload")
# every run step carries its run's end (the tank after its last step): the Tank target the steering gives it
for a, b in runs_of(pre):
    assert all(pre.steps[i]["tank_end"] == pre.steps[b]["tank_temp"] for i in range(a, b + 1)), (a, b)
assert all("tank_end" not in r for r in pre.steps if not r["tank"])
# flat prices: no dear hours to store for; above the Normal tank target only for fewer, longer runs that make the whole
# plan (comfort counted) cheaper, as with water nodes every 0.25 K, or as good as equal (0.1 %: 0.1 cent of 7.46 EUR since a
# change of the heat costs 5 % in the choice, which this sum leaves out)
flat = day(96, cheap=(0, 0), warm=(0, 0))
plf = O.optimise(p, s, flat, 21.0, False, tank=TP.tank_input(tank_model(), flat, p, floor=FLOOR, target=TARGET,
                                                              min_run_min=30, t0=46.0, top=TOP))
plc = O.optimise(p, s, flat, 21.0, False, tank=TP.tank_input(tank_model(), flat, p, floor=FLOOR, target=TARGET,
                                                              min_run_min=30, t0=46.0))
end_of = lambda pl: tk.end_k * max(0.0, TARGET - pl.steps[-1]["tank_temp"])
whole = lambda pl: pl.cost + end_of(pl) + sum(comfort_cost(s, a, r["t_room"], 0.0) for a, r in zip(flat, pl.steps))
assert plf.ok and plf.tank_runs > 0 and (max(r["tank_temp"] for r in plf.steps) <= TARGET + 1e-6 or (
    plf.tank_runs <= plc.tank_runs and whole(plf) < 1.001 * whole(plc))), (plf.tank_runs, plc.tank_runs, whole(plf), whole(plc))
# the end value counts the tank only up to the target: no run in the last dear hours just to end above it
end_tk = TP.tank_input(tank_model(), day(24), p, floor=FLOOR, target=TARGET, min_run_min=30, t0=47.0, top=TOP)
ple = O.optimise(p, s, day(24), 21.0, False, tank=end_tk)
assert ple.ok and ple.tank_runs == 0, [r["tank"] for r in ple.steps]
print("Tank preloading: stores before a dear day, at flat prices only for fewer runs, no credit above the target ok")
same_as_reference("preloading (top 53 °C)", p, s, short,
                  TP.tank_input(tank_model(), short, p, t0=47.0, top=TOP, **args))
same_as_reference("preloading, a fitted-model run, a tank above the target", p, s, short,
                  TP.tank_input(tank_model(bands=(20.0,)), short, p, t0=50.5, top=TOP, **args))

# ---------------------------------------------------------------- 8. the hot-water hours (#87; tank_plan.run_hours)
from datetime import time as clock  # noqa: E402


def tank_h(steps, hours=None, t0=46.0, n=30, model=None, **kw):
    return TP.tank_input(model or tank_model(), steps, p, floor=FLOOR, target=TARGET, min_run_min=n, t0=t0, top=53.0,
                         hours=hours, **kw)


def hours_of(plan):
    """[(start hour, end hour, lowest tank just before it)] of the planned runs, hours from the first midnight."""
    out = []
    for a, b in runs_of(plan):
        before = plan.steps[a - 1]["tank_temp"] if a else None
        out.append((a / 4, (b + 1) / 4, before))
    return out


# hours 1: which steps
quarters = day()
ok, go = TP.run_hours(quarters, "12:00", "16:00", 2)
assert [k / 4 for k in range(96) if go[k]] == [12 + i / 4 for i in range(16)]
assert [k / 4 for k in range(96) if ok[k]] == [12 + i / 4 for i in range(15)]          # 30 minutes fit until 15:30
ok, go = TP.run_hours(quarters, clock(22, 0), clock(6, 0), 2)                                  # across midnight
assert all(go[k] == (k < 24 or k >= 88) for k in range(96)) and not ok[23] and ok[22]
assert TP.run_hours(quarters, "12:10", "13:05", 1)[1].index(True) == 49                      # 12:15, whole steps only
assert sum(TP.run_hours(quarters, "12:10", "13:05", 1)[1]) == 3
ok, go = TP.run_hours(quarters, "12:00", "12:30", 4)                                         # shorter than a run of an hour
assert ok == go and sum(ok) == 2
for same in (("00:00", "00:00"), ("12:00", "12:00"), (None, None), ("x", "12:00")):
    assert TP.run_hours(quarters, *same, 2) is None
print("the steps of the hours ok")

# hours 2: runs only within them, the cheap hours outside
nights = day(192, cheap=(1, 5), warm=(11, 18))                                            # cheap only in the first night
free = O.optimise(p, s, nights, 21.0, False, tank=tank_h(nights))
assert free.ok and any(a < 5 for a, _b, _y in hours_of(free)), hours_of(free)            # without the hours: at night
for lo, hi, args in ((12, 16, ("12:00", "16:00")), (22, 30, ("22:00", "06:00"))):
    tk = tank_h(nights, args)
    pl = O.optimise(p, s, nights, 21.0, False, tank=tk)
    assert pl.ok and pl.tank_runs > 0, pl.message
    runs = hours_of(pl)
    print(f"{args}: runs {runs}, tank min {min(r['tank_temp'] for r in pl.steps)}; €{pl.cost:.3f} (any hour €{free.cost:.3f})")
    for a, b, _y in runs:
        assert (lo <= a % 24 and b % 24 <= hi) if hi <= 24 else (a % 24 >= lo or b % 24 <= hi - 24), (args, runs)
    assert min(r["tank_temp"] for r in pl.steps) >= FLOOR - 1e-6
    assert pl.cost >= free.cost - 1e-6                                                    # a limit is never cheaper
    check_runs(pl, tk, args)
print("runs within the hours only ok")

# hours 3: a tank that cannot wait
cold = O.optimise(p, s, nights, 21.0, False, tank=tank_h(nights, ("12:00", "16:00"), t0=38.0))
assert cold.ok and cold.steps[0]["tank"] and cold.steps[1]["tank"], hours_of(cold)       # below the floor now: at once
first = hours_of(cold)[0]
assert first[1] <= 1.0, first                                                            # ... for a short run only
# a household that uses more than the tank holds: the runs outside the hours start with the tank at its floor
heavy = tank_model()
heavy.use_h = [0.6] * 24
big = O.optimise(p, s, nights, 21.0, False, tank=tank_h(nights, ("12:00", "13:00"), model=heavy))
late = [r for r in hours_of(big) if not 12 <= r[0] % 24 < 13]
low = min(r["tank_temp"] for r in big.steps)
print(f"heavy use, one hour a day: outside it {late}; tank min {low}")
assert big.ok and late and all(y is None or y < FLOOR + 1.6 for _a, _b, y in late), late
assert low > FLOOR - 1.5, low
# enough in the tank until noon: no run in the cheap night before it, and none planned by letting the tank run down
warm = O.optimise(p, s, nights, 21.0, False, tank=tank_h(nights, ("12:00", "16:00"), t0=45.0))
assert all(12 <= a % 24 < 16 for a, _b, _y in hours_of(warm)), hours_of(warm)
print("outside the hours only for the Tank floor ok")

# hours 4: no hours: exactly the plan as before
same_h = O.optimise(p, s, nights, 21.0, False, tank=tank_h(nights, ("00:00", "00:00")))
assert same_h.steps == free.steps and same_h.cost == free.cost
every = tank_h(nights, ("00:00", "23:59"))
assert every.start_ok is not None                                                        # a limit, however long
print("the same time in both: the plan as without the hours ok")

# hours 5: the same values as the reference
for name, kw in (("inside and outside", dict(hours=("01:00", "02:30"), t0=43.0)),
                 ("the tank near its floor", dict(hours=("02:00", "03:00"), t0=40.6)),
                 ("45-minute runs, a run in progress", dict(hours=("00:00", "00:30"), t0=41.0, n=45, running=True)),
                 ("15-minute runs", dict(hours=("02:00", "03:00"), t0=40.3, n=15))):
    same_as_reference(name, p, s, short, tank_h(short, **kw), on0="progress" in name)
# too short for any quarter hour: refused in the settings; a run planned outside them: the tank card says when
for a, b, fits in (("12:00", "12:15", True), ("12:05", "12:15", False), ("12:05", "12:25", False), ("12:05", "12:30", True),
                   ("23:50", "00:15", True), ("23:50", "00:10", False), ("00:00", "00:00", True)):
    assert TF.hours_fit(a, b) == fits == (TP.run_hours(quarters, a, b, 2) is None or any(TP.run_hours(quarters, a, b, 2)[1])), (a, b)
# a Tank floor below 40 °C (#146): the plan's floor is never below where the heat pump starts by itself
assert [TP.plan_floor(f, dk) for f, dk in ((40, -8), (45, -8), (30, -8), (35, -8), (30, -12), (30, None), (38, -2), (30, 8))] \
    == [40, 45, 32, 35, 30, 32, 38, 32]
# ... and with it a tank that falls below 40 °C in the morning waits for the hot-water hours
def early(floor):  # noqa: E302
    tk = TP.tank_input(tank_model(), nights, p, floor=floor, target=TARGET, min_run_min=30, t0=42.0, hours=("12:00", "16:00"))
    pl = O.optimise(p, s, nights, 21.0, False, tank=tk)
    assert pl.ok
    return [r for r in hours_of(pl) if r[0] < 12], min(r["tank_temp"] for r in pl.steps)
at40, at32 = early(40.0), early(32.0)  # noqa: E305
print(f"from 42 °C, hot water 12:00-16:00: floor 40 {at40}, floor 32 {at32}")
assert at40[0] and not at32[0] and 31.0 < at32[1] < 39.5, (at40, at32)
out = TP.outside_run(big.steps, "12:00", "13:00", MIDNIGHT)
assert out == MIDNIGHT + late[0][0] * 3600, (out, late)
assert TP.outside_run(big.steps, "12:00", "13:00", MIDNIGHT + 9 * 3600) == MIDNIGHT + late[1][0] * 3600    # the next one
assert TP.outside_run(warm.steps, "12:00", "16:00", MIDNIGHT) is None and TP.outside_run(big.steps, "00:00", "00:00", 0) is None
print("hot-water hours ok")

# the replan: the optimiser gets a tank only with a tank source, a usable model and Plan hot water on (#109)
async def replan(tank_source=True, model=True, mode=None, top100="Installed", hot=True):
    src = S.src                                        # the coordinator keeps the dict: a new one per setup
    S.src = {**src, "tank_temp": "sensor.tank", "dhw_installed": "sensor.dhw_installed"} if tank_source else dict(src)
    try:
        hass, c = S.setup(S.fc)
    finally:
        S.src = src
    hass.states.set("sensor.tank", 44.0)
    if top100 is not None:                             # not a tank when HeishaMon's DHW installed (TOP100) says so (#39)
        hass.states.set("sensor.dhw_installed", top100)
    if model:
        c.local_fit.tank = tank_model()
    c.settings["plan_hot_water"] = hot
    if mode:
        c.settings["mode"] = mode
    c.live.update_target()
    seen = []
    orig = O.optimise

    def spy(*a):
        seen.append(a[10] if len(a) > 10 else None)
        return orig(*a)
    rp = importlib.import_module("wpo.plan.plan_process")
    rp.optimise = spy
    try:
        t = time.perf_counter()
        await c.planner.async_replan()
        dt = time.perf_counter() - t
    finally:
        rp.optimise = orig
    return c.planner.plan, seen[0], dt


async def main():
    base, tk0, _ = await replan(tank_source=False)
    for kw in (dict(model=False), dict(mode="on"), dict(hot=False), dict(tank_source=False, model=True), dict(top100="Not installed")):
        pl, tkx, _ = await replan(**kw)
        assert tkx is None and pl.steps == base.steps and pl.cost == base.cost, kw
    assert tk0 is None and all("tank" not in r for r in base.steps)
    for top100 in ("unknown", None):                   # no value of TOP100, a real tank temperature: a tank (#120)
        assert (await replan(top100=top100))[1] is not None, top100
    times = {False: [], True: []}
    for _ in range(2):                                 # interleaved: the machine's load hits both alike
        for with_tank in (False, True):
            pl, tkx, dt = await replan(tank_source=True, model=with_tank)
            assert (tkx is not None) == with_tank
            times[with_tank].append(dt)
    assert pl.ok and "tank" in pl.steps[0] and pl.steps[0]["tank_temp"] is not None
    assert pl.baseline_tank_cost != 0.0 and base.baseline_tank_cost == 0.0     # the reheat in the comparison
    a, b = min(times[False]), min(times[True])
    print(f"replan on the smoke test's setup ({len(pl.steps)} steps): {a:.2f} s without the tank, {b:.2f} s with it "
          f"({len(tkx.nodes)} tank nodes, {tkx.min_run_steps + 1} run-timer states; x{b / a:.1f})")
    print("no tank, no model or mode on: the plan as without the tank ok")

asyncio.run(main())
print("tank plan ok")
