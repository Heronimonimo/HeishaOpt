"""Compact 5-minute history for model research, kept apart from the recorder (which may keep only days).

Each row: [ts, room °C, outdoor °C, wind km/h, irradiance W/m², heat into the house kW (5-min mean),
electricity kW (5-min mean), DHW share 0..1, outdoor relative humidity %, compressor Hz (5-min mean, 0 when off),
outdoor pipe °C (5-min mean), defrost share 0..1, defrost starts, the heat pump's outdoor reading °C (5-min mean),
the alternative outdoor sensor's judged share on 0..1]. About 17 KB a day; the last KEEP_DAYS are kept.
Fields added later (five in 0.25, the last two in 0.26) are None in older rows. They let defrosts, the frequency
control and the air at the unit / the alternative sensor be studied over a whole winter (research only: the fits
use the hourly statistics)."""
from __future__ import annotations

from .config import CFG

_S = CFG["statistics"]
KEEP_DAYS = _S["history_keep_days"]
FIELDS = ["ts", "room", "out", "wind", "irr", "heat", "elec", "dhw", "rh", "hz", "pipe", "dfr", "dfr_n", "hp_out", "alt"]
OLD_LENS = (8, 13)             # rows before 0.25, and of 0.25
MAX_GAP_S = _S["history_max_gap_s"]   # a longer gap between samples is not integrated (HA was down)
COVER_S = _S["history_cover_s"]       # a 5-minute value needs at least this much sampled (half the slot)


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
        self._hz, self._pipe, self._dfr = _Mean(), _Mean(), _Mean()
        self._hp_out, self._alt = _Mean(), _Mean()
        self._dfr_n, self._was_dfr = 0, False

    def sample(self, now: float, heat: float | None, elec: float | None, dhw: bool) -> None:
        """Called with every live update (heat: into the house, 0 during hot water)."""
        self._heat.add(now, heat)
        self._elec.add(now, elec)
        self._dhw.add(now, 1.0 if dhw else 0.0)

    def sample_hp(self, now: float, hz: float | None, pipe: float | None, defrost: bool,
                  reading: float | None = None, alt_on: bool | None = None) -> None:
        """Heat-pump state with every live update: compressor Hz (0 when off), outdoor pipe, defrost, its outdoor
        reading and the alternative sensor's judged state (None: no such sensor)."""
        self._hp_out.add(now, reading)
        self._alt.add(now, None if alt_on is None else (1.0 if alt_on else 0.0))
        self._hz.add(now, hz)
        self._pipe.add(now, pipe)
        self._dfr.add(now, 1.0 if defrost else 0.0)
        if defrost and not self._was_dfr:
            self._dfr_n += 1
        self._was_dfr = defrost

    def close(self, now: float, room: float | None, out: float | None, wind: float | None,
              irr: float | None, rh: float | None = None) -> list | None:
        """End of a 5-minute slot: append a row (None where unknown) and drop rows older than KEEP_DAYS."""
        cover = COVER_S                                # at least half the slot sampled
        row = [int(now), _r(room, 3), _r(out, 2), _r(wind, 1), _r(irr, 0), _r(self._heat.take(now, cover), 3),
               _r(self._elec.take(now, cover), 3), _r(self._dhw.take(now, cover), 2),
               _r(rh, 0), _r(self._hz.take(now, cover), 1), _r(self._pipe.take(now, cover), 2),
               _r(self._dfr.take(now, cover), 2), self._dfr_n, _r(self._hp_out.take(now, cover), 2),
               _r(self._alt.take(now, cover), 2)]
        self._dfr_n = 0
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
        out = []
        for r in rows:
            if isinstance(r, list) and (len(r) in OLD_LENS or len(r) == len(FIELDS)):
                out.append(list(r) + [None] * (len(FIELDS) - len(r)))     # older rows: the new fields unknown
        return cls(out)
