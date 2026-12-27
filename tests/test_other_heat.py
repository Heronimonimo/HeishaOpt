"""Other heat sources (models/other_heat.py, history/other_heat_live.py, models/fit.py): heat in the house the plan does not steer. On / off from
the linked entity, heat from a power sensor (× COP), the House model fit learning an unmetered source's kW as a gain
term (recovering a known kW on synthetic data), too few on-hours left out, the fading heat in the plan, and the bias
observer getting it (no double count)."""
import asyncio, importlib, math, os, random, sys, time as _t

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
OH = importlib.import_module("wpo.models.other_heat")
M = importlib.import_module("wpo.models.house_model")
F = importlib.import_module("wpo.models.fit")

# ---------------------------------------------------------------- parsing and on / off
src = OH.parse_sources([{"name": "Wood stove", "on_entity": "sensor.stove_temp", "kind": "fuel"},
                        {"name": "Bathroom heater", "on_entity": "switch.bath", "kind": "electric",
                         "power_entity": "sensor.bath_power"},
                        {"name": "Airco", "on_entity": "climate.split", "kind": "airco", "power_entity": "sensor.ac_w"},
                        {"name": "Wood stove", "on_entity": "binary_sensor.x", "kind": "nonsense"},
                        {"name": "no entity"}])
assert [s["id"] for s in src] == ["wood_stove", "bathroom_heater", "airco", "wood_stove_4"], src
assert [s["mode"] for s in src] == ["learned", "measured", "measured", "learned"]
assert src[3]["kind"] == "fuel"
assert OH.is_on("switch.a", "on", {}) is True and OH.is_on("binary_sensor.a", "off", {}) is False
assert OH.is_on("switch.a", "unavailable", {}) is None
assert OH.is_on("climate.a", "heat", {"hvac_action": "heating"}) is True
assert OH.is_on("climate.a", "heat", {"hvac_action": "idle"}) is False and OH.is_on("climate.a", "heat", {}) is True
assert "threshold" not in OH.clean_sources([{"name": "P", "on_entity": "sensor.p", "threshold": 50}])[0]     # of an earlier version
# no power sensor: the key is left out, also for a list stored with an empty one (the form refuses None)
stored = OH.clean_sources([{"name": "Stove", "on_entity": "sensor.stove", "power_entity": None}])[0]
assert "power_entity" not in stored and OH.parse_sources([stored])[0]["power_entity"] is None
assert OH.clean_sources([{"name": "P", "on_entity": "sensor.p", "power_entity": "sensor.w"}])[0]["power_entity"] == "sensor.w"
W_ = {"unit_of_measurement": "W"}
assert OH.is_on("sensor.p", "120", W_, level=50) is True and OH.is_on("sensor.p", "20", W_, level=50) is False
assert OH.is_on("sensor.p", "0.2", {"unit_of_measurement": "kW"}, level=50) is True and OH.is_on("sensor.p", "120", W_) is None
# the level of a power sensor from its own history: between its standby and what it uses when on
hrs_ = lambda *v: [(w, w) for w, n in v for _ in range(n)]
assert 40 < OH.power_level(hrs_((8.0, 80), (600.0, 20))) < 120                  # a heater
assert 100 < OH.power_level(hrs_((28.0, 40), (56.0, 40), (1500.0, 20))) < 300    # a standby of up to 56 W: 50 W would say on
assert 5 < OH.power_level(hrs_((1.0, 90), (35.0, 10))) < 30           # a pellet stove that burns on 35 W: 50 W would say off
assert OH.power_level(hrs_((5.0, 25), (6.0, 25), (9.0, 25), (12.0, 25))) > 12    # never on: its standby's ups and downs stay off
assert 40 < OH.power_level([(600.0, 650.0)] * 88 + [(8.0, 500.0)] * 12) < 120    # on nearly always, never off for a whole hour
assert OH.power_level(hrs_((0.0, 100))) > 1 and OH.power_level(hrs_((8.0, 20), (600.0, 20))) is None      # too little history
# a temperature sensor: next to the room, no threshold
C_ = {"unit_of_measurement": "°C"}
assert OH.on_level(20.0) == 23.0 and OH.on_level(20.0, {"base_k": -1.0}) == 22.0 and OH.on_level(None) is None
assert OH.is_on("sensor.t", "24", C_, level=23.0) is True and OH.is_on("sensor.t", "22.5", C_, level=23.0) is False
assert OH.is_on("sensor.t", "24", C_) is None
assert OH.is_on("sensor.t", "77", {"unit_of_measurement": "°F"}, level=23.0) is True      # 25 °C
assert OH.power_kw("1500", "W") == 1.5 and OH.power_kw("2", "kW") == 2.0 and OH.power_kw("x", "W") is None

