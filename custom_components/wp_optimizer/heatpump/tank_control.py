"""Steering the planned Tank runs (ADR-0012 stage 4, the switch *Plan hot water*). Pure logic: TankSteer.decide gets
the plan step in force and the tank's state now and returns what the Tank target (SetDHWTemp, SET11) and *Force DHW*
(SetForceDHW, SET10) should be; live.py hands that to the Controller, which writes on change only (whole degrees,
the echo window), like the water target.

* Tank preloading (ADR-0012 decision 11): a planned run's Tank target is its planned end (the plan step's
  tank_end), rounded to whole degrees (SET11) and kept between the Normal tank target and the Maximum tank target; the
  heat pump ends the run there. Without a planned end: the Normal tank target.
* Outside a planned run the Tank target is the **Tank floor**: the heat pump reheats by itself only below the floor
  less its reheat delta. A Tank floor below target_min_c (40 °C) is written as that: the heat pump takes no lower one.
* A planned run starts **calmly** (#96): the Tank target raised above the tank by its reheat delta (TOP22) and a margin,
  at most calm_top_c, so the heat pump starts the run by itself at its normal compressor speed. With the valve on the
  tank for calm_lower_s the target goes down to the run's own; the run goes on to that. Not possible (the tank too warm
  for it, its temperature unknown), not started within calm_wait_s, or calm_fail_limit times in a row not started today:
  with *Force DHW*. A run the heat pump had already started gets its target only.
* With *Force DHW*: the **Normal tank target**, then *Force DHW* once (when the heat pump shows the new target, at most
  force_after_s later: a run forced with the target still at the floor would end at once). Never again while the run
  goes on (a setup that re-sent it every 15 minutes started a new cycle each time); when the unit keeps it set (its
  state on) after the run started or ended, it is reset once.
* The run ends with the Tank floor: when the plan pauses it or the room is below its lowest temperature (neither within
  the *Minimum run time*, #165, which counts from when the tank really heats: the valve on the tank and the compressor
  running, #186; a run not on yet does not start), when the power limit in force falls below the run's
  electricity (at once, ADR-0012 decision 9), when the heat pump ended it (the valve left the tank), or when its
  compressor has been off for stopped_s with the valve still on the tank: the heat pump is at its maximum, and only an
  electric heater would go on (hot water being drawn keeps the compressor on). Another run starts only after a plan
  step without one (no restarts with Force DHW inside one planned block).
* A run whose valve is not on the tank start_wait_s after *Force DHW* did not start: logged and counted; after
  fail_limit of them in a day no more runs are planned that day (blocked) and the Normal tank target is handed back.
* No plan step, a plan without the tank, or blocked: the **Normal tank target** (the heat pump's own reheat). Runs
  HeishaOpt did not plan are never blocked or ended (nothing but the floor is written outside planned runs).
* Switched off (or no longer available) after steering: the Normal tank target back once, *Force DHW* reset if it was
  ours and still on."""
from __future__ import annotations

import math

from collections import deque
from dataclasses import dataclass, field

from ..config import CFG

_T = CFG["tank"]
# s: the valve on the tank within this after Force DHW, or the run did not start
START_WAIT_S = float(_T["start_wait_s"])
TARGET_MIN_C = float(_T["target_min_c"])   # °C: the lowest Tank target the heat pump takes
FAIL_LIMIT = int(_T["fail_limit"])         # runs not started in a day: then no more runs planned that day
FORCE_AFTER_S = float(_T["force_after_s"])   # s: Force DHW at most this long after the Normal tank target
CALM_TOP_C = float(_T["calm_top_c"])       # °C: the calm start raises the Tank target to at most this
CALM_MARGIN_K = float(_T["calm_margin_k"])
CALM_DELTA_K = float(_T["reheat_delta_k"])   # K: the reheat delta when it is not known
CALM_WAIT_S = float(_T["calm_wait_s"])     # s: a calm start not on the tank within this gets Force DHW
CALM_LOWER_S = float(_T["calm_lower_s"])   # s: the valve on the tank this long, then the run's own Tank target
STOPPED_S = float(_T["stopped_s"])         # s: the compressor off this long in a run: the heat pump is at its maximum
CALM_FAIL_LIMIT = int(_T["calm_fail_limit"])
# L all-in-one *Smart DHW*: no tank heating 20:00-05:00 (ADR-0012 decision 10)
NIGHT_BLOCK = tuple(_T["night_block_h"])


