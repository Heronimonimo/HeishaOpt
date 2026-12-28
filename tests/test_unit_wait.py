"""Live control waits for the fitted model: just after a start the map is not loaded yet (heatpump/live.py update_target);
no decision, no command and no NoUnit error until it is, the measuring goes on."""
import asyncio, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T   # noqa: E402


async def main():
    hass, c = T.setup(T.fc)
    await c.planner.async_replan()
    loaded = c.unit_live.unit_model
    c.unit_live.unit_model = lambda: None          # not loaded yet
    c.settings["mode"] = "on"
    n = len(hass.services.calls)
    c.live.update_target()                        # no NoUnit
    assert c.live.target_info.get("waiting") and len(hass.services.calls) == n, c.live.target_info
    c.unit_live.unit_model = loaded
    c.live.update_target()
    assert "waiting" not in c.live.target_info and "freq_wanted" in c.live.target_info, c.live.target_info
    print("fitted model wait ok")

asyncio.run(main())