# ---------------------------------------------------------------- heat from power, heat now
assert OH.airco_cop(7) == OH.AIRCO_COP_7 and OH.airco_cop(-7) == OH.AIRCO_COP_M7 and OH.airco_cop(-60) == 1.0
assert OH.heat_from_power("electric", 1.5, 0) == 1.5
assert abs(OH.heat_from_power("airco", 1.0, 0, 1.1) - OH.airco_cop(0) * 1.1) < 1e-12
assert OH.heat_from_power("fuel", 1.0, 0) is None
stove, bath, ac = src[0], src[1], src[2]
assert OH.heat_now(bath, True, 1.2, 5, None) == (1.2, "measured")
assert OH.heat_now(stove, True, None, 5, None) == (None, "unknown")             # not learned yet
assert OH.heat_now(stove, True, None, 5, {"kw": 3.0}) == (3.0, "learned")
assert OH.heat_now(stove, False, None, 5, {"kw": 3.0}) == (0.0, "off")
assert OH.heat_now(stove, None, None, 5, {"kw": 3.0}) == (None, "unknown")

# ---------------------------------------------------------------- the plan's fading heat
Q = 900.0
v = OH.plan_heat(2.0, 1000.0, 1.0, [1000.0, 1000.0 + Q, 1000.0 + 4 * 3600], Q)
tau = 3600.0
assert abs(v[0] - 2.0 * tau * (1 - math.exp(-Q / tau)) / Q) < 1e-9 and v[0] > v[1] > v[2] > 0
assert OH.plan_heat(2.0, 5000.0, 1.0, [1000.0], Q) == [2.0]                    # before t_ref it holds
assert abs(sum(x * Q / 3600 for x in OH.plan_heat(2.0, 0.0, 1.0, [k * Q for k in range(400)], Q)) - 2.0) < 1e-3   # 2 kW × 1 h

# ---------------------------------------------------------------- the hourly log and the recorder timeline
log = OH.HeatSourceLog()
h0 = 1_800_000_000 // 3600 * 3600
for k in range(0, 2 * 3600 + 1, 60):                         # on from h0+30 min to h0+90 min at 1.2 kW
    on = 1800 <= k < 5400
    log.sample(h0 + k, "bath", on, 1.2 if on else 0.0)
assert abs(log.hours["bath"][h0][0] - 1800) < 1e-6 and abs(log.hours["bath"][h0 + 3600][0] - 1800) < 1e-6
assert abs(log.hours["bath"][h0][2] - 0.6) < 0.03, log.hours["bath"][h0]
assert OH.HeatSourceLog.from_dict(log.to_dict()).hours["bath"][h0][0] == 1800.0
frac, q = OH.row_values(log.hours["bath"][h0], "electric", 5.0)
assert abs(frac - 0.5) < 1e-6 and abs(q - 0.6) < 0.03
tl = [(h0 - 100, False, 0.0), (h0 + 1800, True, 2.0), (h0 + 2700, False, 0.0)]
hb = OH.hourly_from_timeline(tl, h0, h0 + 3600)
assert hb[h0][0] == 900 and hb[h0][1] == 3600 and abs(hb[h0][2] - 0.5) < 1e-9
fa, qa = OH.row_values(hb[h0], "airco", 7.0, True)            # the recorder holds electricity: × the COP
assert abs(fa - 0.25) < 1e-9 and abs(qa - 0.5 * OH.AIRCO_COP_7) < 1e-9
assert OH.row_values([100, 600, None], "fuel", 0) == (None, None)               # seen for less than half the hour
print("other heat basics ok")


