"""*Stop the water pump between runs (DHW only)*: with a hot-water tank the heat pump cannot be switched off in the
planned off steps (it would not heat the tank), so the water pump ran on. In the operating mode "DHW only" the heat pump
looks after the tank by itself and stops its pump once the tank is warm. Pure logic: ModePark.decide says which
operating mode (SetOperationMode, SET9) to send; live.py gathers what it needs and sends it.

The one place where HeishaOpt changes the operating mode, off by default (owner, 23 Dec 2026). A mode left behind would
leave the house without heating, so:
* only from a mode with heating and hot water (Heat+DHW, Auto(Heat)+DHW); that mode is saved on disk before the command
  goes out, and put back. Any other mode is the user's own choice and is left alone, except:
* a "DHW only" that HeishaOpt did not set (or no longer knows of) stays while the plan has no heat for the house, as in
  summer. Once it does, and pause_s after that mode was first seen, the last mode with heating goes back on; at once
  when heating is urgent, but not twice within pause_s (owner, 29 Dec 2026, #170: the house stayed cold).
* only while HeishaMon runs HeishaOpt's rules with the step that puts the mode back when HeishaOpt falls silent
  (heishamon_rules.mode_fallback).
* in every planned stop (the plan keeps *Min off time*) with at least min_left_s to go, with the compressor stopped and
  no defrost, hot-water, forced or sterilisation run on.
* back lead_s before the next heating, at once when something else needs the house's heating (the room below its hard
  minimum, a test, the pump calibration, switched off, mode no longer on, the rules' step gone), and after grace_s
  without a plan. Sent again every resend_s until the heat pump shows it.
* any other mode someone else set meanwhile stays: HeishaOpt does not touch it for pause_s. A heat pump that does not
  take "DHW only" try_limit times in a row is left alone for a day."""
from __future__ import annotations

from dataclasses import dataclass

from ..config import CFG

_D = CFG["dhw_only"]
MIN_LEFT_S = float(_D["min_left_s"])
ECHO_S = float(_D["echo_s"])
RESEND_S = float(_D["resend_s"])
TRY_LIMIT = int(_D["try_limit"])
HOLD_MAX_S = float(_D["hold_max_s"])
DHW_ONLY = 3                                   # TOP4 / SET9
HEAT_DHW = 4
PARK_FROM = (4, 6)                             # Heat+DHW, Auto(Heat)+DHW: the modes it switches from and back to
MODES = {"heat only": 0, "cool only": 1, "auto(heat)": 2, "auto": 2, "dhw only": 3, "heat+dhw": 4, "cool+dhw": 5,
         "auto(heat)+dhw": 6, "auto+dhw": 6, "auto(cool)": 7, "auto(cool)+dhw": 8}


def mode_number(state) -> int | None:
    """The operating mode as HeishaMon numbers it (TOP4), from its number or the HeishaMon integration's text."""
    s = str(state if state is not None else "").strip().lower().replace(" + ", "+")
    if s.isdigit():
        return int(s) if int(s) <= 8 else None
    return MODES.get(s)


def mode_option(options, mode: int) -> str | None:
    """The select's option for an operating mode, None when it has none."""
    return next((str(o) for o in options or () if mode_number(o) == mode), None)


@dataclass
class ParkNow:
    now: float
    mode: int | None                # the operating mode the heat pump shows (None: unknown)
    unavailable: str = ""           # why it may not be used now (switched off, no rules, ...); "": it may
    plan: bool = True               # there is a plan
    stop: bool = False              # a planned stop: no heat for the house for at least MIN_LEFT_S
    heat_soon: bool = False         # ... it has some within the lead
    busy: str | None = None         # why the pump must not be stopped now (the compressor, a defrost, ...)
    tank_run: bool = False          # the heat pump heats the tank (or a forced or sterilisation run is on)
    urgent: str | None = None       # why heating must be possible at once


