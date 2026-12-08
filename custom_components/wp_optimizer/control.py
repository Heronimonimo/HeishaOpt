"""Steering the heat pump (switch "Steer the heat pump (live)" on), or showing what it would do (off: dry run).

Pure logic: `Controller.decide` gets what the plan wants and what the heat pump shows now, and
returns the commands to send. Safety:
  * water target: whole degrees, between the lowest target (off) and the max flow temperature;
    a change is sent at once (a late correction can stop the compressor: outlet − target > 2 K for
    3 min); the same value is not sent again while its echo is pending; nothing while the plan is
    stale or a needed sensor is missing, then once the fallback target
  * alternative outdoor sensor: at most one change per `alt_min_dwell_s`
  * defrost: only when the advice says "now", not while defrosting, at most one per `defrost_gap_s`
  * pump duty: a running adjustment at most once per `pump_min_s`; off ↔ running (urgent) at once
  * heat pump on/off (stop in off steps): at most one change per `hp_min_dwell_s`
  * backup heater free / blocked (Steer the backup heater): when heaterctl.HeaterDecider changes its wish
  * a change by someone else (a value we did not send, after `echo_s`) pauses that item for
    `override_pause_s` (live only: in a dry run another controller, e.g. Node-RED, is still at work)
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .config import CFG, setting_default

_C = CFG["control"]


@dataclass
class ControlSettings:
    # t_low, flow_max and fallback_target: filled from the setting entities (their defaults here);
    # the rest: settings.yaml, control
    t_low: float = float(setting_default("target_low"))
    flow_max: float = float(setting_default("flow_max"))
    alt_min_dwell_s: float = _C["alt_min_dwell_s"]
    defrost_gap_s: float = _C["defrost_gap_s"]
    override_pause_s: float = _C["override_pause_s"]
    echo_s: float = _C["echo_s"]   # HeishaMon reports a sent value back within this time
    fallback_target: float | None = float(setting_default("fallback_target"))
    pump_min_s: float = CFG["pump"]["min_change_s"]
    hp_min_dwell_s: float = _C["hp_min_dwell_s"]
    items: tuple = ("target", "alt", "defrost")


@dataclass
class Want:
    target: float | None = None    # water target (°C); None: no valid plan
    alt: bool | None = None        # alternative outdoor sensor on/off; None: no advice
    defrost_now: bool = False
    pump: int | None = None        # max pump duty; None: leave it
    pump_urgent: bool = False      # off ↔ running, or back to the user's duty: no waiting
    hp_on: bool | None = None      # heat pump switched on (True) / off (False); None: leave it
    heater_free: bool | None = None  # backup heater free (True) / blocked (False); None: leave it (heaterctl.py)
    heater_outdoor: float | None = None  # Heater on outdoor temp to set (20 while steered, your value after); None: leave


@dataclass
class Now:
    target: float | None = None    # the heat pump's current request value
    alt: bool | None = None
    defrosting: bool = False
    pump: float | None = None
    hp_on: bool | None = None
    heater_free: bool | None = None
    heater_outdoor: float | None = None


STARTUP_SETTLE_S = 300.0     # s after a (re)start: values may be stale (MQTT retained states, entities restored; 6 Dec
                             # 02:30: the max pump duty showed an old 96 after a restart) — not someone else
HP_SWITCH_SETTLE_S = 300.0   # s after our on/off command: changed values are the heat pump's own (5 Dec 00:20: a false 'changed by someone else')


@dataclass
class Controller:
    log: deque = field(default_factory=lambda: deque(maxlen=30))
    sent: dict = field(default_factory=dict)        # item -> (ts, value) of our last command
    paused: dict = field(default_factory=dict)      # item -> until ts
    _fallback_done: bool = False
    _first_check: float | None = None               # the first override check since the start

    def _note(self, now: float, item: str, what: str, value=None, dry: bool = False) -> None:
        self.log.appendleft({"ts": now, "item": item, "action": what, "value": value, "dry_run": dry})

    def _override(self, now: float, item: str, value, cs: ControlSettings, dry: bool) -> bool:
        """After our command's echo window, a value on the heat pump that differs from what we sent:
        someone else changed it. During the window the old value may still show: not an override."""
        if self._first_check is None:
            self._first_check = now
        sent = self.sent.get(item)
        if value is None or sent is None:
            return False                               # nothing known, or we have not steered it
        if now - self._first_check <= STARTUP_SETTLE_S:
            return False                               # just (re)started: the value may be stale; we send ours again
        ts, v = sent
        if value == v or now - ts <= cs.echo_s or item in self.paused:
            return False
        hp = self.sent.get("hp")
        if item != "hp" and hp is not None and now - hp[0] <= HP_SWITCH_SETTLE_S:
            return False                               # the heat pump switching on/off changes its own values: not someone else
        self.paused[item] = now + cs.override_pause_s
        # their value becomes the reference: compared with our old command it would count as a new change at the end of
        # every pause (7-8 Dec: pump duty 80 after a calibration, ours 83 → paused again at 23:19, 01:19, 03:19, ...)
        self.sent[item] = (now, value)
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
                    if cs.fallback_target is not None and not self._fallback_done and self.sent.get("target") \
                            and cur.target != cs.fallback_target:
                        out.append(("target", float(cs.fallback_target)))
                        self._note(now, "target", "no valid plan: fallback target", cs.fallback_target, dry)
                        self._fallback_done = True
                else:
                    self._fallback_done = False
                    v = float(round(min(max(want.target, cs.t_low), cs.flow_max)))
                    last = self.sent.get("target")
                    echo_pending = last is not None and last[1] == v and now - last[0] < cs.echo_s
                    if (cur.target is None or v != cur.target) and not echo_pending:
                        out.append(("target", v))
                        self._note(now, "target", "set", v, dry)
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
        # ---- pump duty
        if "pump" in cs.items and want.pump is not None and cur.pump is not None:
            if not dry:
                self._override(now, "pump", cur.pump, cs, dry)
            if not self.is_paused(now, "pump") and round(cur.pump) != want.pump:
                last = self.sent.get("pump")
                echo_pending = last is not None and last[1] == want.pump and now - last[0] < cs.echo_s
                if not echo_pending and (want.pump_urgent or last is None or now - last[0] >= cs.pump_min_s):
                    out.append(("pump", want.pump))
                    self._note(now, "pump", "set", want.pump, dry)
        # ---- heat pump on/off
        if "hp" in cs.items and want.hp_on is not None and cur.hp_on is not None:
            if not dry:
                self._override(now, "hp", cur.hp_on, cs, dry)
            if not self.is_paused(now, "hp") and want.hp_on != cur.hp_on:
                last = self.sent.get("hp")
                echo_pending = last is not None and last[1] == want.hp_on and now - last[0] < cs.echo_s
                if not echo_pending and (last is None or now - last[0] >= cs.hp_min_dwell_s):
                    out.append(("hp", want.hp_on))
                    self._note(now, "hp", "switch on" if want.hp_on else "switch off (planned off)", want.hp_on, dry)
        # ---- backup heater free / blocked (its timing: heaterctl.HeaterDecider)
        if "heater" in cs.items and want.heater_free is not None and cur.heater_free is not None:
            if not self.is_paused(now, "heater") and want.heater_free != cur.heater_free:
                last = self.sent.get("heater")
                echo_pending = last is not None and last[1] == want.heater_free and now - last[0] < cs.echo_s
                if not echo_pending:
                    out.append(("heater", want.heater_free))
                    self._note(now, "heater", "backup heater free" if want.heater_free else "backup heater blocked",
                               want.heater_free, dry)
        if "heater_outdoor" in cs.items and want.heater_outdoor is not None and cur.heater_outdoor is not None \
                and abs(want.heater_outdoor - cur.heater_outdoor) > 0.01:
            last = self.sent.get("heater_outdoor")
            if last is None or last[1] != want.heater_outdoor or now - last[0] >= cs.echo_s:
                out.append(("heater_outdoor", want.heater_outdoor))
                self._note(now, "heater_outdoor", "Heater on outdoor temp", want.heater_outdoor, dry)
        for item, value in out:
            self.sent[item] = (now, value)
        return out