# ---------------------------------------------------------------- the House model fit: a stove's kW learned
def synth(stove_kw, on_days, seed=3, heater=None, airco=None):
    """40 heating days of a thermostat-heated house; a stove on 18:00-22:00 on on_days (its heat not measured);
    heater / airco: (kW, on days) of a metered source, its heat (q) known (airco: the true heat = scale × the default)."""
    true = M.Params(heat_loss=0.21, thermal_mass=32.0, internal_heat_gain=0.6, sun_heat_gain=0.0, sun_heat_gain_slow=0.0,
                    heat_loss_wind=0.002)
    random.seed(seed)
    rows, T, ts = [], 21.0, 1_700_000_000 // 86400 * 86400
    for h in range(40 * 24):
        hod, day = h % 24, h // 24
        out = 5 + 3 * math.sin(h / 24 * 2 * math.pi) + 4 * math.sin(h / (24 * 3.7) * 2 * math.pi)
        st_on = day in on_days and 18 <= hod < 22
        q = max(0.0, min(6.0, 3.5 + 4 * (21.0 - T) + random.gauss(0, 0.6)))
        w = random.uniform(0, 30)
        extra, oth = (stove_kw if st_on else 0.0), {"stove": (1.0 if st_on else 0.0, None)}
        if heater:
            on = day in heater[1] and 7 <= hod < 9
            extra += heater[0] if on else 0.0
            oth["heater"] = (1.0 if on else 0.0, heater[0] if on else 0.0)
        if airco:
            on = day in airco[2] and 12 <= hod < 16
            base = airco[0] * OH.airco_cop(out)                   # the default-COP heat from its electricity
            extra += airco[1] * base if on else 0.0
            oth["airco"] = (1.0 if on else 0.0, base if on else 0.0)
        rows.append({"ts": ts, "room": T + random.gauss(0, 0.01), "out": out, "wind": w, "irr": 0.0, "q": q, "flow": None, "other": oth})
        T = M.room_step(true, T, q + extra, out, w, 0, 1.0); ts += 3600
    return rows


STOVE = [{"id": "stove", "name": "Stove", "kind": "fuel", "mode": "learned"}]
days = set(range(0, 40, 2))                                          # every other evening: 80 on-hours
rows = synth(2.5, days)
res, msgs, p = F.FitResult(), [], M.Params(emitter_u=0.0)
F._fit_house(rows, p, res, msgs, others=STOVE)
st = res.other_heat["stove"]
print(f"stove learned {st['kw']} ± {st['kw_sd']} kW (true 2.5) from {st['on_hours']} h; loss {p.heat_loss:.3f} (true 0.21), "
      f"C {p.thermal_mass:.1f} (32), rmse {res.house_rmse_24h:.3f}")
assert st["identified"] and st["on_hours"] == 80 and abs(st["kw"] - 2.5) < 0.3 and 0 < st["kw_sd"] < 0.5, st
# this house has no building mass; the normal house has, so the room's own store comes out a little smaller
assert abs(p.heat_loss - 0.21) < 0.03 and abs(p.thermal_mass - 32) < 4, (p.heat_loss, p.thermal_mass)
assert any(m.startswith("Stove: 2.") for m in msgs), msgs
# without it the house is wrong (the stove's heat goes into the other terms)
res0, p0 = F.FitResult(), M.Params(emitter_u=0.0)
F._fit_house(rows, p0, res0, [])
assert abs(p0.heat_loss - 0.21) + abs(p0.internal_heat_gain - 0.6) > abs(p.heat_loss - 0.21) + abs(p.internal_heat_gain - 0.6), \
    (p0.heat_loss, p0.internal_heat_gain, p.heat_loss, p.internal_heat_gain)
