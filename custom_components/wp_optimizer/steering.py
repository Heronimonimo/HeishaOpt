"""The water-target steering's own state (architecture #1): the frequency estimate and the identified frequency
controller, the heat pump's check clock, the moves and pulses, the decision in progress, the outlet window and the
target sent. One object owns it (the coordinator holds it as ``steer``); its persistence is to_dict / load. Pure Python,
no Home Assistant: the timers that re-run the decision stay with the live part (live.py)."""
from __future__ import annotations

from .checkctl import CheckClock
from .config import CFG
from .freqctl import FreqEstimator, HzAvg, Model as FreqModel, MoveLog, Pulse

FREQ_AVG_S = CFG["live"]["freq_avg_s"]      # mean frequency for diagnostics


class Steering:
    def __init__(self) -> None:
        self.hz_avg = HzAvg(FREQ_AVG_S)          # 30-s mean frequency (the reading alternates between two values)
        self.fmodel = FreqModel()                # identified model of the heat pump's frequency controller (+ learned scales)
        self.fest = FreqEstimator()              # Kalman estimate of the real frequency
        self.clock = CheckClock()                # when the heat pump checks its gap (once a minute), from its steps
        self.moves = MoveLog()                   # frequency-control moves, for evaluation
        self.pulse = Pulse()                     # step-down pulses: at most 2 min, then 1 min at the hold
        self.ramp_done = False                   # the start ramp of the current run has ended
        self.kind, self.level = "none", 0.0      # previous decision: a move or pulse in progress survives a postponed change
        self.kind_t = 0.0                        # since when that kind
        self.target_changed_at = 0.0
        self.target_now: int | None = None       # the water target decided (sent in mode on)
        self.target_reason = "not computed yet"
        self.outlets: list[tuple[float, float]] = []   # outlet readings of the last minute (frequency control)

    def to_dict(self) -> dict:
        """What survives a restart (the coordinator's store)."""
        return {"moves": self.moves.done, "fmodel": self.fmodel.to_dict(), "check_clock": self.clock.to_dict()}

    def load(self, data: dict, now: float) -> bool:
        """Restore from the store; True when the check clock was restored."""
        if isinstance(data.get("moves"), list):
            self.moves = MoveLog(done=data["moves"])
        self.fmodel.load(data.get("fmodel"))
        return bool(self.clock.load(data.get("check_clock"), now))
