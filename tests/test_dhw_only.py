"""DHW only between runs (heatpump/dhw_only.py): the operating mode changed only in planned stops, always put back.

* ModePark alone: when it switches, when it goes back, what it leaves alone, a heat pump that does not take it.
* The rules: the fallback's mode step only when asked for; the check that it is on HeishaMon as generated.
* On a stand-in Home Assistant: nothing without the rules' step; the mode saved before the command; back before the
  heating, after a restart, when switched off or unloaded, and when the plan stays away."""
import asyncio, importlib, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402
D = importlib.import_module("wpo.heatpump.dhw_only"); HR = importlib.import_module("wpo.heatpump.heishamon_rules")
RD = importlib.import_module("wpo.heatpump.rules_delivery")

KW = dict(lead_s=180.0, grace_s=900.0, pause_s=3600.0)
T0 = 1_000_000.0


def go(p, t, mode, **kw):
    return p.decide(D.ParkNow(now=T0 + t, mode=mode, **kw), **KW)


OFF = dict(stop=True)                          # a planned stop
SOON = dict(heat_soon=True)                    # heating within the lead

# ---------------------------------------------------------------- 1. ModePark alone
assert [D.mode_number(x) for x in ("Heat+DHW", "DHW only", "Auto(Heat)+DHW", "4", 3, "unavailable", None, "Cool+DHW", "9")] == \
    [4, 3, 6, 4, 3, None, None, 5, None]
OPTS = ["Heat only", "Cool only", "Auto(Heat)", "DHW only", "Heat+DHW", "Cool+DHW", "Auto(Heat)+DHW"]
assert D.mode_option(OPTS, 3) == "DHW only" and D.mode_option(OPTS, 6) == "Auto(Heat)+DHW" and D.mode_option(None, 3) is None
for m in (4, 6):                               # a whole stop, from both modes
    p = D.ModePark()
    assert go(p, 0, m) is None and go(p, 60, m, **OFF) == 3 and p.ours and p.saved == p.normal == m
    assert go(p, 90, m, **OFF) is None and p.ours                       # its echo is pending
    assert go(p, 120, 3, **OFF) is None and p.seen
    assert go(p, 7000, 3) is None                                       # the last minutes of the stop: stays
    assert go(p, 7200, 3, **SOON) == m
    assert go(p, 7230, 3, **SOON) is None and go(p, 7265, 3, **SOON) == m   # sent again until it shows
    assert go(p, 7290, m, **SOON) is None and not p.ours and p.saved is None
# not started: short stop, no plan, something on, urgent, not available, another mode of the user's
for kw in ({}, dict(plan=False, **OFF), dict(busy="x", **OFF), dict(tank_run=True, **OFF), dict(urgent="x", **OFF),
           dict(unavailable="x", **OFF)):
    p = D.ModePark()
    assert go(p, 0, 4, **kw) is None and not p.ours, kw
for m in (0, 1, 2, 3, 5, 7, 8, None):
    p = D.ModePark()
    assert go(p, 0, m, **OFF) is None and not p.ours, m
    if m != 3:                                 # ... whatever the house needs
        assert go(p, 9000, m, urgent="the room") is None and go(p, 9060, m, **SOON) is None and not p.ours, m
# DHW only it did not set (#170): stays without planned heat (summer), else the heating goes back on after the pause
p = D.ModePark()
assert go(p, 0, 6) is None and go(p, 60, 3, **OFF) is None and go(p, 90000, 3, **OFF) is None and not p.ours
assert go(p, 90060, 3, plan=False) is None and go(p, 90120, 3, unavailable="x", **SOON) is None and not p.ours
assert go(p, 90180, 3, **SOON) == 6 and go(p, 90245, 3, **SOON) == 6    # the last mode with heating, until it shows
assert go(p, 90300, 6, **SOON) is None and not p.ours
assert go(p, 90360, 3, **SOON) is None and go(p, 93900, 3, **SOON) is None and go(p, 93960, 3, **SOON) == 6
p = D.ModePark()                               # after a hot-water run
go(p, 0, 3)
assert go(p, 3600, 3, tank_run=True, **SOON) is None and go(p, 3660, 3, **SOON) == 4
p = D.ModePark()                               # urgent: at once, but no fight with whatever sets it again
assert go(p, 0, 3, urgent="the room") == 4 and go(p, 30, 4, urgent="the room") is None and not p.ours
assert go(p, 60, 3, urgent="the room") is None and go(p, 3599, 3, urgent="the room") is None
assert go(p, 3600, 3, urgent="the room") == 4
p = D.ModePark()                               # the pause goes on after a restart
go(p, 0, 3)
q = D.ModePark(); q.load(p.to_dict())
assert go(q, 3000, None) is None and go(q, 3540, 3, **SOON) is None and go(q, 3600, 3, **SOON) == 4


