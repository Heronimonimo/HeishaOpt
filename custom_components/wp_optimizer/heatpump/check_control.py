"""Check-aware compressor frequency control for a Panasonic Aquarea in direct mode.

Identified with the test mode (2026-12-01/02, sessions 1-11):

  The heat pump looks at gap = water target − outlet once per ~59.9 s, at a fixed moment (the
  "check"), and only then changes its frequency. A target that is there at the check is seen;
  a push between two checks does nothing. The step per check depends on the gap:
      −1.25 .. +1.0 K     no change (dead band)
      +1.25 .. +1.5       0 .. +2 Hz
      +2.0                +3
      +2.25 .. +2.5       +6 .. +8      (+3.5: +6 .. +9; about 8 Hz is the most per check)
      −1.5 .. −1.75       −2 .. −4
      −2.0                −3
      −2.5                −6 .. −8
  The step shows in the readings about 6 s after the check (over 6-15 s). A gap of about +4 K or
  more takes a fast route (an immediate step) and restarts the check clock at the next target
  change, so it is never used here (and the clock is forgotten when such a gap is seen, e.g.
  the start boost).

The controller: between checks the target stays inside the dead band (no change); for a move it
sends one aimed target from LEAD_S before a check until AFTER_S after it, with the gap whose
expected step comes closest to the frequency still to go (one step per minute, up to ~8 Hz). Far below the wanted
frequency (FAR_HZ) the aim stays out between the checks too and rises along with a warming outlet. The
clock (CheckClock) is learned from the steps themselves: every step starts at a check, so the
first reading that leaves the level dates a check (EXEC_S earlier). Without a known clock the clock is learned
when a move is needed: one aimed target, kept until a step shows (that finds the clock) while it is safe: up, below
the fast route; down, inside the stop rule (at most STOP_GAP below the highest outlet; a deeper one at most FIND_S).
A down search without a step means the heat pump goes no lower now: held there (FLOOR_SEEN_S; shortly after a start only
START_SEEN_S: in its first minutes the heat pump does not react to a lower target at all). Nothing is written to
find the clock while no move is needed.

Pure Python, no Home Assistant imports: tested against a simulated heat pump (tests/test_checkctl.py).
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from ..config import CFG
from ..models.rounding import rnd

# the values and their evidence: tuning.yaml, check_control
_C = CFG["check_control"]
PERIOD_S = _C["period_s"]                  # seconds between two checks
EXEC_S = _C["exec_s"]                      # the first changed reading comes this long after the check
LEAD_S = _C["lead_s"]                      # an aimed target is sent this long before the check ...
LATEST_S = _C["latest_s"]                  # ... (not later than this before it: else wait for the next one)
AFTER_S = _C["after_s"]                    # ... and kept until this long after it
# clock unknown: a search aim the stop rule does not allow to stay: at most this long
FIND_S = _C["find_s"]
FIND_MAX_DOWN = _C["find_max_down"]        # K: clock unknown: at most this far below the outlet
FAST_GAP = _C["fast_gap"]                  # K: from this gap the heat pump reacts at once and restarts its clock
STOP_GAP = _C["stop_gap"]                  # K: outlet − target above this for 3 minutes stops the compressor
FLOOR_MISSES = _C["floor_misses"]          # down-aims to the minimum without a step: then the minimum is where it is
FLOOR_SEARCH_S = _C["floor_search_s"]      # s: ... or one search out this long
FLOOR_SEEN_S = _C["floor_seen_s"]          # s: that minimum holds this long
START_PHASE_S = _C["start_phase_s"]        # s: found within this after a start ...
START_SEEN_S = _C["start_seen_s"]          # ... it holds only this long (the heat pump does not react yet)
DEEP_KEEP_S = _C["deep_keep_s"]            # s: to the minimum, a down-aim deeper than STOP_GAP stays at most this long
KEEP_UP_MARGIN = _C["keep_up_margin"]      # K: a kept up-aim stays this far below FAST_GAP (at the lowest outlet)
# K: strongest aimed gap up (stays below FAST_GAP if the outlet reads 0.5 K lower)
MAX_UP = _C["max_up"]
MAX_DOWN = _C["max_down"]                  # K: strongest aimed gap down
RUNAWAY_DOWN_K = _C["runaway_down_k"]      # K: never more than this below the highest outlet (the outlet ran away)
DEAD_UP, DEAD_DOWN = _C["dead_up"], _C["dead_down"]   # K: dead band −DEAD_DOWN .. +DEAD_UP: no change
FORGET_S = _C["forget_s"]                  # a clock not confirmed for this long is no longer trusted
REVERSE_S = _C["reverse_s"]                # after a step, a move the other way ...
# ... needs the frequency this far off (an overshoot is not chased back and forth)
REVERSE_BAND = _C["reverse_band"]
# K: the outlet range used is at most this far from the current reading (and this far either way while the readings of
# the last minute are not known yet)
SPREAD_MAX = _C["spread_max"]
OVERSHOOT_WEIGHT = _C["overshoot_weight"]  # choosing a target, an overshoot counts 1 + this
WORSE_MAX_HZ = _C["worse_max_hz"]          # no aim when the best target can end up more than this worse than not moving
STEP_MIN_HZ = _C["step_min_hz"]            # a reading this far from the level starts a step
LEVEL_READINGS = _C["level_readings"]      # the level: median of this many recent distinct readings
ONSET_GAP_S = _C["onset_gap_s"]            # a step within this of the previous onset is the rest of that step
OBSERVE_MAX_S = _C["observe_max_s"]        # a check this close to the predicted one moves the clock part way ...
OBSERVE_GAIN = _C["observe_gain"]          # ... by this share
MISS_GRACE_S = _C["miss_grace_s"]          # an aim is closed this long after its check + AFTER_S
CLEAR_PUSH_K = _C["clear_push_k"]          # an aim this far from the outlet without a step is a miss ...
MISSES_FORGET = _C["misses_forget"]        # ... and this many misses forget the clock
SAME_HZ = 0.05                             # the wanted frequency is at the limit within this
LIMIT_HZ = _C["limit_hz"]                  # within this of the limit (up) or the floor (down): no move
FLOOR_MARGIN_HZ = _C["floor_margin_hz"]    # a move down to within this of the floor ...
FLOOR_EXTRA_HZ = _C["floor_extra_hz"]      # ... asks this much more
# an aim out for its check (or searching the clock) is kept while the need is beyond this
KEEP_BAND_HZ = _C["keep_band_hz"]
FAR_HZ = _C["far_hz"]                      # a rise of more than this: the aim is raised along with the outlet ...
FAR_UP_K = _C["far_up_k"]                  # K: ... and may be this far above it
SMALL_NEED_HZ = _C["small_need_hz"]        # a rise of at most this ...
SMALL_UP_K = _C["small_up_k"]              # ... is pushed at most this far above the outlet ...
SMALL_WAIT_S = _C["small_wait_s"]          # ... when none is that close, the normal choice after this long
# an unaimed step far off the clock is matched with the next one this long
ODD_KEEP_S = _C["odd_keep_periods"] * PERIOD_S
UP_BAND = CFG["target"]["up_band_max"]     # Hz: default bands of control() (heatpump/water_target.py passes its own)
DOWN_BAND = CFG["target"]["hz_band"]

# expected step (Hz) per gap (K), interpolated; inside the dead band 0
UP_STEPS = tuple(tuple(x) for x in _C["up_steps"])
DOWN_STEPS = tuple(tuple(x) for x in _C["down_steps"])
# the steps seen ÷ the table: learned within this ...
STEP_RATIO_MIN, STEP_RATIO_MAX = (float(x) for x in _C["step_ratio_range"])
STEP_RATIO_RATE = _C["step_ratio_rate"]           # ... taking this share of each new step
SETTLE_S = _C["step_settle_s"]             # s: a step's size is read this long after its onset


def expected_step(gap: float) -> float:
    """Expected frequency step (Hz) at one check with this gap."""
    tbl = UP_STEPS if gap > 0 else tuple(reversed(DOWN_STEPS))
    if gap > 0:
        if gap <= tbl[0][0]:
            return 0.0
        if gap >= tbl[-1][0]:
            return tbl[-1][1]
    else:
        if gap >= tbl[-1][0]:
            return 0.0
        if gap <= tbl[0][0]:
            return tbl[0][1]
    for (g0, s0), (g1, s1) in zip(tbl, tbl[1:]):
        if g0 <= gap <= g1:
            return s0 + (s1 - s0) * (gap - g0) / (g1 - g0)
    return 0.0


@dataclass
class Aim:
    target: int
    expect: float               # Hz expected at the check
    since: float                # sent at
    chk: float | None           # the check it is aimed at (None: clock unknown)
    direction: str              # "up" / "down"
    seen: bool = False          # a step showed after it
    gap: float = 0.0            # K: the largest target − outlet up to its check (one reading jumps 0.25-0.5 K)
    early: bool = False         # out long before its check (a rise of more than FAR_HZ): it stays out until after it
    pulled: bool = False        # pulled back from an outlet that ran away: not raised again


def choose_target(outlet: float, need: float, t_low: float, t_high: float,
                  max_down: float = MAX_DOWN, lo: float | None = None, hi: float | None = None,
                  small: bool = True, step_ratio_up: float = 1.0,
                  step_ratio_down: float = 1.0) -> tuple[int, float] | None:
    """The whole-degree target whose expected step comes closest to need (Hz, signed), judged over the
    outlet readings of the last minute (lo..hi): the reading at the check can be any of them, and the
    step table has cliffs (+2.0 K: +3 Hz, +2.25 K: +6 Hz), so a target is judged by its worst case
    (an overshoot counts 1.25×). A tie goes to the smaller gap. None when no target outside the dead
    band fits, or when the best one can end up more than 1 Hz worse than not moving. Limits (dead band,
    MAX_UP, max_down) are from the current reading; never a fast-route gap for any of the readings. A rise of at
    most SMALL_NEED_HZ is pushed at most SMALL_UP_K: measured, +1.5 K gave 0..+2 Hz, +1.75 and +2.0 K anything
    from 0 to +5 (one minute too slow is cheaper than an overshoot and its correction). small=False: without
    that limit (control() after SMALL_WAIT_S without a close enough target). step_ratio_up / step_ratio_down: the steps
    seen ÷ the table (CheckClock.step_ratio), scaling the expected steps."""
    def exp(g: float) -> float:
        return expected_step(g) * (step_ratio_up if g > 0 else step_ratio_down)

    # lo/hi: the readings of the last minute (the heat pump reads the same sensor, so a steady reading needs
    # no margin; at low load it jumps by 0.5 K, 31.75 / 32.25). None: not known yet (just after a start):
    # assume it can be SPREAD_MAX either way
    lo = outlet - SPREAD_MAX if lo is None else max(outlet - SPREAD_MAX, min(lo, outlet))
    hi = outlet + SPREAD_MAX if hi is None else min(outlet + SPREAD_MAX, max(hi, outlet))
    outs = sorted({lo, outlet, hi} | {lo + 0.25 * k for k in range(int(round((hi - lo) / 0.25)) + 1)})
    best = None
    max_up = FAR_UP_K if need > FAR_HZ else MAX_UP
    for t in range(int(math.floor(outlet - max_down)), int(math.ceil(outlet + max_up)) + 1):
        if not t_low <= t <= t_high:
            continue
        gap = t - outlet
        if need > 0 and not (DEAD_UP < gap <= max_up and t - lo < FAST_GAP):
            continue
        if small and 0 < need <= SMALL_NEED_HZ and gap > SMALL_UP_K:   # a small rise: only the reliable small push
            continue
        if need < 0 and not (-max_down <= gap < -DEAD_DOWN):
            continue
        cost, es = 0.0, []
        for o in outs:
            e = exp(t - o)
            es.append(e)
            cost = max(cost, abs(e - need) + OVERSHOOT_WEIGHT * max(0.0, abs(e) - abs(need)))
        key = (round(cost, 3), abs(gap))
        if best is None or key < best[0]:
            best = (key, t, exp(gap))
    # not when even the best can end up more than 1 Hz worse than not moving (a cliff in reach):
    # then wait for a reading that offers a safer target
    if best is None or best[0][0] > abs(need) + WORSE_MAX_HZ:
        return None
    return best[1], best[2]


class CheckClock:
    """When the heat pump checks next, learned from its own steps."""

    def __init__(self) -> None:
        self.t0: float | None = None          # time of a check
        self.confirmed: float | None = None   # last time a step matched (or set) the clock
        self.n_obs = 0
        self.misses = 0
        self.aim: Aim | None = None
        self._vals: list[float] = []          # recent distinct readings (the level is their median)
        self._last_change: float | None = None
        self.last_onset: float | None = None
        self.last_move: tuple[str, float] | None = None   # (direction, time) of the last aimed step that showed
        self.small_since: float | None = None   # a small rise has found no target close enough since
        self.dropped: Aim | None = None         # the last aim dropped at or after its check before a step showed
        self._odd: float | None = None          # an unaimed step far off the known clock (a second one moves it)
        self.step_ratio = {"up": 1.0, "down": 1.0}    # the steps seen ÷ the table's (learned from aimed steps)
        # an aimed step being measured: [direction, the table's step, level, onset, extreme]
        self._step: list | None = None
        self.moving: Aim | None = None          # the last aim at a known check: kept between the checks of a move
        self.correcting: str | None = None      # "up" / "down": a correction that goes on to the narrow band
        self.floor_miss = 0                     # down-aims to the minimum in a row that showed no step
        self.floor_seen: tuple[float, float] | None = None   # (frequency, time): the heat pump went no lower
        self.started: float | None = None       # when the compressor started (None: stopped, or not known)

    def run(self, started: float | None) -> None:
        """The compressor started (its time) or stopped (None): a minimum seen in the run before says nothing now."""
        self.started, self.floor_seen, self.floor_miss = started, None, 0
        self.correcting = None

    def bands(self, need: float, want: float, cap: float | None, share: float, up: float, down: float
              ) -> tuple[float, float]:
        """(up, down) Hz: how far off the frequency may be. A correction starts when it is further off than this share
        of the wanted frequency and then goes on until within the bands given. At the limit (the heat pump's own, or the
        power limit) the bands given count at once, and the room above never reaches past that limit."""
        up_from = down_from = share * want
        if cap is not None:
            if want >= cap - SAME_HZ:
                up_from = min(up_from, up)
            down_from = min(down_from, max(down, cap - want))
        way, start, end = ("up", up_from, up) if need > 0 else ("down", down_from, down)
        if abs(need) > start:
            self.correcting = way
        elif self.correcting != way or abs(need) <= end:
            self.correcting = None
        return (min(up_from, up) if self.correcting == "up" else up_from,
                min(down_from, down) if self.correcting == "down" else down_from)

    def floor_missed(self, x: float, now: float) -> None:
        """A down-aim to the minimum showed no step: from FLOOR_MISSES in a row its minimum is the frequency now."""
        self.floor_miss += 1
        if self.floor_miss >= FLOOR_MISSES:
            self.floor_seen, self.floor_miss = (x, now), 0

    def floor_now(self, floor: float | None, x: float, now: float) -> float | None:
        """The minimum to steer to: the model's, or higher where the heat pump just went no lower (for FLOOR_SEEN_S, or
        START_SEEN_S in the start, and while the frequency stays there; the heat pump's minimum varies with its
        conditions)."""
        fs = self.floor_seen
        if fs is None:
            return floor
        in_start = self.started is not None and fs[1] - self.started < START_PHASE_S
        if now - fs[1] < (START_SEEN_S if in_start else FLOOR_SEEN_S) and x >= fs[0] - LIMIT_HZ:
            return fs[0] if floor is None else max(floor, fs[0])
        self.floor_seen = None
        return floor

    # -- the clock
    def known(self, now: float) -> bool:
        return self.t0 is not None and self.confirmed is not None and now - self.confirmed < FORGET_S

    def forget(self) -> None:
        self.t0, self.misses = None, 0

    def to_dict(self) -> dict | None:
        """The learned clock, to keep it across a restart of Home Assistant (the heat pump keeps its own)."""
        if self.t0 is None or self.confirmed is None:
            return None
        return {"t0": self.t0, "confirmed": self.confirmed, "n_obs": self.n_obs}

    def load(self, d: dict | None, now: float) -> bool:
        """Restore a stored clock when it was confirmed less than FORGET_S ago. A wrong one (the heat pump
        restarted meanwhile) is found as before: its aims miss and MISSES_FORGET misses forget it."""
        try:
            t0, conf = float(d["t0"]), float(d["confirmed"])
        except (TypeError, KeyError, ValueError):
            return False
        if not 0 <= now - conf < FORGET_S:
            return False
        self.t0, self.confirmed, self.n_obs, self.misses = t0, conf, int(d.get("n_obs", 0)), 0
        return True

    def next_check(self, after: float) -> float | None:
        """The first check at or after 'after'."""
        if self.t0 is None:
            return None
        n = math.ceil((after - self.t0) / PERIOD_S - 1e-9)
        return self.t0 + n * PERIOD_S

    def drop_aim(self, now: float) -> None:
        """Close the current aim. One that was out at its check is remembered: its step only shows
        EXEC_S later (and is then still its step: it counts as a move for the reverse rule)."""
        a = self.aim
        if a is not None and not a.seen and a.chk is not None and now >= a.chk - LEAD_S:
            self.dropped = a
        self.aim = None

    def _observe(self, chk: float) -> None:
        if self.t0 is not None:
            pred = self.t0 + round((chk - self.t0) / PERIOD_S) * PERIOD_S
            d = chk - pred
            self.t0 = pred + OBSERVE_GAIN * d if abs(d) <= OBSERVE_MAX_S else chk
        else:
            self.t0 = chk
        self.confirmed, self.misses = chk, 0
        self.n_obs += 1

    def reading(self, ts: float, hz: float | None, gap: float | None, trusted: bool) -> bool:
        """A new reading (ts: when its value changed). Returns True when it starts a step (the
        level moved by 2 Hz or more): then a check was EXEC_S earlier. gap: the heat pump's
        target − outlet now (a fast-route gap forgets the clock); trusted: steady running (not
        starting, no defrost or tank heating)."""
        if hz is None or (self._last_change is not None and ts <= self._last_change):
            return False
        self._last_change = ts
        self._measure(ts, hz)
        if gap is not None and gap >= FAST_GAP:        # the fast route: its steps do not date a check
            self.forget()
            self._vals = [hz]
            return False
        level = sorted(self._vals)[len(self._vals) // 2] if self._vals else None
        self._vals = (self._vals + [hz])[-LEVEL_READINGS:]
        if level is None or abs(hz - level) < STEP_MIN_HZ:
            return False
        self._vals = [hz]                        # a new level
        if not trusted or (self.last_onset is not None and ts - self.last_onset < ONSET_GAP_S):
            return False                         # the rest of a step that already started
        self.last_onset = ts
        chk = ts - EXEC_S
        up = hz > level
        d = self.dropped
        self.dropped = None
        if self.aim is None and d is not None and (d.direction == "up") == up \
                and -OBSERVE_MAX_S <= chk - d.chk <= AFTER_S + MISS_GRACE_S:
            self.last_move = (d.direction, ts)     # the step of an aim dropped just after its check
        elif self.aim is None and self.known(ts):
            # an unaimed step far off a known clock is not trusted at once: the tail of a slow step
            # (one reading at a time over ~30 s) looks like one; a second one in phase with it moves the clock
            pred = self.next_check(chk - PERIOD_S / 2)
            if abs(chk - pred) > OBSERVE_MAX_S:
                odd, self._odd = self._odd, chk
                if (odd is None or chk - odd > ODD_KEEP_S
                    or abs((chk - odd + PERIOD_S / 2) % PERIOD_S - PERIOD_S / 2) > OBSERVE_MAX_S):
                    return True
        self._observe(chk)
        if self.aim is not None:
            self.aim.seen = True
            self.last_move = (self.aim.direction, ts)
            # measured against the table's step for the aim's gap (aim.expect already holds the ratio: learning
            # from that settled at the square root of the real one, #188)
            self._step = [self.aim.direction, expected_step(self.aim.gap), level, ts, hz]
            if self.aim.chk is None:
                self.aim.chk = ts - EXEC_S         # a search found its check
        return True

    def _measure(self, ts: float, hz: float) -> None:
        """Follow an aimed step to its end (SETTLE_S after its onset), then learn its size ÷ the table's."""
        s = self._step
        if s is None:
            return
        if ts - s[3] <= SETTLE_S:
            s[4] = max(s[4], hz) if s[0] == "up" else min(s[4], hz)
            return
        self._step = None
        seen = s[4] - s[2]
        if abs(s[1]) >= 2.0 and seen * s[1] > 0:                # a clear expected step, seen the same way
            r = max(STEP_RATIO_MIN, min(STEP_RATIO_MAX, seen / s[1]))
            self.step_ratio[s[0]] += STEP_RATIO_RATE * (r - self.step_ratio[s[0]])

    def info(self, now: float, local=None) -> dict:
        nxt = self.next_check(now) if self.known(now) else None
        a = self.aim
        fmt = local or (lambda t: round(t))
        return {"known": self.known(now), "next_check": None if nxt is None else fmt(nxt),
                "seconds_to_check": None if nxt is None else round(nxt - now),
                "steps_seen": self.n_obs, "misses": self.misses,
                "step_ratio": {k: rnd(v, "ratio") for k, v in self.step_ratio.items()},
                "aim": None if a is None else {"target": a.target, "expect_hz": rnd(a.expect, "frequency_hz"),
                                                "direction": a.direction, "seen": a.seen,
                                                "at_check": None if a.chk is None else fmt(a.chk)}}


