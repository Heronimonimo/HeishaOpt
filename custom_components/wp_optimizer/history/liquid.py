"""The heating liquid: water or glycol (HeishaMon TOP107 Liquid_Type), and its factor on the heat from flow × ΔT
(models/physics.cw). Glycol carries less heat per litre per K than water (physics.yaml glycol), so with water's value
the heat came out a few percent high: in the House model fit, the measured COP and the unit map's bias correction, and
in every planned flow temperature (the water's rise for a given heat).

The integration's own house heat power (sensor.wpo_house_heat_power) was recorded with the factor of its time: the
changes are kept (to_dict) and rescale_rows brings those rows to the factor now. Before the first change it was water.
HeishaMon's own heat (TOP15) is the heat pump's figure, left as it is (the unit knows its own liquid setting).
Pure Python: the coordinator calls apply on every live update and set_liquid follows."""
from __future__ import annotations

from ..config import CFG
from ..models.physics import glycol_ratio, set_liquid
from ..models.rounding import rnd

MAX_CHANGES = CFG["statistics"]["liquid_changes"]   # changes of the heating liquid kept


def kind_from(reading, last: str = "water") -> tuple[str, str]:
    """(water | glycol, where from): HeishaMon's reading (Water / Glycol, any case); nothing readable: the last known
    one (HeishaMon away for a moment does not turn glycol into water)."""
    r = str(reading or "").strip().lower()
    if "glycol" in r:
        return "glycol", "heishamon"
    if "water" in r:
        return "water", "heishamon"
    return last, "default"


class Liquid:
    def __init__(self) -> None:
        self.changes: list[tuple[float, float]] = []   # (from ts, factor), oldest first; before the first: water (1.0)
        self.kind, self.source, self.glycol_pct = "water", "default", None

    @property
    def k(self) -> float:
        return self.changes[-1][1] if self.changes else 1.0

    def k_at(self, ts: float) -> float:
        k = 1.0
        for t, v in self.changes:
            if t <= ts:
                k = v
            else:
                break
        return k

    def apply(self, now: float, glycol_pct: float | None, reading) -> float:
        """Decide the liquid, note a change of its factor, and set it for every flow × ΔT. Returns the factor."""
        self.kind, self.source = kind_from(reading, "glycol" if self.k < 1.0 else "water")
        self.glycol_pct = float(glycol_pct if glycol_pct is not None else 30.0) if self.kind == "glycol" else None
        k = glycol_ratio(self.glycol_pct) if self.kind == "glycol" else 1.0
        if abs(k - self.k) > 1e-9:
            self.changes.append((float(now), k))
            self.changes = self.changes[-MAX_CHANGES:]
        set_liquid(k)
        return k

    def rescale_rows(self, rows: list[dict]) -> int:
        """The integration's own house heat (rows marked q_house) recorded with another factor: to the factor now."""
        n, k = 0, self.k
        for r in rows:
            q, ts = r.get("q"), r.get("ts")
            if q is None or ts is None or not r.get("q_house"):
                continue
            then = self.k_at(ts)
            if abs(then - k) > 1e-9:
                r["q"] = q * k / then
                n += 1
        return n

    def info(self) -> dict:
        return {"kind": self.kind, "from": self.source, "glycol_pct": self.glycol_pct, "factor": rnd(self.k, "ratio"),
                "since": self.changes[-1][0] if self.changes else None}

    def to_dict(self) -> list:
        return [list(c) for c in self.changes]

    def load(self, data) -> None:
        try:
            self.changes = [(float(t), float(k)) for t, k in (data or [])][-MAX_CHANGES:]
        except (TypeError, ValueError):
            self.changes = []
        set_liquid(self.k)
