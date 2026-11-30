"""Steering the heat pump (switch "Steer the heat pump (live)" on), or showing what it would do (off: dry run).

Pure logic: `Controller.decide` gets what the plan wants and what the heat pump shows now, and
returns the commands to send. Safety:
  * water target: whole degrees, between the lowest target (off) and the max flow temperature;
    a new value must hold for `settle_s` and at most one change per `min_interval_s`, unless it is a
    big step (start / stop); nothing while the plan is stale or a needed sensor is missing, then
    once the fallback target
  * alternative outdoor sensor: at most one change per `alt_min_dwell_s`
  * defrost: only when the advice says "now", not while defrosting, at most one per `defrost_gap_s`
  * a change by someone else (a value we did not send, after `echo_s`) pauses that item for
    `override_pause_s` (live only: in a dry run another controller, e.g. Node-RED, is still at work)
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class ControlSettings:
    t_low: float = 20.0
    flow_max: float = 40.0
    min_interval_s: float = 180.0
    settle_s: float = 60.0
    big_step: float = 3.0
    alt_min_dwell_s: float = 900.0
    defrost_gap_s: float = 2700.0
    override_pause_s: float = 7200.0
    echo_s: float = 300.0          # HeishaMon reports a sent value back within this time
    fallback_target: float | None = 35.0
    items: tuple = ("target", "alt", "defrost")


@dataclass
class Want:
    target: float | None = None    # water target (°C); None: no valid plan
    alt: bool | None = None        # alternative outdoor sensor on/off; None: no advice
    defrost_now: bool = False


@dataclass
class Now:
    target: float | None = None    # the heat pump's current request value
    alt: bool | None = None
    defrosting: bool = False


@dataclass
class Controller:
    log: deque = field(default_factory=lambda: deque(maxlen=30))
    sent: dict = field(default_factory=dict)        # item -> (ts, value) of our last command
    paused: dict = field(default_factory=dict)      # item -> until ts
    _pending: tuple | None = None                   # (value, since ts) for the water target
    _seen: dict = field(default_factory=dict)       # item -> last value seen on the heat pump
    _fallback_done: bool = False

    def _note(self, now: float, item: str, what: str, value=None, dry: bool = False) -> None:
        self.log.appendleft({"ts": now, "item": item, "action": what, "value": value, "dry_run": dry})

    def _override(self, now: float, item: str, value, cs: ControlSettings, dry: bool) -> bool:
        """A value on the heat pump that we did not send: someone else changed it."""
        prev = self._seen.get(item)
        self._seen[item] = value
        if prev is None or value is None or value == prev:
            return False
        ts_val = self.sent.get(item)
        if ts_val and ts_val[1] == value and now - ts_val[0] <= cs.echo_s:
            return False                               # the echo of our own command
        if ts_val is None and item not in self.paused:
            return False                               # we have not steered it yet: nothing to defend
        self.paused[item] = now + cs.override_pause_s
        self._note(now, item, f"changed by someone else to {value}: paused for {cs.override_pause_s / 3600:g} h", value, dry)
        return True

    def is_paused(self, now: float, item: str) -> bool:
        until = self.paused.get(item)
        if until is not None and now >= until:
            del self.paused[item]
            return False
        return until is not None

    def decide(self, now: float, want: Want, cur: Now, cs: ControlSettings, dry: bool) -> list[tuple]:
        """Commands as (item, value): ("target", 34.0), ("alt", True), ("defrost", True)."""
        out: list[tuple] = []
        # ---- water target
        if "target" in cs.items:
            if not dry:
                self._override(now, "target", cur.target, cs, dry)
            if not self.is_paused(now, "target"):
                if want.target is None:
                    self._pending = None
                    if cs.fallback_target is not None and not self._fallback_done and self.sent.get("target") \
                            and cur.target != cs.fallback_target:
                        out.append(("target", float(cs.fallback_target)))
                        self._note(now, "target", "no valid plan: fallback target", cs.fallback_target, dry)
                        self._fallback_done = True
                else:
                    self._fallback_done = False
                    v = float(round(min(max(want.target, cs.t_low), cs.flow_max)))
                    if cur.target is not None and v == cur.target:
                        self._pending = None
                    else:
                        if self._pending is None or self._pending[0] != v:
                            self._pending = (v, now)
                        last = self.sent.get("target")
                        big = cur.target is None or abs(v - cur.target) >= cs.big_step
                        settled = now - self._pending[1] >= cs.settle_s
                        spaced = last is None or now - last[0] >= cs.min_interval_s
                        if big or (settled and spaced):
                            out.append(("target", v))
                            self._note(now, "target", "set", v, dry)
                            self._pending = None
        # ---- alternative outdoor sensor
        if "alt" in cs.items and want.alt is not None and cur.alt is not None:
            if not dry:
                self._override(now, "alt", cur.alt, cs, dry)
            if not self.is_paused(now, "alt") and want.alt != cur.alt:
                last = self.sent.get("alt")
                if last is None or now - last[0] >= cs.alt_min_dwell_s:
                    out.append(("alt", want.alt))
                    self._note(now, "alt", "on" if want.alt else "off", want.alt, dry)
        # ---- defrost
        if "defrost" in cs.items and want.defrost_now and not cur.defrosting and not self.is_paused(now, "defrost"):
            last = self.sent.get("defrost")
            if last is None or now - last[0] >= cs.defrost_gap_s:
                out.append(("defrost", True))
                self._note(now, "defrost", "force a defrost", True, dry)
        for item, value in out:
            self.sent[item] = (now, value)
            self._seen[item] = value if not dry else self._seen.get(item)
        return out