def _search_safe(a: Aim, now: float, outlet: float, lo: float | None, hi: float | None) -> bool:
    """A search aim (clock unknown) that may stay until its step shows: up, below the fast route at the lowest outlet of
    the last minute; down, one the stop rule allows to stay (_edge_safe); a deeper one only its first FIND_S. Kept
    instead of written in and out (19 Dec 2026, a 5H after two reloads: 32/30 °C in and out five times in a minute)."""
    if now - a.since < FIND_S:
        return True
    if a.direction == "up":
        lo_ = outlet - SPREAD_MAX if lo is None else min(lo, outlet)
        return a.target - lo_ < FAST_GAP - KEEP_UP_MARGIN
    return _edge_safe(a, outlet, hi)


def _pick(clock: CheckClock, now: float, outlet: float, need: float, t_low: float, t_high: float,
          max_down: float, lo: float | None, hi: float | None) -> tuple[int, float] | None:
    """choose_target, with the small-rise limit for up to SMALL_WAIT_S (the outlet reading moves in 0.25 K
    steps, so a close enough target usually comes within a few minutes; a whole-degree outlet never offers one)."""
    g = {"step_ratio_up": clock.step_ratio["up"], "step_ratio_down": clock.step_ratio["down"]}
    pick = choose_target(outlet, need, t_low, t_high, max_down=max_down, lo=lo, hi=hi, **g)
    if pick is not None or not 0 < need <= SMALL_NEED_HZ:
        clock.small_since = None
        return pick
    if clock.small_since is None:
        clock.small_since = now
    if now - clock.small_since < SMALL_WAIT_S:
        return None
    return choose_target(outlet, need, t_low, t_high, max_down=max_down, lo=lo, hi=hi, small=False, **g)


