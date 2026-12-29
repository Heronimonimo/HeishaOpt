"""The alert for a room that stays too cold while the house is not heated (heatpump/cold_room.py), on a stand-in Home
Assistant: after an hour, not for a dip or while the heat pump heats, with the reason; in the health; gone by itself."""
import asyncio, importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402
CR = importlib.import_module("wpo.heatpump.cold_room")
T0, HOUR = 1_800_000_000.0, 3600.0


async def main():
    S.src.update({"heatpump_switch": "switch.hp", "operating_mode": "select.mode"})
    hass, c = S.setup(S.fc)
    st, cold = hass.states, c.cold_room
    ir = sys.modules["homeassistant.helpers.issue_registry"]
    gone = []
    ir.async_delete_issue = lambda hass, domain, issue_id: gone.append(issue_id)
    shown = lambda: [kw for _d, i, kw in ir.ISSUES if i == "cold_room"]
    st.set("switch.hp", "on"); st.set("select.mode", "Heat+DHW")
    await c.planner.async_replan()
    c.settings["mode"] = "on"
    room = S.src["room"]

    def go(t, running=False, dhw=False):
        c.live.dhw_now = dhw
        cold.update(T0 + t, running)
        return cold.reason

    st.set(room, 15.0)
    assert go(0) is None and go(HOUR - 1) is None and not shown()
    assert go(HOUR - 1, running=True) is None and go(HOUR + 60) is None          # it heated: the hour starts again
    assert go(HOUR + 120, running=True, dhw=True) is None                        # a hot-water run is no heating
    why = go(2 * HOUR + 60)
    assert why == "not known, the heat pump does not start", why
    kw = shown()[-1]
    assert kw["translation_key"] == "cold_room" and kw["translation_placeholders"]["room"] == "15.0"
    state, info = c.health()
    assert state == "degraded" and any("room too cold" in x and why in x for x in info["reduced"]), (state, info)
    n = len(shown())
    go(2 * HOUR + 120)
    assert len(shown()) == n                                                     # not again for the same reason
    t = 2 * HOUR + 200
    st.set("select.mode", "DHW only")
    assert go(t) == "the heat pump is on DHW only" and len(shown()) == n + 1
    st.set("select.mode", "Cool+DHW")
    assert go(t) == "the heat pump is set to cooling"
    st.set("switch.hp", "off")
    assert go(t) == "the heat pump is switched off"
    st.set("switch.hp", "on"); st.set("select.mode", "Heat only")
    c.live.controller.paused["target"] = T0 + 9 * HOUR
    assert "paused" in go(t)
    c.live.controller.paused.clear()
    assert "tank for hot water" in go(t, running=True, dhw=True)
    st.set(room, "unavailable")
    assert go(t) and "cold_room" not in gone                                     # the sensor away for a moment: it stays
    st.set(room, 15.0)
    assert go(t, running=True) is None and gone == ["cold_room"] and not any("too cold" in x for x in c.health()[1]["reduced"])
    # warm enough, or HeishaOpt does not steer: none
    st.set(room, 21.0)
    assert go(t + HOUR) is None and go(t + 3 * HOUR) is None
    st.set(room, 15.0)
    c.settings["mode"] = "shadow"
    assert go(t + 4 * HOUR) is None and go(t + 6 * HOUR) is None
    c.settings["mode"] = "on"
    assert go(t + 6 * HOUR) is None and go(t + 7 * HOUR) is not None
    print("cold room alert ok")

asyncio.run(main())
