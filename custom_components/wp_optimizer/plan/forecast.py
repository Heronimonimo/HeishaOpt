"""Forecasts for the plan: the hourly weather (Open-Meteo, the only weather source since 2026.12) and the day-ahead
price forecast. A part of WpoCoordinator (coordinator.py, part.py).

When Open-Meteo cannot be reached the plan keeps using the last forecast fetched (stored, so it also survives a
restart) while it still covers the planning horizon; after that the heat pump's own outdoor reading (HeishaMon
TOP14) is held flat, the health sensor says so and the repair issue *No weather forecast* is raised."""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime

from homeassistant.util import dt as dt_util

from ..history import climate
from . import open_meteo
from . import price_forecast
from . import tariff
from ..config import CFG
from ..const import DOMAIN, SRC_OUT_HP
from ..ha import currency as CUR
from ..ha.states import _float
from ..models.units import PRICE_SLOT_S
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_FC = CFG["forecast"]
MIN_FETCH_S = _FC["min_fetch_s"]            # external forecasts are fetched at every plan, at most once a minute
HTTP_TIMEOUT_S = _FC["http_timeout_s"]
PRICE_FC_KEEP_S = _FC["price_keep_h"] * 3600  # the last price forecast is used this long when the site is unreachable
PRICE_FC_FETCH_S = _FC["price_fetch_h"] * 3600   # the price forecast is fetched again after this long ...
PRICE_FC_RETRY_S = _FC["price_retry_s"]          # ... and after a failure (also of the exchange rate) after this long
RATE_FETCH_S = _FC["rate_fetch_h"] * 3600        # the exchange rate is fetched again after this long ...
RATE_KEEP_S = _FC["rate_keep_d"] * 86400         # ... and the last one used this long
SKY_KEEP_S = _FC["sky_keep_h"] * 3600      # the weather of each hour for the panel's drawing is kept this long
NO_FORECAST_ISSUE = "no_weather_forecast"  # repair issue: Open-Meteo unreachable and its last forecast used up
NO_PRICES_ISSUE = "no_market_prices"        # repair issue: no new prices from EpexPredictor for a day