def _edge_room(outlet: float, hi: float | None) -> float:
    """K below the current outlet reading that a down-aim can go and still be kept between checks: the stop rule
    allows at most STOP_GAP below the highest outlet of the last minute (SPREAD_MAX above the reading while that is not
    known yet)."""
    hi_ = outlet + SPREAD_MAX if hi is None else max(hi, outlet)
    return STOP_GAP - (hi_ - outlet)


def _pick_down(clock: CheckClock, now: float, outlet: float, need: float, t_low: float, t_high: float,
               max_down: float, lo: float | None, hi: float | None, to_floor: bool) -> tuple[int, float] | None:
    """_pick, and on the way down to the minimum frequency the edge hold first: the deepest target that can stay
    between checks (at most STOP_GAP below the highest outlet), so one target walks the frequency down check after
    check (-2..-4 Hz each) instead of a deeper aim written in and out around every check. The floor makes accuracy
    free there (it cannot overshoot below the minimum), so the smaller steps cost only time. Without a whole degree in
    that range (whole-degree targets, an outlet in 0.25 K steps): the deeper aim as before."""
    if to_floor and need < 0:
        room = _edge_room(outlet, hi)
        if room > DEAD_DOWN:
            pick = _pick(clock, now, outlet, need, t_low, t_high, min(max_down, room), lo, hi)
            if pick is not None:
                return pick
    return _pick(clock, now, outlet, need, t_low, t_high, max_down, lo, hi)