@dataclass
class TankNow:
    now: float
    planned: bool | None            # the plan step in force holds a Tank run; None: no step, or a plan without the tank
    valve_tank: bool                # the three-way valve on the tank (live.dhw_now)
    target: float | None = None     # the Tank target the heat pump shows (TOP9 / SET11)
    force_on: bool | None = None    # Force DHW's state (None: unknown)
    room: float | None = None
    hard_min: float | None = None   # the room's lowest temperature in this step
    limit_w: float = 0.0            # the power limit in force (W; 0: none)
    run_kw: float | None = None     # the run's electricity (kW): the planned step's, else the learned run's
    day: str = ""                   # the local date (the failures count per day)
    hour: int | None = None         # the local hour (the night block's note)
    defrost: bool = False           # defrosting or its state unknown: the valve may leave the tank for a while
    tank: float | None = None       # °C: the tank now (TOP10)
    delta: float | None = None      # K: the reheat delta (TOP22; its sign does not matter)
    run_end: float | None = None    # °C: the planned run's end (the plan step's tank_end; None: the Normal tank target)
    compressor: bool | None = None  # the compressor runs (TOP8); None: not known


@dataclass
class TankWant:
    target: float | None = None     # the Tank target to write (None: leave it)
    force: bool | None = None       # True: send Force DHW; False: reset it; None: leave it
    state: str = "off"              # off | idle | starting | run | handed back
    reason: str = ""


