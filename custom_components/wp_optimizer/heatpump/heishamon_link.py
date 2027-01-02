"""The link to the heat pump through the HeishaMon integration: what HeishaOpt writes and how often, the alternative
sensor's fail-safe, and whether HeishaMon publishes its "Installer settings" topics. A part of WpoCoordinator (part.py);
the heating curve is coord.heat_curve (heatpump/heat_curve_live.py).

Writes: every value HeishaMon sends to the heat pump ends up in its EEPROM; HeishaMon's README asks for "a few writes
per hour per setting". WriteCounter counts HeishaOpt's commands and the HeishaMon integration's own resends (its retry
part resends an unconfirmed command up to 3 times: the `retry_total_retries` attribute of the entities written). The
sensor *Heat pump writes (last hour)* shows them per item, with the 24-hour total; above WRITES_LIMIT in a rolling hour
a repair issue appears, which clears after a whole hour under it. Nothing is throttled.

Alternative sensor fail-safe: with the sensor on, the heat pump judges its defrosts at a reading 4-7 K too low; if
HeishaOpt stops while it is on, the coil may ice up (seen with Node-RED, 2025). So a sensor HeishaOpt switched on is
switched off when the integration unloads, when Home Assistant stops, and at start-up when it is still on.

Installer settings: without HeishaMon's "Installer settings" topic group (Advanced settings, off by default) TOP95
(max pump duty), TOP108 (alternative sensor) and 32 more are never published, so the integration cannot confirm a
command: it resends it three times and its switch shows only the last command.

Buffer tank: with one installed (TOP99) the heat pump adds the buffer delta (TOP113) and a fixed 2 K to the water target
it is given and to its heating curve (the service manuals: target water temperature = target buffer tank temperature + 2
°C, that one = zone target + buffer delta; #89: a zone target of 29 °C, a delta of 5 K, 36 °C asked). HeishaOpt reckons
with the water target the heat pump really follows: that is added where the target is read and taken off where it is
written (heatpump/live.py), and taken off the heating curve and the fallback rules' curve (heat_curve_live.py)."""
from __future__ import annotations

from collections import deque
import logging
import time as _time

from homeassistant.core import callback

from ..config import CFG
from ..const import (DOMAIN, SRC_ALT, SRC_FORCE_DHW, SRC_OPERATING_MODE, SRC_HEATER_OUTDOOR, SRC_HEATER_SET,
                     SRC_HP_SWITCH, SRC_PUMP_DUTY,
                     SRC_TANK_TARGET, SRC_TARGET_SET)
from ..models.units import DAY_S, HOUR_S
from ..part import Part
from .dhw_only import mode_option
from .water_target import DIRECT_MIN_C

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_W = CFG["writes"]
WRITES_LIMIT = _W["limit_per_hour"]          # writes in a rolling hour above which the repair issue appears
WRITES_CLEAR_S = _W["clear_after_s"]         # ... and under it this long before it clears
INSTALLER_GRACE_S = _W["installer_grace_s"]  # after a start: HeishaMon publishes every topic within this
WRITE_SINKS = {"target": SRC_TARGET_SET, "alt": SRC_ALT, "pump": SRC_PUMP_DUTY, "hp": SRC_HP_SWITCH,
               "heater": SRC_HEATER_SET, "heater_outdoor": SRC_HEATER_OUTDOOR,
               "tank": SRC_TANK_TARGET, "force": SRC_FORCE_DHW,   # Plan hot water (ADR-0012 stage 4)
               "mode": SRC_OPERATING_MODE}   # DHW only between runs (dhw_only.py)
# of these, the ones HeishaMon confirms on an Installer settings topic (TOP108, TOP95)
INSTALLER_ITEMS = ("alt", "pump")
# with a buffer tank: target = zone target + delta + this (service manuals, 14.1.5)
BUFFER_FIXED_K = 2.0
# what the diagnostics file holds about a buffer tank: {HeishaMon's name: its domains}: whether it is installed (TOP99),
# its delta (TOP113), its temperature (TOP46), the water target the heat pump makes of it (TOP7) and the water of zone 1
# behind it (TOP36); the HeishaMon integration switches some of them off by default
BUFFER_ENTITIES = {"buffer_installed": ("switch", "binary_sensor"), "buffer_tank_delta": ("number", "sensor"),
                   "buffer_temp": ("sensor",), "main_target_temp": ("sensor",), "z1_water_temp": ("sensor",)}
BUFFER_DELTA_MAX_K = 10.0                    # HeishaMon's range of the buffer tank delta (SET27: 0-10 K)