def _edge_safe(a: "Aim", outlet: float, hi: float | None) -> bool:
    """A down-aim that the stop rule allows to stay: below the outlet, at most STOP_GAP below the highest outlet."""
    return a.direction == "down" and a.target < outlet and outlet - a.target <= _edge_room(outlet, hi)


@dataclass
class Step:
    value: int
    kind: str                     # "aim" (aimed target at a check), "await" (between checks), "hold"
    reason: str
    level: float = 0.0            # gap of an aimed target (K)


def _kept(clock: CheckClock, now: float, direction: str, outlet: float, lo: float | None, hi: float | None,
          t_low: float, t_high: float, to_floor: bool = False) -> float | None:
    """The last aimed target, kept between the checks of a move in the same direction (write reduction, step 7: no
    return to the hold and out again each minute). Only while its check is at most one period ago, and safe: down, the
    highest outlet at most STOP_GAP above it (the 3-minute stop rule); up, the lowest outlet more than FAST_GAP −
    KEEP_UP_MARGIN below it is not allowed (the fast route restarts the clock). to_floor: on the way to the minimum a
    down-aim up to FIND_MAX_DOWN deep may also stay, while it has been out at most DEEP_KEEP_S (two checks, inside the
    stop rule's 3 minutes): no whole degree fits between −1.25 and −2.0 K at an outlet of x.25."""
    m = clock.moving
    if m is None or m.chk is None or m.direction != direction or now - m.chk > PERIOD_S or now < m.chk:
        return None
    lo_ = outlet - SPREAD_MAX if lo is None else min(lo, outlet)
    hi_ = outlet + SPREAD_MAX if hi is None else max(hi, outlet)
    if not t_low <= m.target <= t_high:
        return None
    deep_ok = to_floor and hi_ - m.target <= FIND_MAX_DOWN and now - m.since <= DEEP_KEEP_S
    if direction == "down" and ((hi_ - m.target > STOP_GAP and not deep_ok) or m.target >= outlet):
        return None
    if direction == "up" and (m.target - lo_ >= FAST_GAP - KEEP_UP_MARGIN or m.target <= outlet):
        return None
    return m.target


