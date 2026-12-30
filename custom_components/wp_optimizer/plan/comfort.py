"""How far the plan may usually let the room move from the target, in °C (the comfort style, or the user's own range),
and how heavily being off the target has to count for that (Settings.comfort_weight). One weight gives another range in
every house and in cold weather, so every plan corrects it a little: tighter when the plan strays too far, back to
normal when there is room. Never below normal: then a mild day would use the whole range for hardly any saving. What
the house can't hold at any weight (a warm day, a heat pump too small) doesn't count. Also how the real room did, for
the panel.
No Home Assistant imports."""
from __future__ import annotations

from datetime import timedelta

from ..config import CFG
from ..models.rounding import rnd

_P = CFG["plan"]
RANGES = _P["comfort_ranges"]                # °C per style
FIRM = float(_P["comfort_firm"])             # the weight that holds the room as well as it can
MIN_STEPS = 48                               # fewer plan steps that count: no correction
MAX_GAP_H = 3.0                              # after a pause a plan counts as this many hours at most
SAMPLE_S = 600                               # the room is counted at most this often
BIN_K = 0.05


def comfort_range(settings: dict) -> float:
    """± °C around the target the plan usually stays within."""
    style = settings["comfort_style"]
    return float(RANGES[style] if style in RANGES else settings["comfort_range"])


def comfort_band(settings: dict, target: float | None) -> tuple[float | None, float | None]:
    """(lowest, highest) °C the plan aims to stay between around this target."""
    if target is None:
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
        self._weight = 0.0
        self._at: float | None = None        # the last correction
        self._held: dict[float, float] = {}  # {step ts: K off the target} at the firmest: what can't be avoided
        self.days: list[dict] = []           # the real room: {"day", "at", "bins": {K off, in bins: count}}

    def weight(self, settings: dict) -> float:
        """The weight for the next plan. Another range: starts at its normal weight."""
        wanted = comfort_range(settings)
        if wanted != self._range:
            self._range, self._weight, self._at = wanted, normal_weight(wanted), None
        return self._weight

    def firmest(self, rows: list[dict]) -> None:
        """The steps of a plan that holds the target as well as it can (plan/style_saving.py, once a day)."""
        if not rows:
            return
        self._held = {r["ts"]: rnd(abs(r["t_room"] - r["target"]), "temperature") for r in rows
                      if r.get("target") is not None}

    def correct(self, rows: list[dict], now: float) -> None:
        """After every plan: a small step to the weight that keeps the room within the range most of the time."""
        if self._range is None:
            return
        gap_h = min(MAX_GAP_H, max(0.0, now - self._at) / 3600) if self._at is not None else 0.0
        self._at = now
        off = [abs(r["t_room"] - r["target"]) for r in rows
               if r.get("target") is not None and self._held.get(r["ts"], 0.0) <= self._range]
        if len(off) < MIN_STEPS:
            return
        ratio = share_within(off, _P["comfort_share"]) / self._range
        if ratio <= 1:                       # in between: the weight stays
            ratio = min(1.0, ratio / _P["comfort_loosen_below"])
        step = min(2.0, max(0.5, ratio)) ** (_P["comfort_power"] * gap_h / _P["comfort_tau_h"])
        normal = normal_weight(self._range)
        self._weight = min(max(self._weight * step, normal), normal * _P["comfort_max"])

    def count(self, room: float, target: float, now) -> None:
        """The room now (local time), while HeishaOpt steers and heats: for info()."""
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
        """{"range": ± °C aimed for, "room": {"within": ± °C the real room stayed within most of the time, "days"};
        None: no full day yet}."""
        seen = [int(k) * BIN_K for d in self.days for k, n in d["bins"].items() for _ in range(n)]
        room = None
        if len(self.days) > 1:
            room = {"days": len(self.days), "within": rnd(share_within(seen, _P["comfort_share"]), "temperature")}
        return {"range": self._range, "room": room}

    def to_dict(self) -> dict:
        return {"range": self._range, "weight": self._weight, "at": self._at, "days": self.days,
                "held": [[ts, off] for ts, off in self._held.items() if off >= min(RANGES.values()) / 2]}

    def load(self, stored) -> None:
        try:
            wanted, weight = float(stored["range"]), float(stored["weight"])
            at, held = stored["at"], {float(ts): float(off) for ts, off in stored["held"]}
            days = [{"day": str(d["day"]), "at": float(d["at"]),
                     "bins": {str(int(k)): int(n) for k, n in d["bins"].items()}} for d in stored["days"]]
        except (TypeError, ValueError, KeyError, AttributeError):
            return                           # nothing stored yet, or damaged: from the start
        self._range, self._weight, self._held, self.days = wanted, weight, held, days
        self._at = float(at) if isinstance(at, (int, float)) else None
