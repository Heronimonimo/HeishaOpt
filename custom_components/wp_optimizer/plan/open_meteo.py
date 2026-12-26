"""Hourly forecast from Open-Meteo (free, no key): temperature, wind, solar radiation and relative humidity; and for the
panel's drawing only (parse_sky) the weather code, rain, snowfall, cloud cover, visibility and snow depth."""
from __future__ import annotations

from ..config import CFG

URL = "https://api.open-meteo.com/v1/forecast"
# the panel's weather drawing (issue #32)
SKY_FIELDS = "weather_code,precipitation,snowfall,cloud_cover,visibility,snow_depth"
_F = CFG["forecast"]


def query(lat: float, lon: float, past_days: int = 0) -> dict:
    """Request parameters. The location is rounded to 0.1° (~10 km): enough for the weather."""
    d = _F["location_decimals"]
    return {"latitude": round(lat, d), "longitude": round(lon, d),
            "hourly": "temperature_2m,wind_speed_10m,shortwave_radiation,relative_humidity_2m," + SKY_FIELDS,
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


def parse_sky(data: dict) -> dict[int, dict]:
    """Open-Meteo JSON → {hour start (unix s): {"code", "rain", "snow", "cloud", "vis", "depth"}} for the panel's
    weather drawing: the WMO weather code, precipitation (mm) and snowfall (cm) of the hour (Open-Meteo stamps them at
    the hour's end), cloud cover (%), visibility (m) and the snow lying on the ground (m) at its start. Not used by the
    plan."""
    h = (data or {}).get("hourly") or {}
    ts = h.get("time") or []
    col = lambda k, i: (h.get(k) or [])[i] if i < len(h.get(k) or []) else None
    out: dict[int, dict] = {}
    for i, t in enumerate(ts):
        t = int(t)
        a = out.setdefault(t, {})
        a["cloud"], a["vis"], a["depth"] = col("cloud_cover", i), col("visibility", i), col("snow_depth", i)
        b = out.setdefault(t - 3600, {})
        b["code"], b["rain"], b["snow"] = col("weather_code", i), col("precipitation", i), col("snowfall", i)
    return {t: v for t, v in out.items() if any(x is not None for x in v.values())}