def control(clock: CheckClock, now: float, x: float, want: float, outlet: float, hold: int,
            t_low: float, t_high: float, cap: float | None = None, floor: float | None = None,
            up_band: float = UP_BAND, down_band: float = DOWN_BAND, label: str = "",
            lo: float | None = None, hi: float | None = None, sent: float | None = None,
            share: float = 0.0) -> Step:
    """The target now (_control), pulled back when the outlet ran away from it (#47): up, never more than
    FAST_GAP − KEEP_UP_MARGIN above the lowest outlet of the last minute (the fast route: a jump of the frequency and a
    lost clock); down, never more than RUNAWAY_DOWN_K below the highest (the compressor stops). An aim chosen at one
    outlet is otherwise kept until after its check, and a fast-falling or -rising outlet can carry it past both."""
    st = _control(clock, now, x, want, outlet, hold, t_low, t_high, cap, floor, up_band, down_band, label, lo, hi, sent,
                  share)
    # the lowest reading counts at most SPREAD_MAX below the outlet now, as in choose_target: when the water warms
    # fast, a reading of a minute ago says nothing any more, and it cut every aim to half a step (#187)
    lo_ = outlet if lo is None else max(outlet - SPREAD_MAX, min(lo, outlet))
    hi_ = outlet if hi is None else max(hi, outlet)
    top = max(t_low, math.floor(lo_ + FAST_GAP - KEEP_UP_MARGIN))
    bottom = min(t_high, math.ceil(hi_ - RUNAWAY_DOWN_K))
    v = min(max(st.value, bottom), top) if bottom <= top else st.value
    if v == st.value:
        return st
    for a in (clock.aim, clock.moving):
        if a is not None and a.target == st.value:
            a.target, a.pulled = v, True
    why = "the outlet fell fast" if v < st.value else "the outlet rose fast"
    return Step(v, st.kind, f"{st.reason}; pulled back to {v - outlet:+.2f} K ({why})", abs(v - outlet))


