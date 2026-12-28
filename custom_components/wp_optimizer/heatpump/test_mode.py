"""Test mode (identification): the plan is ignored and the test water target (or frequency) is sent as set,
with the safety rules kept here. Started and stopped with the service wp_optimizer.test_run (since step 7; before it
four entities: switch test_mode, numbers test_target, test_max_min, test_freq). A part of WpoCoordinator (part.py)."""
from __future__ import annotations

import logging
import math

from homeassistant.util import dt as dt_util

from ..config import CFG
from ..const import SRC_ROOM
from .water_target import Decision, Live, TargetSettings
from ..ha.states import _float
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_LIVE = CFG["live"]
TEST_ROOM_MARGIN = _LIVE["test_room_margin_k"]  # test mode stops when the room leaves its range by this ...
TEST_STOP_S = _LIVE["test_stop_s"]          # ... or the compressor does not run this long after the start
# a test target this far below the outlet is deep (latched)
TEST_DEEP = (_LIVE["test_deep_on_k"], _LIVE["test_deep_off_k"])
TEST_TARGET_RANGE = tuple(CFG["test_mode"]["target_range_c"])   # °C: the test water target (whole degrees)
TEST_MINUTES_RANGE = tuple(CFG["test_mode"]["minutes_range"])   # min: the safety time limit (0: stop)


class TestMode(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        # test mode: target more than 2 K below the outlet (latched)
        self._test_deep = False
        # test mode (identification): since when, fixed-gap step input
        self._test_since: float | None = None
        self._test_msg: str | None = None

    def test_run(self, target: float | None, hz: float = 0.0, minutes: float = 60) -> str:
        """wp_optimizer.test_run: start a test (send the water target, or with hz > 0 and frequency control steer to
        that frequency) for at most `minutes`; minutes 0 stops it. The safety rules of _test_check stay. Applied at
        once, without a new plan. Returns what it did (for the log)."""
        if not minutes:
            was = bool(self.settings.get("test_mode"))
            self._test_stop("stopped by the service" if was else None)
            self.coord.live.update_target()
            return "test stopped" if was else "no test running"
        if target is None:
            raise ValueError("test_run: a water target is needed")
        if not TEST_TARGET_RANGE[0] <= float(target) <= TEST_TARGET_RANGE[1]:
            raise ValueError(f"test_run: target {target} outside {TEST_TARGET_RANGE[0]}..{TEST_TARGET_RANGE[1]} °C")
        # the Model's range (fitted model / catalogue)
        lo, hi = self.coord.unit_live.hz_range() or tuple(CFG["test_mode"]["hz_range_fallback"])
        if hz and not lo <= float(hz) <= hi:
            raise ValueError(f"test_run: frequency {hz} outside {lo:g}..{hi:g} Hz, this Model's range (0: none)")
        if not TEST_MINUTES_RANGE[0] <= float(minutes) <= TEST_MINUTES_RANGE[1]:
            raise ValueError(f"test_run: minutes {minutes} outside {TEST_MINUTES_RANGE[0]}..{TEST_MINUTES_RANGE[1]}")
        restart = not self.settings.get("test_mode")
        self.settings.update(test_mode=True, test_target=float(target), test_freq=float(hz or 0.0),
                             test_max_min=float(minutes))
        if restart:
            self._test_since = None                     # the time limit counts from the first check
        self.coord.live.update_target()
        return (f"test {'started' if restart else 'changed'}: water target {float(target):g} °C"
                + (f", {float(hz):g} Hz" if hz else "") + f", at most {float(minutes):g} min")

    def _test_stop(self, why: str | None) -> None:
        if why:
            self._test_msg = f"{dt_util.now().strftime('%H:%M')}: {why}"
        self.settings["test_mode"] = False
        self._test_since = None
        notify = getattr(self.coord, "_notify", None)
        if notify is not None:
            notify()

    def _test_check(self, now: float, running: bool, step: dict | None) -> bool:
        """Test mode on and safe to go on; else switch it off with the reason."""
        s = self.settings
        if not s.get("test_mode"):
            self._test_since = None
            return False
        if not self.coord.frequency_report.steering_live():
            return False
        if self._test_since is None:
            self._test_since, self._test_msg = now, None
        room = _float(self.hass, self.coord.sources.get(SRC_ROOM))
        why = None
        if now - self._test_since > float(s["test_max_min"]) * 60:
            why = "time limit reached"
        elif room is not None and step and (room > (step.get("hmax") or (step.get("tmax") or 99) + TEST_ROOM_MARGIN)
                                           or room < (step.get("hmin")
                                                      or (step.get("tmin") or -99) - TEST_ROOM_MARGIN)):
            why = f"room {room:.2f} °C left its range"
        elif not running and now - self._test_since > TEST_STOP_S:
            why = "compressor not running"
        if why:
            _LOGGER.warning("Test mode switched off: %s", why)
            self._test_stop(why)
            return False
        return True

    def _test_decision(self, d, live: Live, ts: TargetSettings):
        """Test mode: send the test water target as set (whole degrees), so a controller can be tried
        from outside. Safety stays here: more than 2 K below the outlet at most 2 minutes, then
        1 minute at the outlet (the stop rule); never above the maximum water temperature; during
        defrost, planned off or a start the normal decision stands."""
        if d.kind in ("none", "off", "start") or live.outlet is None:
            return Decision(d.value, f"test: {d.reason}", d.kind, d.level)
        t = int(min(ts.t_high, max(ts.t_low, math.floor(float(self.settings["test_target"]) + 0.5))))
        # latched with a margin: the outlet reads in 0.25 K steps, so a single threshold flipped the target
        self._test_deep = live.outlet - t > (TEST_DEEP[1] if self._test_deep else TEST_DEEP[0])
        if self._test_deep:
            if not live.deep_ok:
                return Decision(int(min(ts.t_high, math.floor(live.outlet + 0.5))),
                                f"test: pause at the outlet ({t} °C is more than 2 K below it)", "testpause")
            return Decision(t, f"test: water target {t} °C (more than 2 K below the outlet: at most 2 min)", "testdeep")
        return Decision(t, f"test: water target {t} °C", "testgap")
