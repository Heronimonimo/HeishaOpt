"""How often each daily mean outdoor temperature occurs at the home location, over the last `climate_years` full
winters (July to June) of Open-Meteo's historical weather (ERA5 reanalysis, free, no key): days per year per °C, and
each winter's coldest daily mean (the chance that a winter gets that cold). Fetched once and kept (refreshed yearly),
for the dashboard's heat-balance graphs."""
from __future__ import annotations

import datetime as _dt
import math

from ..config import CFG
from ..models.rounding import rnd

URL = "https://archive-api.open-meteo.com/v1/archive"
_F = CFG["forecast"]
YEARS = _F["climate_years"]
REFRESH_S = _F["climate_refresh_days"] * 86400
RETRY_S = _F["climate_retry_h"] * 3600


def location(lat: float, lon: float) -> list:
    """The location as sent: rounded like the forecast (0.1° ≈ 10 km)."""
    d = _F["location_decimals"]
    return [round(lat, d), round(lon, d)]


def query(lat: float, lon: float, today: _dt.date | None = None) -> dict:
    """The last YEARS full winters (1 July to 30 June) of daily mean temperature."""
    today = today or _dt.date.today()
    y = today.year if today.month >= 7 else today.year - 1          # the last full winter ended 30 June of y
    la, lo = location(lat, lon)
    return {"latitude": la, "longitude": lo, "start_date": f"{y - YEARS}-07-01", "end_date": f"{y}-06-30",
            "daily": "temperature_2m_mean", "timezone": "auto"}


def parse(data: dict) -> dict | None:
    """Archive JSON → {"years": n, "days": {°C: days per year}, "winter_min": [coldest daily mean per winter]}
    (daily means to the nearest whole degree; a winter runs from July to June and counts when nearly complete)."""
    d = (data or {}).get("daily") or {}
    pairs = [(t, v) for t, v in zip(d.get("time") or [], d.get("temperature_2m_mean") or []) if v is not None]
    if len(pairs) < CFG["weather_history"]["min_days"]:
        return None
    years = len(pairs) / 365.25
    days: dict[int, float] = {}
    winters: dict[int, list] = {}
    for t, v in pairs:
        k = math.floor(v + 0.5)
        days[k] = days.get(k, 0.0) + 1.0
        y, m = int(t[:4]), int(t[5:7])
        w = winters.setdefault(y if m >= 7 else y - 1, [99.0, 0])
        w[0], w[1] = min(w[0], v), w[1] + 1
    return {"years": rnd(years, "duration"), "days": {k: rnd(n / years, "ratio") for k, n in sorted(days.items())},
            "winter_min": [rnd(w[0], "temperature") for _, w in sorted(winters.items())
                           if w[1] >= CFG["weather_history"]["winter_min_days"]]}


def days_per_year(clim: dict | None, t: int) -> float | None:
    """Days per year with a daily mean of t °C (0 when it did not occur), None without the climate."""
    if not clim or not clim.get("days"):
        return None
    d = clim["days"]
    return float(d.get(t, d.get(str(t), 0.0)))


def winter_chance(clim: dict | None, t: int) -> float | None:
    """Share of winters with at least one day of daily mean t °C or colder (to the nearest degree): 1 = every
    winter, 1/YEARS = once in the period, 0 = not in the period. None without the climate."""
    m = (clim or {}).get("winter_min")
    if not m:
        return None
    return rnd(sum(1 for v in m if math.floor(v + 0.5) <= t) / len(m), "ratio")
