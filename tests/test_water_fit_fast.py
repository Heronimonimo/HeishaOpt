"""The Water loop model's simulation on prepared rows (water_loop_error: _water_rows + _water_run, 18 Dec) gives
exactly what the row-by-row one gave (_water_loop_error_py): the same arithmetic in the same order, on rows with gaps,
defrosts, hot water, missing readings, noise and the heat pump off."""
import importlib, os, random, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T  # noqa: F401  (stand-in HA, the package as "wpo")
F = importlib.import_module("wpo.models.fit"); M = importlib.import_module("wpo.models.house_model")

truth = M.Params(water_mass=0.2, emitter_u=0.16, emitter_n=1.3)
def series(days, seed, rough):
    g, out, x, ts = random.Random(seed), [], 12.0, 1.79e9
    for k in range(12 * 24 * days):
        q = 3.0 + g.random() if (k // 12) % 3 != 2 else (0.1 if g.random() < 0.2 else 0.0)
        x2, _ = M.water_step(truth, x, q, 1 / 12)
        w = 20.5 + 0.5 * (x + x2) + g.gauss(0, 0.3)
        dt = q / (14.0 * 4.186 / 60)
        r = {"ts": ts, "room": 20.5 + g.gauss(0, 0.1), "q": q, "flow": w + dt / 2, "inlet": w - dt / 2,
             "flow_min": w + dt / 2 - 0.1, "dhw": 0.0, "lpm": 14.0}
        if rough:
            u = g.random()
            if u < 0.02: r["flow_min"] = r["inlet"] - 3.0          # a defrost
            elif u < 0.04: r["dhw"] = 2.5                           # hot water
            elif u < 0.06: r["flow"] = None                         # no flow reading
            elif u < 0.08: r["inlet"] = float("nan")                # no inlet: the outlet less half the ΔT
            elif u < 0.09: r["room"] = None
            elif u < 0.10: r["q"] = -0.2
            ts += 900 if g.random() < 0.01 else 0                   # a gap
        out.append(r)
        ts += 300
        x = x2
    g.shuffle(out)                                                  # the rows' order is the function's to fix
    return out

loop = [[0.0, 0.0], [3.0, 3.0 / (14 * 4.186 / 60)], [6.0, 6.0 / (14 * 4.186 / 60)]]
cases = 0
for days, seed, rough in ((3, 1, False), (5, 2, True), (8, 3, True)):
    rows = series(days, seed, rough)
    for lp in (loop, []):
        for u, n, c in ((0.16, 1.3, 0.2), (0.05, 1.0, 0.02), (0.4, 1.6, 0.6), (0.11, 1.2, 0.0), (1.5, 1.1, 0.35)):
            p = M.Params(emitter_u=u, emitter_n=n, heat_loss=0.22, loop_dt=lp)
            a, b = F.water_loop_error(rows, p, c), F._water_loop_error_py(rows, p, c)
            assert a == b, (days, seed, u, n, c, {k: (a[k], b[k]) for k in a if a[k] != b[k]})
            cases += 1
assert F.water_loop_error([], M.Params(), 0.2) == F._water_loop_error_py([], M.Params(), 0.2)

# the whole fit on the prepared rows (7 days of 5-minute rows)
rows = series(7, 5, True)
start = M.Params(water_mass=0.1, emitter_u=0.11, emitter_n=1.3, heat_loss=0.22, loop_dt=loop)
t0 = _t.perf_counter(); r = F.fit_water_loop(rows, start, 1.2, True, False); tf = _t.perf_counter() - t0
assert r["water_mass"] is not None and set(r["n_scores"]) == set(F.EMITTER_N_GRID), r
print(f"water loop simulation on prepared rows ok ({cases} cases identical; 7-day fit {tf:.2f} s)")
