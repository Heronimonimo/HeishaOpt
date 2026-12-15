"""Frequency limits (models/frequency_limits.py, Q16/Q21, issue #9): learning per grid point from 5-minute rows (starts, stops,
defrosts, hot water and cooling left out; the maximum held, the minimum held, the minimum stable frequency), the
maximum never lower when colder, the fallback order Model file → Series file → learned → interpolated, the conservative
lookup between grid points, and an export that carries aggregated values only."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
FL = importlib.import_module("wpo.models.frequency_limits")
CFG = importlib.import_module("wpo.config")

GRID = [-20, -15, -10, -7, -2, 2, 7, 12, 15, 20]
T0 = 1_700_000_000


def run(start, n, hz, reading, **kw):
    """n consecutive 5-minute rows at a frequency (a number or a list) and reading."""
    hzs = hz if isinstance(hz, list) else [hz] * n
    return [{"ts": start + i * 300, "hz": hzs[i], "hp_out": reading, "dfr": 0, "dhw": 0, "heat": 3.0, **kw}
            for i in range(n)]


# --- learning: a long run at the limit (47 Hz at 1 °C) and at the floor (19/20 Hz alternating at 6 °C)
rows = run(T0, 60, 47.0, 1.0) + run(T0 + 86400, 60, [19.0, 20.0] * 30, 6.0)
L = {r["outdoor_c"]: r for r in FL.learn(rows, GRID)}
assert L[2]["max_hz"] == 47.0 and L[2]["hours"] > 4.5, L[2]
assert 19.0 <= L[7]["min_hz"] <= 20.0 and 19.0 <= L[7]["min_stable_hz"] <= 20.0, L[7]
assert L[-20]["max_hz"] is None and L[-20]["hours"] == 0                 # nothing seen: blank
assert L[7]["max_hz"] <= 20.0 and L[2]["max_hz"] == 47.0               # warmer than 2 °C: only the floor was seen

# starts, stops, defrosts, hot water and cooling are left out
noisy = run(T0, 1, 10.0, 1.0) + run(T0 + 300, 50, 47.0, 1.0)            # a start row (10 Hz) before the run
noisy[5]["dfr"] = 0.4; noisy[6]["hz"] = 75.0                            # a defrost row, and the one after it at 75 Hz
noisy += run(T0 + 20000, 30, 60.0, 1.0, dhw=1.0)                        # hot water at 60 Hz
noisy += run(T0 + 40000, 30, 65.0, 1.0, heat=-2.0)                      # cooling at 65 Hz
st = FL.steady_rows(noisy)
assert all(r["hz"] == 47.0 for r in st), sorted({r["hz"] for r in st})
assert FL.learn(noisy, GRID)[GRID.index(2)]["max_hz"] == 47.0

# minimum stable frequency: a level held only in short bursts (10 minutes) is not stable
bursts = []
for k in range(10):
    bursts += run(T0 + k * 7200, 2, 25.0, 6.0) + run(T0 + k * 7200 + 600, 10, 30.0, 6.0)
lb = {r["outdoor_c"]: r for r in FL.learn(bursts, GRID)}
assert lb[7]["min_stable_hz"] == 30.0, lb[7]

# monotonic enforcement: a colder maximum below a warmer one takes the warmer
m = FL.enforce_monotonic([{"outdoor_c": -7, "max_hz": 40.0}, {"outdoor_c": -2, "max_hz": 47.0},
                          {"outdoor_c": 2, "max_hz": None}, {"outdoor_c": 7, "max_hz": 35.0}])
assert [r["max_hz"] for r in m] == [47.0, 47.0, None, 35.0] and m[0]["raised"] == ["max_hz"]

# --- fallback order: Model file, then Series file, then learned, then interpolated
model = [{"outdoor_c": g, "min_hz": 19.5 if g >= 2 else None, "max_hz": {-7: 59.0}.get(g), "min_stable_hz": None,
          "source": "x"} for g in GRID]
series = [{"outdoor_c": g, "min_hz": None, "max_hz": 35.0 if g == 20 else None, "min_stable_hz": None, "note": "x"}
          for g in GRID]
learned = [{"outdoor_c": g, "min_hz": 18.0, "max_hz": {2: 47.0, 7: 40.0}.get(g), "min_stable_hz": 20.0,
            "hours": 10.0} for g in GRID]
R = {r["outdoor_c"]: r for r in FL.resolve(model, series, learned, GRID)}
assert R[-7]["max_hz"] == 59.0 and R[-7]["origin"]["max_hz"] == FL.ORIGIN_MODEL
assert R[20]["max_hz"] == 35.0 and R[20]["origin"]["max_hz"] == FL.ORIGIN_SERIES
assert R[2]["max_hz"] == 47.0 and R[2]["origin"]["max_hz"] == FL.ORIGIN_LEARNED
assert R[2]["min_hz"] == 19.5 and R[-7]["min_hz"] == 18.0                # the Model file's minimum wins where it has one
assert R[-2]["origin"]["max_hz"] == FL.ORIGIN_INTERP and 47.0 <= R[-2]["max_hz"] <= 59.0
assert R[12]["origin"]["max_hz"] == FL.ORIGIN_INTERP                     # between 7 (40) and 20 (35)
assert R[-20]["max_hz"] is None                                         # nothing colder than -7 to interpolate from
hz = [R[g]["max_hz"] for g in GRID if R[g]["max_hz"] is not None]
assert all(a >= b for a, b in zip(hz, hz[1:])), hz                      # never lower when colder
s = FL.status(list(R.values()))
assert 2 in s["estimated_locally_c"] and -20 in s["unknown_c"] and "issue #9" in s["note"]
assert FL.status(FL.resolve([{"outdoor_c": g, "min_hz": 19.5, "max_hz": 40.0, "source": "x"} for g in GRID],
                            None, None, GRID))["note"] is None

# --- a file value's confidence: locally learned values overrule it after YIELD_HOURS (low: as soon as learned)
def one(conf_row, hours, **extra):
    m = [{"outdoor_c": g, "min_hz": 19.0, "max_hz": 60.0, "source": "owner reports", **conf_row} for g in GRID]
    lr = [{"outdoor_c": g, "min_hz": 22.0, "max_hz": 55.0, "min_stable_hz": None, "hours": hours} for g in GRID]
    return {r["outdoor_c"]: r for r in FL.resolve(m, None, lr, GRID)}[2]


assert FL.YIELD_HOURS["low"] == FL.MIN_HOURS < FL.YIELD_HOURS["medium"] < FL.YIELD_HOURS["high"]
r = one({"confidence": "low"}, FL.MIN_HOURS)
assert r["min_hz"] == 22.0 and r["max_hz"] == 55.0 and r["origin"]["min_hz"] == FL.ORIGIN_LEARNED
assert set(r["overruled"]) == {"min_hz", "max_hz"} and r["confidence"]["min_hz"] == "low"
r = one({"confidence": "medium"}, FL.MIN_HOURS)                       # medium: not yet
assert r["min_hz"] == 19.0 and r["origin"]["min_hz"] == FL.ORIGIN_MODEL and "overruled" not in r
r = one({"confidence": "medium"}, FL.YIELD_HOURS["medium"])
assert r["min_hz"] == 22.0
r = one({}, FL.YIELD_HOURS["medium"])                                 # no confidence: high
assert r["min_hz"] == 19.0 and r["confidence"]["min_hz"] == "high"
r = one({}, FL.YIELD_HOURS["high"])                                   # ... but learned values always win in the end
assert r["min_hz"] == 22.0
r = one({"confidence": "high", "max_hz_confidence": "low"}, FL.MIN_HOURS)   # per value
assert r["min_hz"] == 19.0 and r["max_hz"] == 55.0 and r["overruled"] == ["max_hz"]
assert FL.confidence({"confidence": "bogus"}, "min_hz") == "high"
print("confidence ok")

# conservative lookup between grid points: the warmer neighbour's maximum
rows_known = [{"outdoor_c": -7, "max_hz": 59.0}, {"outdoor_c": -2, "max_hz": 47.0}, {"outdoor_c": 7, "max_hz": 35.0}]
assert FL.max_hz_at(rows_known, -5) == 47.0 and FL.max_hz_at(rows_known, -9) == 59.0
assert FL.max_hz_at(rows_known, 30) == 35.0 and FL.max_hz_at(rows_known, None) is None
cap = importlib.import_module("wpo.models.capacity")
steps = FL.steps_from_grid(rows_known)
assert cap.freq_limit(steps, -9) == 59.0 and cap.freq_limit(steps, -5) == 47.0 and cap.freq_limit(steps, 12) == 35.0

# --- the export: the Model file's layout, a source per value, aggregated only
y = FL.export_yaml("MDC05J3E5", "0.28.0", ("2026-11-01", "2026-12-01"), FL.learn(rows, GRID))
doc = CFG.parse(y)
assert doc["model"] == "MDC05J3E5" and [r["outdoor_c"] for r in doc["frequency_limits"]] == GRID
for r in doc["frequency_limits"]:
    assert set(r) <= {"outdoor_c", "min_hz", "max_hz", "min_stable_hz", "hours", "source", "note"}, r
    assert (r.get("source") or "").startswith("user export") or r.get("note"), r
assert "unit_heat_factor" not in doc and "unit_defrost_factor" not in doc      # no unit level factors
assert str(T0) not in y and "sensor." not in y and "latitude" not in y        # no time series, entities or location


# --- in the coordinator: a Model whose file has blanks (the 7 kW J) learns them from the hourly statistics
import asyncio


async def coordinator():
    hass, c = _T.setup(_T.fc)
    c.local_fit.model_code = "MDC07J3E5"
    lim0 = c.local_fit.frequency_limits()                                         # before learning: the files alone
    assert lim0 and lim0["learned"] is None and lim0["status"]["note"], lim0
    # the recorder's hourly statistics: 6 h held at 47 Hz at 1 °C, 6 h at 19-20 Hz at 6 °C
    hist = ([{"ts": T0 + h * 3600, "hz": 47.0, "hz_spread": 0.5, "hp_out": 1.0, "dhw": 0.0, "heat": 3.0} for h in range(6)]
            + [{"ts": T0 + 86400 + h * 3600, "hz": 19.0 + h % 2, "hz_spread": 1.0, "hp_out": 6.0, "dhw": 0.0, "heat": 2.0}
               for h in range(6)])

    async def _hourly():
        return hist
    c.local_fit._hourly_freq_rows = _hourly
    await c.local_fit.async_learn_frequency_limits()
    rows = {r["outdoor_c"]: r for r in c.local_fit.frequency_limits()["rows"]}
    assert rows[2]["max_hz"] == 47.0 and rows[2]["origin"]["max_hz"] == FL.ORIGIN_LEARNED, rows[2]
    assert c.local_fit.freq_steps() and dict((th, hz) for th, hz in c.local_fit.freq_steps())[2] == 47.0
    y = await c.local_fit.async_hardware_export()
    assert CFG.parse(y)["model"] == "MDC07J3E5" and "user export" in y
    c.local_fit.model_code = "MDC05J3E5"                                            # the Model file's steps in use
    assert c.local_fit.freq_steps() == [(-11.0, 68.5), (-4.0, 58.5), (4.0, 46.5), (None, 33.5)], c.local_fit.freq_steps()

asyncio.run(coordinator())
print("frequency limits ok")

# --- the maximum as steps (frequency_max_steps): flat between the steps, the grid rows follow, blanks filled flat
STEPS = [{"up_to_c": -15, "max_hz": 69.0, "confidence": "medium", "source": "s"},
         {"up_to_c": -5, "max_hz": 59.0, "source": "s"}, {"up_to_c": 4, "max_hz": 47.0, "source": "s"},
         {"up_to_c": None, "max_hz": 35.0, "source": "s"}]
fs = FL.file_steps(STEPS)
assert fs == [(-15.0, 69.0), (-5.0, 59.0), (4.0, 47.0), (None, 35.0)], fs
assert [FL.step_at(fs, t) for t in (-20, -15, -14, -5, -4, 4, 5, 30)] == [69, 69, 59, 59, 47, 47, 35, 35]
assert FL.max_hz_at([], -3.0, fs) == 47.0 and FL.max_hz_at([], 4.5, fs) == 35.0
R = {r["outdoor_c"]: r for r in FL.resolve(None, None, None, GRID, STEPS)}
assert [R[g]["max_hz"] for g in GRID] == [69, 69, 59, 59, 47, 47, 35, 35, 35, 35], [R[g]["max_hz"] for g in GRID]
assert R[-20]["confidence"]["max_hz"] == "medium" and R[-7]["confidence"]["max_hz"] == "high"
# blanks of the maximum: the warmer neighbour's value (flat), not a slope
gaps = [{"outdoor_c": g, "min_hz": 19.5, "max_hz": {-20: 78.0, 2: 60.0}.get(g), "source": "s"} for g in GRID]
G = {r["outdoor_c"]: r for r in FL.resolve(gaps, None, None, GRID)}
assert G[-10]["max_hz"] == 60.0 and G[-2]["max_hz"] == 60.0 and G[7]["max_hz"] is None, G

# --- the hourly maximum per 1 °C of the reading: whole steady hours only, a defrost hour left out
T1 = T0 - T0 % 3600
hr = run(T1, 12, 58.6, -6.0) + run(T1 + 3600, 12, 58.6, -6.0) + run(T1 + 7200, 12, 47.0, 1.0) \
    + run(T1 + 10800, 12, 47.0, 1.0) + run(T1 + 14400, 12, 34.0, 7.0) + run(T1 + 18000, 12, 35.0, 7.0)
dh = run(T1 + 30000 - 30000 % 3600 + 3600, 12, 58.0, 2.0)
dh[3]["dfr"] = 1.0                                     # a defrost hour at 58 Hz: too few steady rows left
H = {h["outdoor_c"]: h for h in FL.hourly_max(hr + dh)}
assert H[-6]["max_hz"] == 58.6 and H[-6]["hours"] == 2 and H[-6]["near_hours"] == 2, H[-6]
assert H[1]["max_hz"] == 47.0 and H[7]["max_hz"] == 35.0 and H[7]["near_hours"] == 2, H
assert 2 not in H, H                                   # the defrost hour does not count
D = FL.draft_steps(list(H.values()))
assert [(d["up_to_c"], d["max_hz"]) for d in D] == [(-6, 58.6), (1, 47.0), (None, 35.0)], D
y = FL.export_yaml("MDC05J3E5", "x", ("2026-01-01", "2026-02-01"), FL.learn(hr, GRID), list(H.values()))
assert "hourly_max_hz:" in y and "frequency_max_steps:" in y and "up_to_c: -6" in y, y
print("frequency max steps + hourly max ok")

# --- the warmest step unknown (max_hz null): no maximum there, the colder steps flat
UNK = [{"up_to_c": -4, "max_hz": 78.5, "source": "s"}, {"up_to_c": -2, "max_hz": 68.5, "source": "s"},
       {"up_to_c": None, "max_hz": None, "note": "unknown"}]
fu = FL.file_steps(UNK)
assert FL.step_at(fu, -10) == 78.5 and FL.step_at(fu, -3) == 68.5 and FL.step_at(fu, 0) is None, fu
U = {r["outdoor_c"]: r for r in FL.resolve(None, None, None, GRID, UNK)}
assert [U[g]["max_hz"] for g in GRID[:5]] == [78.5] * 4 + [68.5] and U[7]["max_hz"] is None, U
print("unknown warmest step ok")

# --- R290: the maximum kept as found (no monotonic raise), R410A / R32 raised
dip = [{"outdoor_c": g, "min_hz": 19.5, "max_hz": {-10: 63.0, -7: 63.0}.get(g, 68.0), "source": "x"} for g in GRID]
assert {r["outdoor_c"]: r for r in FL.resolve(dip, None, None, GRID, monotonic=False)}[-7]["max_hz"] == 63.0
assert {r["outdoor_c"]: r for r in FL.resolve(dip, None, None, GRID)}[-7]["max_hz"] >= 68.0
