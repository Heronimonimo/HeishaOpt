"""Forecasts for the plan: the hourly weather (Open-Meteo or the weather entity, with the fallbacks), the outdoor
humidity and the day-ahead price forecast. A part of WpoCoordinator (coordinator.py, part.py)."""
from __future__ import annotations

import logging
import time as _time

from ..history import climate
from . import open_meteo
from . import price_forecast
from ..config import CFG
from ..const import SRC_HUMIDITY, SRC_OUT_HP, SRC_OUTDOOR, SRC_WEATHER
from .inputs import WIND_TO_KMH, parse_forecast
from ..ha.states import _float
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_FC = CFG["forecast"]
MIN_FETCH_S = _FC["min_fetch_s"]            # external forecasts are fetched at every plan, at most once a minute
HTTP_TIMEOUT_S = _FC["http_timeout_s"]
PRICE_FC_KEEP_S = _FC["price_keep_h"] * 3600  # the last price forecast is used this long when the site is unreachable
OPEN_METEO_KEEP_S = _FC["open_meteo_keep_h"] * 3600  # ... the last Open-Meteo forecast


class Forecast(Part):
    def _http_get(self):
        """GET with Home Assistant's shared session and the forecast timeout, for both fetchers (each keeps its
        own cache and fallback). aiohttp is imported here, on first use, as before: not needed outside HA."""
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        return lambda url, **kw: async_get_clientsession(self.hass).get(
            url, **kw, timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_S))

    async def _price_forecast(self) -> list | None:
        """Price forecast, checked at every plan with a conditional request (only downloaded when it
        changed); the last one is kept up to a day if the site cannot be reached."""
        now = _time.time()
        if self._pfc and now - self._pfc[0] < MIN_FETCH_S:   # several replans in a row (settings changes)
            return self._pfc[1]
        get = self._http_get()
        headers = {"If-None-Match": self._pfc[2]} if self._pfc and self._pfc[2] else {}
        try:
            async with get(price_forecast.URL, headers=headers) as r:
                if r.status == 304 and self._pfc:
                    self._pfc = (now, self._pfc[1], self._pfc[2])
                    return self._pfc[1]
                r.raise_for_status()
                fc = price_forecast.parse(await r.json(content_type=None))
                etag = r.headers.get("ETag")
        except Exception as err:  # noqa: BLE001 - plan up to the last known price
            _LOGGER.warning("Price forecast failed: %s", err)
            return self._pfc[1] if self._pfc and now - self._pfc[0] < PRICE_FC_KEEP_S else None
        if not fc:
            return None
        self._pfc = (now, fc, etag)
        return fc

    async def _open_meteo(self) -> tuple | None:
        """(forecast, current) from Open-Meteo, fetched at every plan; on failure the last one is
        used for up to 6 h, then None."""
        now = _time.time()
        if self._om and now - self._om[0] < MIN_FETCH_S:     # several replans in a row (settings changes)
            return self._om[1], self._om[2]
        try:
            get = self._http_get()
            past = self.coord.wx_hist.past_days(now)
            async with get(open_meteo.URL, params=open_meteo.query(self.hass.config.latitude, self.hass.config.longitude,
                                                                 past)) as r:
                r.raise_for_status()
                fc, cur = open_meteo.parse(await r.json())
            if self.coord.wx_hist.add(fc, now):                # the local weather history (history/weather_history.py)
                self.coord._wx_store.async_delay_save(self.coord.wx_hist.to_list, 60)
        except Exception as err:  # noqa: BLE001 - fall back to the weather entity
            _LOGGER.warning("Open-Meteo forecast failed: %s", err)
            if self._om and now - self._om[0] < OPEN_METEO_KEEP_S:
                return self._om[1], self._om[2]
            return None
        if not any(x[1] is not None for x in fc):
            return None
        self._om = (now, fc, cur)
        return fc, cur

    def om_now(self, t: float) -> tuple | None:
        """Open-Meteo's weather at time t from the last forecast (kept OPEN_METEO_KEEP_S): (temperature, wind km/h,
        radiation W/m²), each None where missing; temperature and wind linear between the hours (instantaneous at the
        hour), radiation the mean of the hour that holds t (stamped at its end), as the fits read the history
        (weather_history.apply). None without a forecast or outside it."""
        om = getattr(self, "_om", None)
        if not om or t - om[0] > OPEN_METEO_KEEP_S:
            return None
        rows = [r for r in om[1] if r[1] is not None]
        for a, b in zip(rows, rows[1:]):
            if a[0] <= t <= b[0]:
                f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
                lin = lambda i: (a[i] + (b[i] - a[i]) * f if len(a) > i and len(b) > i and a[i] is not None
                                 and b[i] is not None else None)
                return lin(1), lin(2), (b[3] if len(b) > 3 else None)
        return None

    async def _ensure_climate(self) -> None:
        """How often each daily mean outdoor temperature occurs here (history/climate.py): loaded from the store, fetched
        when missing, a year old or the location changed; a failure is retried a day later. Never blocks the plan
        for long (the forecast timeout) and never fails it."""
        now = _time.time()
        if self._clim_loaded is False:
            self._clim_loaded = True
            try:
                self._clim = await self.coord._clim_store.async_load() or None
            except Exception:  # noqa: BLE001 - a broken store only means fetching it again
                self._clim = None
        lat, lon = getattr(self.hass.config, "latitude", None), getattr(self.hass.config, "longitude", None)
        if lat is None or lon is None:
            return
        loc = climate.location(lat, lon)
        c = self._clim
        if c and c.get("loc") == loc and now - float(c.get("fetched", 0)) < climate.REFRESH_S:
            return
        if now - self._clim_tried < climate.RETRY_S:
            return
        self._clim_tried = now
        try:
            get = self._http_get()
            async with get(climate.URL, params=climate.query(lat, lon)) as r:
                r.raise_for_status()
                res = climate.parse(await r.json())
        except Exception as err:  # noqa: BLE001 - the graphs only lose their climate line
            _LOGGER.warning("Climate (Open-Meteo archive) failed: %s", err)
            return
        if not res:
            return
        self._clim = {**res, "loc": loc, "fetched": now}
        self.coord._clim_store.async_delay_save(lambda: self._clim, 1)
        _LOGGER.info("Climate fetched: %s years of daily mean temperatures", res["years"])

    def _humidity_now(self) -> float | None:
        """Outdoor relative humidity now: the humidity source, else the weather entity's attribute."""
        v = _float(self.hass, self.coord.sources.get(SRC_HUMIDITY))
        if v is None:
            wst = self.hass.states.get(self.coord.sources.get(SRC_WEATHER) or "")
            try:
                v = float(wst.attributes.get("humidity")) if wst and wst.attributes.get("humidity") is not None else None
            except (TypeError, ValueError):
                v = None
        return v

    async def _weather(self):
        """(hourly forecast, current (temperature, wind km/h, None)), or None without any outdoor
        temperature (then plan_message says why). Open-Meteo for the home location (the one weather source since
        step 7); the weather entity when it fails, or without a home location."""
        src, hass = self.coord.sources, self.hass
        cfg = getattr(hass, "config", None)
        located = getattr(cfg, "latitude", None) is not None and getattr(cfg, "longitude", None) is not None
        om = await self._open_meteo() if located else None
        if om is not None:
            self._weather_fallback = None
            fc, cur = om
            if cur[0] is None:
                first = next(x for x in fc if x[1] is not None)
                cur = (first[1], first[2], None, first[4] if len(first) > 4 else None)
            rh_src = _float(self.hass, self.coord.sources.get(SRC_HUMIDITY))
            if rh_src is not None:                       # the measured humidity now (the forecast takes over after)
                cur = (*cur[:3], rh_src)
            return fc, cur
        wid = src[SRC_WEATHER]
        try:
            resp = await hass.services.async_call("weather", "get_forecasts", {"entity_id": wid, "type": "hourly"},
                                                  blocking=True, return_response=True)
            items = ((resp or {}).get(wid) or {}).get("forecast") or []
        except Exception as err:  # noqa: BLE001 - plan with current weather instead
            _LOGGER.warning("Hourly forecast from %s failed: %s", wid, err)
            items = []
        wst = hass.states.get(wid)
        wattr = dict(wst.attributes) if wst else {}
        unit = wattr.get("wind_speed_unit")
        fc = parse_forecast(items, unit)
        cw = wattr.get("wind_speed")
        t_cur = wattr.get("temperature")
        self._weather_fallback = None
        if not fc and t_cur is None:                   # weather fully unavailable: use an outdoor sensor
            for key in (SRC_OUTDOOR, SRC_OUT_HP):
                t_cur = _float(hass, src.get(key))
                if t_cur is not None:
                    self._weather_fallback = f"no weather: outdoor from {src.get(key)}, held flat"
                    break
            if t_cur is None:
                self.coord.plan_message = "no outdoor temperature: weather and outdoor sensors unavailable"
                return None
        elif not fc:
            self._weather_fallback = "no hourly forecast: current weather held flat"
        if located and self._weather_fallback is None:
            self._weather_fallback = f"Open-Meteo unavailable: forecast from {wid}"
        rh_now = self._humidity_now()                   # the humidity source, else the weather entity's
        current = (t_cur,
                   None if cw is None else float(cw) * WIND_TO_KMH.get(unit or "km/h", 1.0), None, rh_now)
        return fc, current
