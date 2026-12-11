"""The fitted model on this unit (unit_factors.py): the shipped J model (hardware/fitted_model.yaml), the per-call
converged solver, the steady filters, the three unit factors from Daily values (heat: the median of 30 daily medians,
7 days minimum, the guard; recomputed after a fitted-model update; defrost: counted ÷ expected; outdoor offset per
hour with a jump), the live comparison and the store round trip."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
SL = importlib.import_module("wpo.unit_factors")
DP = importlib.import_module("wpo.defrost_plan")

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

# the heat factor scales the plan's way round: measured heat = model heat × factor, so the model makes q ÷ factor
m1, m2 = SL.power_for_heat(pn, 4.0, 33.0, 15.0, 5.0, 85.0), SL.power_for_heat(pn, 4.0, 33.0, 15.0, 5.0, 85.0, 1.1)
mq = SL.power_for_heat(pn, 4.0 / 1.1, 33.0 - (4.0 - 4.0 / 1.1) / (RF.CW * 15.0), 15.0, 5.0, 85.0)
assert m2[1] < m1[1] and abs(m2[1] - mq[1]) < 0.05, (m1, m2, mq)
print("heat factor in the plan's way round ok")

# ------------------------------------------------------------------------------- steady filters
base = {"f": 25.0, "fmin": 24.0, "fmax": 26.0, "q": 3.0, "pel": 0.7, "flow": 33.0, "inlet": 30.0, "flow_min": 32.5,
        "lpm": 15.0, "out": 5.0, "rh": 85.0, "dhw": 0.0}
rows = [dict(base, ts=i * 300) for i in range(9)]
rows[2].update(fmin=0.0); rows[3].update(fmax=40.0); rows[4].update(dhw=1.0); rows[5].update(flow_min=28.0)
rows[6].update(flow=35.0)
st = SL.steady_recorder(rows)
assert [r["ts"] for r in st] == [300, 2400], [r["ts"] for r in st]     # row 0: no previous; 7: right after the jump
own0 = {"hz": 25.0, "heat": 3.0, "flow": 33.0, "inlet": 30.0, "lpm": 15.0, "out": 5.0, "rh": 85.0, "dhw": 0.0, "dfr": 0.0,
        "dfr_n": 0}
own = [dict(own0, ts=i * 300.0) for i in range(11)]
own[2].update(hz=8.0); own[4].update(dhw=0.5); own[6].update(dfr=0.2); own[9].update(flow=35.0)
# 1 ok; 2 off; 3 after off; 4 valve switching; 5 first after a switch; 6 defrost; 7 after it; 8 ok; 9 outlet jumped; 10 after
assert [r["ts"] for r in SL.steady_own(own)] == [300, 2400], [r["ts"] for r in SL.steady_own(own)]
# hot water: periods on the tank count like the house's, with the Heat power (all water); not the first after a switch
tankr = [dict(own0, ts=i * 300.0, dhw=1.0 if i >= 2 else 0.0, heat=0.0 if i >= 2 else 3.0, heat_all=3.5 if i >= 2 else 3.0,
              flow=33.0 + 0.5 * i, inlet=30.0 + 0.5 * i) for i in range(6)]
st = SL.steady_own(tankr)
assert [(r["ts"], r["tank"], r["q"]) for r in st] == [(300, False, 3.0), (900, True, 3.5), (1200, True, 3.5),
                                                       (1500, True, 3.5)], st
# rows from before heat_all was kept: house periods only (their heat is the house's)
assert [r["ts"] for r in SL.steady_own([dict(r, heat_all=None) for r in tankr])] == [300]
assert SL.history_rows([[0.0] + [None] * 17])[0]["lpm"] is None
print("steady filters ok")

# ------------------------------------------------------------------------------- the Unit heat factor
DAY = 86400.0
day_of = lambda ts: f"d{int(ts // DAY):03d}"
def own_day(d, u, n=20, ts0=None):
    """n steady periods on day d whose measured heat is u × the model's (ratio exactly u)."""
    out = []
    for i in range(n):
        hz, air, ret = 25.0 + (i % 5) * 4, -2.0 + (i % 7), 30.0 + (i % 3)
        q = RF.heating(pn, hz, ret, 15.0, air, 85.0).heat_kw * u
        out.append({"ts": d * DAY + 3600 + i * 300, "q": q, "f": hz, "flow": ret + q / (RF.CW * 15.0), "inlet": ret,
                    "lpm": 15.0, "out": air, "rh": 85.0})
    return out
per = [r for d in range(10) for r in own_day(d, 1.05 if d < 9 else 1.20)]
per += own_day(10, 2.0, n=SL.MIN_PERIODS_DAY - 1)                    # a day with too few periods: no value
dv = SL.heat_daily(pn, per, day_of, "v1")
assert all(abs(dv[f"d{d:03d}"][0] - 1.05) < 1e-6 for d in range(9)) and abs(dv["d009"][0] - 1.2) < 1e-6, dv
assert dv["d010"][0] is None and dv["d010"][1] == SL.MIN_PERIODS_DAY - 1
f = SL.heat_factor(dv, "d999", "v1")
assert f["in_use"] and abs(f["value"] - 1.05) < 1e-6 and f["days"] == 10 and f["status"] == "in use", f   # a median
# the 7-day minimum: 6 counting days → learning
six = {d: v for d, v in dv.items() if d < "d006"}
f6 = SL.heat_factor(six, "d999", "v1")
assert f6["value"] is None and not f6["in_use"] and f6["status"] == "learning, 6 of 7 days", f6
# only days before today count, and only the last 30
assert SL.heat_factor(dv, "d007", "v1")["days"] == 7
many = {f"d{d:03d}": [1.0 if d < 20 else 1.1, 50, "v1"] for d in range(50)}
assert SL.heat_factor(many, "d999", "v1")["value"] == 1.1          # days 20-49: 1.1
# the guard: outside 0.75-1.30 reported, not used
bad = {f"d{d:03d}": [1.4, 50, "v1"] for d in range(10)}
fb = SL.heat_factor(bad, "d999", "v1")
assert fb["value"] == 1.4 and not fb["in_use"] and fb["status"] == "outside 0.75–1.3: check your meters", fb
# another fitted-model version: those values do not count (the coordinator recomputes them)
assert SL.heat_factor(dv, "d999", "v2")["status"] == "learning, 0 of 7 days"
print("unit heat factor ok (daily medians, 7-day minimum, 30-day window, guard, version)")

