"""How far the plan may usually let the room move from the target, in °C (the comfort style, or the user's own range),
and how heavily being off the target has to count for that (Settings.comfort_weight). One weight gives another range in
every house and in cold weather, so every plan corrects it a little: tighter when the plan strays too far, back to
normal when there is room. Never below normal: then a mild day would use the whole range for hardly any saving. What
the house can't hold at any weight (a warm day, a heat pump too small) counts too: leaving that out made no
difference or kept the room off the target more (10 real houses, 31 Dec 2026). With a new range or new comfort hours the
first corrections are full ones, and the plan is made again at once: else it took half a day to get there. Also how the
real room did, for the panel.

Comfort hours (comfort_from, comfort_until; off by default): the target counts only in those hours. Outside them the
room is free between the lowest and the highest room temperature, and the plan decides when to warm it up again.
No Home Assistant imports."""
from __future__ import annotations

from datetime import timedelta

from ..config import CFG
from ..models.house_model import local_hour
from ..models.rounding import rnd
from .tariff import _minutes, hours_fit

_P = CFG["plan"]
RANGES = _P["comfort_ranges"]                # °C per style
MIN_STEPS = 48                               # a plan with fewer steps: no correction
MAX_GAP_H = 3.0                              # after a pause a plan counts as this many hours at most
SAMPLE_S = 600                               # the room is counted at most this often
BIN_K = 0.05
SETTLED = 0.05                               # a full correction smaller than this: the weight fits


def comfort_range(settings: dict) -> float:
    """± °C around the target the plan usually stays within."""
    style = settings["comfort_style"]
    return float(RANGES[style] if style in RANGES else settings["comfort_range"])


def comfort_hours(settings: dict) -> tuple[str, str] | None:
    """(from, until) as "HH:MM" when the target counts only in part of the day; None: all day. Hours no quarter hour
    fits in also count as all day: else the target would never count."""
    start, end = settings.get("comfort_from"), settings.get("comfort_until")
    m0, m1 = _minutes(start), _minutes(end)
    if m0 is None or m1 is None or m0 == m1 or not hours_fit(start, end):
        return None
    return tuple(f"{m // 60:02d}:{m % 60:02d}" for m in (int(m0), int(m1)))


def counts_at(hours: tuple[str, str] | None, ts: float) -> bool:
    """The target counts at this time (hours: comfort_hours())."""
    if hours is None:
        return True
    m0, m1 = _minutes(hours[0]), _minutes(hours[1])
    return (local_hour(ts) * 60 - m0 + 1e-6) % 1440 < (m1 - m0) % 1440


def comfort_band(settings: dict, target: float | None, ts: float | None = None) -> tuple[float | None, float | None]:
    """(lowest, highest) °C the plan aims to stay between around this target; (None, None) outside the comfort hours."""
    if target is None or (ts is not None and not counts_at(comfort_hours(settings), ts)):
        return None, None
    off = comfort_range(settings)
    return rnd(target - off, "temperature"), rnd(target + off, "temperature")


def normal_weight(range_k: float) -> float:
    """The weight that gives about this range in a usual house and normal weather."""
    return _P["comfort_weight_ref"] * (_P["comfort_ref_k"] / range_k) ** _P["comfort_power"]


def share_within(values: list[float], share: float) -> float:
    """The value this share of the values stays within."""
    return sorted(values)[min(len(values) - 1, int(share * len(values)))]


