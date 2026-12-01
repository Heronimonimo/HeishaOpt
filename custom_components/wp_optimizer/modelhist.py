"""Compact 5-minute history for model research, kept apart from the recorder (which may keep only days).

Each row: [ts, room °C, outdoor °C, wind km/h, irradiance W/m², heat into the house kW (5-min mean),
electricity kW (5-min mean), DHW share 0..1]. About 10 KB a day; the last KEEP_DAYS are kept."""
from __future__ import annotations

KEEP_DAYS = 180
FIELDS = ["ts", "room", "out", "wind", "irr", "heat", "elec", "dhw"]
MAX_GAP_S = 600          # a longer gap between samples is not integrated (HA was down)


class _Mean:
    """Time-weighted mean of a signal sampled at irregular moments (value held until the next sample)."""

    def __init__(self) -> None:
        self.last: tuple[float, float | None] | None = None
        self.sum = self.covered = 0.0

    def add(self, now: float, v: float | None) -> None:
        if self.last is not None and self.last[1] is not None:
            dt = now - self.last[0]
            if 0 < dt <= MAX_GAP_S:
                self.sum += self.last[1] * dt
                self.covered += dt
        self.last = (now, v)

    def take(self, now: float, min_cover: float) -> float | None:
        self.add(now, self.last[1] if self.last else None)
        v = self.sum / self.covered if self.covered >= min_cover else None
        self.sum = self.covered = 0.0
        return v


def _r(v, n):
    return None if v is None else round(float(v), n)


class ModelHistory:
    def __init__(self, rows: list | None = None) -> None:
        self.rows: list[list] = rows or []
        self._heat, self._elec, self._dhw = _Mean(), _Mean(), _Mean()

    def sample(self, now: float, heat: float | None, elec: float | None, dhw: bool) -> None:
        """Called with every live update (heat: into the house, 0 during hot water)."""
        self._heat.add(now, heat)
        self._elec.add(now, elec)
        self._dhw.add(now, 1.0 if dhw else 0.0)

    def close(self, now: float, room: float | None, out: float | None, wind: float | None,
              irr: float | None) -> list | None:
        """End of a 5-minute slot: append a row (None where unknown) and drop rows older than KEEP_DAYS."""
        cover = 150.0                                  # at least half the slot sampled
        row = [int(now), _r(room, 3), _r(out, 2), _r(wind, 1), _r(irr, 0), _r(self._heat.take(now, cover), 3),
               _r(self._elec.take(now, cover), 3), _r(self._dhw.take(now, cover), 2)]
        if room is None and row[5] is None:
            return None
        self.rows.append(row)
        cut = now - KEEP_DAYS * 86400
        if self.rows and self.rows[0][0] < cut:
            self.rows = [r for r in self.rows if r[0] >= cut]
        return row

    def days(self) -> float:
        return round((self.rows[-1][0] - self.rows[0][0]) / 86400, 1) if len(self.rows) > 1 else 0.0

    def to_dict(self) -> dict:
        return {"fields": FIELDS, "rows": self.rows}

    @classmethod
    def from_dict(cls, data: dict | None) -> "ModelHistory":
        rows = (data or {}).get("rows") or []
        return cls([list(r) for r in rows if isinstance(r, list) and len(r) == len(FIELDS)])
