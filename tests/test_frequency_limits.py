"""Frequency limits (models/frequency_limits.py, ADR-0011): the limits come only from the table shipped with HeishaOpt
(the manifest's Model and Series rows, as the model build resolved them): the fallback order Model → Series →
interpolated, the maximum never lower when colder (not for R290), the conservative lookup between grid points, the
maximum as steps. Nothing is learned on site: the unit's own history never changes the plan's limits (it feeds only the
frequency report), and an old store with learned values loads without error."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
FL = importlib.import_module("wpo.models.frequency_limits")

GRID = [-20, -15, -10, -7, -2, 2, 7, 12, 15, 20]
T0 = 1_700_000_000

# no learning left in the module
assert not any(hasattr(FL, n) for n in ("learn", "YIELD_HOURS", "ORIGIN_LEARNED", "export_yaml", "hourly_max")), dir(FL)

# monotonic enforcement: a colder maximum below a warmer one takes the warmer
m = FL.enforce_monotonic([{"outdoor_c": -7, "max_hz": 40.0}, {"outdoor_c": -2, "max_hz": 47.0},
                          {"outdoor_c": 2, "max_hz": None}, {"outdoor_c": 7, "max_hz": 35.0}])
assert [r["max_hz"] for r in m] == [47.0, 47.0, None, 35.0] and m[0]["raised"] == ["max_hz"]

# --- fallback order: Model, then Series, then interpolated
model = [{"outdoor_c": g, "min_hz": 19.5 if g >= 2 else None, "max_hz": {-7: 59.0, 2: 47.0, 7: 40.0}.get(g),
          "min_stable_hz": None, "source": "x"} for g in GRID]
series = [{"outdoor_c": g, "min_hz": 18.0 if g < 2 else None, "max_hz": 35.0 if g == 20 else None, "min_stable_hz": None,
           "note": "x"} for g in GRID]
R = {r["outdoor_c"]: r for r in FL.resolve(model, series, GRID)}
assert R[-7]["max_hz"] == 59.0 and R[-7]["origin"]["max_hz"] == FL.ORIGIN_MODEL
assert R[20]["max_hz"] == 35.0 and R[20]["origin"]["max_hz"] == FL.ORIGIN_SERIES
assert R[2]["min_hz"] == 19.5 and R[-7]["min_hz"] == 18.0 and R[-7]["origin"]["min_hz"] == FL.ORIGIN_SERIES
assert R[-2]["origin"]["max_hz"] == FL.ORIGIN_INTERP and 47.0 <= R[-2]["max_hz"] <= 59.0
assert R[12]["origin"]["max_hz"] == FL.ORIGIN_INTERP                     # between 7 (40) and 20 (35)
assert R[-20]["max_hz"] is None                                         # nothing colder than -7 to interpolate from
hz = [R[g]["max_hz"] for g in GRID if R[g]["max_hz"] is not None]
assert all(a >= b for a, b in zip(hz, hz[1:])), hz                      # never lower when colder
s = FL.status(list(R.values()))
assert -2 in s["interpolated_c"] and -20 in s["unknown_c"] and "frequency report" in s["note"], s
assert FL.status(FL.resolve([{"outdoor_c": g, "min_hz": 19.5, "max_hz": 40.0, "source": "x"} for g in GRID],
                            None, GRID))["note"] is None

# conservative lookup between grid points: the warmer neighbour's maximum
rows_known = [{"outdoor_c": -7, "max_hz": 59.0}, {"outdoor_c": -2, "max_hz": 47.0}, {"outdoor_c": 7, "max_hz": 35.0}]
assert FL.max_hz_at(rows_known, -5) == 47.0 and FL.max_hz_at(rows_known, -9) == 59.0
assert FL.max_hz_at(rows_known, 30) == 35.0 and FL.max_hz_at(rows_known, None) is None
cap = importlib.import_module("wpo.models.capacity")
steps = FL.steps_from_grid(rows_known)
assert cap.freq_limit(steps, -9) == 59.0 and cap.freq_limit(steps, -5) == 47.0 and cap.freq_limit(steps, 12) == 35.0

# --- in the coordinator: the limits are the manifest's alone; the unit's own history never changes them
import asyncio


async def coordinator():
    hass, c = _T.setup(_T.fc)
    c.local_fit.model_code = "MDC07J3E5"
    lim = c.local_fit.frequency_limits()
    assert lim and "learned" not in lim, lim
    before = [dict(r, origin=dict(r["origin"])) for r in lim["rows"]]
    steps0 = c.local_fit.freq_steps()
    assert not hasattr(c.local_fit, "async_learn_frequency_limits") and not hasattr(c.local_fit, "async_hardware_export")
    # a year of observations far outside the table (held 90 Hz at 1 °C, 17 Hz at 6 °C): a fit and the frequency
    # report read them, the plan's limits stay the table's
    hist = ([{"ts": T0 + h * 3600, "f": 90.0, "fmin": 89.0, "fmax": 91.0, "hp_out": 1.0, "q": 6.0} for h in range(48)]
            + [{"ts": T0 + 86400 * 3 + h * 3600, "f": 17.0, "fmin": 17.0, "fmax": 17.0, "hp_out": 6.0, "q": 1.0}
               for h in range(48)])
    MH = importlib.import_module("wpo.history.measured_history")
    fetch0 = MH._fetch

    async def _fetch(*a, **k):
        return hist, []
    MH._fetch = _fetch
    try:
        await c.frequency_report.async_frequency_report(force=True)
    finally:
        MH._fetch = fetch0
    bins = {b["outdoor_c"]: b for b in c.frequency_report._freq_report["bins"]}
    assert bins[1]["max_hz"] == 90.0 and bins[6]["min_hz"] == 17.0, c.frequency_report._freq_report   # the report sees them
    for r in lim["rows"]:
        assert all(o in (FL.ORIGIN_MODEL, FL.ORIGIN_SERIES, FL.ORIGIN_INTERP) for o in r["origin"].values()), r
    c.local_fit.freq_limits = None                                                  # recomputed: the same
    assert c.local_fit.frequency_limits()["rows"] == before and c.local_fit.freq_steps() == steps0
    mu = c.unit_map.unit_model()
    if mu is not None:
        assert mu.max_hz(1.0) != 90.0 and (mu.min_hz(6.0) or 0) != 17.0
    c.local_fit.model_code = "MDC05J3E5"                                            # the Model file's steps in use
    assert c.local_fit.freq_steps() == [(-11.0, 68.5), (-4.0, 58.5), (4.0, 46.5), (None, 33.5)], c.local_fit.freq_steps()

    # an old store with what earlier versions kept next to the limits (and learned rows, never stored but tolerated)
    old = {"learned": {"p_heat_loss": 0.2}, "freq_limits": {"rows": [{"outdoor_c": 2, "max_hz": 90.0,
                                                                     "origin": {"max_hz": "learned locally"}}],
                                                            "learned": [{"outdoor_c": 2, "max_hz": 90.0, "hours": 50}]},
           "frequency_limits": [{"outdoor_c": 2, "max_hz": 90.0, "origin": "learned"}], "unit": {"lpm": 20.0}}

    async def _load():
        return old
    c._store.async_load = _load
    await c.async_load()
    c.local_fit.model_code = "MDC07J3E5"
    assert c.local_fit.frequency_limits()["rows"] == before
    assert all(r.get("max_hz") != 90.0 for r in c.local_fit.frequency_limits()["rows"])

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
R = {r["outdoor_c"]: r for r in FL.resolve(None, None, GRID, STEPS)}
assert [R[g]["max_hz"] for g in GRID] == [69, 69, 59, 59, 47, 47, 35, 35, 35, 35], [R[g]["max_hz"] for g in GRID]
# blanks of the maximum: the warmer neighbour's value (flat), not a slope
gaps = [{"outdoor_c": g, "min_hz": 19.5, "max_hz": {-20: 78.0, 2: 60.0}.get(g), "source": "s"} for g in GRID]
G = {r["outdoor_c"]: r for r in FL.resolve(gaps, None, GRID)}
assert G[-10]["max_hz"] == 60.0 and G[-2]["max_hz"] == 60.0 and G[7]["max_hz"] is None, G

print("frequency max steps ok")

# --- the warmest step unknown (max_hz null): no maximum there, the colder steps flat
UNK = [{"up_to_c": -4, "max_hz": 78.5, "source": "s"}, {"up_to_c": -2, "max_hz": 68.5, "source": "s"},
       {"up_to_c": None, "max_hz": None, "note": "unknown"}]
fu = FL.file_steps(UNK)
assert FL.step_at(fu, -10) == 78.5 and FL.step_at(fu, -3) == 68.5 and FL.step_at(fu, 0) is None, fu
U = {r["outdoor_c"]: r for r in FL.resolve(None, None, GRID, UNK)}
assert [U[g]["max_hz"] for g in GRID[:5]] == [78.5] * 4 + [68.5] and U[7]["max_hz"] is None, U
print("unknown warmest step ok")

# --- R290: the maximum kept as found (no monotonic raise), R410A / R32 raised
dip = [{"outdoor_c": g, "min_hz": 19.5, "max_hz": {-10: 63.0, -7: 63.0}.get(g, 68.0), "source": "x"} for g in GRID]
assert {r["outdoor_c"]: r for r in FL.resolve(dip, None, GRID, monotonic=False)}[-7]["max_hz"] == 63.0
assert {r["outdoor_c"]: r for r in FL.resolve(dip, None, GRID)}[-7]["max_hz"] >= 68.0