@dataclass
class TankSteer:
    run_on: bool = False            # a planned run HeishaOpt started is on
    run_start: float | None = None  # when its Normal tank target was set
    force_at: float | None = None   # when Force DHW was sent for it (None: not yet)
    valve_seen: bool = False        # its valve was on the tank
    failed: bool = False            # it did not start (counted)
    calm: float | None = None       # °C: the raised Tank target of a calm start (None: not raised, or down again)
    compressor_seen: bool = False   # the compressor ran for the tank in it
    stopped_at: float | None = None # since when it is off again with the valve on the tank
    valve_at: float | None = None   # when the valve was first on the tank in it
    heat_at: float | None = None    # when the tank first heated in it: its Minimum run time counts from here (#186)
    calm_fails: int = 0             # calm starts in a row today that needed Force DHW
    force_ours: bool = False        # Force DHW sent by us and not seen off since
    reset_sent: bool = False        # its reset was sent (once per run)
    wait_gap: bool = False          # a run ended: the next only after a step without one
    steered: bool = False           # the Tank target was steered (a hand-back is due when switched off)
    day: str = ""
    fails_today: int = 0
    blocked: bool = False           # fail_limit runs did not start today: no more runs planned today
    fails: deque = field(default_factory=lambda: deque(maxlen=_T["fails_kept"]))  # {"ts", "hour", "night"}: not started
    last: TankWant = field(default_factory=TankWant)

    def _force_reset(self, n: TankNow) -> bool | None:
        """False once when our Force DHW is still on after its run started (valve on the tank) or ended."""
        if n.force_on is False:
            self.force_ours = False
        if self.force_ours and n.force_on is True and not self.reset_sent and (self.valve_seen or not self.run_on):
            self.reset_sent = True
            return False
        return None

    def _end(self, n: TankNow, floor: float, why: str) -> TankWant:
        self.run_on, self.wait_gap, self.calm = False, True, None
        return TankWant(floor, self._force_reset(n), "idle", why)

    def decide(self, n: TankNow, *, enabled: bool, floor: float, normal: float, min_run_s: float,
               top: float | None = None) -> TankWant:
        self.last = self._decide(n, enabled, max(TARGET_MIN_C, float(floor)), float(normal), float(min_run_s),
                                 float(normal) if top is None else max(float(normal), float(top)))
        return self.last

    def _decide(self, n: TankNow, enabled: bool, floor: float, normal: float, min_run_s: float, top: float) -> TankWant:
        # a planned run's Tank target: its planned end, whole degrees, between the Normal and the Maximum tank target
        goal = normal if n.run_end is None else float(round(min(top, max(normal, n.run_end))))
        if n.day != self.day:                        # a new day: the failures start again
            self.day, self.fails_today, self.blocked, self.calm_fails = n.day, 0, False, 0
        if not enabled:
            if not self.steered:
                return TankWant(None, None, "off", "Plan hot water off: nothing written")
            self.steered, self.run_on, self.wait_gap, self.calm = False, False, False, None
            return TankWant(normal, self._force_reset(n), "off", "Plan hot water off: the Normal tank target back")
        self.steered = True
        if n.planned is None or self.blocked:
            self.run_on = self.wait_gap = False
            self.calm = None
            why = ("runs that did not start today: the heat pump's own reheat until tomorrow" if self.blocked
                   else "no plan with the tank: the heat pump's own reheat")
            return TankWant(normal, self._force_reset(n), "handed back", why)
        # a run that is on the tank or forced gets its Minimum run time, from when the tank heats (until then: from its
        # start, so a compressor that never starts does not hold it)
        if self.run_on and self.heat_at is None and n.valve_tank and n.compressor is not False:
            self.heat_at = n.now
        held = (self.run_on and (self.valve_seen or n.valve_tank or self.force_at is not None)
                and n.now - (self.run_start if self.heat_at is None else self.heat_at) < min_run_s)
        stop = None
        if n.room is not None and n.hard_min is not None and n.room < n.hard_min and not held:
            stop = f"the room {n.room:.1f} °C below its lowest temperature {n.hard_min:.1f} °C"
        elif n.limit_w > 0 and n.run_kw is not None and n.run_kw * 1000.0 > n.limit_w:
            stop = f"power limit {n.limit_w:.0f} W below the run's {n.run_kw * 1000:.0f} W"
        if self.run_on:
            if n.valve_tank:
                self.valve_seen = True
            elif (not self.valve_seen and not self.failed and self.force_at is not None
                  and n.now - self.force_at >= START_WAIT_S):
                self.failed = True                   # Force DHW sent, the valve never went to the tank
                self.fails_today += 1
                self.fails.append({"ts": n.now, "hour": n.hour, "night": _in_night(n.hour)})
                self.blocked = self.fails_today >= FAIL_LIMIT
            if stop:
                return self._end(n, floor, stop + ": the run ends")
            if self.failed:
                why = (f"the run did not start ({self.fails_today} today"
                       + ("; no more runs planned today)" if self.blocked else ")"))
                if self.blocked:
                    self.run_on = False
                    return TankWant(normal, self._force_reset(n), "handed back", why)
                return self._end(n, floor, why)
            if self.valve_seen and not n.valve_tank and not n.defrost:
                return self._end(n, floor, "the heat pump ended the run (the tank at its target)")
            if self._stopped(n):
                return self._end(n, floor, "the compressor stopped: the heat pump heats the tank no further by itself")
            if not n.planned and not held:
                return self._end(n, floor, "the plan pauses the run")
            if self.calm is not None:
                if n.valve_tank:
                    self.valve_at = n.now if self.valve_at is None else self.valve_at
                    if n.now - self.valve_at >= CALM_LOWER_S:
                        self.calm, self.calm_fails = None, 0             # it runs: down to the run's own target
                    else:
                        return TankWant(max(goal, self.calm), None, "starting",
                                        _to("a planned Tank run: started calmly", goal, normal))
                elif not self.valve_seen and n.now - self.run_start >= CALM_WAIT_S:
                    # Force DHW after all
                    self.calm, self.calm_fails, self.run_start = None, self.calm_fails + 1, n.now
                else:
                    return TankWant(max(goal, self.calm), None, "starting", _to(
                        f"a planned Tank run: the Tank target raised to {max(goal, self.calm):.0f} °C for a calm "
                        f"start", goal, normal))
            if self.force_at is None and not self.valve_seen:    # the target first, then Force DHW once
                if (n.target is not None and n.target >= goal - 0.5) or n.now - self.run_start >= FORCE_AFTER_S:
                    self.force_at, self.force_ours, self.reset_sent = n.now, True, False
                    return TankWant(goal, True, "starting", _to("a planned Tank run: Force DHW", goal, normal))
                return TankWant(goal, None, "starting", _to("a planned Tank run: the Tank target first", goal, normal))
            why = "a planned Tank run" + ("" if n.planned else " (held: the Minimum run time)")
            return TankWant(goal, self._force_reset(n), "run", _to(why, goal, normal))
        if not n.planned:
            self.wait_gap = False
        elif not stop and not self.wait_gap:
            self.run_on, self.run_start, self.force_at = True, n.now, None
            self.valve_seen, self.failed, self.valve_at = n.valve_tank, False, None
            self.compressor_seen, self.stopped_at = False, None
            self.heat_at = n.now if n.valve_tank and n.compressor is not False else None
            if n.valve_tank:                         # the heat pump heats the tank already: only this run's target
                return TankWant(goal, None, "run", _to("a planned Tank run", goal, normal))
            self.calm = self._calm_target(n)
            if self.calm is not None:
                return TankWant(max(goal, self.calm), None, "starting", _to(
                    f"a planned Tank run: the Tank target raised to {max(goal, self.calm):.0f} °C for a calm "
                    f"start", goal, normal))
            if n.target is not None and n.target >= goal - 0.5:     # already there: Force DHW at once
                self.force_at, self.force_ours, self.reset_sent = n.now, True, False
                return TankWant(goal, True, "starting", _to("a planned Tank run: Force DHW", goal, normal))
            return TankWant(goal, None, "starting", _to("a planned Tank run: the Tank target first", goal, normal))
        why = (stop + ": the planned run waits") if stop and n.planned else (
            "the planned run ended: the next after a step without one" if n.planned else "no planned run: the Tank "
                                                                                         "floor")
        return TankWant(floor, self._force_reset(n), "idle", why)

    def _stopped(self, n: TankNow) -> bool:
        """The compressor ran for the tank and has been off for STOPPED_S since, the valve still on the tank."""
        if not n.valve_tank or n.defrost or n.compressor is not False:
            self.compressor_seen |= bool(n.valve_tank and n.compressor)
            self.stopped_at = None
            return False
        if self.compressor_seen and self.stopped_at is None:
            self.stopped_at = n.now
        return self.stopped_at is not None and n.now - self.stopped_at >= STOPPED_S

    def _calm_target(self, n: TankNow) -> float | None:
        """The raised Tank target the heat pump starts a run at by itself: the tank below it by more than the reheat
        delta. None: the tank is not known or too warm for one up to CALM_TOP_C, or it did not work today."""
        if n.tank is None or self.calm_fails >= CALM_FAIL_LIMIT:
            return None
        need = n.tank + (CALM_DELTA_K if n.delta is None else abs(n.delta))
        return None if need + 1.0 > CALM_TOP_C else float(min(CALM_TOP_C, math.ceil(need + CALM_MARGIN_K)))

    def info(self) -> dict:
        return {"state": self.last.state, "reason": self.last.reason, "target": self.last.target,
                "fails_today": self.fails_today, "blocked": self.blocked, "fail_limit": FAIL_LIMIT,
                "fails": list(self.fails)[-5:]}


def _to(why: str, goal: float, normal: float) -> str:
    """The reason with the run's Tank target when it is above the Normal tank target (Tank preloading)."""
    return why if goal <= normal else f"{why} (to {goal:.0f} °C: stores heat for dearer hours)"


def _in_night(hour: int | None) -> bool:
    return hour is not None and (hour >= NIGHT_BLOCK[0] or hour < NIGHT_BLOCK[1])


def mode_has_dhw(state) -> bool | None:
    """The operating mode (HeishaMon TOP4, the select SetOperationMode) includes hot water: "Heat+DHW", "DHW only",
    "Auto(Heat)+DHW", ... or the numbers 3-6 and 8; None when unknown."""
    if state is None:
        return None
    s = str(state).strip().lower()
    if s in ("", "unknown", "unavailable", "none"):
        return None
    if s.isdigit():
        return int(s) in (3, 4, 5, 6, 8)
    return "dhw" in s or "tank" in s or "hot water" in s