@dataclass
class ModePark:
    ours: bool = False              # HeishaOpt set DHW only (or is about to put the mode back)
    saved: int | None = None        # the mode to put back
    normal: int = HEAT_DHW          # the last mode with heating and hot water seen: the rules' fallback puts it back
    seen: bool = False              # the heat pump showed DHW only since
    tries: int = 0                  # times in a row it did not take DHW only
    sent: tuple | None = None       # (when, mode) of the last command
    since: float | None = None      # when DHW only was sent
    no_plan: float | None = None    # without a plan since
    hold: float | None = None       # going back waits for a tank run since
    foreign: float | None = None    # DHW only that HeishaOpt did not set, seen since
    taken: float | None = None      # when HeishaOpt last took such a DHW only over, to put the heating back on
    until: float = 0.0              # not used before (someone else's mode, not taken)
    reason: str = "not used"

    def to_dict(self) -> dict:
        return {"ours": self.ours, "saved": self.saved, "normal": self.normal, "since": self.since,
                "foreign": self.foreign}

    def load(self, d) -> None:
        d = d if isinstance(d, dict) else {}
        if d.get("normal") in PARK_FROM:
            self.normal = d["normal"]
        self.foreign = d.get("foreign")
        # after a restart: seen, so another mode now is someone else's
        if d.get("ours") and d.get("saved") in PARK_FROM:
            self.ours, self.saved, self.seen, self.since = True, d["saved"], True, d.get("since")

    def _done(self, why: str) -> None:
        self.ours, self.saved, self.seen, self.hold, self.reason = False, None, False, None, why

    def _back(self, n: ParkNow, why: str) -> int | None:
        self.reason = f"the heating back on: {why}"
        if self.sent is not None and self.sent[1] == self.saved and n.now - self.sent[0] < RESEND_S:
            return None
        self.sent = (n.now, self.saved)
        return self.saved

    def decide(self, n: ParkNow, *, lead_s: float, grace_s: float, pause_s: float) -> int | None:
        """The operating mode to send now, or None."""
        if n.mode in PARK_FROM:
            self.normal = n.mode
        self.no_plan = None if n.plan else (n.now if self.no_plan is None else self.no_plan)
        if n.mode is None:
            self.reason = "the operating mode is not known"
            # an unknown mode never keeps the house without heating: the mode back is sent all the same
            return self._back(n, n.unavailable or n.urgent) if self.ours and (n.unavailable or n.urgent) else None
        if self.ours or n.mode != DHW_ONLY:
            self.foreign = None
        elif self.foreign is None:
            self.foreign = n.now
        if not self.ours and not self._take_over(n, pause_s):
            return self._start(n)
        if n.mode == DHW_ONLY:
            self.seen, self.tries = True, 0
        elif self.sent is not None and self.sent[1] == self.saved and n.mode == self.saved:
            self._done("the heating is on")
            return None
        elif self.seen:
            self._done("the operating mode was changed by someone else")
            self.until = n.now + pause_s
            return None
        elif self.sent is None or n.now - self.sent[0] >= ECHO_S:
            self.tries += 1
            self._done("the heat pump did not take DHW only")
            if self.tries >= TRY_LIMIT:
                self.tries, self.until = 0, n.now + 86400.0
            return None
        why = (n.unavailable or n.urgent
               or (f"no plan for {grace_s / 60:.0f} min" if self.no_plan is not None
                   and n.now - self.no_plan >= grace_s else None))
        if why:
            if n.urgent:
                self.until = n.now + pause_s                 # not back and forth around the room's lowest temperature
            return self._back(n, why)
        if not n.heat_soon:
            self.hold, self.reason = None, "DHW only: the water pump stops while the tank is warm"
            return None
        if n.tank_run:                                       # let it finish; the house's heat waits for it anyway
            self.hold = n.now if self.hold is None else self.hold
            if n.now - self.hold < HOLD_MAX_S:
                self.reason = "the heating back on after the hot-water run"
                return None
        return self._back(n, f"heating within {lead_s / 60:.0f} min")

    def _take_over(self, n: ParkNow, pause_s: float) -> bool:
        """Whether a DHW only that HeishaOpt did not set ends now: from here on it goes back like HeishaOpt's own."""
        if self.foreign is None or n.unavailable or not (n.urgent or n.heat_soon):
            return False
        since = self.taken if n.urgent else self.foreign
        if since is not None and n.now - since < pause_s:
            return False
        self.ours, self.saved, self.since, self.taken = True, self.normal, self.foreign, n.now
        self.foreign = None
        return True

    def _start(self, n: ParkNow) -> int | None:
        if n.unavailable:
            self.reason = n.unavailable
        elif n.mode == DHW_ONLY:
            self.reason = "DHW only, not set by HeishaOpt: it stays for a while, or until the plan needs heating"
        elif n.mode not in PARK_FROM:
            self.reason = "the operating mode is not Heat+DHW or Auto(Heat)+DHW: left as you set it"
        elif n.now < self.until:
            self.reason = ("waits after an urgent return, a change by someone else, or a heat pump that did not take "
                           "DHW only")
        elif n.urgent or not n.plan or not n.stop:
            self.reason = n.urgent or ("no plan yet" if not n.plan else "no planned stop, or it is nearly over")
        elif n.busy or n.tank_run:
            self.reason = f"not yet: {n.busy or 'a hot-water run'}"
        else:
            self.ours, self.saved, self.seen, self.since = True, n.mode, False, n.now
            self.sent, self.reason = (n.now, DHW_ONLY), "a planned stop: DHW only"
            return DHW_ONLY
        return None

    def info(self) -> dict:
        return {"parked": self.ours, "saved_mode": self.saved, "since": self.since, "reason": self.reason}