class ComfortKeeper:
    def __init__(self) -> None:
        self._range: float | None = None
        self._hours: tuple[str, str] | None = None
        self._weight = 0.0
        self._at: float | None = None        # the last correction
        self._full = 0                       # corrections still to take in full, not spread over hours
        self.days: list[dict] = []           # the real room: {"day", "at", "bins": {K off, in bins: count}}

    def weight(self, settings: dict) -> float:
        """The weight for the next plan. Another range or other comfort hours: starts at its normal weight."""
        wanted, hours = comfort_range(settings), comfort_hours(settings)
        if hours != self._hours:             # what the real room did in other hours says nothing about these
            self._hours, self._range, self.days = hours, None, []
        if wanted != self._range:
            self._range, self._weight, self._at = wanted, normal_weight(wanted), None
            self._full = _P["comfort_full_steps"]
        return self._weight

    def correct(self, rows: list[dict], now: float) -> bool:
        """After every plan: a small step to the weight that keeps the room within the range most of the time; the whole
        step at first (comfort_full_steps). True: the weight changed so much that the plan is worth making again now."""
        if self._range is None:
            return False
        gap_h = min(MAX_GAP_H, max(0.0, now - self._at) / 3600) if self._at is not None else 0.0
        self._at = now
        rows = [r for r in rows if r.get("target") is not None]
        off = [abs(r["t_room"] - r["target"]) for r in rows if counts_at(self._hours, r["ts"])]
        if len(rows) < MIN_STEPS or not off:
            return False
        ratio = share_within(off, _P["comfort_share"]) / self._range
        if ratio <= 1:                       # in between: the weight stays
            ratio = min(1.0, ratio / _P["comfort_loosen_below"])
        share = 1.0 if self._full else gap_h / _P["comfort_tau_h"]
        step = min(2.0, max(0.5, ratio)) ** (_P["comfort_power"] * share)
        normal, before = normal_weight(self._range), self._weight
        self._weight = min(max(before * step, normal), normal * _P["comfort_max"])
        if not self._full:
            return False
        moved = abs(self._weight / before - 1) > SETTLED
        self._full = self._full - 1 if moved else 0
        return moved

    def count(self, room: float, target: float, now) -> None:
        """The room now (local time), while HeishaOpt steers and heats, in the comfort hours: for info()."""
        if not counts_at(self._hours, now.timestamp()):
            return
        day, off = now.date().isoformat(), room - target
        if not self.days or self.days[-1]["day"] != day:
            first = (now.date() - timedelta(days=_P["style_days"] - 1)).isoformat()
            self.days = [d for d in self.days if first <= d["day"] < day]
            self.days.append({"day": day, "at": 0.0, "bins": {}})
        last = self.days[-1]
        if 0 <= now.timestamp() - last["at"] < SAMPLE_S:
            return
        key = str(round(abs(off) / BIN_K))   # (text: it is stored as JSON)
        last["at"] = now.timestamp()
        last["bins"][key] = last["bins"].get(key, 0) + 1

    def info(self) -> dict:
        """{"range": ± °C aimed for, "hours": [from, until] (only when set), "room": {"within": ± °C the real room
        stayed within most of the time, "days"};
        None: no full day yet}."""
        seen = [int(k) * BIN_K for d in self.days for k, n in d["bins"].items() for _ in range(n)]
        room = None
        if len(self.days) > 1:
            room = {"days": len(self.days), "within": rnd(share_within(seen, _P["comfort_share"]), "temperature")}
        return {"range": self._range, "room": room, **({"hours": list(self._hours)} if self._hours else {})}

    def to_dict(self) -> dict:
        return {"range": self._range, "weight": self._weight, "at": self._at, "days": self.days, "full": self._full,
                "hours": list(self._hours) if self._hours else None}

    def load(self, stored) -> None:
        try:
            wanted, weight = float(stored["range"]), float(stored["weight"])
            at, hours, full = stored["at"], stored.get("hours"), int(stored.get("full", 0))
            hours = (str(hours[0]), str(hours[1])) if hours else None
            days = [{"day": str(d["day"]), "at": float(d["at"]),
                     "bins": {str(int(k)): int(n) for k, n in d["bins"].items()}} for d in stored["days"]]
        except (TypeError, ValueError, KeyError, IndexError, AttributeError):
            return                           # nothing stored yet, or damaged: from the start
        self._range, self._weight, self.days, self._hours, self._full = wanted, weight, days, hours, full
        self._at = float(at) if isinstance(at, (int, float)) else None