# fit_all passes it on
fa = F.fit_all(rows, M.Params(emitter_u=0.0), others=STOVE)
assert fa.ok and abs(fa.other_heat["stove"]["kw"] - 2.5) < 0.3, fa.other_heat

# too few on-hours: not identifiable, its hours left out of the fit
few = synth(2.5, {3})                                                # 4 on-hours
res_f, msgs_f, p_f = F.FitResult(), [], M.Params(emitter_u=0.0)
F._fit_house(few, p_f, res_f, msgs_f, others=STOVE)
sf = res_f.other_heat["stove"]
assert not sf["identified"] and sf["kw"] is None and "left out" in sf["note"] and sf["on_hours"] == 4, sf
res_n = F.FitResult(); F._fit_house(few, M.Params(emitter_u=0.0), res_n, [])
assert res_f.hours_house <= res_n.hours_house - 4, (res_f.hours_house, res_n.hours_house)
assert abs(p_f.heat_loss - 0.21) < 0.03 and any("not identifiable" in m for m in msgs_f), msgs_f

# a learned value outside 0..MAX_KW is fixed at the bound
big = synth(OH.MAX_KW * 1.6, days)
res_b, p_b = F.FitResult(), M.Params(emitter_u=0.0)
F._fit_house(big, p_b, res_b, [], others=STOVE)
assert res_b.other_heat["stove"]["kw"] == OH.MAX_KW and "fixed" in res_b.other_heat["stove"]["note"], res_b.other_heat

# metered: an electric heater's heat known (power × 1), an airco's scale on its default COP learned
both = synth(0.0, set(), heater=(1.5, set(range(0, 40, 3))), airco=(0.6, 1.2, set(range(1, 40, 2))))
ms = [{"id": "heater", "name": "Heater", "kind": "electric", "mode": "measured"},
      {"id": "airco", "name": "Airco", "kind": "airco", "mode": "measured"}]
res_m, msgs_m, p_m = F.FitResult(), [], M.Params(emitter_u=0.0)
F._fit_house(both, p_m, res_m, msgs_m, others=ms)
am = res_m.other_heat["airco"]
print(f"airco COP scale {am['scale']} ± {am['scale_sd']} (true 1.2); loss {p_m.heat_loss:.3f}")
assert abs(am["scale"] - 1.2) < 0.15 and abs(p_m.heat_loss - 0.21) < 0.02, (am, p_m.heat_loss)
assert res_m.other_heat["heater"]["identified"] and res_m.other_heat["heater"]["kw"] is None
print("other heat fit ok")


# ---------------------------------------------------------------- a temperature sensor on the stove (owner, 25 Dec 2026)
import types
OL = importlib.import_module("wpo.history.other_heat_live")
assert OH.temp_c("68", "°F") == 20.0 and OH.temp_c("40", "°C") == 40.0 and OH.temp_c("5", "W") is None and OH.temp_c("x", "°C") is None
x = OH.tail([0, 1, 0, 0, 0, None, 1.0, 0.5], 1.5)               # after it went off it still gives heat, less and less
assert x[0] == 0 and x[1] == 1 and 0.7 < x[2] < 0.8 and x[2] > x[3] > x[4] > 0 and x[5] is None and 0.5 < x[7] < 1, x
assert OH.tail([0.5, 1, 1], 1.5) == [0.5, 1.0, 1.0]            # lit half-way the hour: no fade-out before it
assert OH.tail([0, 0], 1.5) == [0, 0]


