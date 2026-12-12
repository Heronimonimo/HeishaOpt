"""What it is busy with (issue #6): a fit or a plan shows at once, a second fit while one runs is dropped, the plan's
result and duration are recorded."""
import asyncio, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T


async def main():
    hass, c = T.setup(T.fc)
    a = c.activity
    assert a.info("fit")["state"] == "idle" and a.info("plan")["state"] == "idle"
    # a fit already running: a second request is dropped (the button refuses it with a message)
    a.start("fit")
    assert a.running("fit") and a.since("fit") != "?"
    assert await c.local_fit.async_fit(apply=False) is False
    assert a.running("fit")                             # the first one's state is untouched
    a.end("fit", "ok; test")
    assert not a.running("fit") and a.info("fit")["result"] == "ok; test" and a.info("fit")["duration_s"] is not None
    # a plan: running while it runs, idle afterwards with its message and duration
    seen = []
    c._listeners.append(lambda: seen.append(a.info("plan")["state"]))
    await c.planner.async_replan()
    assert "running" in seen, seen
    info = a.info("plan")
    assert info["state"] == "idle" and info["finished"] and info["duration_s"] is not None, info
    assert info["result"] == c.plan_message[:240], (info["result"], c.plan_message)
    print("activity ok:", info["result"][:60], f"({info['duration_s']} s)")


asyncio.run(main())