def parked(m=4):
    q = D.ModePark()
    go(q, 0, m, **OFF)
    go(q, 60, 3, **OFF)
    assert q.ours and q.seen
    return q


# back at once: something urgent, not available any more (switched off, the rules gone); no plan only after the grace
for kw in (dict(urgent="the room", **OFF), dict(unavailable="switched off", **OFF), dict(unavailable="x", tank_run=True, **OFF)):
    assert go(parked(), 600, 3, **kw) == 4, kw
p = parked()
assert go(p, 600, 3, plan=False) is None and go(p, 1400, 3, plan=False) is None and go(p, 1501, 3, plan=False) == 4
p = parked()
assert go(p, 600, None, **OFF) is None and go(p, 700, None, unavailable="switched off") == 4   # mode unknown: still back
# a tank run on: the heating waits for it, not longer than HOLD_MAX_S
p = parked()
assert go(p, 600, 3, tank_run=True, **SOON) is None and go(p, 660, 3, **SOON) == 4
p = parked()
go(p, 600, 3, tank_run=True, **SOON)
assert go(p, 601 + D.HOLD_MAX_S, 3, tank_run=True, **SOON) == 4
# someone else changed the mode: theirs stays, not touched for the pause
p = parked()
assert go(p, 600, 0, **OFF) is None and not p.ours and go(p, 1200, 4, **OFF) is None and go(p, 4300, 4, **OFF) == 3
# not taken: tried TRY_LIMIT times, then left alone for a day
p, t = D.ModePark(), 0
for k in range(D.TRY_LIMIT):
    assert go(p, t, 4, **OFF) == 3
    assert go(p, t + D.ECHO_S, 4, **OFF) is None and not p.ours
    t += D.ECHO_S + 1
assert go(p, t, 4, **OFF) is None and go(p, t + 80000, 4, **OFF) is None and go(p, t + 86400, 4, **OFF) == 3
# a restart: what it had set is put back, a mode it had not set is left
p = parked(6)
q = D.ModePark(); q.load(p.to_dict())
assert q.ours and q.saved == 6 and go(q, 9000, 3, **SOON) == 6
q = D.ModePark(); q.load({"ours": True, "saved": 1, "normal": 9}); assert not q.ours and q.normal == 4
q = D.ModePark(); q.load(None); assert not q.ours
print("ModePark ok")

# ---------------------------------------------------------------- 2. the rules' step and its check
v = {"model": "X", "offset": -5.0, "slope": -0.1, "line": [[-10.0, -20.0], [5.0, -5.0]], "min_heating_min": 40.0,
     "pipe_below_min": 3.0, "auto_force_after_h": None, "auto_force_below_c": None}
plain, want = HR.generate(v, 80, 48.0), HR.generate(v, 80, 48.0, mode_normal=6)
assert "SetOperationMode" not in plain.text and "@SetOperationMode = 6;" in want.text and plain.digest == want.digest
assert HR.mode_fallback(want.text, want) is None and "no step" in HR.mode_fallback(plain.text, want)
assert HR.mode_fallback(None, want) and HR.mode_fallback(want.text, plain)
assert "timer=97" in HR.mode_fallback(HR.generate(v, 80, 48.0, mode_normal=4).text, want)
assert HR.mode_fallback(want.text.replace("#quietLimit = 180", "#quietLimit = 9000"), want)       # the trigger edited
assert HR.mode_fallback(want.text.replace("setTimer(97, 70);", ""), want)                         # never started
assert HR.mode_fallback(HR.generate(v, 60, 48.0, mode_normal=6).text, want) is None               # another duty: fine
assert HR.check(want.text, plain).ok and HR.tank_fallback(want.text, plain) is None
own = "on mymode then\n   @SetOperationMode = 0;\nend\n"
assert [c["block"] for c in RD.analyse(want.text + "\n" + own, want, mode=True)["conflicts"]] == ["mymode"]
assert RD.analyse(want.text + "\n" + own, want)["conflicts"] == [] and RD.analyse(want.text, want, mode=True)["conflicts"] == []
print("the rules' mode step ok")