def stove_house(seed, cap, sensor=1.0, nd=40):
    """A house with a stove: the fire heats its body (cap kWh/K), the body the room. sensor: the share of the body's
    temperature above the room that the sensor sees."""
    true = M.Params(heat_loss=0.15, thermal_mass=9.0, mass_coupling=0.0, internal_heat_gain=0.4, sun_heat_gain=0.0,
                    sun_heat_gain_slow=0.0, heat_loss_wind=0.0)
    g = random.Random(seed)
    fires = {d: (g.uniform(17, 19), g.uniform(2.5, 5), g.uniform(4, 8)) for d in range(nd) if g.random() < 0.5}
    out_rows, T_, body, ts = [], 21.0, 21.0, 1_790_000_000 // 86400 * 86400
    for h in range(nd * 24):
        d, hod = divmod(h, 24)
        o = 5 + 3 * math.sin(h / 24 * 2 * math.pi) + 4 * math.sin(h / 90 * 2 * math.pi)
        q = max(0.0, min(6.0, 2.2 + 3 * (21 - T_) + g.gauss(0, 0.5)))
        on = heat = temp = 0.0
        for s in range(60):
            t = hod + s / 60
            f = fires[d][2] if d in fires and fires[d][0] <= t < fires[d][0] + fires[d][1] else 0.0
            e = 0.014 * max(0.0, body - T_) ** 1.25
            body += (f - e) / cap / 60
            on, heat, temp = on + (f > 0) / 60, heat + e / 60, temp + (T_ + sensor * (body - T_)) / 60
        out_rows.append({"ts": ts, "room": T_ + g.gauss(0, 0.05), "out": o, "wind": 0.0, "irr": 0.0, "q": q, "flow": None,
                         "_on": on, "_t": temp + g.gauss(0, 0.2), "_heat": heat})
        T_ = M.room_step(true, T_, q + heat, o, 0, 0, 1.0)
        ts += 3600
    return out_rows


def stove_rows(rr, temp, known_h, **src):
    st = types.SimpleNamespace(state="25", attributes={"unit_of_measurement": "°C"} if temp else {})
    hass = types.SimpleNamespace(states=types.SimpleNamespace(get=lambda e: st))
    oh = OL.OtherHeat(hass, types.SimpleNamespace(options={"heat_sources": [
        {"name": "Stove", "on_entity": "sensor.t" if temp else "switch.s", "kind": "fuel", **src}]}))
    new = [dict(r) for r in rr]
    for r in new[len(new) - known_h:]:
        oh.log.hours.setdefault("stove", {})[int(r["ts"])] = [r["_on"] * 3600, 3600.0, None]
    note = oh._rows_filled(new, oh.sources(), {}, {"stove": {int(r["ts"]): r["_t"] for r in new}} if temp else {})
    return oh, new, note


def fitted(rr, others):
    res_, p_ = F.FitResult(), M.Params(emitter_u=0.0)
    F._fit_house(rr, p_, res_, [], others=others)
    return res_, p_


for cap, sensor in ((0.05, 1.0), (0.3, 1.0), (0.05, 0.06)):         # an iron stove, a heavy one, a sensor beside it (+6 K)
    rr = stove_house(1, cap, sensor)
    oh, new, note = stove_rows(rr, True, 336)
    assert "960 h known by its temperature" in note and not any(r.get("other_unknown") for r in new), note
    res_, p_ = fitted(new, oh.fit_sources())
    w = res_.other_heat["stove"]["warm"]
    print(f"stove body {cap} kWh/K, sensor {sensor}: loss {p_.heat_loss:.3f} (true 0.15), C {p_.thermal_mass:.1f} (9), "
          f"cooling {w['tau_h']:.1f} h, {res_.other_heat['stove']['kw']} kW at +{w['hot_k']:.0f} K")
    assert abs(p_.heat_loss - 0.15) < 0.02 and abs(p_.thermal_mass - 9) < 2.5 and res_.house_rmse_24h < 0.15, (p_.heat_loss, p_.thermal_mass)
    assert (0.7 < w["tau_h"] < 3) if cap < 0.1 else (4 < w["tau_h"] < 14), w
