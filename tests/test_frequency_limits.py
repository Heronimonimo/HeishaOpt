"""Frequency limits (models/frequency_limits.py, ADR-0011): they come only from the table shipped with HeishaOpt, complete
for every Model (the model build refuses a gap): the conservative lookup between grid points, the maximum as steps, one
rule for the reading. Nothing is learned on site: the unit's own history never changes the plan's limits (it feeds only
the frequency report), and an old store with learned values loads without error."""
import asyncio, importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
from tools.modelbuild import catalogue as BUILD, limits as LIM, limits_plot as PLOT
FL = importlib.import_module("wpo.models.frequency_limits")
CAT = importlib.import_module("wpo.models.catalogue")
# the minimum is drawn as the plan takes it: a reading between two grid points has the warmer one's
for code in ("WDG05LE5", "WDG07LE5", "MXC09J3E8", "UX09HE8", "UDZ09KE8"):
    res = LIM.resolve(code)
    plan = FL.FrequencyLimits(res["rows"], res["max_steps"])
    low = [[r["outdoor_c"], r["min_hz"], True] for r in res["rows"]]
    drawn = PLOT.lines({"fitted": [], "steps": [], "low": low})
    for t in range(-24, 26):
        want, = [hz for _, a, b, hz in drawn if a < t <= b]
        assert plan.min_hz(t - 0.5) == want, (code, t)
T0 = 1_700_000_000

# --- the rows: between two grid points the warmer one's minimum; the Minimum stable frequency before the minimum
row = lambda t, low, stable=None: {"outdoor_c": t, "min_hz": low, "max_hz": 50.0, "min_stable_hz": stable}
STEPS = [{"up_to_c": -15, "max_hz": 69}, {"up_to_c": -5, "max_hz": 59}, {"up_to_c": 4, "max_hz": 47},
         {"up_to_c": None, "max_hz": 35}]
fl = FL.FrequencyLimits([row(-7, 30.0), row(2, 20.0), row(20, 18.0)], STEPS)
assert [fl.min_hz(t) for t in (-20, -8, -7, 0, 2, 30, None)] == [30, 30, 20, 20, 20, 18, 18]     # judged 0.5 K warmer
stable = FL.FrequencyLimits([row(-7, 16.0, 24.0), row(20, 16.0, 19.0)], STEPS)
assert (stable.min_hz(-10), stable.min_hz(5), stable.min_hz(None)) == (24.0, 19.0, 19.0)
# --- the maximum: flat between its steps, a step not counted on within half a degree of its end
assert fl.steps == [(-15.0, 69.0), (-5.0, 59.0), (4.0, 47.0), (None, 35.0)] and fl.range == (18.0, 69.0)
assert [fl.max_hz(t) for t in (-20, -16, -14, -6, -4, 3, 5, 30)] == [69, 69, 59, 59, 47, 47, 35, 35]
assert fl.max_hz(-15) == 59.0 and fl.max_hz(None) is None and FL.of_entry(None) is None

# --- every Model in the catalogue: complete, the rows' maxima those of the steps
for e in CAT.models():
    lim = FL.of_entry(e)
    ups = [up for up, _hz in lim.steps]
    assert ups[-1] is None and ups[:-1] == sorted(ups[:-1]), e["code"]
    for r in lim.rows:
        assert r["min_hz"] <= r["max_hz"] == next(hz for up, hz in lim.steps if up is None or r["outdoor_c"] <= up), (
            e["code"], r)
# ... a gap is refused by the model build
good = {"rows": [row(-7, 30.0), row(20, 18.0)], "max_steps": STEPS}
assert BUILD._frequency("X", good)["max_steps"] == STEPS
for bad in ({**good, "rows": [row(-7, None), row(20, 18.0)]}, {**good, "max_steps": None}, {**good, "max_steps": STEPS[:-1]},
            {**good, "max_steps": STEPS[:-1] + [{"up_to_c": None, "max_hz": None}]}):
    try:
        BUILD._frequency("X", bad)
        raise AssertionError(bad)
    except SystemExit as err:
        assert "not complete" in str(err), err
print("frequency limits of every Model ok")


# --- in the coordinator: the limits are the catalogue's alone; the unit's own history never changes them
async def coordinator():
    hass, c = _T.setup(_T.fc)
    c.local_fit.model_code = "MDC07J3E5"
    lim = c.local_fit.frequency_limits()
    before, steps0 = [dict(r) for r in lim.rows], c.local_fit.freq_steps()
    # a year of observations far outside the table (held 90 Hz at 1 °C, 17 Hz at 6 °C): a fit and the frequency
    # report read them, the plan's limits stay the table's
    hist = ([{"ts": T0 + h * 3600, "f": 90.0, "fmin": 89.0, "fmax": 91.0, "hp_out": 1.0, "q": 6.0} for h in range(48)]
            + [{"ts": T0 + 86400 * 3 + h * 3600, "f": 17.0, "fmin": 17.0, "fmax": 17.0, "hp_out": 6.0, "q": 1.0}
               for h in range(48)])
    RC = importlib.import_module("wpo.history.recorder")
    fetch0 = RC.read_rows

    async def read_rows(*a, **k):
        return hist, []
    RC.read_rows = read_rows
    try:
        await c.frequency_report.async_frequency_report(force=True)
    finally:
        RC.read_rows = fetch0
    bins = {b["outdoor_c"]: b for b in c.frequency_report._freq_report["bins"]}
    assert bins[1]["max_hz"] == 90.0 and bins[6]["min_hz"] == 17.0, c.frequency_report._freq_report   # the report sees them
    assert c.local_fit.frequency_limits().rows == before and c.local_fit.freq_steps() == steps0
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
    assert c.local_fit.frequency_limits().rows == before

asyncio.run(coordinator())
print("frequency limits ok")
