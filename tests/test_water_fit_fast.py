"""The Water loop model's fit (models/water_loop_fit.py): the simulation over prepared stretches gives what one row by
row with house_model.water_step gives, on rows with gaps, defrosts, hot water, missing readings, noise and the heat pump
off; and the search finds the least error, also with much water and from a poor start."""
import importlib, math, os, random, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T  # noqa: F401  (stand-in HA, the package as "wpo")
F = importlib.import_module("wpo.models.fit"); WL = importlib.import_module("wpo.models.water_loop_fit"); M = importlib.import_module("wpo.models.house_model")


def loop_error(rows, p, c):
    return WL.Stretches(rows, p).result(p, c)



TRUTH = M.Params(water_mass=0.2, emitter_u=0.16, emitter_n=1.3)
def series(days, seed, rough, truth=TRUTH):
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


def row_by_row(rows5, p, c):
    """Stretches.result as simply as it can be written."""
    ok = lambda *vs: all(isinstance(v, (int, float)) and math.isfinite(v) for v in vs)
    heats = lambda r: ok(r["q"]) and r["q"] >= F.HEATING_KW
    skip = lambda r: (ok(r["flow_min"], r["inlet"]) and r["flow_min"] < r["inlet"] - 1.0) or r["dhw"] > F.DHW_MAX_KW \
        or not ok(r["room"], r["q"])
    water = M.Params(**{**p.as_dict(), "water_mass": c if c > 0 else M.WATER_MASS_DEFAULT})
    rr, x, sq, steady, days = sorted(rows5, key=lambda r: r["ts"]), None, 0.0, 0.0, {}
    for prev, r in zip(rr, rr[1:]):
        if skip(r) or r["ts"] - prev["ts"] > 600:
            x = None
            continue
        if x is None:
            if not heats(prev) or not ok(prev["flow"], prev["room"]) or skip(prev):
                continue
            x = F.water_in(p, prev) - prev["room"]
        x2 = M.water_step(water, x, max(0.0, r["q"]), 1 / 12)[0]
        if heats(r) and ok(r["flow"]):
            e = r["room"] + 0.5 * (x + x2) - F.water_in(p, r)
            d = days.setdefault(int(r["ts"]) // 86400, [0.0, 0])
            d[0], d[1], sq = d[0] + e * e, d[1] + 1, sq + e * e
            steady += (r["room"] + M.water_steady(p, r["q"]) - F.water_in(p, r)) ** 2
        x = x2
    n = sum(d[1] for d in days.values())
    return math.sqrt(sq / n), math.sqrt(steady / n), n / 12, days


# ---- the simulation
cases = 0
for days, seed, rough in ((3, 1, False), (5, 2, True), (8, 3, True)):
    rows = series(days, seed, rough)
    for lp in (loop, []):
        for u, n, c in ((0.16, 1.3, 0.2), (0.05, 1.0, 0.02), (0.4, 1.6, 0.6), (0.11, 1.2, 0.0), (1.5, 1.1, 0.35)):
            p = M.Params(emitter_u=u, emitter_n=n, heat_loss=0.22, loop_dt=lp)
            a, (rmse, steady, hours, per_day) = loop_error(rows, p, c), row_by_row(rows, p, c)
            assert abs(a["rmse"] - rmse) < 1e-9 * rmse and abs(a["rmse_steady"] - steady) < 0.01, (days, seed, u, n, c)
            assert abs(a["hours"] - hours) <= 0.05 and a["enough"] == (hours >= 24.0), (a["hours"], hours)
            assert a["days"].keys() == per_day.keys(), (a["days"], per_day)
            assert all(a["days"][d][1] == v[1] and abs(a["days"][d][0] - v[0]) < 1e-9 * v[0] for d, v in per_day.items())
            cases += 1
assert loop_error([], M.Params(), 0.2)["rmse"] is None

# ---- the search: the water that made the rows (U within 5 %, the capacity 10 % + 0.01), from any start the same, and nothing beside it is better
t0 = _t.perf_counter()
for u, n, c in ((0.16, 1.3, 0.2), (0.08, 1.4, 0.45), (0.3, 1.0, 0.05), (0.45, 1.1, 0.1)):
    rows = series(6, 5, True, M.Params(water_mass=c, emitter_u=u, emitter_n=n))
    found = []
    for start_u, start_c in ((0.11, 0.1), (0.4, 0.5), (0.095, 0.03)):   # U within five times the start: the range searched
        p = M.Params(water_mass=start_c, emitter_u=start_u, emitter_n=n, heat_loss=0.22, loop_dt=loop)
        r = WL.fit_water_loop(rows, p, n, False, False)
        found.append((r["emitter_u_fitted"], r["water_mass"]))
    (u1, c1), p = found[0], M.Params(emitter_n=n, heat_loss=0.22, loop_dt=loop)
    assert all(abs(a / u1 - 1) < 0.01 and abs(b / c1 - 1) < 0.02 for a, b in found), found
    assert abs(u1 / u - 1) < 0.05 and abs(c1 - c) < 0.01 + 0.1 * c, (u, c, found)
    err = lambda a, b: loop_error(rows, M.Params(**{**p.as_dict(), "emitter_u": u1 * a}), c1 * b)["rmse"]
    assert all(err(a, b) > err(1, 1) for a, b in ((0.97, 1), (1.03, 1), (1, 0.95), (1, 1.05), (0.97, 1.06), (1.03, 0.94))), (u, c)

# ---- two valleys: much water, noisy, from a start with little water and too good emitters. From one start the search ended
# at the least water allowed (0.02 kWh/K, error 1.59 K)
truth, g = M.Params(water_mass=0.45, emitter_u=2 / 12 ** 1.4, emitter_n=1.4), random.Random(0)
rows, x = [], 12.0
for k in range(288 * 3):
    q = 2.0 * (1 + 0.3 * g.random()) if (k // 12) % 6 != 5 else 0.0
    x2, _ = M.water_step(truth, x, q, 1 / 12)
    w, half, x = 20.5 + 0.5 * (x + x2) + g.gauss(0, 1.0), q / (14 * 4.186 / 60) / 2, x2
    rows.append({"ts": 1.79e9 + 300 * k, "room": 20.5, "q": q, "flow": w + half, "inlet": w - half, "flow_min": w + half - 0.1,
                 "dhw": 0.0, "lpm": 14.0})
r = WL.fit_water_loop(rows, M.Params(water_mass=0.1, emitter_u=3 / 12 ** 1.4, emitter_n=1.4, heat_loss=0.22, loop_dt=loop), 1.2)
assert r["rmse"] < 1.1 and 0.35 < r["water_mass"] < 0.55, r

# ---- the whole fit, over every exponent
rows = series(7, 5, True)
start = M.Params(water_mass=0.1, emitter_u=0.11, emitter_n=1.3, heat_loss=0.22, loop_dt=loop)
t1 = _t.perf_counter()
r = WL.fit_water_loop(rows, start, 1.2, True, False)
assert r["water_mass"] is not None and set(r["n_scores"]) == set(WL.EMITTER_N_GRID), r
print(f"water loop fit ok ({cases} simulations as row by row; 12 searches {t1 - t0:.2f} s; a 7-day fit "
      f"{_t.perf_counter() - t1:.2f} s)")