# on or off only, a part of the time known: the unknown hours left out, the fade-out counted
rr = stove_house(1, 0.05)
oh, new, note = stove_rows(rr, False, 336)
assert "624 hours in which one was not known left out" in note and sum(bool(r.get("other_unknown")) for r in new) == 624, note
res_, p_ = fitted(new, oh.fit_sources())
old = [{**r, **({"other": {"stove": (r["_on"], None)}} if k >= 624 else {})} for k, r in enumerate(rr)]
res_o, p_o = fitted(old, STOVE)
print(f"on / off: loss {p_.heat_loss:.3f}, C {p_.thermal_mass:.1f}; before: {p_o.heat_loss:.3f}, {p_o.thermal_mass:.1f}")
assert res_.hours_house <= 336 and abs(p_.heat_loss - 0.15) < 0.04 and abs(p_.thermal_mass - 9) < abs(p_o.thermal_mass - 9)
# too few known hours, or never on in them: nothing left out
assert not any(r.get("other_unknown") for r in stove_rows(rr, False, 100)[1])
assert not any(r.get("other_unknown") for r in stove_rows([{**r, "_on": 0.0} for r in rr], False, 336)[1])
# a stove that heats only its own room: on or off as before, no share
oh, new, note = stove_rows(rr, True, 0, own_room=True)
assert oh.warm["stove"] is None and "heating only its own room left out" in note and not any(r.get("other_unknown") for r in new), note
# ... and with only a part of the time known, the rest is left out too
oh, new, note = stove_rows(rr, False, 336, own_room=True)
assert sum(bool(r.get("other_unknown")) for r in new) == 624, note
assert not any(r.get("other_unknown") for r in stove_rows(rr, False, 130, own_room=True)[1])    # too little would remain
# a sensor without enough history, or one that never gets warm: no share
assert OH.warm_learn({h * 3600: 50.0 for h in range(20)}, {h * 3600: 20.0 for h in range(20)}) is None
assert OH.warm_learn({h * 3600: 21.0 + h % 2 for h in range(200)}, {h * 3600: 20.0 for h in range(200)}) is None
print("stove by its temperature ok")


# ---------------------------------------------------------------- a power sensor's level from Home Assistant's history
def power_source(stats, states):
    """An OtherHeat on a pellet stove's power sensor, its history read: the long-term statistics, else the states."""
    import asyncio, datetime as dt
    MH = importlib.import_module("wpo.history.measured_history")
    async def read(*_a):
        return {"sensor.w": stats}
    async def job(fn, *a):
        return fn(*a)
    rec = types.SimpleNamespace(async_add_executor_job=job)
    hist = types.SimpleNamespace(get_significant_states=lambda *a, **k: {"sensor.w": [types.SimpleNamespace(
        state=v, attributes=dict(W_), last_updated=dt.datetime.fromtimestamp(t, dt.timezone.utc)) for t, v in states]})
    comp = types.ModuleType("homeassistant.components.recorder")
    comp.get_instance, comp.history = (lambda _h: rec), hist
    old, had = MH._read_stats, sys.modules.get("homeassistant.components.recorder")
    MH._read_stats, sys.modules["homeassistant.components.recorder"] = read, comp
    try:
        hass = types.SimpleNamespace(states=types.SimpleNamespace(get=lambda e: types.SimpleNamespace(state="1", attributes=dict(W_))),
                                     async_add_executor_job=job)
        oh = OL.OtherHeat(hass, types.SimpleNamespace(options={"heat_sources": [{"name": "Pellet", "on_entity": "sensor.w", "kind": "fuel"}]}))
        t0 = int(_t.time()) // 3600 * 3600 - 100 * 3600
        rr = [{"ts": t0 + 3600 * h, "room": 20.0, "out": 5.0, "q": 1.0} for h in range(100)]
        asyncio.run(oh.rows(rr))
    finally:
        MH._read_stats = old
        if had is None:
            del sys.modules["homeassistant.components.recorder"]
        else:
            sys.modules["homeassistant.components.recorder"] = had
    return oh, rr


