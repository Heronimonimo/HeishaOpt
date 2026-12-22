"""The daily fit: every night at a fixed local time, applied by the settings, and a missed night made up for; new prices no
longer start one."""
import asyncio, importlib, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
C = importlib.import_module("wpo.coordinator")
CONST = importlib.import_module("wpo.const")
assert "fit_day" not in CONST.SELECTS and "fit_time" not in CONST.TIMES


async def main():
    hass, c = T.setup(T.fc)
    timers = []
    C.async_track_time_change = lambda hass, action, **kw: timers.append((action, kw)) or (lambda: None)
    c.start()
    at = [kw for action, kw in timers if action == c._nightly_fit]
    assert at == [{"hour": 3, "minute": 35, "second": 0}], at
    fits = []

    async def fit(apply):
        fits.append(apply)
        c.local_fit._fit_tried = time.time()
        return True
    c.local_fit.async_fit = fit
    await c._nightly_fit()
    assert fits == [None]                              # None: applied by *Apply fit automatically* and the error limit
    await c.planner.async_replan()                     # a plan on a longer price list starts no fit
    await c._tick()
    assert fits == [None]
    c.local_fit._fit_tried = time.time() - (C.FIT_FALLBACK_H + 1) * 3600
    await c._tick()                                    # the night's fit was missed
    assert fits == [None, None]
    assert "price_end" not in c._stored()
    print("nightly fit tests ok")


asyncio.run(main())
