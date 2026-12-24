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
                        {"name": "Wood stove", "on_entity": "binary_sensor.x", "kind": "nonsense", "threshold": "60"},
                        {"name": "no entity"}])
assert [s["id"] for s in src] == ["wood_stove", "bathroom_heater", "airco", "wood_stove_4"], src
assert [s["mode"] for s in src] == ["learned", "measured", "measured", "learned"]
assert src[3]["kind"] == "fuel" and src[3]["threshold"] == 60.0
assert OH.is_on("switch.a", "on", {}) is True and OH.is_on("binary_sensor.a", "off", {}) is False
assert OH.is_on("switch.a", "unavailable", {}) is None
assert OH.is_on("climate.a", "heat", {"hvac_action": "heating"}) is True
assert OH.is_on("climate.a", "heat", {"hvac_action": "idle"}) is False and OH.is_on("climate.a", "heat", {}) is True
assert OH.is_on("sensor.p", "120", {"unit_of_measurement": "W"}) is True and OH.is_on("sensor.p", "20", {"unit_of_measurement": "W"}) is False
assert OH.is_on("sensor.p", "0.2", {"unit_of_measurement": "kW"}) is True
assert OH.is_on("sensor.t", "55", {"unit_of_measurement": "°C"}) is True and OH.is_on("sensor.t", "30", {"unit_of_measurement": "°C"}) is False
assert OH.is_on("sensor.t", "55", {"unit_of_measurement": "°C"}, threshold=60) is False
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
    # stored and restored
    d = c._stored()["other_heat"]
    assert d["learned"]["stove"]["kw"] == 2.0 and "stove" in d["log"]
    c2 = T.C.WpoCoordinator(hass, c.entry)
    c2.other_heat.load(d)
    assert c2.other_heat.learned["stove"]["kw"] == 2.0 and c2.other_heat.log.hours.keys() == c.other_heat.log.hours.keys()
    print("other heat in the coordinator ok")

asyncio.run(_run())
