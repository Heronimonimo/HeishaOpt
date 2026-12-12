"""*Power limit schedules* (heatpump/power_limit_schedule.py): HA schedule helpers with a kW limit. The weekly blocks resolved per plan
step (local time, DST), the fallback on next_event, the per-step limit (the lowest of the plan's limit and every
schedule on in the step), and in the coordinator: the plan's steps capped under it, the live limit while a schedule is
on, a missing helper ignored with a note."""
import asyncio, importlib, os, sys, time as _t
from datetime import datetime, time as dtime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
PS = importlib.import_module("wpo.heatpump.power_limit_schedule")

# ---------------------------------------------------------------- the options' list
assert PS.parse_links([{"entity_id": "schedule.cook", "kw": 1.5}, {"entity_id": "schedule.cook", "kw": 2.0},
                       {"entity_id": "switch.x", "kw": 1}, {"entity_id": "schedule.y", "kw": 0},
                       {"entity_id": "schedule.z", "kw": "2.5"}, "junk", None]) == \
    [{"entity_id": "schedule.cook", "kw": 1.5}, {"entity_id": "schedule.z", "kw": 2.5}]
assert PS.parse_links(None) == []

# ---------------------------------------------------------------- the weekly blocks
conf = {"monday": [{"from": dtime(17, 0), "to": dtime(19, 30)}], "tuesday": [{"from": "22:00:00", "to": "24:00:00"}],
        "wednesday": [{"from": dtime(23, 0), "to": dtime.max}], "thursday": [], "friday": [{"from": "07:00", "to": "08:00"}],
        "saturday": [], "sunday": [{"from": "bad", "to": "08:00"}]}
week = PS.parse_week(conf)
assert week[0] == [(17 * 3600.0, 19.5 * 3600.0)] and week[1] == [(22 * 3600.0, 86400.0)], week
assert week[2] == [(23 * 3600.0, 86400.0)] and week[3] == [] and week[4] == [(7 * 3600.0, 8 * 3600.0)] and week[6] == []
assert PS.parse_week(None) is None and PS.parse_week({"foo": 1}) is None

tz = timezone(timedelta(hours=1))
mon = datetime(2026, 12, 7, 0, 0, tzinfo=tz)          # a Monday
ts = lambda d, h, m=0: (mon + timedelta(days=d, hours=h, minutes=m)).timestamp()
Q = 900.0
assert not PS.week_overlaps(week, ts(0, 16, 30), ts(0, 16, 45), tz)
assert PS.week_overlaps(week, ts(0, 16, 50), ts(0, 17, 5), tz)          # the block starts inside the step: limited
assert PS.week_overlaps(week, ts(0, 19, 15), ts(0, 19, 30), tz)
assert not PS.week_overlaps(week, ts(0, 19, 30), ts(0, 19, 45), tz)     # the block's end is exclusive
assert PS.week_overlaps(week, ts(1, 23, 45), ts(2, 0, 0), tz)           # to 24:00
assert not PS.week_overlaps(week, ts(2, 0, 0), ts(2, 0, 15), tz)
assert PS.week_overlaps(week, ts(2, 23, 50), ts(3, 0, 5), tz)           # time.max, across midnight
assert PS.week_overlaps(week, ts(7, 17, 0), ts(7, 17, 15), tz)          # next Monday again
try:                                                                    # local wall clock across the DST change
    from zoneinfo import ZoneInfo
    ams = ZoneInfo("Europe/Amsterdam")
except Exception:  # noqa: BLE001 - no tz database: skip that part
    ams = None
if ams is not None:
    w = PS.parse_week({"sunday": [{"from": "07:00", "to": "08:00"}]})
    t7 = datetime(2026, 3, 29, 7, 0, tzinfo=ams).timestamp()              # summer time starts 29 Mar 2026, 02:00
    assert PS.week_overlaps(w, t7, t7 + Q, ams) and not PS.week_overlaps(w, t7 - Q, t7, ams)
    t7w = datetime(2026, 10, 25, 7, 0, tzinfo=ams).timestamp()            # winter time
    assert PS.week_overlaps(w, t7w, t7w + Q, ams) and not PS.week_overlaps(w, t7w - Q, t7w, ams)

# ---------------------------------------------------------------- the fallback: its state until next_event
ne = ts(0, 12)
assert PS.fallback_overlaps(True, ne, ts(0, 11, 45), ts(0, 12)) and not PS.fallback_overlaps(True, ne, ts(0, 12), ts(0, 12, 15))
assert not PS.fallback_overlaps(False, ne, ts(0, 11, 45), ts(0, 12)) and PS.fallback_overlaps(False, ne, ts(0, 11, 50), ts(0, 12, 5))
assert PS.fallback_overlaps(True, None, ts(5, 0), ts(5, 0, 15)) and not PS.fallback_overlaps(False, None, ts(5, 0), ts(5, 0, 15))

# ---------------------------------------------------------------- resolving a link and the per-step limit
St = type("St", (), {})
def state(s, ne=None):
    x = St(); x.state, x.attributes = s, ({"next_event": ne} if ne is not None else {}); return x
