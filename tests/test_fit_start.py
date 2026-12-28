"""The fit and Home Assistant's event loop (#80, a Home Assistant Green froze for minutes): the history is processed in the
executor, never on the event loop; the flow zeros are found and applied as before without a list rebuilt per row; and a
start or reload keeps a recent fit made on the same inputs instead of fitting again."""
import asyncio, importlib, json, math, os, random, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
MH = importlib.import_module("wpo.history.measured_history")
RC = importlib.import_module("wpo.history.recorder")
FR = importlib.import_module("wpo.history.fit_run")
WX = importlib.import_module("wpo.history.weather_history")
CO = importlib.import_module("wpo.const")
F = importlib.import_module("wpo.models.fit")
rec = sys.modules["homeassistant.components.recorder"]
stats = sys.modules["homeassistant.components.recorder.statistics"]

# ---- the flow zeros from history: as the plain definition (every known one compared), and as fast with thousands
random.seed(4)


def hist(n, step, stopped):
    return [{"ts": 1.76e9 + i * step + random.choice((0, 0, 700)), "lpm": random.choice((0.5, 0.9, 25.0)) if stopped(i) else 14.0,
             "q": 3.0, "prpm_max": 0.0 if stopped(i) else 2500.0, "fmax": 0.0 if stopped(i) else 30.0} for i in range(n)]


def plain_seed(fz, rows):
    have, added = [t for t, _ in fz.events], 0
    for r in rows:
        if r["prpm_max"] < 1 and r["fmax"] < 1 and not any(abs(r["ts"] - t) < 3600.0 for t in have) and fz.add_event(r["ts"], r["lpm"]):
            have.append(r["ts"]); added += 1
    return added


sets = [hist(600, 3600, lambda i: 100 < i < 400), hist(600, 3600, lambda i: i % 9 == 0), hist(500, 300, lambda i: i % 40 < 12)]
a, b = MH.FlowZero(), MH.FlowZero()
for z in (a, b):
    z.add_event(1.76e9 + 50 * 3600, 0.7)
assert MH.seed_history(a, *sets) == sum(plain_seed(b, s) for s in sets) and a.events == b.events and a.rejected == b.rejected
big = [hist(9600, 3600, lambda i: 3000 < i < 7000) for _ in range(2)]
t0 = time.perf_counter(); z = MH.FlowZero(); MH.seed_history(z, *big)
for s in big:
    MH.correct_history_rows(s, z, None)
assert len(z.events) > 2000 and time.perf_counter() - t0 < 2.0, (len(z.events), time.perf_counter() - t0)   # was 6 s