# ------------------------------------------------------------------------------- the Unit defrost factor
rate = DP.rate("J", 1.0, 90.0)
dfr_rows = []
for d in range(8):
    for i in range(24):                                           # two running hours a day at 1 °C, 90 %
        dfr_rows.append({"ts": d * DAY + i * 300, "hz": 30.0, "out": 1.0, "rh": 90.0, "dhw": 0.0,
                         "dfr_n": 1 if i in (0, 12) else 0})
dd = SL.defrost_daily(dfr_rows, "J", day_of, "v1")
assert dd["d000"][0] == 2 and abs(dd["d000"][1] - 2 * rate) < 1e-3 and abs(dd["d000"][2] - 2.0) < 1e-3, dd["d000"]
fd = SL.defrost_factor(dd, "d999", "v1")
assert fd["in_use"] and abs(fd["value"] - 16 / round(16 * rate, 2)) < 0.02, (fd, rate)
assert SL.defrost_factor({k: v for k, v in dd.items() if k < "d005"}, "d999", "v1")["status"].startswith("learning, 5 of 7")
short = SL.defrost_daily([dict(r, hz=0.0) for r in dfr_rows], "J", day_of, "v1")   # not running: days do not count
assert SL.defrost_factor(short, "d999", "v1")["days"] == 0
print(f"unit defrost factor ok ({fd['value']} at rate {rate:.2f}/h)")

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
    assert c.fitted_spec()[0] == "J" and c.unit_heat_factor() is None
    # 12 days of own 5-minute history at 1.08 × the model's heat: the factor is in use after the first update
    now = _t.time()
    t0 = (now // DAY - 12) * DAY
    hist = []
    steady = []
    for i in range(20):                                   # a steady run: small steps in Hz, the water steady
        hz, air, ret = 30.0 + (i % 3), 3.0, 30.0
        q = RF.heating(pn, hz, ret, 15.0, air, 85.0).heat_kw * 1.08
        steady.append({"ts": 3600 + i * 300, "q": q, "f": hz, "flow": ret + q / (RF.CW * 15.0), "inlet": ret, "lpm": 15.0,
                       "out": air})
    for d in range(12):
        for r in steady:
            ts = t0 + d * DAY + (r["ts"] - 3600) + 10 * 3600
            hist.append([ts, 20.0, r["out"], 0.0, 0.0, r["q"], 0.8, 0.0, 85.0, r["f"], None, 0.0, 0, r["out"] - 1.0, 0.0,
                         r["flow"], r["inlet"], r["lpm"]])
    c.mhist.rows = hist
    async def _no_recorder(*a, **k):
        raise AssertionError("the own history covers these days")
    import wpo.unit_factors as UFm
    UFm.fetch_rows_5min_series = _no_recorder
    await c.async_update_unit_factors(force=True)
    info = c.unit_heat_factor_info()
    assert info["in_use"] and abs(info["value"] - 1.08) < 1e-3 and info["days"] >= 7, (info, c._unit_note)
    assert c.unit_outdoor_offset() == -1.0 and c.unit_offset["days"] >= 7
    attrs = c.unit_heat_factor_attrs()
    assert attrs["fitted_model_version"] == c.fitted_version() and len(attrs["daily_values"]) == info["days"]
    ex = c.unit_factors_export()                     # the hardware-data export (frequency_limits.export_yaml)
    assert abs(ex["unit_heat_factor"]["value"] - 1.08) < 1e-3 and ex["unit_heat_factor"]["days"] == info["days"], ex
    import wpo.frequency_limits as FLm
    y = FLm.export_yaml("MDC05J3E5", "0.28", None, [], ex)
    import re as _re
    _m = _re.search(r"unit_heat_factor:\n  value: ([0-9.]+)", y)
    assert _m and abs(float(_m.group(1)) - 1.08) < 1e-3 and "unit_defrost_factor:\n  value: null" in y, y
    # a fitted-model update: the daily values of the old version are recomputed at once from the stored history
    c.unit_daily["heat"] = {d: [0.9, 30, "old"] for d in c.unit_daily["heat"]}
    assert c.unit_heat_factor() is None
    await c.async_update_unit_factors(force=True)
    assert abs(c.unit_heat_factor() - 1.08) < 1e-3, c.unit_heat_factor_info()
    # the live comparison: the model run for heat ÷ the factor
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
    assert abs(info["now"]["unit_heat_factor"] - 1.08) < 1e-3 and info["last_hour"]["minutes"] == 1
    c.fitted_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c._track_busy
    # the store round trip
    d = c._stored()["unit_factors"]
    c2 = T.setup(T.fc)[1]; c2.unit_factors_load(d)
    assert c2.unit_daily == c.unit_daily and c2.unit_offset == c.unit_offset
    c2.unit_factors_load({"level": 1.0})                                 # an old or odd store: ignored
    c3 = T.setup(T.fc)[1]; c3.settings["series_shadow"] = False
    assert c3.fitted_info()["comparison"].startswith("off")
    print("unit factors in the coordinator ok")

asyncio.run(_run())
