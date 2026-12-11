"""The fitted model on this unit (unit_factors.py): the shipped J model (hardware/fitted_model.yaml), the per-call
converged solver, the plan's way round (heat → power, Hz), the Unit outdoor offset per hour with a jump, the update in
the coordinator (no unit level factor: ADR-0009), the live comparison and the store round trip."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
SL = importlib.import_module("wpo.unit_factors")

# the shipped fitted model covers J, T-CAP J, L and M (round RC2) and the table-fitted Series; every parameter is a model parameter
FM = HC.FittedModel()
assert FM.ok, FM.problems
sid, spec = FM.for_model("MDC05J3E5", simple=False)   # the Cycle model (the Simple model: test_simple_model.py)
assert sid == "J" and FM.for_model("MDC07J3E5")[0] == "J" and FM.for_model("MDC07H3E5")[0] == "H" and FM.for_model(None) is None
assert FM.for_model("WDG05LE5")[0] == "L" and FM.for_model("MXC12J9E8")[0] == "TC" and FM.for_model("WXG09ME8")[0] == "M"
assert FM.for_model("WDG09LE5")[1]["params"]["startup_time_constant_min"] != FM.for_model("WDG05LE5")[1]["params"]["startup_time_constant_min"]   # the L9 Model its own start-up
_fp = set(FM.doc["parameters"])                                  # every required parameter, nothing unknown
assert set(RF.PARAMS) - set(RF.OPTIONAL_PARAMS) <= _fp <= set(RF.PARAMS), (set(RF.PARAMS) - _fp, _fp - set(RF.PARAMS))
assert not spec["params"].get("subcooler_present") and spec["params"].get("pin_volumetric_to_rated")   # the J: no subcooler, leak from its datasheet
p = {**RF.defaults(), **spec["params"]}

# the solver is chosen per parameter set: '_newton' converges, without it the relaxation steps (no module flag)
assert not hasattr(RF, "SOLVER_NEWTON")
a = RF.heating({**p, "_newton": True}, 30.0, 30.0, 15.0, 5.0, 85.0)
c = RF.heating(p, 30.0, 30.0, 15.0, 5.0, 85.0)
assert a.heat_kw > 0 and c.heat_kw > 0 and abs(a.heat_kw - c.heat_kw) / a.heat_kw < 0.02
print("per-call solver ok")

# the plan's way round: heat → (power, Hz); more heat needs more of both; the J floor sits near 19.5 Hz at low heat
pn = {**p, "_newton": True}
lo, hi = SL.power_for_heat(pn, 2.5, 33.0, 15.0, 8.0, 85.0), SL.power_for_heat(pn, 5.0, 33.0, 15.0, 8.0, 85.0)
assert lo and hi and hi[0] > lo[0] > 0.3 and hi[1] > lo[1] > 10, (lo, hi)
q20 = RF.heating(pn, 19.5, 30.0, 15.0, 8.0, 85.0).heat_kw
m = SL.power_for_heat(pn, q20, 30.0 + q20 / (RF.CW * 15.0), 15.0, 8.0, 85.0)
assert m and abs(m[1] - 19.5) < 0.3, m
# mild weather, low flow temperature: solved (the search stops at HZ_SEARCH_MAX, not 130 Hz)
for lpm in (12.0, 15.0):
    m = SL.power_for_heat(pn, 3.3, 30.0, lpm, 8.8, 85.0)
    assert m and 20.0 < m[1] < 30.0, (lpm, m)
print("power for heat ok")


assert SL.history_rows([[0.0] + [None] * 17])[0]["lpm"] is None
for gone in ("steady_own", "steady_recorder", "heat_daily", "defrost_daily", "heat_factor", "defrost_factor"):
    assert not hasattr(SL, gone), gone                                   # no unit level factors (ADR-0009)

DAY = 86400.0
day_of = lambda ts: f"d{int(ts // DAY):03d}"
# ------------------------------------------------------------------------------- the Unit outdoor offset
hour_of = lambda ts: int(ts % DAY // 3600)
orows = []
for d in range(20):
    for h in range(24):
        off = (-1.0 if h < 12 else 1.0) if d < 12 else (-4.0 if h < 12 else -2.0)   # a jump of −3 K on day 12
        orows.append({"ts": d * DAY + h * 3600, "out": 5.0, "hp_out": 5.0 + off, "alt": 0.0})
        orows.append({"ts": d * DAY + h * 3600 + 1800, "out": 5.0, "hp_out": 0.0, "alt": 1.0})   # alternative: apart
oo = SL.outdoor_offset(orows, day_of, hour_of, "d999")
assert oo["jump"] == "d012" and oo["days"] == 8, oo
assert oo["by_hour"] == {h: 1.0 if False else (-4.0 if h < 12 else -2.0) for h in range(24)}, oo["by_hour"]
assert oo["value"] == -3.0 and oo["alternative"] == -5.0, oo
one = SL.outdoor_offset([dict(r, hp_out=r["hp_out"] + 3.0 if r["ts"] // DAY == 15 else r["hp_out"]) for r in orows],
                        day_of, hour_of, "d999")
assert one["jump"] == "d012" and one["days"] == 8          # one odd day after the jump is not another jump
print("unit outdoor offset ok (per hour, jump, alternative sensor apart)")


# ------------------------------------------------------------------------------- in the coordinator
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    K = importlib.import_module("wpo.const")
    assert K.INTERNAL_SETTINGS["series_shadow"] is True and "series_shadow" not in K.SWITCHES and "refrigerant_shadow" not in K.SWITCHES
    c.settings["series_shadow"] = True                                    # (the shared test setup turns it off)
    # The model known only after the start (HeishaMon loaded later): resolve_table starts the unit update at once
    calls = []
    real_update, real_resolve = c.async_update_unit_factors, c._resolve_table

    async def _upd(force=False):
        calls.append(force)
    c.async_update_unit_factors = _upd
    c.table_key = None
    c._resolve_table = lambda: setattr(c, "table_key", "MDC05J3E5")
    c.resolve_table()
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.resolve_table()                                     # no change: no second update
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.async_update_unit_factors = real_update
    print("unit update started when the model becomes known after the start ok")
    c.table_key = "MDC05J3E5"
    c.resolve_table = lambda: None
    c._resolve_table = lambda: None
    assert c.fitted_spec()[0] == "J" and not hasattr(c, "unit_heat_factor")
    # 12 days of own 5-minute history: the outdoor offset after the first update
    now = _t.time()
    t0 = (now // DAY - 12) * DAY
    hist = []
    steady = []
    for i in range(20):                                   # a steady run: small steps in Hz, the water steady
        hz, air, ret = 30.0 + (i % 3), 3.0, 30.0
        q = RF.heating(pn, hz, ret, 15.0, air, 85.0).heat_kw
        steady.append({"ts": 3600 + i * 300, "q": q, "f": hz, "flow": ret + q / (RF.CW * 15.0), "inlet": ret, "lpm": 15.0,
                       "out": air})
    for d in range(12):
        for r in steady:
            ts = t0 + d * DAY + (r["ts"] - 3600) + 10 * 3600
            hist.append([ts, 20.0, r["out"], 0.0, 0.0, r["q"], 0.8, 0.0, 85.0, r["f"], None, 0.0, 0, r["out"] - 1.0, 0.0,
                         r["flow"], r["inlet"], r["lpm"]])
    c.mhist.rows = hist
    await c.async_update_unit_factors(force=True)
    assert c.unit_outdoor_offset() == -1.0 and c.unit_offset["days"] >= 7, c._unit_note
    assert c._unit_note.startswith("series J"), c._unit_note
    # the live comparison: the model run for the measured heat
    for k, v in (("compressor_freq", 25.0), ("outlet", 33.0), ("pump_flow", 15.0), ("outdoor", 5.0)):
        hass.states.set(T.src[k], v)
    c._unit_at = now
    c.fitted_track(now, True, 0.8, 3.0); await asyncio.sleep(0)
    for _ in range(50):
        if c._track_last:
            break
        await asyncio.sleep(0.02)
    info = c.fitted_info()
    assert info["series"] == "J" and info["now"] and info["now"]["power_measured_kw"] == 0.8, info
    assert "unit_heat_factor" not in info["now"] and info["last_hour"]["minutes"] == 1
    c.fitted_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c._track_busy
    # the store round trip
    d = c._stored()["unit_factors"]
    c2 = T.setup(T.fc)[1]; c2.unit_factors_load(d)
    assert c2.unit_offset == c.unit_offset and "daily" not in d
    c2.unit_factors_load({"level": 1.0, "daily": {"heat": {}}})          # an old or odd store: ignored
    c3 = T.setup(T.fc)[1]; c3.settings["series_shadow"] = False
    assert c3.fitted_info()["comparison"].startswith("off")
    print("unit outdoor offset and live comparison in the coordinator ok")

asyncio.run(_run())