# ---- the frost valve guard (#143): only when asked for; the rest of the rules and their marker stay the same
fv = HR.generate(v, 80, 48.0, mode_normal=6, frost=True)
assert "SetPump" not in want.text and fv.text.count("@SetPump = 1;") == 1 and fv.marker == want.marker
assert HR.frost_guard(fv.text, fv) is None and HR.frost_guard(None, want) is None
assert "not in them" in HR.frost_guard(want.text, fv) and "not in them" in HR.frost_guard(None, fv)
for a, b in (("<= 10", "<= 1"), ("setTimer(98, 60);", ""), ("#frostWait = 30", "#frostWait = 3"), ("#frostRun = 99;", "")):
    assert a in fv.text and "current" in HR.frost_guard(fv.text.replace(a, b, 1), fv), a
# with it or without it the other steps are good: both ways, also for the fallback alone
for a, b in ((fv, want), (want, fv)):
    assert HR.check(a.text, b).ok and HR.mode_fallback(a.text, b) is None and HR.tank_fallback(a.text, b) is None
f0, f1 = (HR.generate(HR.fallback_values("X", 0, 0)[0], 80, guard=False, frost=x) for x in (False, True))
assert f0.marker == f1.marker and HR.check(f1.text, f0).ok and HR.check(f0.text, f1).ok and HR.frost_guard(f1.text, f1) is None
# steps whose setting is off now are still HeishaOpt's own: replaced without asking about rules of the user's
assert RD.analyse(fv.text, plain)["kind"] == "own" and RD.analyse(fv.text, f0)["kind"] == "own"
# a rule of the user's own that steers the pump: a conflict only with the guard
own = "on mypump then\n   @SetPump = 1;\nend\n"
assert [c["writes"] for c in RD.analyse(fv.text + "\n" + own, fv)["conflicts"]] == [["water pump"]]
assert RD.analyse(want.text + "\n" + own, want)["conflicts"] == [] == RD.analyse(fv.text, fv)["conflicts"]
print("the frost valve guard in the rules ok")


