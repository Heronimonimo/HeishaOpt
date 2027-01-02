"""Steering the heat pump (Mode on), or showing what it would send (Mode shadow).

Pure logic: `Controller.decide` gets what the plan wants and what the heat pump shows now, and
returns the commands to send. Safety:
  * water target: whole degrees, between the lowest target (off) and the max flow temperature;
    a change is sent at once (a late correction can stop the compressor: outlet − target > 2 K for
    3 min); the same value is not sent again while its echo is pending; nothing while the plan is
    stale or a needed sensor is missing, then once the fallback target
  * a water target the heat pump never got (the HeishaMon integration shows it as failed: heishamon_link.command_taken)
    is sent again after `echo_s`, each time after twice as long up to `lost_wait_s` (it may be one the heat pump does
    not take), and does not count as a change for the heartbeat;
  * heartbeat (Mode on only): the HeishaMon fallback rules take over with the heating curve when the water target has
    not changed for 180 min, so with a valid plan the target changes at least every `heartbeat_s` (120 min): one
    write of ±1 K inside the controller's dead band (down while stopped or heating the tank, #126), kept until the
    plan's target changes
  * alternative outdoor sensor: at most one change per `alt_min_dwell_s`
  * no defrost commands: forced defrosts are the HeishaMon rules' job (step 7); a defrost is a defrost for the model
  * pump duty: a running adjustment at most once per `pump_min_s`; off ↔ running (urgent) at once
  * heat pump on/off (stop in off steps): at most one change per `hp_min_dwell_s`
  * backup heater free / blocked (Steer the backup heater): when heater_control.HeaterDecider changes its wish
  * Tank target (Plan hot water, heatpump/tank_control.py): whole degrees, on change, not again while its echo is
    pending; Force DHW: sent when TankSteer asks (once per run), reset when it asks, not again while its echo is pending
  * a change by someone else (a value we did not send, after `echo_s`) pauses that item for
    `override_pause_s` (the setting Pause after a change by someone else, 1 h by default; the Resume steering button
    ends every pause at once, #60) (Mode on only: in shadow another controller, e.g. Node-RED, is still at work). Not a
    pause: a value we sent ourselves within the last `own_recent_s` (an earlier write that landed late, or the last one
    lost: ours is sent again; 19 Dec 2026, a 5H: our 30 °C of a minute before counted as someone else's and paused 2 h),
    what the fallback rules do when they take over (alternative sensor off, heat pump on, pump duty back to the user's),
    and any change once our last target write is older than `fallback_quiet_s` (the rules have taken over: we simply
    take control again)
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from ..config import CFG, setting_default

_C = CFG["control"]


def zone1_mode(state) -> str | None:
    """HeishaMon's heating mode (TOP76, Heating_Mode) as "direct" or "curve" (weather compensation); None: not known.
    In curve mode the heat pump reads Z1_Heat_Request_Temp as a shift of its curve (a few degrees), so an absolute water
    target written there comes back as another value, and the steering would pause itself as "changed by someone else"
    every 2 hours (19 Dec 2026, a 5H in curve mode: paused 5 min after every resume)."""
    s = str(state or "").strip().lower()
    if not s or s in ("unknown", "unavailable", "none"):
        return None
    if "direct" in s or s == "1":
        return "direct"
    if "compens" in s or "curve" in s or s == "0":
        return "curve"
    return None


def zone1_sensor(state) -> str | None:
    """What HeishaMon's zone 1 sensor setting (TOP111, Z1_Sensor_Settings) makes of Z1_Heat_Request_Temp: "water" (water
    temperature or an external thermostat: a water target) or "room" (the remote's internal thermostat or a room
    thermistor: the wanted ROOM temperature, so a water target of 38 °C would ask for a room of 38 °C); None: not
    known."""
    s = str(state or "").strip().lower()
    if s in ("0", "1") or "water" in s or "external" in s:
        return "water"
    if s in ("2", "3") or "internal" in s or "thermistor" in s:
        return "room"
    return None


@dataclass
class ControlSettings:
    # t_low, flow_max and fallback_target: filled by the coordinator (the settings' defaults here);
    # the rest: tuning.yaml, control
    t_low: float = CFG["target"]["t_low"]
    flow_max: float = float(setting_default("flow_max"))
    alt_min_dwell_s: float = _C["alt_min_dwell_s"]
    override_pause_s: float = 60.0 * float(setting_default("override_pause_min"))   # the setting (#60: 1 h by default)
    echo_s: float = _C["echo_s"]   # HeishaMon reports a sent value back within this time
    lost_wait_s: float = _C["lost_wait_s"]   # a lost water target is sent again at least this often
    give_up_n: int = int(_C["give_up_n"])   # the same setting sent this often without being taken ...
    give_up_s: float = _C["give_up_s"]      # ... is tried again only after this long
    own_recent_s: float = _C["own_recent_s"]   # a value we sent this recently is ours, not someone else's
    fallback_target: float | None = float(setting_default("fallback_target"))
    pump_min_s: float = CFG["pump"]["min_change_s"]
    hp_min_dwell_s: float = _C["hp_min_dwell_s"]
    heartbeat_s: float = _C["heartbeat_s"]          # the target changes at least this often (live, valid plan)
    fallback_quiet_s: float = _C["fallback_quiet_s"]  # no target write by us this long: the rules may have taken over
    rules: bool = True                              # HeishaOpt's rules can run on HeishaMon (not on a PanaProxy)
    user_pump: int | None = None                    # the user's own max pump duty (the rules set it back)
    items: tuple = ("target", "alt")


@dataclass
class Want:
    target: float | None = None    # water target (°C); None: no valid plan
    alt: bool | None = None        # alternative outdoor sensor on/off; None: no advice
    pump: int | None = None        # max pump duty; None: leave it
    pump_urgent: bool = False      # off ↔ running, or back to the user's duty: no waiting
    hp_on: bool | None = None      # heat pump switched on (True) / off (False); None: leave it
    # backup heater free (True) / blocked (False); None: leave it (heatpump/heater_control.py)
    heater_free: bool | None = None
    # Heater on outdoor temp to set (20 while steered, your value after); None: leave
    heater_outdoor: float | None = None
    tank_target: float | None = None  # the Tank target (°C, SET11); None: leave it (heatpump/tank_control.py)
    force_dhw: bool | None = None  # Force DHW (SET10): True start a run, False reset it; None: leave it


@dataclass
class Now:
    target: float | None = None    # the heat pump's current request value
    target_taken: bool | None = True   # the heat pump has it; None: not confirmed yet; False: our last one was lost
    alt: bool | None = None
    pump: float | None = None
    outlet: float | None = None    # for the heartbeat's direction
    running: bool | None = None
    hot_water: bool = False        # the three-way valve on the tank: the water target does nothing for the compressor
    hp_on: bool | None = None
    heater_free: bool | None = None
    heater_outdoor: float | None = None
    tank_target: float | None = None
    force_dhw: bool | None = None

    @property
    def steps(self) -> bool:
        """The water target can step the compressor now: it runs, and for the house."""
        return bool(self.running) and not self.hot_water


STARTUP_SETTLE_S = CFG["control"]["startup_settle_s"]   # s after a (re)start: values may be stale — not someone else
# s after our on/off command: changed values are the heat pump's own (5 Dec 00:20: a false 'changed by someone else')
HP_SWITCH_SETTLE_S = CFG["control"]["hp_switch_settle_s"]


@dataclass
class Controller:
    log: deque = field(default_factory=lambda: deque(maxlen=_C["log_entries"]))
    # the same entries, drained into the 7-day write log (history/write_log.py)
    journal: list = field(default_factory=list)
    sent: dict = field(default_factory=dict)        # item -> (ts, value) of our last command
    # item -> [(ts, value), ...] of our commands of the last own_recent_s
    recent: dict = field(default_factory=dict)
    paused: dict = field(default_factory=dict)      # item -> until ts
    tries: dict = field(default_factory=dict)       # item -> (value, sends) of a setting not yet taken by the heat pump
    _fallback_done: bool = False
    _first_check: float | None = None               # the first override check since the start
    _target_seen: tuple | None = None               # (value, since): the heat pump's target and when it last changed
    _target_quiet_s: float = 0.0                    # how long the target before that one had stood
    _nudge: tuple | None = None                     # (plan value, heartbeat value) while a heartbeat stands
    # item -> (shown value, our command's ts) already noted as ours, late
    _late_noted: dict = field(default_factory=dict)

    def _note(self, now: float, item: str, what: str, value=None, dry: bool = False) -> None:
        e = {"ts": now, "item": item, "action": what, "value": value, "dry_run": dry}
        self.log.appendleft(e)
        self.journal.append(e)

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
        if self._own_recent(now, item, value, cs):
            if self._late_noted.get(item) != (value, ts):  # once per value and command: not at every check
                self._late_noted[item] = (value, ts)       # (20 Dec 2026: 8 of the same lines in a minute)
                self._note(now, item, f"shows {value}, an earlier value of ours (not someone else: not paused)", value,
                           dry)
            # ours: the reference from now on, not only for own_recent_s (#54: 26 shown, 25 sent last → paused as
            # someone else's 15 min later); our spacing still counts from our command
            self.sent[item] = (ts, value)
            # ours, landed late (or our last one lost): decide sends ours again
            return False
        if self._fallback_like(now, item, value, cs):
            self.sent[item] = (ts, value)              # the rules' value as the reference (our spacing still counts
                                                       # from our own command): the next command takes control again
            self._note(now, item, f"set to {value} by the fallback rules (not paused)", value, dry)
            return False
        hp = self.sent.get("hp")
        if item != "hp" and hp is not None and now - hp[0] <= HP_SWITCH_SETTLE_S:
            # the heat pump switching on/off changes its own values: not someone else
            return False
        self.paused[item] = now + cs.override_pause_s
        # their value becomes the reference: compared with our old command it would count as a new change at the end of
        # every pause (7-8 Dec: pump duty 80 after a calibration, ours 83 → paused again at 23:19, 01:19, 03:19, ...)
        self.sent[item] = (now, value)
        self._note(now, item, f"changed by someone else to {value}: paused for {cs.override_pause_s / 60:g} min",
                   value, dry)
        return True

    def resume(self, now: float, dry: bool = False) -> list[str]:
        """End every pause at once (the Resume steering button, #60): the next decision steers with the plan again. The
        other value stays the reference, so steering it back is a command of ours, not a new change by someone else."""
        items = sorted(self.paused)
        for item in items:
            self._note(now, item, "pause ended by you (Resume steering)", None, dry)
        self.paused.clear()
        return items

    def forget(self, item: str) -> None:
        """Our earlier commands of an item no longer count as the reference (its scale changed: the buffer delta)."""
        self.sent.pop(item, None)
        self.recent.pop(item, None)

    def _own_recent(self, now: float, item: str, value, cs: ControlSettings) -> bool:
        """A value we sent ourselves within the last own_recent_s (not the last one: that is no change)."""
        return any(v == value and now - t <= cs.own_recent_s for t, v in self.recent.get(item, ()))

    def _fallback_like(self, now: float, item: str, value, cs: ControlSettings) -> bool:
        """What the HeishaMon fallback rules do when they take over, or any change once we have been quiet long enough
        for them to take over: not someone else's change to respect."""
        if not cs.rules:
            return False
        if item == "alt" and value is False:
            return True
        if item == "hp" and value is True:
            return True
        if item == "pump" and cs.user_pump is not None and round(value) == round(cs.user_pump):
            return True
        if item == "target" and self._target_quiet_s >= cs.fallback_quiet_s:
            return True                                # the rules count from the last change the heat pump got
        last = self.sent.get("target")
        return last is not None and now - last[0] >= cs.fallback_quiet_s

    @staticmethod
    def _beat_ok(x: float, cur: Now, cs: ControlSettings) -> bool:
        """A heartbeat value: within the targets allowed and, running for the house, inside the heat pump's dead band
        (target − outlet −1.25..+1.0 K: no frequency step)."""
        if not cs.t_low <= x <= cs.flow_max:
            return False
        cc = CFG["check_control"]
        return not cur.steps or cur.outlet is None or -cc["dead_down"] <= x - cur.outlet <= cc["dead_up"]

    def _heartbeat(self, base: float, cur: Now, cs: ControlSettings) -> float | None:
        """±1 K from the target now: down first while stopped (no start) or heating the tank, else the one nearer the
        outlet."""
        options = [base - 1, base + 1]
        if cur.steps and cur.outlet is not None:
            options.sort(key=lambda x: abs(x - cur.outlet))
        return next((float(x) for x in options if self._beat_ok(x, cur, cs)), None)

    def is_paused(self, now: float, item: str) -> bool:
        until = self.paused.get(item)
        if until is not None and now >= until:
            del self.paused[item]
            return False
        return until is not None

    def decide(self, now: float, want: Want, cur: Now, cs: ControlSettings, dry: bool) -> list[tuple]:
        """Commands as (item, value): ("target", 34.0), ("alt", True), ("pump", 80), ..."""
        out: list[tuple] = []
        if cur.target is not None and cur.target_taken and (self._target_seen is None
                                                            or self._target_seen[0] != cur.target):
            self._target_quiet_s = now - self._target_seen[1] if self._target_seen else 0.0
            self._target_seen = (cur.target, now)      # only what the heat pump confirmed: the rules see no other
        # ---- water target
        if "target" in cs.items:
            if not dry and cur.target_taken is not False:  # lost: the value before it, no one's change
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
                    if self._nudge is not None and self._nudge[0] != v:
                        self._nudge = None                 # the plan moved on: its own value again
                    goal = self._nudge[1] if self._nudge is not None else v
                    last = self.sent.get("target")
                    if cur.target_taken or self.tries.get("target", (goal,))[0] != goal:
                        self.tries.pop("target", None)     # taken, or another value now
                    n = self.tries.get("target", (goal, 0))[1]      # lost so often in a row: twice as long each time
                    wait = min(cs.echo_s * 2 ** max(0, n - 1), cs.lost_wait_s)
                    echo_pending = last is not None and last[1] == goal and now - last[0] < wait
                    if (cur.target is None or goal != cur.target) and not echo_pending:
                        if cur.target_taken is False:
                            self.tries["target"] = (goal, n + 1)
                        out.append(("target", goal))
                        self._note(now, "target", "set again: the heat pump did not get it" if cur.target_taken is False
                                   and last is not None and last[1] == goal else "set" if self._nudge is None
                                   else "heartbeat (kept)", goal, dry)
                    elif (not dry and cs.rules and cur.target is not None and self._target_seen is not None
                          and now - self._target_seen[1] >= cs.heartbeat_s and not echo_pending):
                        if self._nudge is not None and self._beat_ok(v, cur, cs):
                            hb = v                           # back to the plan's own value
                        else:
                            hb = self._heartbeat(cur.target, cur, cs)
                        if hb is not None:
                            self._nudge = None if hb == v else (v, hb)
                            out.append(("target", hb))
                            self._note(now, "target", f"heartbeat: unchanged for {cs.heartbeat_s / 60:.0f} min "
                                       "(the HeishaMon fallback rules wait for 180 min)", hb, dry)
        # ---- alternative outdoor sensor
        if "alt" in cs.items and want.alt is not None and cur.alt is not None:
            if not dry:
                self._override(now, "alt", cur.alt, cs, dry)
            if not self.is_paused(now, "alt") and want.alt != cur.alt:
                last = self.sent.get("alt")
                if last is None or now - last[0] >= cs.alt_min_dwell_s:
                    out.append(("alt", want.alt))
                    self._note(now, "alt", "on" if want.alt else "off", want.alt, dry)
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
        # ---- backup heater free / blocked (its timing: heater_control.HeaterDecider)
        if "heater" in cs.items and want.heater_free is not None and cur.heater_free is not None:
            if not self.is_paused(now, "heater") and want.heater_free != cur.heater_free:
                last = self.sent.get("heater")
                echo_pending = last is not None and last[1] == want.heater_free and now - last[0] < cs.echo_s
                if not echo_pending:
                    out.append(("heater", want.heater_free))
                    self._note(now, "heater", "backup heater free" if want.heater_free else "backup heater blocked",
                               want.heater_free, dry)
        if "heater_outdoor" in cs.items and want.heater_outdoor is not None and cur.heater_outdoor is not None:
            if abs(want.heater_outdoor - cur.heater_outdoor) <= 0.01:
                self.tries.pop("heater_outdoor", None)          # taken
            else:
                last = self.sent.get("heater_outdoor")
                v, n = self.tries.get("heater_outdoor", (None, 0))
                n = n if v == want.heater_outdoor else 0
                wait = cs.give_up_s if n >= cs.give_up_n else cs.echo_s   # #48: not resent every 5 minutes for ever
                if last is None or last[1] != want.heater_outdoor or now - last[0] >= wait:
                    n = 0 if n >= cs.give_up_n else n                       # the next day's try starts a new round
                    out.append(("heater_outdoor", want.heater_outdoor))
                    self.tries["heater_outdoor"] = (want.heater_outdoor, n + 1)
                    self._note(now, "heater_outdoor", "Heater on outdoor temp" + (
                        f" (try {n + 1}: not taken by the heat pump, the next try in {cs.give_up_s / 3600:.0f} h)"
                        if n + 1 >= cs.give_up_n else ""), want.heater_outdoor, dry)
        # ---- the Tank target and Force DHW (Plan hot water; what and when: heatpump/tank_control.TankSteer)
        if "tank" in cs.items and want.tank_target is not None:
            if not dry:
                self._override(now, "tank", None if cur.tank_target is None else float(round(cur.tank_target)), cs, dry)
            if not self.is_paused(now, "tank"):
                v = float(round(want.tank_target))
                last = self.sent.get("tank")
                echo_pending = last is not None and last[1] == v and now - last[0] < cs.echo_s
                if (cur.tank_target is None or round(cur.tank_target) != v) and not echo_pending:
                    out.append(("tank", v))
                    self._note(now, "tank", "Tank target", v, dry)
        if "force" in cs.items and want.force_dhw is not None and cur.force_dhw is not want.force_dhw:
            last = self.sent.get("force")
            if last is None or last[1] != want.force_dhw or now - last[0] >= cs.echo_s:
                out.append(("force", want.force_dhw))
                self._note(now, "force", "Force DHW" if want.force_dhw else "Force DHW reset", want.force_dhw, dry)
        for item, value in out:
            self.sent[item] = (now, value)
            self.recent[item] = [e for e in self.recent.get(item, ()) if now - e[0] <= cs.own_recent_s] + [(now, value)]
        return out