class WriteCounter:
    """Writes to the heat pump: (ts, item, kind) with kind 'command' (HeishaOpt) or 'resend' (the HeishaMon
    integration's retries), kept for 24 h; the limit's state with its hour under it before it clears."""

    def __init__(self, limit: int = WRITES_LIMIT, clear_s: float = WRITES_CLEAR_S) -> None:
        self.limit, self.clear_s = limit, clear_s
        self.events: deque = deque()
        self.over = False
        self._under_since: float | None = None
        self.peak: int = 0

    def add(self, ts: float, item: str, kind: str = "command", n: int = 1) -> None:
        for _ in range(max(0, int(n))):
            self.events.append((ts, item, kind))

    def _prune(self, now: float) -> None:
        while self.events and now - self.events[0][0] > DAY_S:
            self.events.popleft()

    def hour(self, now: float) -> list[tuple]:
        self._prune(now)
        return [e for e in self.events if now - e[0] <= HOUR_S]

    def last_hour(self, now: float) -> int:
        return len(self.hour(now))

    def update(self, now: float) -> bool | None:
        """The limit's state now; True / False when it changed (create / clear the issue), else None."""
        n = self.last_hour(now)
        self.peak = max(self.peak, n) if self.over else n
        if n > self.limit:
            self._under_since = None
            if not self.over:
                self.over = True
                return True
            return None
        if not self.over:
            return None
        self._under_since = self._under_since or now
        if now - self._under_since >= self.clear_s:
            self.over, self._under_since = False, None
            return False
        return None

    def info(self, now: float) -> dict:
        hour, day = self.hour(now), list(self.events)

        def per(evts):
            out: dict = {}
            for _, item, kind in evts:
                key = item if kind == "command" else f"{item} (resend)"
                out[key] = out.get(key, 0) + 1
            return dict(sorted(out.items()))
        return {"per_item": per(hour), "commands": sum(1 for e in hour if e[2] == "command"),
                "resends": sum(1 for e in hour if e[2] == "resend"), "total_24h": len(day), "per_item_24h": per(day),
                "limit_per_hour": self.limit, "over_limit": self.over}

    def to_list(self) -> list:
        return [list(e) for e in self.events]

    def load(self, rows, now: float) -> None:
        self.events = deque(tuple(r) for r in (rows or []) if isinstance(r, (list, tuple)) and len(r) == 3
                            and now - float(r[0]) <= DAY_S)


class RetryWatch:
    """The HeishaMon integration's resends and failed commands per entity, from its retry attributes (deltas)."""

    def __init__(self) -> None:
        self.seen: dict = {}            # entity -> (retries, failed)
        self.failed: list[tuple[float, str]] = []        # (ts, entity) of the last 24 h

    def sample(self, now: float, eid: str, attrs: dict) -> int:
        """Resends since the last sample (0 the first time); failed commands are remembered for the health check."""
        try:
            r, f = int(attrs.get("retry_total_retries")), int(attrs.get("retry_failed_commands") or 0)
        except (TypeError, ValueError):
            return 0
        last = self.seen.get(eid)
        self.seen[eid] = (r, f)
        if last is None or r < last[0]:                  # first look, or the integration restarted (counters reset)
            return 0
        if f > last[1]:
            self.failed += [(now, eid)] * (f - last[1])
        return r - last[0]

    def failed_24h(self, now: float, eids) -> int:
        """Failed commands of these entities in the last 24 h."""
        self.failed = [x for x in self.failed if now - x[0] <= DAY_S]
        return sum(1 for _t, e in self.failed if e in eids)


def command_taken(shown: float, attrs) -> bool | None:
    """Whether the heat pump has the value a number of the HeishaMon integration shows. That number shows a value we ask
    for at once, and keeps showing it when the heat pump never confirms it: `command_status` then says "failed" with our
    value as `command_desired_value` (2 Jan 2027: 33 °C shown for two hours, the heat pump at 32). True: reported by the
    heat pump, or no such status (an older version, a PanaProxy); False: lost; None: not known yet. Just after a write
    the status is still that of the command before, so it only counts with the value it belongs to."""
    status = attrs.get("command_status")
    try:
        ours = abs(float(attrs.get("command_desired_value")) - shown) < 0.1
    except (TypeError, ValueError):
        return True
    if status == "failed":
        return not ours
    return None if status == "pending" or (status == "confirmed" and not ours) else True


def installer_topics_missing(readonly_state: str | None, readonly_exists: bool, failed_24h: int,
                             since_start_s: float) -> str | None:
    """Why HeishaMon's Installer settings topics look off (None: fine). The alternative sensor's read-only twin (TOP108)
    decides: a state means the topics are on, whatever command got lost; none after the grace period means they are off.
    Without that entity: commands that need these topics (INSTALLER_ITEMS) the HeishaMon integration could not
    confirm."""
    if since_start_s < INSTALLER_GRACE_S:
        return None
    if readonly_exists:
        return None if readonly_state in ("on", "off") else "TOP108 (alternative outdoor sensor) is not published"
    if failed_24h > 0:
        return (f"{failed_24h} command{'' if failed_24h == 1 else 's'} in 24 h {'was' if failed_24h == 1 else 'were'} "
                f"not confirmed by the heat pump")
    return None