lk = PS.resolve_link({"entity_id": "schedule.cook", "kw": 1.5}, state("off", datetime.fromtimestamp(ts(0, 17), tz)), conf)
assert lk["ok"] and lk["blocks_from"] == "schedule" and lk["week"] == week and lk["next_event"] == ts(0, 17)
fb = PS.resolve_link({"entity_id": "schedule.fb", "kw": 1.0}, state("on", datetime.fromtimestamp(ts(0, 10), tz).isoformat()), None)
assert fb["ok"] and fb["blocks_from"] == "fallback" and fb["next_event"] == ts(0, 10) and "next_event" in fb["note"]
gone = PS.resolve_link({"entity_id": "schedule.gone", "kw": 0.5}, None)
bad = PS.resolve_link({"entity_id": "schedule.bad", "kw": 0.5}, state("unavailable"))
assert not gone["ok"] and "ignored" in gone["note"] and not bad["ok"] and "unavailable" in bad["note"]
steps = [ts(0, 9, 30) + k * Q for k in range(48)]                         # Monday 09:30 - 21:30
lims = PS.step_limits(steps, Q, 3.0, [lk, fb, gone, bad], tz)
for t, (lim, by) in zip(steps, lims):
    h = (t - mon.timestamp()) / 3600
    if h < 10:
        assert lim == 1.0 and by == ["schedule.fb"], (h, lim, by)            # the fallback: on until 10:00
    elif 17 <= h < 19.5:
        assert lim == 1.5 and by == ["schedule.cook"], (h, lim, by)
    else:
        assert lim == 3.0 and by == ["plan"], (h, lim, by)
assert PS.step_limits(steps[:2], Q, 0.0, [], tz) == [(None, []), (None, [])]
assert PS.step_limits([ts(0, 17)], Q, 1.5, [lk], tz) == [(1.5, ["plan", "schedule.cook"])]
print("schedule resolution ok")


# ---------------------------------------------------------------- in the coordinator
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    ltz = T.ha_stub.sys.modules["homeassistant.util.dt"].get_default_time_zone()
    h1 = (datetime.now(ltz) + timedelta(hours=3)).hour
    h2 = min(24, h1 + 2)
    blocks = [{"from": dtime(h1, 0), "to": dtime.max if h2 == 24 else dtime(h2, 0)}]
    eid = "schedule.cooking_hours"
    c.entry.options = {**c.entry.options, "power_schedules": [{"entity_id": eid, "kw": 1.5},
                                                              {"entity_id": "schedule.missing", "kw": 0.5}]}
    hass.states.set(eid, "off", {"next_event": datetime.now(ltz) + timedelta(hours=3)})
    orig = hass.services.async_call

    async def call(domain, service, data, blocking=False, return_response=False):
        if (domain, service) == ("schedule", "get_schedule"):
            return {e: {d: list(blocks) for d in PS.WEEKDAYS} for e in data["entity_id"]}
        return await orig(domain, service, data, blocking, return_response)
    hass.services.async_call = call
    await c.planner.async_replan()
    assert c.planner.plan and c.planner.plan.ok, c.plan_message
    rows = c.planner.plan.steps
    inside = lambda r: (datetime.fromtimestamp(r["ts"], ltz).hour >= h1 and datetime.fromtimestamp(r["ts"], ltz).hour < h2)
    lim_rows = [r for r in rows if r.get("p_limit") is not None]
    assert lim_rows and all(inside(r) for r in lim_rows), [(datetime.fromtimestamp(r["ts"], ltz).hour, r["p_limit"]) for r in lim_rows][:6]
    assert all(r["p_limit"] == 1.5 and r["limit_by"] == [eid] for r in lim_rows)
    assert all(r.get("p_limit") is None and r.get("limit_by") is None for r in rows if not inside(r))
    assert all(r["p_el"] <= 1.5 + 0.005 for r in lim_rows if r["q_set"] > 0), [(r["q_set"], r["p_el"]) for r in lim_rows]
    info = {x["entity_id"]: x for x in c.planner.power_schedule_info()}
    assert info[eid]["blocks_from"] == "schedule" and info[eid]["on"] is False and info[eid]["note"] is None
    assert info["schedule.missing"]["on"] is None and "ignored" in info["schedule.missing"]["note"]
    # live: only while it is on (its state), the lowest of the limits in force
    assert c.planner.power_limit_w() == 0.0
    hass.states.set(eid, "on")
    assert c.planner.power_limit_w() == 1500.0 and c.planner.schedules_on_now() == [(eid, 1.5)]
    c.set_setting("power_limit", 1200.0)
    assert c.planner.power_limit_w() == 1200.0
    c.set_setting("power_limit", 0.0)
    hass.states.set(eid, "unavailable")
    assert c.planner.power_limit_w() == 0.0 and "ignored" in c.planner.power_schedule_info()[0]["note"]
    # together with the plan's own limit: the lower one per step
    hass.states.set(eid, "off", {"next_event": datetime.now(ltz) + timedelta(hours=3)})
    c.set_setting("power_limit_plan", 2500.0)
    await c.planner.async_replan()
    for r in c.planner.plan.steps:
        want = 1.5 if inside(r) else 2.5
        assert r["p_limit"] == want, (r["p_limit"], want)
    c.set_setting("power_limit_plan", 0.0)
    # get_schedule fails (an older HA): the state until next_event, the opposite after it
    async def fail(domain, service, data, blocking=False, return_response=False):
        if domain == "schedule":
            raise RuntimeError("no such service")
        return await orig(domain, service, data, blocking, return_response)
    hass.services.async_call = fail
    ne = _t.time() + 2 * 3600
    hass.states.set(eid, "off", {"next_event": datetime.fromtimestamp(ne, ltz)})
    await c.planner.async_replan()
    assert c.planner.power_schedule_info()[0]["blocks_from"] == "fallback"
    for r in c.planner.plan.steps:
        assert (r.get("p_limit") == 1.5) == (r["ts"] + 900 > ne), (r["ts"] - ne, r.get("p_limit"))
    print("power schedules in the plan ok")

asyncio.run(_run())