class Forecast(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self._weather_fallback: str | None = None
        self._pfc: tuple | None = None                # (fetched ts, prices in €, zone, the published ones' end), stored
        self._issues: set[str] = set()                # the repair issues shown
        self._pfc_try: dict = {}                      # zone: the last try
        self._rates: tuple | None = None              # (fetched ts, {currency: per €})
        self._rates_try = 0.0
        self._om: tuple | None = None                 # (fetched ts, forecast, current) from Open-Meteo, stored
        # days per year per daily mean °C (history/climate.py), stored
        self._clim: dict | None = None
        self._clim_loaded = False
        self._clim_tried = 0.0

    def _http_get(self):
        """GET with Home Assistant's shared session and the forecast timeout, for both fetchers (each keeps its
        own cache and fallback). aiohttp is imported here, on first use, as before: not needed outside HA."""
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        return lambda url, **kw: async_get_clientsession(self.hass).get(
            url, **kw, timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_S))

    async def _price_forecast(self) -> tuple[list | None, str | None]:
        """(EpexPredictor's prices in Home Assistant's currency without taxes, None) or (None, why not). Fetched every
        PRICE_FC_FETCH_S (one person's free server: fair use), after a failure, or while tomorrow's published prices
        are not in yet, again after PRICE_FC_RETRY_S. The last fetch extends a price sensor up to PRICE_FC_KEEP_S; as
        the price source itself (market_prices) it is stored and used however old it is. An answer with older prices
        than the kept ones is not taken (price_forecast.better)."""
        market, zone = tariff.from_market(self.settings), self._zone()
        if zone is None:
            return None, "price forecast needs a price zone (Reconfigure)"
        now, kept = _time.time(), self._pfc if self._pfc and self._pfc[2] == zone else None
        local = datetime.fromtimestamp(now, dt_util.get_default_time_zone())
        if ((kept is None or now - kept[0] >= PRICE_FC_FETCH_S or (market and price_forecast.due(kept[3], local)))
            and now - self._pfc_try.get(zone, 0.0) >= PRICE_FC_RETRY_S):
            self._pfc_try[zone] = now
            try:
                async with self._http_get()(price_forecast.URL, params=price_forecast.query(zone, local)) as r:
                    r.raise_for_status()
                    fc, known_end = price_forecast.parse(await r.json(content_type=None))
                known_end = min(known_end, price_forecast.newest_end(local))
                if fc and (kept is None or price_forecast.better(fc, known_end, kept[1], kept[3], now)):
                    self._pfc = kept = (now, fc, zone, known_end)
                    self._px_save()
                else:
                    _LOGGER.info("EpexPredictor gave no or older prices: the last ones are kept")
            except Exception as err:  # noqa: BLE001 - plan on the last forecast, else up to the last known price
                _LOGGER.warning("EpexPredictor's prices failed: %s", err)
        rate = await self._euro_rate(now)
        old = kept is None or now - kept[0] >= PRICE_FC_KEEP_S
        self._issue(NO_PRICES_ISSUE, market and (old or price_forecast.behind(kept[3], local)))
        if kept is None or rate is None or (old and not market):
            return None, "price forecast unavailable"
        return self._in_currency(kept[1], rate), None

    def _zone(self) -> str | None:
        cfg = self.hass.config
        return price_forecast.zone_for(self.settings.get("price_zone"), getattr(cfg, "country", None),
                                       str(getattr(cfg, "time_zone", None) or ""))

    @staticmethod
    def _in_currency(prices: list, rate: float) -> list:
        return prices if rate == 1.0 else [(s, e, v * rate) for s, e, v in prices]

    async def market_prices(self) -> tuple[list, float]:
        """The dynamic prices without a price sensor (tariff.from_market): (the prices, the end of the published ones:
        EpexPredictor's forecast follows them, and past that an estimate); ([], 0) when none could ever be fetched."""
        await self._price_forecast()
        return self.market_now()

    def market_now(self) -> tuple[list, float]:
        """market_prices as fetched last, without fetching."""
        cur = CUR.code(self.hass)
        rate = 1.0 if cur == "EUR" else self._rates[1].get(cur) if self._rates else None
        if not self._pfc or rate is None or self._pfc[2] != self._zone():      # (the zone was changed: other prices)
            return [], 0.0
        now = _time.time()
        prices = price_forecast.fill(self._in_currency(self._pfc[1], rate), now, now + self._horizon_s() + 3600,
                                     dt_util.get_default_time_zone())
        return price_forecast.hourly(prices) if self.settings.get("price_hourly") else prices, self._pfc[3]

    def _px_save(self) -> None:
        store = getattr(self.coord, "_px_store", None)
        if store is not None:                              # kept over a restart without internet
            store.async_delay_save(lambda: {"fetched": self._pfc[0], "zone": self._pfc[2], "known_end": self._pfc[3],
                                            "prices": [[a, v] for a, _, v in self._pfc[1]], "rates": self._rates}, 60)

    def px_load(self, data) -> None:
        """The stored last prices (coordinator.async_load)."""
        try:
            prices = [(float(a), float(a) + PRICE_SLOT_S, float(v)) for a, v in data["prices"]]
            self._pfc = (float(data["fetched"]), prices, str(data["zone"]), float(data["known_end"]))
            self._rates = (float(data["rates"][0]), dict(data["rates"][1])) if data.get("rates") else None
        except (AttributeError, KeyError, TypeError, ValueError):
            self._pfc = None

    async def _euro_rate(self, now: float) -> float | None:
        """Home Assistant's currency per euro: the European Central Bank's reference rate, fetched once a day and kept
        RATE_KEEP_S; None: not known."""
        cur = CUR.code(self.hass)
        if cur == "EUR":
            return 1.0
        if (not self._rates or now - self._rates[0] >= RATE_FETCH_S) and now - self._rates_try >= PRICE_FC_RETRY_S:
            self._rates_try = now
            try:
                async with self._http_get()(price_forecast.RATES_URL) as r:
                    r.raise_for_status()
                    rates = price_forecast.parse_rates(await r.text())
                if rates:
                    self._rates = (now, rates)
            except Exception as err:  # noqa: BLE001 - the last rates, else no price forecast
                _LOGGER.warning("Exchange rate failed: %s", err)
        return self._rates[1].get(cur) if self._rates and now - self._rates[0] < RATE_KEEP_S else None

    def _horizon_s(self) -> float:
        return float((getattr(self.coord, "settings", None) or {}).get("horizon_h", 48)) * 3600

    def _om_covers(self, now: float) -> bool:
        """The last Open-Meteo forecast (fetched or stored) still reaches the planning horizon from now."""
        om = self._om
        if not om:
            return False
        end = max((x[0] for x in om[1] if x[1] is not None), default=0.0)
        return end >= now + self._horizon_s()

    async def _open_meteo(self) -> tuple | None:
        """(forecast, current) from Open-Meteo, fetched at every plan and stored; on failure the last one while it still
        covers the planning horizon (_om_covers), then None."""
        now = _time.time()
        if self._om and now - self._om[0] < MIN_FETCH_S:     # several replans in a row (settings changes)
            return self._om[1], self._om[2]
        try:
            get = self._http_get()
            past = self.coord.wx_hist.past_days(now)
            async with get(open_meteo.URL, params=open_meteo.query(self.hass.config.latitude,
                                                                   self.hass.config.longitude,
                                                                 past)) as r:
                r.raise_for_status()
                data = await r.json()
                fc, cur = open_meteo.parse(data)
            self.sky_add(open_meteo.parse_sky(data), now)
            if self.coord.wx_hist.add(fc, now):                # the local weather history (history/weather_history.py)
                self.coord._wx_store.async_delay_save(self.coord.wx_hist.to_list, 60)
        except Exception as err:  # noqa: BLE001 - plan on the last forecast, then the heat pump's outdoor reading
            _LOGGER.warning("Open-Meteo forecast failed: %s", err)
            return self._om_kept(now)
        if not any(x[1] is not None for x in fc):
            return self._om_kept(now)
        self._om = (now, fc, cur)
        store = getattr(self.coord, "_om_store", None)
        if store is not None:                              # kept over a restart (the fallback above): the hours ahead
            store.async_delay_save(lambda: {"fetched": self._om[0], "current": list(self._om[2]),
                                            "forecast": [list(x) for x in self._om[1] if x[0] >= self._om[0] - 3600],
                                            "sky": {str(k): v for k, v in self.sky.items()}}, 60)
        return fc, cur

    def _om_kept(self, now: float) -> tuple | None:
        """The last forecast, its 'current' taken from the forecast at now, while it covers the horizon."""
        if not self._om_covers(now):
            return None
        t = self.om_now(now)
        cur = (t[0], t[1], None, self.rh_now(now)) if t else self._om[2]
        return self._om[1], cur

    def sky_add(self, sky: dict, now: float) -> None:
        """The weather of each hour for the panel's drawing (open_meteo.parse_sky), merged with the earlier fetches (the
        measured hours of the last day are no longer in a fetch without past days), kept SKY_KEEP_S."""
        cur = getattr(self, "sky", None) or {}
        cur.update(sky)
        self.sky = {k: v for k, v in cur.items() if k >= now - SKY_KEEP_S}

    def sky_at(self, t: float) -> dict | None:
        """The weather of the hour that holds t (sky_add), None when not known."""
        return (getattr(self, "sky", None) or {}).get(int(t // 3600 * 3600))

    def om_load(self, data) -> None:
        """The stored last forecast (coordinator.async_load)."""
        try:
            self.sky = {int(k): v for k, v in (data.get("sky") or {}).items() if isinstance(v, dict)}
        except (AttributeError, TypeError, ValueError):
            self.sky = {}
        try:
            self._om = (float(data["fetched"]), [tuple(x) for x in data["forecast"]], tuple(data["current"]))
        except (KeyError, TypeError, ValueError):
            self._om = None

    def om_now(self, t: float) -> tuple | None:
        """Open-Meteo's weather at time t from the last forecast (fetched or stored): (temperature, wind km/h,
        radiation W/m²), each None where missing; temperature and wind linear between the hours (instantaneous at the
        hour), radiation the mean of the hour that holds t (stamped at its end), as the fits read the history
        (weather_history.apply). None without a forecast or outside it."""
        om = getattr(self, "_om", None)
        if not om:
            return None
        rows = [r for r in om[1] if r[1] is not None]
        for a, b in zip(rows, rows[1:]):
            if a[0] <= t <= b[0]:
                f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
                lin = lambda i: (a[i] + (b[i] - a[i]) * f if len(a) > i and len(b) > i and a[i] is not None
                                 and b[i] is not None else None)
                return lin(1), lin(2), (b[3] if len(b) > 3 else None)
        return None

    def rh_now(self, t: float) -> float | None:
        """Open-Meteo's relative humidity (%) of the forecast hour nearest t (within 2 h), else None."""
        om = getattr(self, "_om", None)
        rows = [r for r in (om[1] if om else []) if len(r) > 4 and r[4] is not None and abs(r[0] - t) <= 7200]
        return min(rows, key=lambda r: abs(r[0] - t))[4] if rows else None

    async def _ensure_climate(self) -> None:
        """How often each daily mean outdoor temperature occurs here (history/climate.py): loaded from the store,
        fetched when missing, a year old or the location changed; a failure is retried a day later. Never blocks the
        plan for long (the forecast timeout) and never fails it."""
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

    def _no_forecast_issue(self, on: bool) -> None:
        """The repair issue *No weather forecast* while the plan holds the heat pump's outdoor reading flat."""
        self._issue(NO_FORECAST_ISSUE, on)

    def clear_issues(self) -> None:
        """At an unload: the next start doesn't know the repair issues of this one, and shows them again if still true."""
        for key in tuple(self._issues):
            self._issue(key, False)

    def _issue(self, key: str, on: bool) -> None:
        if on == (key in self._issues):
            return
        (self._issues.add if on else self._issues.discard)(key)
        try:
            from homeassistant.helpers import issue_registry as ir
        except ImportError:                                  # tests without Home Assistant
            return
        if on:
            ir.async_create_issue(self.hass, DOMAIN, key, is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key=key,
                                  learn_more_url="https://heronimonimo.github.io/HeishaOpt/troubleshooting/")
        else:
            ir.async_delete_issue(self.hass, DOMAIN, key)

    async def _weather(self):
        """(hourly forecast, current (temperature, wind km/h, None, humidity %)), or None without any outdoor
        temperature (then plan_message says why). Open-Meteo for the home location; while it cannot be reached its
        last forecast as long as that covers the horizon; then the heat pump's outdoor reading held flat."""
        src, hass = self.coord.sources, self.hass
        cfg = getattr(hass, "config", None)
        located = getattr(cfg, "latitude", None) is not None and getattr(cfg, "longitude", None) is not None
        now = _time.time()
        om = await self._open_meteo() if located else self._om_kept(now)   # no location: only a stored forecast
        if om is not None:
            fc, cur = om
            fetched = self._om[0] if self._om else now
            self._weather_fallback = (None if now - fetched < MIN_FETCH_S * 2 else
                                      f"Open-Meteo unreachable: planning on its forecast of "
                                      f"{_time.strftime('%Y-%m-%d %H:%M', _time.localtime(fetched))}")
            self._no_forecast_issue(False)
            if cur[0] is None:
                first = next(x for x in fc if x[1] is not None)
                cur = (first[1], first[2], None, first[4] if len(first) > 4 else None)
            return fc, cur
        t_cur = _float(hass, src.get(SRC_OUT_HP))
        if t_cur is None:
            self._weather_fallback = "no weather forecast and no outdoor reading"
            self.coord.plan_message = ("no outdoor temperature: Open-Meteo unreachable" if located else
                                       "no outdoor temperature: set the home location in Home Assistant") + \
                " and the heat pump's outdoor sensor unavailable"
            self._no_forecast_issue(located)
            return None
        self._weather_fallback = (f"no weather forecast: outdoor from {src.get(SRC_OUT_HP)}, held flat" if located else
                                  f"no home location in Home Assistant: outdoor from {src.get(SRC_OUT_HP)}, held flat")
        self._no_forecast_issue(located)
        return [], (t_cur, None, None, None)
