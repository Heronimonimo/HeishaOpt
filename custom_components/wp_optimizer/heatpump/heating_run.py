"""The house's heating runs, for *Min on time* and *Min off time* (#142): hot water does not count for them. A hot-water
run between two heating steps only interrupts the heating; when the plan then stops the heating, it ended when the
hot-water run began."""
from __future__ import annotations

from ..config import CFG

BRIEF_S = CFG["live"]["heating_run_brief_s"]


class HeatingRun:
    """start: when the heating run began, the hot-water time in it left out; None: not heating. stop: when the last one
    ended; None: none seen. interrupted: when a hot-water run took over from the heating (start is then still set)."""

    def __init__(self):
        self._after_hot_water = False                  # the compressor has not stopped since a hot-water run
        self.start: float | None = None
        self.stop: float | None = None
        self.interrupted: float | None = None

    def sample(self, now: float, running: bool, hot_water: bool, step: dict | None) -> None:
        """running: the compressor; hot_water: the three-way valve on the tank; step: the plan's step now, or None."""
        tank = bool((step or {}).get("tank"))
        wanted = step is None or (step.get("q_set") or 0) > 0
        if hot_water:
            if self.start is not None and self.interrupted is None:
                self._interrupt(now)
        elif self.interrupted is not None:
            if running and wanted:                     # the heating goes on
                self.start += now - self.interrupted
                self.interrupted = None
            elif not wanted and not tank:              # the plan stops it
                self.stop, self.start, self.interrupted = self.interrupted, None, None
        elif not running:
            if self.start is not None:
                self.stop, self.start = now, None
        elif self.start is None and (wanted or not self._after_hot_water):
            self.start = now
        self._after_hot_water = running and (hot_water or self._after_hot_water)

    def _interrupt(self, now: float) -> None:
        if now - self.start < BRIEF_S:                 # the start of the hot-water run itself, the valve a moment later
            self.start = None
        else:
            self.interrupted = now

    def counts_from(self, first_ts: float) -> tuple[bool, float | None]:
        """For a plan from first_ts on: whether the heating counts as on, and since when it is on or off (None: not
        known). Interrupted: as if it had been on for as long as before the hot-water run."""
        if self.start is None:
            return False, self.stop
        return True, self.start + (0.0 if self.interrupted is None else first_ts - self.interrupted)
