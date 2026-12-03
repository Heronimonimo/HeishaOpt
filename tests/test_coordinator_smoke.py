import time
"""Smoke test of the coordinator with stand-in HA modules: live updates, water target, health,
replanning, and sensors becoming unavailable."""
import asyncio, importlib, os, sys, time, types
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.coordinator")

src = {"room": "sensor.room", "price": "sensor.price", "weather": "weather.knmi", "outdoor": "sensor.knmi_t",
       "heat_power": "sensor.hp_heat", "elec_power": "sensor.hp_elec", "outlet": "sensor.outlet", "inlet": "sensor.inlet",
       "pump_flow": "sensor.flow", "compressor_freq": "sensor.freq", "defrost": "switch.defrost_routine",
       "outdoor_hp": "sensor.hp_out", "outdoor_pipe": "sensor.pipe", "three_way_valve": "sensor.valve"}
now = datetime.now(timezone(timedelta(hours=1)))
mid = now.replace(hour=0, minute=0, second=0, microsecond=0)
raw = lambda d: [{"start": (mid + timedelta(days=d, hours=h)).isoformat(), "end": (mid + timedelta(days=d, hours=h + 1)).isoformat(),
                  "value": 0.10 + 0.05 * (17 <= h < 21)} for h in range(24)]
fc = [{"datetime": (now + timedelta(hours=h)).isoformat(), "temperature": 3.0, "wind_speed": 4.0} for h in range(24)]


def setup(forecast, settled=True):
    hass = ha_stub.Hass(forecast)
    s = hass.states
    s.set("sensor.room", 20.3, {"unit_of_measurement": "°C"})
    s.set("sensor.price", 0.12, {"raw_today": raw(0), "raw_tomorrow": raw(1)})
    s.set("weather.knmi", "cloudy", {"temperature": 3.0, "wind_speed": 4.0, "wind_speed_unit": "m/s"})
    s.set("sensor.knmi_t", 3.0); s.set("sensor.hp_out", 2.5); s.set("sensor.pipe", -4.0)
    s.set("sensor.hp_heat", 2500, {"unit_of_measurement": "W"}); s.set("sensor.hp_elec", 600, {"unit_of_measurement": "W"})
    s.set("sensor.outlet", 28.0); s.set("sensor.inlet", 25.0); s.set("sensor.flow", 14.0); s.set("sensor.freq", 22)
    s.set("switch.defrost_routine", "off"); s.set("sensor.valve", "Room")
    coord = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    if settled:
        coord._started -= importlib.import_module("wpo.planning").ROOM_SETTLE_S              # as if started a while ago
    return hass, coord


async def main():
    hass, c = setup(fc, settled=False)                 # just started: the first plan waits for the room sensor
    await c.async_replan()
    assert c.plan is None and "settle" in c.plan_message, c.plan_message
    hass, c = setup(fc)
    # replans on the clock: just after each quarter hour, or to catch up after 16 min
    from datetime import datetime as _dt
    c._last_plan = time.time()
    due = [m for m in range(4, 60, 5) if c._replan_due(_dt(2026, 12, 1, 7, m, 30))]
    assert due == [14, 29, 44, 59], due
    c._last_plan = time.time() - 17 * 60
    assert c._replan_due(_dt(2026, 12, 1, 7, 10, 30))
    c.update_target()
    await c.async_replan()
    print("plan:", c.plan_message, "| steps", len(c.plan.steps) if c.plan else 0, "| target", c.target_now,
          f"({c.target_reason}) | health", c.health()[0])
    assert c.plan and c.plan.ok and c.target_now is not None and c.health()[0] == "ok", c.health()
    assert abs(c.net_heat - 14 / 60 * 4.186 * 3) < 0.01

    # defrost state unknown → water target left unchanged, health degraded
    before = c.target_now
    hass.states.set("switch.defrost_routine", "unavailable")
    hass.states.set("sensor.outlet", 31.0)
    c.update_target()
    st, info = c.health()
    print("defrost unknown:", c.target_reason, "| health", st, info["reduced"])
    assert c.target_now == before and "unknown" in c.target_reason and st == "degraded"
    assert "defrost" in info["unavailable_since"]
    hass.states.set("switch.defrost_routine", "off")

    # hot water: house net heat 0
    hass.states.set("sensor.valve", "Tank"); c.update_target()
    assert c.net_heat == 0.0 and c.dhw_now
    hass.states.set("sensor.valve", "Room"); c.update_target()

    # weather fully unavailable → the real outdoor sensor (not the heat pump's, which may be lowered), not 0 °C
    hass2, c2 = setup(None)
    hass2.states.set("weather.knmi", "unavailable", {})
    await c2.async_replan()
    print("no weather:", c2.plan_message, "| fallback:", c2._weather_fallback, "| t_out", c2.plan.steps[0]["t_out"])
    assert c2.plan and c2.plan.steps[0]["t_out"] == 3.0
    assert c2._weather_fallback and "sensor.knmi_t" in c2._weather_fallback
    # and with all outdoor sources gone → no plan instead of a wrong one
    hass3, c3 = setup(None)
    for e in ("weather.knmi",):
        hass3.states.set(e, "unavailable", {})
    hass3.states.set("sensor.hp_out", "unavailable"); hass3.states.set("sensor.knmi_t", "unavailable")
    await c3.async_replan()
    print("no outdoor at all:", c3.plan_message, "| health", c3.health()[0])
    assert c3.plan is None and "no outdoor temperature" in c3.plan_message and c3.health()[0] == "no plan"

    # room unavailable → no new plan; after the stale limit the plan stops driving the target
    hass.states.set("sensor.room", "unavailable")
    await c.async_replan()
    c.plan_at = c.plan_at - timedelta(minutes=c.settings["plan_stale_min"] + 1)
    c.update_target()
    st, info = c.health()
    print("room unavailable + stale:", c.plan_message, "|", c.target_reason, "| health", st)
    assert c.current_step() is None and st == "no plan" and info["plan_stale"]

    # HeishaMon's heat sensor missing: the calculated heat (flow × ΔT) carries on, no gap
    hass.states.set("sensor.hp_heat", "unavailable"); c.update_target()
    assert not c.observer._gap and c.net_heat is not None
    # no heat at all (pump flow missing too): the bias window is skipped, not counted as zero heat
    hass.states.set("sensor.flow", "unavailable"); c.update_target()
    assert c.observer._gap and c.room_filter._gap
    print("coordinator smoke test ok")

if __name__ == "__main__":
    asyncio.run(main())


# replans do not pile up: many requests while one runs leave at most one waiting (3-4 Dec: dozens queued at a restart)
async def _pile():
    hass, c = setup(fc)
    c.update_target()
    n = {"plans": 0}
    orig = c._replan

    async def slow():
        n["plans"] += 1
        await asyncio.sleep(0.05)
        await orig()
    c._replan = slow
    await asyncio.gather(*[c.async_replan() for _ in range(20)])
    assert n["plans"] == 2, n
    # the room listener: no replan while the plan only waits for start-up
    c.plan_message = "start-up: the room temperature settles (2 min)"
    calls = []
    c.hass.async_create_task = lambda coro: (calls.append(1), coro.close())
    c._on_room(type("E", (), {"data": {"new_state": type("S", (), {"state": "20.5"})()}})())
    assert not calls
    print("replan queue ok")
asyncio.run(_pile())