h0 = int(_t.time()) // 3600 * 3600 - 100 * 3600
burns = lambda h: h % 10 == 9                                       # one hour in ten, on 35 W; else 1 W standby
sts = [(h0 + 3600 * h, "35" if burns(h) else "1") for h in range(100)]
for stats in ([{"start": t, "min": float(v), "mean": float(v), "max": float(v)} for t, v in sts], []):
    oh, rr = power_source(stats, sts)
    assert 5 < oh.level_w["sensor.w"] < 30, oh.level_w
    got = [r["other"]["pellet"][0] for r in rr if "other" in r]
    assert len(got) >= 98 and all((g == 1.0) == burns(h) for h, g in enumerate(got[:98])), got      # between: fading (tail)
print("the level of a power sensor ok")


# ---------------------------------------------------------------- in the coordinator: live, observer, plan
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    base = sum(r["q_set"] for r in c.planner.plan.steps)
    assert all(r["q_other"] == 0.0 for r in c.planner.plan.steps)
    c.entry.options = {**c.entry.options, "heat_sources": [
        {"name": "Stove", "on_entity": "switch.stove", "kind": "fuel"},
        {"name": "Bath", "on_entity": "switch.bath", "kind": "electric", "power_entity": "sensor.bath_w"}]}
    hass.states.set("switch.stove", "on"); hass.states.set("switch.bath", "on")
    hass.states.set("sensor.bath_w", 1000, {"unit_of_measurement": "W"})
    now = _t.time()
    assert c.other_heat.sample(now, 3.0) is None                     # the stove on, its heat not learned yet
    info = c.other_heat.info()
    assert info["sources"][0]["how"] == "unknown" and "not learned" in info["sources"][0]["note"]
    assert info["sources"][1]["heat_kw"] == 1.0 and info["name_2"] == "Bath" and info["heat_2"] == 1.0
    c.other_heat.learn({"stove": {"identified": True, "kw": 2.0, "kw_sd": 0.2, "on_hours": 50}})
    assert abs(c.other_heat.sample(now + 60, 3.0) - 3.0) < 1e-9 and c.other_heat.kw == 3.0
    # the observer and the room filter get the heat pump's heat plus the Other heat sources'
    c.live.update_target()
    hp = c.observer._last_sample[1]
    hass.states.set("switch.stove", "off"); hass.states.set("sensor.bath_w", 0, {"unit_of_measurement": "W"})
    c.live.update_target()
    hp_off = c.observer._last_sample[1]
    # the heater's 1 kW stopped; the stove's 2 kW fades out from when it went off (just now: still ~2 kW)
    assert hp is not None and hp_off is not None and 0.95 < hp - hp_off < 1.05, (hp, hp_off)
    assert c.room_filter._last_sample[1] == hp_off
    # off now: the stove's heat fades from when it went off; the heater stops (within its step)
    h = c.other_heat.now["stove"]
    assert h["off_since"] is not None and h["how"] == "fading" and 1.9 < h["heat_kw"] <= 2.0, h
    hass.states.set("switch.stove", "on"); c.other_heat.sample(_t.time(), 3.0)
    await c.planner.async_replan()
    qo = [r["q_other"] for r in c.planner.plan.steps]
    assert qo[0] > 1.0 and qo[0] > qo[4] > qo[12] >= 0 and qo[-1] < 0.05, qo[:16]
    assert sum(r["q_set"] for r in c.planner.plan.steps) < base, (base, sum(r["q_set"] for r in c.planner.plan.steps))
    # a temperature sensor on it: the heat follows it, also when the fire is out, and fades as it cools
    warm = {"base_k": 0.5, "hot_k": 50.0, "tau_h": 4.0}
    keep = dict(c.other_heat.learned["stove"])
    c.other_heat.learn({"stove": {"identified": True, "kw": 3.0, "kw_sd": 0.2, "on_hours": 50, "warm": warm}})
    c.entry.options = {**c.entry.options, "heat_sources": [{"name": "Stove", "on_entity": "sensor.stove_t", "kind": "fuel", "threshold": 40}]}
    hass.states.set("sensor.stove_t", 35.5, {"unit_of_measurement": "°C"})      # 15 K over its usual level; the old threshold of 40 is not used
    assert abs(c.other_heat.sample(_t.time(), 3.0, 20.0) - 3.0 * 15 / 50) < 1e-6
    h = c.other_heat.now["stove"]
    assert h["on"] is True and h["how"] == "temperature", h
    hass.states.set("sensor.stove_t", 22.5, {"unit_of_measurement": "°C"})      # 2 K over it: "off", still a little warm
    assert abs(c.other_heat.sample(_t.time(), 3.0, 20.0) - 3.0 * 2 / 50) < 1e-6
    assert c.other_heat.now["stove"]["on"] is False and c.other_heat.now["stove"]["how"] == "temperature"
    hass.states.set("sensor.stove_t", 35.5, {"unit_of_measurement": "°C"})
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) > 0
    await c.planner.async_replan()
    q4 = [r["q_other"] for r in c.planner.plan.steps]
    assert 0.7 < q4[0] <= 0.9 and 0.3 < q4[16] / q4[0] < 0.45 and c.other_heat.info()["sources"][0]["by_temperature"], q4[:20]
    hass.states.set("sensor.stove_t", 20.6, {"unit_of_measurement": "°C"})      # cold
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) == 0.0 and c.other_heat.now["stove"]["how"] == "off"
    hass.states.set("sensor.stove_t", "unavailable", {"unit_of_measurement": "°C"})
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) is None
    # a power sensor: not known until its level is learned from its history, which is stored
    c.entry.options = {**c.entry.options, "heat_sources": [{"name": "Stove", "on_entity": "sensor.pellet_w", "kind": "fuel", "threshold": 50}]}
    hass.states.set("sensor.pellet_w", 35, {"unit_of_measurement": "W"})
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) is None and c.other_heat.now["stove"]["on"] is None
    c.other_heat._learn_level("sensor.pellet_w", [(0.001, 0.001)] * 90 + [(None, None)] + [(0.035, 0.035)] * 10)
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) == 3.0 and c.other_heat.now["stove"]["on"] is True
    c.other_heat._learn_level("sensor.pellet_w", [(0.5, 0.5)] * 3)                       # too little history: kept
    again = OL.OtherHeat(hass, c.entry); again.load(c.other_heat.to_dict())
    assert again.level_w == c.other_heat.level_w and 5 < again.level_w["sensor.pellet_w"] < 30
    hass.states.set("sensor.pellet_w", 1, {"unit_of_measurement": "W"})
    c.other_heat.sample(_t.time(), 3.0, 20.0); assert c.other_heat.now["stove"]["on"] is False
    # a switch chosen instead of the sensor: on or off again
    c.entry.options = {**c.entry.options, "heat_sources": [{"name": "Stove", "on_entity": "switch.stove", "kind": "fuel"}]}
    hass.states.set("switch.stove", "on")
    assert c.other_heat.sample(_t.time(), 3.0, 20.0) == 3.0 and c.other_heat.now["stove"]["how"] == "learned"
    c.other_heat.learned["stove"] = keep
    # stored and restored
    d = c._stored()["other_heat"]
    assert d["learned"]["stove"]["kw"] == 2.0 and "stove" in d["log"]
    c2 = T.C.WpoCoordinator(hass, c.entry)
    c2.other_heat.load(d)
    assert c2.other_heat.learned["stove"]["kw"] == 2.0 and c2.other_heat.log.hours.keys() == c.other_heat.log.hours.keys()
    print("other heat in the coordinator ok")

asyncio.run(_run())