def _raise(clock: CheckClock, a: Aim, outlet: float, need: float, t_low: float, t_high: float,
           lo: float | None, hi: float | None) -> None:
    """Far below the wanted frequency, an aim out for its check goes up along with the outlet: a warming outlet ate the
    gap before the check came and the step was small or none (#187). Only ever up, so a jumping outlet reading can't
    write it in and out; choose_target keeps it below the fast route."""
    if a.direction != "up" or need <= FAR_HZ or a.pulled:
        return
    pick = choose_target(outlet, need, t_low, t_high, lo=lo, hi=hi, step_ratio_up=clock.step_ratio["up"])
    if pick is not None and pick[0] > a.target:
        a.target, a.expect, a.gap = *pick, pick[0] - outlet


def _control(clock: CheckClock, now: float, x: float, want: float, outlet: float, hold: int,
             t_low: float, t_high: float, cap: float | None = None, floor: float | None = None,
             up_band: float = UP_BAND, down_band: float = DOWN_BAND, label: str = "",
             lo: float | None = None, hi: float | None = None, sent: float | None = None,
             share: float = 0.0) -> Step:
    """The target now. x: estimated frequency; want: wanted frequency (already within cap/floor);
    hold: the target inside the dead band for between checks and when there; floor: lowest
    frequency (a move down to it may overshoot: the heat pump stops at its minimum); lo/hi: the
    lowest and highest outlet reading of the last minute (it jumps by 0.25-0.5 K at low load); None
    while not known yet (then a margin of SPREAD_MAX is assumed). sent: the target the heat pump has now (a new aim
    with the same value continues the one before: its time out counts on, for the stop rule). share: a correction
    starts only when the frequency is further off than this share of want (CheckClock.bands; 0: the bands given)."""
    w = label or f"{want:.0f} Hz"
    a = clock.aim
    if a is not None and not a.seen and (a.chk is None or now <= a.chk):
        a.gap = max(a.gap, a.target - outlet, key=abs)
    to_floor = floor is not None and want <= floor + FLOOR_MARGIN_HZ
    floor = clock.floor_now(floor, x, now)

    def between(direction: str, verb: str, secs: float) -> Step:
        """Between two checks of a move: the last aimed target kept (no write back to the hold and out again), if
        safe for the stop rule and the fast route; else the hold."""
        k = _kept(clock, now, direction, outlet, lo, hi, t_low, t_high, to_floor)
        if k is not None:
            return Step(k, "await", f"{verb} to {w}: next check in {secs:.0f} s (aim kept)", abs(k - outlet))
        return Step(hold, "await", f"{verb} to {w}: next check in {secs:.0f} s")
    # close an aim whose check has passed: a clear push without a step is a miss (the clock moved)
    if a is not None and a.chk is not None and now > a.chk + AFTER_S + MISS_GRACE_S:
        at_limit = (a.direction == "up" and cap is not None and x >= cap - LIMIT_HZ) or \
                   (a.direction == "down" and floor is not None and x <= floor + LIMIT_HZ)
        if not a.seen and abs(a.target - outlet) >= CLEAR_PUSH_K and not at_limit:
            clock.misses += 1
            if clock.misses >= MISSES_FORGET:
                clock.forget()
            if to_floor and a.direction == "down":
                clock.floor_missed(x, now)
        elif a.seen:
            clock.floor_miss = 0
        clock.drop_aim(now)
        a = None
    need = want - x
    if share and not to_floor:
        up_band, down_band = clock.bands(need, want, cap, share, up_band, down_band)
    if to_floor and need < 0:
        need -= FLOOR_EXTRA_HZ                                 # to the minimum: a little more is fine
    # an aim already out for its check, or searching the clock, is kept while the need is still clearly
    # there (the estimate wobbles by ~0.5 Hz around a band edge with the 1 Hz reading jitter: dropping and
    # re-sending would miss the check; searching, it toggled the target every 5-15 s and only a lucky
    # toggle met a check)
    keep = a is not None and not a.seen and (
        (a.chk is not None and now <= a.chk + AFTER_S)
        or (a.chk is None and _search_safe(a, now, outlet, lo, hi)))
    ub = KEEP_BAND_HZ if keep and a.direction == "up" else up_band
    db = KEEP_BAND_HZ if keep and a.direction == "down" else down_band
    if clock.last_move is not None and now - clock.last_move[1] < REVERSE_S:
        if clock.last_move[0] == "up":       # just stepped up: not straight back down for a small overshoot
            db = max(db, REVERSE_BAND)
        else:
            ub = max(ub, REVERSE_BAND)
    up = need > ub and (cap is None or x < cap - LIMIT_HZ)
    down = need < -db and (floor is None or x > floor + LIMIT_HZ)
    if not (up or down):
        if a is not None and a.chk is not None and a.seen and now <= a.chk + AFTER_S:
            # its step is under way: keep the target as long as in the tests (12 s after the check)
            return Step(a.target, "aim", f"holding {w}: step under way", abs(a.target - outlet))
        clock.drop_aim(now)
        if clock.floor_seen is not None and need < 0:
            return Step(hold, "hold", f"holding {w}: the heat pump goes no lower than {clock.floor_seen[0]:.0f} Hz now")
        return Step(hold, "hold", f"holding {w}")
    direction = "up" if need > 0 else "down"
    if a is not None and a.direction == direction:
        _raise(clock, a, outlet, need, t_low, t_high, lo, hi)
    verb = "rising" if direction == "up" else "lowering"
    if clock.known(now):
        if a is not None and a.chk is not None and now <= a.chk + AFTER_S:
            if now >= a.chk - LEAD_S or (a.early and direction == "up"):
                return Step(a.target, "aim", f"{verb} to {w}: {a.target - outlet:+.2f} K at the check "
                                              f"(expect {a.expect:+.0f} Hz)", abs(a.target - outlet))
            return between(direction, verb, a.chk - now)
        chk = clock.next_check(now + LATEST_S)
        pick = _pick_down(clock, now, outlet, need, t_low, t_high, MAX_DOWN, lo, hi, to_floor)
        if pick is None:
            clock.moving = None        # and not back to the kept aim at the next reading (#188: in and out in a second)
            return Step(hold, "hold", f"holding {w} (no target fits)")
        if now >= chk - LEAD_S or (direction == "up" and need > FAR_HZ):
            # far below, the aim is out all the time: it can't miss a check when the clock is off (#187)
            m = clock.moving
            since = m.since if (m is not None and m.target == pick[0] and m.direction == direction
                                and sent is not None and sent == m.target) else now
            if to_floor and direction == "down" and pick[0] < outlet - _edge_room(outlet, hi) \
                    and now - since + PERIOD_S > DEEP_KEEP_S + LEAD_S + AFTER_S:
                # deeper than the stop rule allows to stay and out too long to reach the next check within
                # DEEP_KEEP_S: back to the hold for this check (the stop rule's clock starts again)
                return Step(hold, "await", f"{verb} to {w}: a rest at the hold (stop rule)")
            clock.aim = clock.moving = Aim(pick[0], pick[1], since, chk, direction, gap=pick[0] - outlet,
                                           early=now < chk - LEAD_S)
            return Step(pick[0], "aim", f"{verb} to {w}: {pick[0] - outlet:+.2f} K at the check "
                                        f"(expect {pick[1]:+.0f} Hz)", abs(pick[0] - outlet))
        return between(direction, verb, chk - now)
    # clock unknown: learned when a move is needed: one aimed target until a step shows (that finds the clock)
    if a is not None and a.chk is None:
        # kept while it is outside the dead band for some of the recent outlet readings (one reading
        # jumping 0.5 K must not drop and re-send it; while they are not known yet, SPREAD_MAX either way)
        lo_, hi_ = (outlet - SPREAD_MAX, outlet + SPREAD_MAX) if lo is None else (min(lo, outlet), max(hi, outlet))
        still = (a.target - lo_ > DEAD_UP) if direction == "up" else (a.target - hi_ < -DEAD_DOWN)
        # a down search without a step: the heat pump goes no lower now (its own minimum, which varies with the
        # conditions): held there for FLOOR_SEEN_S instead of searching again and again (19 Dec 2026, a 5H: 30/32 °C
        # in and out). An edge-hold search may stay through two checks (the stop rule never completes at it), a deeper
        # one has had its check after FIND_S
        if direction == a.direction == "down" and not a.seen and (
                now - a.since >= FLOOR_SEARCH_S or (now - a.since >= FIND_S and not _edge_safe(a, outlet, hi))):
            clock.floor_seen, clock.floor_miss = (x, now), 0
            clock.aim = None
            return Step(hold, "hold", f"holding {w}: the heat pump goes no lower than {x:.0f} Hz now")
        if not a.seen and a.direction == direction and still and _search_safe(a, now, outlet, lo, hi):
            return Step(a.target, "aim", f"{verb} to {w}: {a.target - outlet:+.2f} K until the next check "
                                          f"(finding the check clock)", abs(a.target - outlet))
        if to_floor and direction == "down" and not a.seen:
            clock.floor_missed(x, now)
        clock.aim = None
    # down: first a target the stop rule allows to stay (kept until its step shows); else a deeper one, at most 2.25 K
    # below the outlet (whole degrees and an outlet in 0.25 K steps leave nothing between −1.25 and −2.0 K at an outlet
    # of x.25), kept FIND_S: well inside the 3-minute stop rule
    pick = _pick_down(clock, now, outlet, need, t_low, t_high, FIND_MAX_DOWN, lo, hi, True)
    if pick is None:
        return Step(hold, "hold", f"holding {w} (no target fits)")
    clock.aim = Aim(pick[0], pick[1], now, None, direction, gap=pick[0] - outlet)
    return Step(pick[0], "aim", f"{verb} to {w}: {pick[0] - outlet:+.2f} K until the next check "
                                f"(finding the check clock)", abs(pick[0] - outlet))
