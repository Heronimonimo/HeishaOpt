"""The local weather history (refactor step 7): hourly outdoor temperature, wind, solar radiation and humidity from
Open-Meteo for the home's (rounded) location, built from the forecast fetches: the first fetch asks for PAST_DAYS_FIRST
days back (`past_days`), later ones for a day, and every fetch adds its past hours. Kept KEEP_DAYS, stored in its own
file. Used for the coldest outdoor temperature (the heating curve's cold point) and the fits' weather."""
from __future__ import annotations

from ..config import CFG

_W = CFG["weather_history"]
PAST_DAYS_FIRST = _W["past_days_first"]   # days asked back when the history is empty or has a gap
PAST_DAYS = _W["past_days"]               # days asked back otherwise
KEEP_DAYS = CFG["statistics"]["history_days"]
GAP_S = _W["gap_h"] * 3600                # newest hour older than this: ask PAST_DAYS_FIRST again


class WeatherHistory:
    def __init__(self) -> None:
        self.rows: dict[int, list] = {}        # hour ts → [temp, wind km/h, irr W/m², rh %]

    def add(self, fc: list, now: float) -> int:
        """Add the rows of an Open-Meteo parse (ts, temp, wind, irr, rh) up to now; the number of new or completed
        hours. The parse puts the radiation (the mean of an hour) on a point of its own at the middle of that hour,
        without a temperature: it is stored with the hour that ends there, once that hour is over."""
        n = 0
        sun = {int(r[0]) + 1800: r[3] for r in fc if r[1] is None and len(r) > 3 and r[3] is not None}
        for r in fc:
            ts = int(r[0])
            if ts > now or r[1] is None:
                continue
            if sun.get(ts) is not None and r[3] is None:
                r = (r[0], r[1], r[2], sun[ts], *r[4:])
                if ts in self.rows and self.rows[ts][2:3] in ([], [None]):
                    n += 1                     # an hour stored without its sun (before 2026.12.0b41)
            if ts not in self.rows:
                n += 1
            old = self.rows.get(ts) or [None] * 4
            self.rows[ts] = [v if v is not None else o for v, o in zip(list(r[1:5]) + [None] * (4 - len(r[1:5])), old)]
        cut = now - KEEP_DAYS * 86400
        for ts in [t for t in self.rows if t < cut]:
            del self.rows[ts]
        return n

    def past_days(self, now: float) -> int:
        """Days to ask back: all of them when the history is empty, has a gap or holds no sun at all (the versions
        before 2026.12.0b41 did not store it)."""
        newest = max(self.rows, default=None)
        if newest is None or now - newest > GAP_S or not self.has_sun():
            return PAST_DAYS_FIRST
        return PAST_DAYS

    def has_sun(self) -> bool:
        return any(len(r) > 2 and r[2] is not None for r in self.rows.values())

    def coldest(self) -> float | None:
        temps = [r[0] for r in self.rows.values() if r[0] is not None]
        return min(temps) if temps else None

    def span_days(self) -> float:
        return (max(self.rows) - min(self.rows)) / 86400 if len(self.rows) > 1 else 0.0

    def _at(self, i: int, t: float) -> float | None:
        """Field i (0 temperature, 1 wind) linearly between the hourly values (instantaneous at the hour)."""
        h0 = int(t // 3600 * 3600)
        a, b = self.rows.get(h0), self.rows.get(h0 + 3600)
        va, vb = (a or [None])[i] if a else None, (b or [None])[i] if b else None
        if va is None or vb is None:
            return va if vb is None else (vb if va is None else None)
        f = (t - h0) / 3600.0
        return va + (vb - va) * f

    def apply(self, rows: list[dict], step_s: float) -> int:
        """The fit's weather from this history (one weather source, step 7): each row's out / wind / irr (and rh)
        replaced by the history's over the row's period [ts, ts + step_s): temperature and wind are Open-Meteo's
        values at the hour (their mean over the period: the value at its middle), radiation is the mean over the
        hour before its time stamp. The measured values move to out_sensor / wind_sensor / irr_sensor (diagnostics).
        Rows the history does not cover keep the heat pump's outdoor reading (no wind, sun or humidity: since 2026.12
        Open-Meteo is the only weather source). Returns the number of rows replaced."""
        n = 0
        for r in rows:
            mid = r["ts"] + step_s / 2.0
            t = self._at(0, mid)
            if t is None:
                continue
            irr_row = self.rows.get(int(r["ts"] // 3600 * 3600) + 3600)
            for k in ("out", "wind", "irr"):
                r.setdefault(k + "_sensor", r.get(k))
            r["out"] = t
            w = self._at(1, mid)
            if w is not None:
                r["wind"] = w
            if irr_row is not None and irr_row[2] is not None:
                r["irr"] = irr_row[2]
            if irr_row is not None and len(irr_row) > 3 and irr_row[3] is not None:
                r["rh"] = irr_row[3]
            n += 1
        return n

    def to_list(self) -> list:
        return [[t, *r] for t, r in sorted(self.rows.items())]

    def load(self, rows) -> None:
        self.rows = {int(r[0]): list(r[1:5]) for r in (rows or []) if isinstance(r, list) and len(r) >= 2}