# ---------------------------------------------------------------- 3. on a stand-in Home Assistant
async def main():
    S.src.update({"heatpump_switch": "switch.hp", "dhw_installed": "binary_sensor.tank", "water_target_set": "number.z1",
                  "operating_mode": "select.mode", "force_dhw": "switch.force"})
    hass, c = S.setup(S.fc)
    st = hass.states
    opts = {"options": OPTS}
    st.set("switch.hp", "on"); st.set("binary_sensor.tank", "on"); st.set("number.z1", 30.0); st.set("switch.force", "off")
    st.set("select.mode", "Heat+DHW", opts)
    c.live.update_target()
    await c.planner.async_replan()
    c.settings["mode"] = "on"
    st.set("sensor.freq", 0); st.set("sensor.hp_heat", 0, {"unit_of_measurement": "W"})
    sent = lambda: [x[2]["option"] for x in hass.services.calls if x[2].get("entity_id") == "select.mode"]
    saves = []
    real = c._store.async_save

    async def save(data):
        saves.append((dict(data["dhw_only"]), len(sent())))
        return await real(data)
    c._store.async_save = save

    async def tick(mode=None):
        if mode:
            st.set("select.mode", mode, opts)
        c.live.update_target()
        for _ in range(4):
            await asyncio.sleep(0)

    def plan(q):
        for s in c.planner.plan.steps:
            s["q_set"], s["mode"] = (q, "normal") if q > 0 else (0.0, "off")

    st.set(S.src["room"], 21.2)
    plan(0)
    await tick()
    assert sent() == [] and c.hot_water.park_unavailable() == "switched off"                        # off by default
    c.settings["control_dhw_only"] = True
    await tick()
    assert sent() == [] and "not checked" in c.hot_water.park_unavailable()                         # the rules not read yet
    c.rules.mode_why = "the fallback has no step that puts the operating mode back"
    await tick()
    assert sent() == [] and "no step" in c.hot_water.park_unavailable()
    assert not c.pump.pump_stops()
    c.rules.mode_why = None
    assert c.hot_water.park_unavailable() == "" and c.pump.pump_stops()       # the plan prices the off steps without the pump
    await tick()
    assert sent() == ["DHW only"] and saves[-1][0]["ours"] and saves[-1][0]["saved"] == 4 and saves[-1][1] == 0, (sent(), saves)
    await tick("DHW only")
    await tick()
    assert sent() == ["DHW only"] and c.hot_water.park.info()["parked"]
    # heating planned: the user's mode back  (past the min off time)
    c.live.heating.stop = time.time() - 3600
    plan(3.0)
    await tick()
    assert sent() == ["DHW only", "Heat+DHW"], sent()
    await tick("Heat+DHW")
    assert not c.hot_water.park.ours
    # parked again, then switched off: back at once, also in mode off
    plan(0)
    await tick()
    await tick("DHW only")
    assert c.hot_water.park.ours and sent()[-1] == "DHW only"
    c.settings["mode"] = "off"
    await tick()
    assert sent()[-1] == "Heat+DHW", sent()
    await tick("Heat+DHW")
    assert not c.hot_water.park.ours
    # the room below its lowest temperature while parked: back at once, and not parked again for a while
    c.settings["mode"] = "on"
    await tick()
    await tick("DHW only")
    n = len(sent())
    st.set(S.src["room"], 15.0)
    await tick()
    assert sent()[n:] == ["Heat+DHW"] and "lowest temperature" in c.hot_water.park.reason, (sent()[n:], c.hot_water.park.reason)
    st.set(S.src["room"], 21.2)
    await tick("Heat+DHW")
    await tick()
    assert len(sent()) == n + 1 and "urgent" in c.hot_water.park.reason
    c.hot_water.park.until = 0.0
    # HeishaOpt unloads while parked: back
    c.settings["mode"] = "on"
    plan(0)
    await tick()
    await tick("DHW only")
    n = len(sent())
    assert await c.hot_water.async_mode_handback("test") and sent()[n:] == ["Heat+DHW"] and not c.hot_water.park.ours
    assert not await c.hot_water.async_mode_handback("test")
    # a restart while parked: the rules not read yet right after the start is no reason to go back; after the grace it is
    await tick("Heat+DHW")
    await tick()
    await tick("DHW only")
    assert c.hot_water.park.ours
    stored = c._stored()["dhw_only"]
    c.hot_water.park = D.ModePark(); c.hot_water.park.load(stored)
    c.rules.mode_why, c._started, n = "HeishaMon's rules are not checked yet", time.time(), len(sent())
    await tick()
    assert len(sent()) == n and c.hot_water.park.ours
    c._started -= 1000
    await tick()
    assert sent()[n:] == ["Heat+DHW"], sent()
    # DHW only that HeishaOpt did not set stays for the pause, then the planned heating puts the mode back (#170)
    c.hot_water.park = D.ModePark(); c.rules.mode_why = None; n = len(sent())
    plan(3.0)
    await tick("DHW only")
    assert len(sent()) == n and not c.hot_water.park.ours
    c.hot_water.park.foreign -= 7200
    await tick()
    assert sent()[n:] == ["Heat+DHW"], sent()[n:]
    await tick("Heat+DHW")
    assert not c.hot_water.park.ours
    # no tank: not used (the stop switches the heat pump off then)
    st.set("binary_sensor.tank", "off")
    assert "no hot-water tank" in c.hot_water.park_unavailable()
    print("DHW only on the stand-in ok")

asyncio.run(main())