class Rec:
    async def async_add_executor_job(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(None, fn, *args)


rec.get_instance = lambda hass: Rec()


def during(hass, start, end, ids, period, units, types):
    step = 3600 if period == "hour" else 300
    n = int(min((end - start).total_seconds(), 40 * 86400) // step)
    val = {"sensor.room": 20.5, "sensor.outlet": 30.0, "sensor.inlet": 26.0, "sensor.flow": 14.0, "sensor.freq": 25.0,
           "sensor.hp_out": 5.0, "sensor.hp_heat": 3000.0, "sensor.hp_elec": 700.0}
    return {e: [{"start": end.timestamp() - (n - i) * step, "mean": val[e], "min": val[e], "max": val[e]} for i in range(n)]
            for e in ids if e in val}


stats.statistics_during_period = during
on_loop = []


def watched(obj, name):
    fn = getattr(obj, name)

    def run(*args, **kw):
        if threading.get_ident() == LOOP:
            on_loop.append(name)
        SEEN.add(name)
        return fn(*args, **kw)
    setattr(obj, name, run)


SEEN, LOOP = set(), threading.get_ident()
for obj, name in ((RC._Rows, "add"), (RC._Rows, "finish"), (MH, "correct_rows"), (MH, "seed_from_rows"), (WX.WeatherHistory, "apply"),
                  (FR, "mass_rows"), (FR, "defrost_hours"), (FR, "fit_all"), (FR, "house_envelope")):
    watched(obj, name)


async def main():
    hass, c = T.setup(T.fc)

    async def job(fn, *args):
        return await asyncio.get_running_loop().run_in_executor(None, fn, *args)
    hass.async_add_executor_job = job
    h0 = int(time.time() // 3600 * 3600)
    c.wx_hist.rows = {h0 - k * 3600: [5.0, 10.0, 0.0, 85] for k in range(24 * 41)}

    # ---- a fit: nothing of the history's work on the event loop
    fits = []
    real = c.local_fit._async_fit

    async def counted(apply):
        fits.append(apply)
        await real(apply)
    c.local_fit._async_fit = counted
    await c.local_fit.async_fit(apply=False)
    assert c.local_fit.fit and not c.local_fit.fit.message.startswith(("error", "not fitted")), c.local_fit.fit.message
    assert not on_loop, on_loop
    assert SEEN == {"add", "finish", "correct_rows", "seed_from_rows", "apply", "mass_rows", "defrost_hours",
                    "fit_all", "house_envelope"}, SEEN
    assert c.mass_seeded and len(fits) == 1

    # ---- a start with a recent fit on the same inputs: taken back, no new fit
    lf = c.local_fit
    fit = F.FitResult(ok=True, message="test", params={"heat_loss": 0.2}, house_rmse_24h=0.2, hours_house=900,
                      validation=[(1.0, 20.0, 20.1)], start_profile=[{"minute": 5, "heat": 0.5, "elec": 0.9}])
    fit.house_envelope = {"out": [1.0, 9.0]}
    lf.fit_missing = []
    await lf._fit_finish(fit, False)
    stored = json.loads(json.dumps(c._fit_store.data, allow_nan=False))       # as Home Assistant's store: JSON, no NaN
    ramp = lf.build_ramp(5)

    def fresh():
        lf.fit, lf.fit_at, lf._fit_tried, lf.fit_missing = None, None, 0.0, []
        c._fit_store.data = json.loads(json.dumps(stored))
        fits.clear()

    plans = []

    async def replan():
        plans.append(1)
    c.planner.async_replan = replan
    fresh()
    await c._first()
    assert not fits and plans == [1] and lf.fit.ok and lf.fit.message == "test" and lf.fit.house_envelope == {"out": [1.0, 9.0]}
    assert math.isnan(lf.fit.house_r2) and lf.fit.house_rmse_24h == 0.2 and lf.build_ramp(5) == ramp
    assert abs(lf.fit_at.timestamp() - stored["fit_at"]) < 1e-3 and lf._fit_tried == stored["fit_at"]

    # ---- a fit with a large 24 h error is applied too (no limit); one that learned no house, or not asked, is not
    c.settings["fit_auto_apply"] = True
    for ok, apply, used in ((True, None, True), (False, None, False), (True, False, False)):
        c.settings["p_heat_loss"] = 0.15
        rough = F.FitResult(ok=ok, message="rough", params={"heat_loss": 0.2} if ok else {}, house_rmse_24h=1.5, hours_house=100)
        plans.clear()
        await lf._fit_finish(rough, apply)
        assert (c.settings["p_heat_loss"] == 0.2) is used and bool(plans) is used, (ok, apply, c.settings["p_heat_loss"], plans)

    # ---- else a new fit: too old, other settings, sources, Model or version, not reusable, no building mass, a broken store
    async def refits(why, **over):
        fresh(); c._fit_store.data.update(over)
        assert await lf.async_reuse_fit() is False and lf.fit is None, why
    await refits("too old", fit_at=time.time() - FR.REUSE_S - 60)
    await refits("the clock went back", fit_at=time.time() + 3600)
    await refits("another version", inputs={**stored["inputs"], "version": "0"})
    await refits("not reusable", reuse=False)
    await refits("broken", fit=None)
    model = lf._resolve_model
    lf._resolve_model = lambda: setattr(lf, "model_code", "OTHER")
    await refits("another Model")
    lf._resolve_model = model
    for k, v in (("fit_days", c.settings["fit_days"] + 1), ("correct_water_temps", not c.settings["correct_water_temps"])):
        old, c.settings[k] = c.settings[k], v
        await refits(k)
        c.settings[k] = old
    old, c._sources = c._sources, {**c._sources, "room": "sensor.other_room"}
    await refits("another source")
    c._sources = old
    old, c.t_mass = c.t_mass, (time.time() - 7 * 3600, 20.0)
    await refits("the building mass too old")
    c.t_mass = old
    # a setting the fit does not use (a price, the comfort band): the stored fit still counts
    fresh(); c.settings["target_temp"] = 21.5
    assert await lf.async_reuse_fit() is True

    # ---- a fit that failed or misses statistics is stored as not reusable
    for bad, miss in ((F.FitResult(ok=False, message="no"), []), (F.FitResult(ok=True), ["sensor.x"])):
        lf.fit_missing = miss
        await lf._fit_finish(bad, False)
        assert c._fit_store.data["reuse"] is False
    await asyncio.sleep(0.05)
    print("fit start tests ok")


asyncio.run(main())
