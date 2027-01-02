"""sensor.wpo_plan_power (#190): the planned electricity now and per plan step. Other planners (batteries) read it, so its
layout stays as it is here: `plan` = [{start, power_kw}], start in UTC, power_kw the mean of the step."""
import asyncio, os, sys, types
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_entity_writes import SN, hass, c  # noqa: E402

Q = 900
t0 = datetime(2027, 1, 2, 14, 15, tzinfo=timezone.utc).timestamp()
clock = [t0 + 60]
SN._time = type("clock", (), {"time": staticmethod(lambda: clock[0])})


def step(k, p_el, **more):
    return {"ts": t0 + k * Q, "p_el": p_el, **more}


plan = types.SimpleNamespace(steps=[step(-1, 0.4), step(0, 1.12), step(1, 0.02), step(2, 0.5, source_el_kwh=0.75)])
c.planner.plan, c.planner.plan_at, c.planner._prev_steps = plan, datetime(2027, 1, 2, 14, 14, tzinfo=timezone.utc), []
added = []
asyncio.run(SN.async_setup_entry(hass, types.SimpleNamespace(runtime_data=c), added.extend))
s = next(e for e in added if e.key == "plan_power")
assert s.entity_id == "sensor.wpo_plan_power" and s._attr_device_class == "power"
assert s._attr_native_unit_of_measurement == "kW" and "plan" in s._unrecorded_attributes

assert s.native_value == 1.12
# from the current quarter on; the electricity of a second heat source (a backup heater: 0.75 kWh in 15 min) included
assert s.extra_state_attributes == {"generated_at": "2027-01-02T14:14:00+00:00", "plan": [
    {"start": "2027-01-02T14:15:00+00:00", "power_kw": 1.12}, {"start": "2027-01-02T14:30:00+00:00", "power_kw": 0.02},
    {"start": "2027-01-02T14:45:00+00:00", "power_kw": 3.5}]}, s.extra_state_attributes
# a plan made just before the quarter starts at the next one: the previous plan's step is still the current one
c.planner._prev_steps, plan.steps = [step(0, 0.9)], [step(1, 0.3), step(2, 0.3)]
assert s.native_value == 0.9
assert [r["power_kw"] for r in s.extra_state_attributes["plan"]] == [0.9, 0.3, 0.3]
# a plan that ran out, and no plan
clock[0] = t0 + 99 * Q
assert s.native_value is None and s.extra_state_attributes["plan"] == []
c.planner.plan = c.planner.plan_at = None
assert s.native_value is None and s.extra_state_attributes == {"plan": [], "generated_at": None}
print("planned power ok")
