"""Test mode (identification): the plan is ignored and the test water target (or frequency) is sent as set,
with the safety rules kept here. A mixin of WpoCoordinator (coordinator.py)."""
from __future__ import annotations

import logging
import math

from homeassistant.util import dt as dt_util

from .config import CFG
from .const import SRC_ROOM
from .target import Decision, Live, TargetSettings
from .util import _float

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rpartition(".")[0] + ".coordinator")
_LIVE = CFG["live"]
TEST_ROOM_MARGIN = _LIVE["test_room_margin_k"]  # test mode stops when the room leaves its range by this ...
TEST_STOP_S = _LIVE["test_stop_s"]          # ... or the compressor does not run this long after the start
TEST_DEEP = (_LIVE["test_deep_on_k"], _LIVE["test_deep_off_k"])  # a test target this far below the outlet is deep (latched)


class TestModeMixin:
    def _test_check(self, now: float, running: bool, step: dict | None) -> bool:
        """Test mode on and safe to go on; else switch it off with the reason."""
        s = self.settings
        if not s.get("test_mode"):
            self._test_since = None
            return False
        if s["mode"] != "on":
            return False
        if self._test_since is None:
            self._test_since, self._test_msg = now, None
        room = _float(self.hass, self.sources.get(SRC_ROOM))
        why = None
        if now - self._test_since > float(s["test_max_min"]) * 60:
            why = "time limit reached"
        elif room is not None and step and (room > (step.get("hmax") or (step.get("tmax") or 99) + TEST_ROOM_MARGIN)
                                           or room < (step.get("hmin") or (step.get("tmin") or -99) - TEST_ROOM_MARGIN)):
            why = f"room {room:.2f} °C left its range"
        elif not running and now - self._test_since > TEST_STOP_S:
            why = "compressor not running"
        if why:
            self._test_msg = f"{dt_util.now().strftime('%H:%M')}: {why}"
            _LOGGER.warning("Test mode switched off: %s", why)
            self.settings["test_mode"] = False
            ent = self._entities.get("test_mode")
            if ent is not None:
                ent.async_write_ha_state()
            self._test_since = None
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