class HeishaMonLink(Part):
    """WpoCoordinator's writes counter, retry watch, alternative-sensor fail-safe and Installer-settings check."""

    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.writes = WriteCounter()
        self.retry_watch = RetryWatch()
        self.coord.alt_on_by_us = False            # the alternative sensor was switched on by HeishaOpt (stored)
        self.installer_problem: str | None = None
        self._buffer_on = False                    # a buffer tank is installed (TOP99), as last seen
        self._buffer_k: float | None = None        # its delta (TOP113), as last seen
        self.buffer_seen = "ok"
        self._target_had: float | None = None      # the water target the heat pump last confirmed, as it is set there

    def target(self) -> tuple[float | None, bool | None]:
        """(the water target the heat pump follows: the one it was given + its buffer tank delta, command_taken()).
        A lost one: the last it confirmed (None: not known)."""
        st = self.hass.states.get(self.coord.sources.get(SRC_TARGET_SET) or "")
        try:
            value = float(st.state)
        except (AttributeError, TypeError, ValueError):
            return None, True
        taken = command_taken(value, getattr(st, "attributes", None) or {})
        if taken:
            self._target_had = value
        elif taken is False:
            value = self._target_had
        return None if value is None else value + self.buffer_offset(), taken

    def to_dict(self) -> dict:
        return {"writes": self.writes.to_list(), "alt_on_by_us": self.coord.alt_on_by_us}

    def load(self, d: dict | None) -> None:
        d = d or {}
        self.writes.load(d.get("writes"), _time.time())
        self.coord.alt_on_by_us = bool(d.get("alt_on_by_us"))

    def command(self, item: str, value) -> tuple | None:
        """The service call (domain, service, data) that sets an item (WRITE_SINKS) to a value; None: its entity does
        not take it. The water target is given as the heat pump should follow it (its buffer delta is taken off)."""
        eid = self.coord.sources.get(WRITE_SINKS[item]) or ""
        if item in ("target", "pump", "heater_outdoor", "tank"):
            if item == "target":
                value = max(DIRECT_MIN_C, value - self.buffer_offset())
            return "number", "set_value", {"entity_id": eid, "value": value}
        if item in ("alt", "hp"):
            return "switch", "turn_on" if value else "turn_off", {"entity_id": eid}
        if item == "heater":
            return "select", "select_option", {"entity_id": eid, "option": "free" if value else "blocked"}
        domain = eid.split(".", 1)[0]
        if item == "force" and domain in ("switch", "input_boolean"):      # HeishaMon's; else a select's on / off
            return domain, "turn_on" if value else "turn_off", {"entity_id": eid}
        st = self.hass.states.get(eid)
        options = (st.attributes.get("options") if st is not None else None) or []
        if item == "mode":
            opt = None if value is None else mode_option(options, value)
        else:
            want = ("on", "1", "true") if value else ("off", "0", "false")
            opt = next((o for o in map(str, options) if o.lower() in want), None)
        return None if opt is None else ("select", "select_option", {"entity_id": eid, "option": opt})

    def send(self, now: float, item: str, value, why: str) -> None:
        """Send one command to the heat pump: logged, counted, not waited for."""
        call = self.command(item, value)
        if call is None:
            return
        _LOGGER.info("%s: %s %s.%s %s", why, item, *call)
        self.count_command(now, item, value)
        self.hass.async_create_task(self.hass.services.async_call(*call, blocking=False))

    def count_command(self, now: float, item: str, value) -> None:
        """A command HeishaOpt sends (live); the alternative sensor's flag for the fail-safe."""
        self.writes.add(now, item)
        if item == "alt":
            self.coord.alt_on_by_us = bool(value)
            self.coord.save_soon()

    @callback
    def tick(self, now: float) -> None:
        """Each tick: the HeishaMon integration's resends, the limit's repair issue, the Installer-settings check."""
        raw = getattr(self.coord, "_sources", None) or {}
        for item, key in WRITE_SINKS.items():
            eid = raw.get(key)
            st = self.hass.states.get(eid) if eid else None
            if st is not None:
                n = self.retry_watch.sample(now, eid, dict(st.attributes))
                if n > 0:
                    self.writes.add(now, item, "resend", n)
        changed = self.writes.update(now)
        from homeassistant.helpers import issue_registry as ir
        if changed is True:
            info = self.writes.info(now)
            _LOGGER.warning("Heat pump writes: %d in the last hour (more than %d): %s", self.writes.last_hour(now),
                            WRITES_LIMIT, info["per_item"])
            ir.async_create_issue(self.hass, DOMAIN, "too_many_writes", is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key="too_many_writes",
                                  translation_placeholders={"count": str(self.writes.last_hour(now)),
                                                            "limit": str(WRITES_LIMIT),
                                                            "items": ", ".join(f"{k}: {v}"
                                                                               for k, v in info["per_item"].items())})
        elif changed is False:
            ir.async_delete_issue(self.hass, DOMAIN, "too_many_writes")
        ro = self.coord.live._alt_readonly_id()
        rst = self.hass.states.get(ro) if ro else None
        problem = installer_topics_missing(None if rst is None else str(rst.state), rst is not None,
                                           self.retry_watch.failed_24h(now, {raw.get(WRITE_SINKS[i])
                                                                             for i in INSTALLER_ITEMS}),
                                           now - self.coord._started)
        if problem != self.installer_problem:
            if problem:
                ir.async_create_issue(self.hass, DOMAIN, "heishamon_installer_topics", is_fixable=True,
                                      is_persistent=False, severity=ir.IssueSeverity.WARNING,
                                      translation_key="heishamon_installer_topics",
                                      translation_placeholders={"problem": problem}, data={"problem": problem})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, "heishamon_installer_topics")
            self.installer_problem = problem

    def entity(self, suffix: str, domain: str = "number") -> str | None:
        """A HeishaMon integration entity next to the water target's (number.<prefix>z1_heat_request_temp); with
        a PanaProxy its own entity for it (ha/panaproxy.EXTRA)."""
        pana = getattr(self.coord, "panaproxy", None)
        if pana is not None:
            eid = pana.get(suffix)
            return eid if eid and self.hass.states.get(eid) is not None else None
        tgt = (getattr(self.coord, "_sources", None) or {}).get(SRC_TARGET_SET) or ""
        if not tgt.endswith("z1_heat_request_temp"):
            return None
        eid = f"{domain}.{tgt.split('.', 1)[1][:-len('z1_heat_request_temp')]}{suffix}"
        return eid if self.hass.states.get(eid) is not None else None

    def buffer_entities(self) -> dict[str, str | None]:
        """{name: entity id, None without one} of BUFFER_ENTITIES."""
        return {name: next((eid for dom in domains if (eid := self.entity(name, dom))), None)
                for name, domains in BUFFER_ENTITIES.items()}

    def buffer_offset(self) -> float:
        """K the heat pump adds to the water target (and to its heating curve) for a buffer tank: its delta (TOP113) +
        BUFFER_FIXED_K while a buffer tank is installed (TOP99), else 0. Delta not known: the fixed part alone. The last
        known values count while HeishaMon is away. buffer_seen: "ok", "wait" (the delta has an entity but no value yet)
        or "missing" (a buffer tank, but the delta has no entity: the HeishaMon integration switches it off by
        default)."""
        def state(suffix: str, *domains: str):
            for dom in domains:
                eid = self.entity(suffix, dom)
                if eid:
                    return str(self.hass.states.get(eid).state).lower()
            return None
        inst = state("buffer_installed", "switch", "binary_sensor")
        if inst in ("on", "off"):
            self._buffer_on = inst == "on"
        if not self._buffer_on:
            self.buffer_seen = "ok"
            return 0.0
        raw = state("buffer_tank_delta", "number", "sensor")
        try:
            k = float(raw)
            if 0.0 <= k <= BUFFER_DELTA_MAX_K:              # False for nan
                self._buffer_k = float(round(k))            # whole degrees, as the target
        except (TypeError, ValueError):
            pass
        self.buffer_seen = "ok" if self._buffer_k is not None else "missing" if raw is None else "wait"
        return (self._buffer_k or 0.0) + BUFFER_FIXED_K

    def writes_info(self) -> dict:
        return {**self.writes.info(_time.time()), "installer_settings": self.installer_problem or "ok"}

    async def async_alt_failsafe(self, why: str) -> bool:
        """Switch the alternative sensor off if HeishaOpt switched it on and it is still on. True: a command was
        sent."""
        eid = (getattr(self.coord, "_sources", None) or {}).get(SRC_ALT)
        if not self.coord.alt_on_by_us or not eid:
            return False
        st = self.hass.states.get(eid)
        self.coord.alt_on_by_us = False
        self.coord.save_soon()
        if st is None or str(st.state) != "on":
            return False
        _LOGGER.warning("Alternative outdoor sensor switched off (%s): HeishaOpt switched it on, and without HeishaOpt "
                        "the heat pump's own defrosts would come too late", why)
        self.writes.add(_time.time(), "alt")
        await self.hass.services.async_call("switch", "turn_off", {"entity_id": eid}, blocking=True)
        return True
