"""The plan's backward pass once more, slow and simple: one state at a time through the choices the forward pass reads
(options.py). The real one (values.PlanValues) must give the same values: test_plan_numpy.py, test_tank_plan.py."""
import importlib, itertools, math
import numpy as np
HS = importlib.import_module("wpo.plan.heat_search")
OP = importlib.import_module("wpo.plan.options")
SP = importlib.import_module("wpo.plan.step_physics")
SS = importlib.import_module("wpo.plan.state_space")
PRECISE = [importlib.import_module("wpo.plan." + m) for m in ("backward", "heat_search", "step_values")]


def set_real(real):
    """The number format of the backward pass (state_space.REAL)."""
    for module in PRECISE:
        module.REAL = real


def read_every_heat(search):
    """heat_search.HeatSearch.best without its choice of heats."""
    heat, point = np.indices((search.heats, len(search.top))).reshape(2, -1)
    return search.table.read(search.look(heat, point)).reshape(search.heats, len(search.top), -1).min(axis=0)


def every_heat(value, low, high):
    """The best of the backward pass's heats and the highest possible one."""
    heats = OP.heat_levels(low, high)
    if len(heats) > 1 and value(low) < OP.INF and value(high) == OP.INF:
        heats.append(OP.highest_possible(value, low, high))
    best = min(heats, key=value)
    return best if value(best) < OP.INF else None


def reference_step(sp, step, mass, k, after, rooms):
    """The value of every state at step k in these rooms (places in the grid), from the values after it: per state index a
    list."""
    options, times = OP.Options(sp, every_heat), sp.timers
    timers = [SS.TimerState(*state) for state in
              itertools.product(range(times.heat_pumps), range(times.sources), range(times.runs))]
    physics = SP.StepPhysics(sp.p, sp.s, sp.A, step, mass, sp.cop_memo)
    values = [[math.inf] * len(rooms) for _ in range(sp.NS)]
    floor = SS.tank_floor_penalty(sp, step) or [0.0]
    nodes = itertools.product(enumerate(sp.DL), enumerate(sp.XN), enumerate(sp.TN))
    for (j, drop), (w, excess), (t, tank) in nodes:
        node = (j * sp.NW + w) * sp.NT + t
        for i, room in enumerate(rooms):
            here = OP.Here(options, physics, k, after, SS.State(0, 0, 0, sp.grid[room], excess, drop, tank))
            for state in timers:
                best = min((option.value for option in here.options(state)), default=math.inf)
                if best >= OP.BIG / 1e3 and times.held_on(state) and physics.qhi > 0 and here.stage(
                        physics.qlo, times.held_ramp(state), 0.0) is None:       # too warm: it stops by itself
                    best = min((option.value for option in here.options(times.way_out(state))), default=math.inf)
                if best < OP.BIG / 1e3:
                    values[times.base(*state) * sp.NC + node][i] = best + floor[t]
    return values


class Checked:
    """Instead of optimizer.PlanValues: every value, checked with the reference. Step by step, each from the same values after
    it, and in every EVERY-th room, another one each step: a mistake anywhere shows in some step."""
    EVERY = 5

    def __init__(self, optimizer):
        self.optimizer, self.plan_values = optimizer, optimizer.PlanValues
        self.diff, self.only_one, self.sp = 0.0, 0, None       # the greatest difference (€); states possible in only one

    def __call__(self, sp, steps, mass, end, *_):
        values, self.sp = self.plan_values(sp, steps, mass, end), sp
        found = [np.minimum(value, OP.BIG).tolist() for value in values]
        for k, step in enumerate(steps):
            rooms = range(k % self.EVERY, sp.G, self.EVERY)
            for row, expected in zip(found[k], reference_step(sp, step, mass[k], k, found[k + 1], rooms)):
                for room, b in zip(rooms, expected):
                    a = row[room]
                    if a < OP.BIG and b < OP.BIG:
                        self.diff = max(self.diff, abs(a - b))
                    else:
                        self.only_one += (a < OP.BIG) != (b < OP.BIG)
        return values

    def plan(self, *args, **kw):
        """optimise() with every heat tried and in the reference's precision."""
        best, HS.HeatSearch.best = HS.HeatSearch.best, read_every_heat
        set_real(np.float64)
        try:
            self.optimizer.PlanValues = self
            return self.optimizer.optimise(*args, **kw)
        finally:
            self.optimizer.PlanValues, HS.HeatSearch.best = self.plan_values, best
            set_real(SS.REAL)
