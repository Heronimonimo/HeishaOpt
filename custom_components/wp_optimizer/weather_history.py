"""The local weather history (refactor step 7): hourly outdoor temperature, wind, solar radiation and humidity from
Open-Meteo for the home's (rounded) location, built from the forecast fetches: the first fetch asks for PAST_DAYS_FIRST
days back (`past_days`), later ones for a day, and every fetch adds its past hours. Kept KEEP_DAYS, stored in its own
file. Used for the coldest outdoor temperature (the heating curve's cold point) and the fits' weather."""
from __future__ import annotations

from .config import CFG

_W = CFG["weather_history"]
PAST_DAYS_FIRST = _W["past_days_first"]   # days asked back when the history is empty or has a gap
PAST_DAYS = _W["past_days"]               # days asked back otherwise
KEEP_DAYS = _W["keep_days"]
GAP_S = _W["gap_h"] * 3600                # newest hour older than this: ask PAST_DAYS_FIRST again


class WeatherHistory:
    def __init__(self) -> None:
        self.rows: dict[int, list] = {}        # hour ts → [temp, wind km/h, irr W/m², rh %]

    def add(self, fc: list, now: float) -> int:
        """Add the rows of an Open-Meteo parse (ts, temp, wind, irr, rh) up to now; the number of new hours."""
        n = 0
        for r in fc:
            ts = int(r[0])
            if ts > now or r[1] is None:
                continue
            if ts not in self.rows:
                n += 1
            old = self.rows.get(ts) or [None] * 4
            self.rows[ts] = [v if v is not None else o for v, o in zip(list(r[1:5]) + [None] * (4 - len(r[1:5])), old)]
        cut = now - KEEP_DAYS * 86400
        for ts in [t for t in self.rows if t < cut]:
            del self.rows[ts]
        return n

    def past_days(self, now: float) -> int:
        newest = max(self.rows, default=None)
        return PAST_DAYS_FIRST if newest is None or now - newest > GAP_S else PAST_DAYS

    def coldest(self) -> float | None:
        temps = [r[0] for r in self.rows.values() if r[0] is not None]
        return min(temps) if temps else None

    def span_days(self) -> float:
        return (max(self.rows) - min(self.rows)) / 86400 if len(self.rows) > 1 else 0.0

    def to_list(self) -> list:
        return [[t, *r] for t, r in sorted(self.rows.items())]

    def load(self, rows) -> None:
        self.rows = {int(r[0]): list(r[1:5]) for r in (rows or []) if isinstance(r, list) and len(r) >= 2}
