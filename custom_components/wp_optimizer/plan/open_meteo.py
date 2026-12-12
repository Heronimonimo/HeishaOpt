"""Hourly forecast from Open-Meteo (free, no key): temperature, wind, solar radiation and relative humidity."""
from __future__ import annotations

from ..config import CFG

URL = "https://api.open-meteo.com/v1/forecast"
_F = CFG["forecast"]


def query(lat: float, lon: float, past_days: int = 0) -> dict:
    """Request parameters. The location is rounded to 0.1° (~10 km): enough for the weather."""
    d = _F["location_decimals"]
    return {"latitude": round(lat, d), "longitude": round(lon, d),
            "hourly": "temperature_2m,wind_speed_10m,shortwave_radiation,relative_humidity_2m",
            "current": "temperature_2m,wind_speed_10m,relative_humidity_2m",
            "wind_speed_unit": "kmh", "timeformat": "unixtime", "forecast_days": _F["open_meteo_days"],
            **({"past_days": int(past_days)} if past_days else {})}


def parse(data: dict) -> tuple[list, tuple]:
    """Open-Meteo JSON → (sorted [(ts, temp, wind_kmh, irr, rh)], current (temp, wind_kmh, None, rh)).
    Radiation is the mean over the preceding hour, so it is placed at the middle of that hour."""
    h = (data or {}).get("hourly") or {}
    ts, temp = h.get("time") or [], h.get("temperature_2m") or []
    wind, rad = h.get("wind_speed_10m") or [], h.get("shortwave_radiation") or []
    rh = h.get("relative_humidity_2m") or []
    pts: dict[float, list] = {}
    for i, t in enumerate(ts):
        p = pts.setdefault(float(t), [None, None, None, None])
        p[0] = temp[i] if i < len(temp) else None
        p[1] = wind[i] if i < len(wind) else None
        p[3] = rh[i] if i < len(rh) else None
        if i < len(rad) and rad[i] is not None:
            pts.setdefault(float(t) - 1800, [None, None, None, None])[2] = rad[i]
    fc = sorted((t, *v) for t, v in pts.items())
    c = (data or {}).get("current") or {}
    return fc, (c.get("temperature_2m"), c.get("wind_speed_10m"), None, c.get("relative_humidity_2m"))
