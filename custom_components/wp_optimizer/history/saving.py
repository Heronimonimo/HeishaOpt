"""Measured saving: what HeishaOpt saved on each past day against a plain thermostat on the same day.

The baseline (GLOSSARY: *Measured saving*, *Plain-thermostat baseline*; docs/how-it-works.md) is simulated on the
actual day with the House model and the Water loop model in force, the day's measured weather (outdoor temperature,
wind, sun) and the day's all-in prices:
- a weather-compensated heating curve without optimisation: the water temperature that holds the comfort reference
  (the soft minimum of the comfort band, night reduction included; the plan's own end and its thermostat
  comparison use the same reference) in steady state at the outdoor temperature, with the house's typical wind and
  its internal heat gains but without sun (a curve does not see the sun; the emitters give less when the room warms),
  plus a room influence of ROOM_INFLUENCE K of water per K the room is below the reference;
- the same room-temperature limits: off at or above the soft maximum of the comfort band;
- the heat pump's own limits: the maximum output at the outdoor temperature, below the minimum output on/off at the
  minimum output, the same COP (model, Frequency limits, reference tables) as the plan;
- it starts from the measured room temperature at midnight;
- hot water (ADR-0012 stage 3), only with a ready Tank model and the tank temperature in the rows: the heat pump's own
  reheat, from the measured tank at midnight: a Tank run starts when the tank falls the reheat delta (TOP22) below the
  Normal tank target and heats it to the target, with the learned run's heat and electricity at that outdoor
  temperature (else the fitted model's COP), at that step's price; the house gets no heat then. The tank falls by the
  model's standing loss and its use profile, scaled so the day's use is the measured day's. Without a Tank model hot
  water is left out of both sides, as before.

The actual side is measured: the heat pump's electricity outside hot-water runs × the all-in price, per 5 minutes
(with the tank: the hot-water runs' electricity too, the larger of the heat pump's electricity and TOP41).
So that a model error does not count as saving, the baseline's electricity is scaled by the day's Model factor:
measured ÷ modelled electricity for the heat that was actually delivered (the same model, minute for minute). The
room's end-of-day difference (measured − baseline) × the thermal mass is valued at the baseline's cost per kWh of
heat and credited to (or charged against) the actual day: heat stored for tomorrow is not a loss. The tank's end-of-day
difference likewise, at the baseline runs' cost per kWh of heat. The Model factor scales the house's baseline only (a
run's electricity is measured).

A day is compared only when it is complete (MIN_COVER of its 5-minute rows with room, outdoor, heat and
electricity; every price known), without the hybrid's second heat source, and with a Model factor within
FACTOR_RANGE; otherwise it is stored with status "missing" and the reason. One day's record is made in
saving_day.py (pure functions); SavingTracker here runs it nightly in the executor and keeps the days (Store), the panel
reads them through `wp_optimizer/panel_data`."""
from __future__ import annotations

from ..config import CFG, setting_default

import bisect
from datetime import date, datetime, time, timedelta
import logging

from ..plan import tariff
from ..const import SRC_PRICE
from ..plan.inputs import effective_price, parse_prices
from ..ha.price_source import price_attributes
from .recorder import FIELDS, HOUSE_HEAT_POWER_ENTITY, fetch_saving_rows
from .saving_day import VERSION, compute_day
from ..models.tank_model import run_mode_key

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = CFG["statistics"]["history_days"]   # days kept
PRICE_KEEP_S = CFG["saving"]["price_keep_s"]   # the price log keeps this much (the night run needs yesterday's)
HOURLY_AT, NIGHTLY_AT = CFG["saving"]["hourly_at"], CFG["saving"]["nightly_at"]
# days back the saving is computed (and a "missing" day tried again): the recorder's 5-minute statistics
RECOMPUTE_DAYS = CFG["saving"]["recompute_days"]
I = {k: n for n, k in enumerate(FIELDS)}


def day_bounds(d: date, tz) -> tuple[float, float]:
    """Local midnight to midnight as unix seconds (23 or 25 h on a clock change)."""
    a = datetime.combine(d, time(0), tz)
    b = datetime.combine(d + timedelta(days=1), time(0), tz)
    return a.timestamp(), b.timestamp()


def price_lookup(prices: list[tuple[float, float, float]]):
    """price(ts) from (start, end, all-in value) intervals; None outside."""
    ps = sorted(prices)

    def at(ts: float) -> float | None:
        lo, hi = 0, len(ps)
        while lo < hi:
            mid = (lo + hi) // 2
            if ps[mid][0] <= ts:
                lo = mid + 1
            else:
                hi = mid
        if lo and ps[lo - 1][0] <= ts < ps[lo - 1][1]:
            return ps[lo - 1][2]
        return None
    return at


def typical_wind(rows: list[list]) -> float:
    w = [r[I["wind"]] for r in rows if r[I["wind"]] is not None]
    return sum(w) / len(w) if w else 0.0


def days_to_compute(stored: dict, today: date) -> list[date]:
    """Local days before today, back to RECOMPUTE_DAYS (the recorder's 5-minute statistics: kept purge_keep_days),
    that are not stored, or stored "missing" (filled when the data arrives)."""
    d = today - timedelta(days=RECOMPUTE_DAYS)
    out = []
    while d < today:
        rec = stored.get(d.isoformat())
        if rec is None or rec.get("status") == "missing":
            out.append(d)
        d += timedelta(days=1)
    return out


def compute_days(p, s, rows: list[list], prices: list, days: list[date], settings: dict, tz,
                 hybrid: bool, air_shift: bool = True, tank: dict | None = None) -> dict[str, dict]:
    """Every day in `days` (the executor job); tank: see compute_day."""
    at, wind_ref, out = price_lookup(prices), typical_wind(rows), {}
    rows = sorted(rows, key=lambda r: r[0])
    ts = [r[0] for r in rows]
    for d in days:
        t0, t1 = day_bounds(d, tz)
        part = rows[bisect.bisect_right(ts, t0):bisect.bisect_right(ts, t1)]
        try:
            out[d.isoformat()] = compute_day(p, s, part, at, t0, t1, settings, tz, wind_ref, hybrid, d.isoformat(),
                                             air_shift, tank)
        except Exception as err:  # noqa: BLE001 - one bad day must not stop the rest
            _LOGGER.warning("Measured saving for %s failed: %s", d, err)
            out[d.isoformat()] = {"date": d.isoformat(), "status": "missing", "version": VERSION,
                                  "reason": f"computation failed: {err}"}
    return out


def price_value(v: float, unit: str | None) -> float:
    """A price sensor's state per kWh (per MWh, ct/kWh, p/kWh and gr/kWh converted; unknown unit: above 5 is €/MWh)."""
    u = (unit or "").lower()
    if "mwh" in u or (not u and abs(v) > 5):
        return v / 1000.0
    # pence, grosze, öre as cents
    if "ct" in u or "cent" in u or u.split("/")[0] in ("p", "pence", "gbx", "gr", "öre", "øre"):
        return v / 100.0
    return v


def summary(days: dict[str, dict]) -> list[dict]:
    """The stored days for the panel, oldest first."""
    return [days[k] for k in sorted(days)][-KEEP_DAYS:]


class SavingTracker:
    """Runs compute_days every night (and once after start-up for the days not stored yet), logs the price list every
    hour so yesterday's prices are known at night, keeps the days in a Store. Reads the coordinator only."""

    def __init__(self, hass, entry, coord) -> None:
        from homeassistant.helpers.storage import Store
        self.hass, self.entry, self.coord = hass, entry, coord
        self.store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.saving")
        self.days: dict[str, dict] = {}
        self.prices: dict[str, list] = {}
        self.updated_at: str | None = None
        self.message = "not run yet"
        self._unsubs: list = []
        self._running = False

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_call_later, async_track_time_change
        data = await self.store.async_load() or {}
        self.days = data.get("days") or {}
        self.prices = data.get("prices") or {}
        self.updated_at = data.get("updated_at")
        self._unsubs.append(async_track_time_change(self.hass, self._on_hour, minute=HOURLY_AT[0], second=HOURLY_AT[1]))
        self._unsubs.append(async_track_time_change(self.hass, self._on_night, hour=NIGHTLY_AT[0],
                                                    minute=NIGHTLY_AT[1], second=NIGHTLY_AT[2]))
        # after start-up: the days not stored
        self._unsubs.append(async_call_later(self.hass, CFG["saving"]["startup_delay_s"], self._on_night))
        self._log_prices()

    def stop(self) -> None:
        for u in self._unsubs:
            try:
                u()
            except Exception:  # noqa: BLE001
                pass
        self._unsubs = []

    def _save(self) -> None:
        self.store.async_delay_save(lambda: {"days": self.days, "prices": self.prices, "updated_at": self.updated_at},
                                    10)

    def _on_hour(self, _now=None) -> None:
        self._log_prices()

    def _tariff_prices(self, start: float, end: float) -> list[tuple[float, float, float]]:
        """A fixed or two-rate tariff's all-in prices (plan/tariff.py) from start to end."""
        from homeassistant.util import dt as dt_util
        st = self.coord.settings
        return [(a, b, effective_price(v, st)) for a, b, v in
                tariff.prices(st, dt_util.get_default_time_zone(), start, end, self.coord.planner.holiday)]

    def _replace_from(self, t: float) -> None:
        """Drop the logged slots from t on (they are logged anew; a 15-minute tariff slot must not outlive an hourly
        price that replaces it, or the reverse)."""
        self.prices = {k: v for k, v in self.prices.items() if float(k) < t}

    def _log_prices(self) -> None:
        try:
            from homeassistant.util import dt as dt_util
            if not tariff.is_dynamic(self.coord.settings):
                # the tariff's prices as they are now, from the last hour on: a later change of the tariff overwrites
                # the coming hours only, so each past day keeps the prices it had
                now = dt_util.now().timestamp()
                new = self._tariff_prices(now - 3600, now + 86400)
                self._replace_from(new[0][0] if new else now)
                for a, b, v in new:
                    self.prices[str(int(a))] = [b, v]
                self.prices = {k: v for k, v in self.prices.items() if float(k) >= now - PRICE_KEEP_S}
                self._save()
                return
            now = dt_util.now()
            if tariff.from_market(self.coord.settings):    # the published prices only, not the forecast after them
                prices, known_end = self.coord.forecast.market_now()
                new = [x for x in prices if x[1] <= known_end]
            else:
                eid = (self.coord.sources or {}).get(SRC_PRICE)
                st = self.hass.states.get(eid) if eid else None
                if st is None:
                    return
                new = parse_prices(price_attributes(self.hass, st), dt_util.get_default_time_zone(), now)
            if new:                                   # slots of another layout (a tariff's) from there on are replaced
                self._replace_from(min(x[0] for x in new))
            for s, e, v in new:
                if s >= now.timestamp() - PRICE_KEEP_S:
                    self.prices[str(int(s))] = [e, effective_price(v, self.coord.settings)]
            cut = now.timestamp() - PRICE_KEEP_S
            self.prices = {k: v for k, v in self.prices.items() if float(k) >= cut}
            self._save()
        except Exception as err:  # noqa: BLE001 - a price layout we cannot read: the recorder fills in
            _LOGGER.debug("Measured saving: price log failed: %s", err)

    async def _on_night(self, _now=None) -> None:
        if self._running:
            return
        self._running = True
        try:
            await self.async_run()
        except Exception as err:  # noqa: BLE001 - never disturb the integration
            self.message = f"failed: {err}"
            _LOGGER.warning("Measured saving failed: %s", err)
        finally:
            self._running = False

    async def _recorder_prices(self, start: float, end: float) -> list[tuple[float, float, float]]:
        """Hourly means of the price sensor from the recorder's long-term statistics (all-in, €/kWh); with a fixed or
        two-rate tariff its prices."""
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period
        from homeassistant.util import dt as dt_util
        if not tariff.is_dynamic(self.coord.settings):    # older than the log: the tariff as it is set now
            return self._tariff_prices(start, end)
        eid = (self.coord.sources or {}).get(SRC_PRICE)
        if not eid:
            return []
        st = self.hass.states.get(eid)
        unit = st.attributes.get("unit_of_measurement") if st else None
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end),
            {eid}, "hour", None, {"mean"})
        out = []
        for row in stats.get(eid, []):
            s = row.get("start")
            s = s.timestamp() if hasattr(s, "timestamp") else float(s) / (1000.0 if float(s) > 1e11 else 1.0)
            if row.get("mean") is not None:
                out.append((s, s + 3600, effective_price(price_value(row["mean"], unit), self.coord.settings)))
        return out

    async def async_run(self) -> None:
        from homeassistant.util import dt as dt_util
        c = self.coord
        if getattr(c.local_fit, "fit", None) is None:
            self.message = "waiting for the first House model fit"
            return
        if c.unit_live.unit_model() is None:
            self.message = "no fitted model (Model not supported, or its model not loaded yet)"
            return
        tz, now = dt_util.get_default_time_zone(), dt_util.now()
        todo = days_to_compute(self.days, now.date())
        if not todo:
            self.message = "up to date"
            return
        start, _ = day_bounds(todo[0], tz)
        _, end = day_bounds(todo[-1], tz)
        from datetime import timezone
        rows = await fetch_saving_rows(self.hass, c.sources, datetime.fromtimestamp(start, timezone.utc),
                                       datetime.fromtimestamp(end, timezone.utc), HOUSE_HEAT_POWER_ENTITY,
                                       getattr(c, "wx_hist", None))
        logged = [(float(k), v[0], v[1]) for k, v in self.prices.items()]
        lo = min((x[0] for x in logged), default=end)
        rec = []
        if start < lo:                                # older than the price log: the recorder's statistics
            try:
                rec = await self._recorder_prices(start, min(end, lo))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Measured saving: recorder prices failed: %s", err)
        prices = [x for x in rec if x[0] < lo] + logged
        p, s = c.local_fit.params(), c.planner.opt_settings()
        settings = dict(c.settings)
        hybrid = bool(settings.get("hybrid"))
        # Open-Meteo's temperature (weather_history.apply) gets the local shift; the heat pump's own reading, where
        # the history has no hours, is already at the unit
        own = not getattr(getattr(c, "wx_hist", None), "rows", None)
        # hot water (ADR-0012 stage 3): only with a tank and a ready Tank model (else left out, as before)
        lf, tank = c.local_fit, None
        if getattr(lf, "tank_present", lambda: False)() and getattr(getattr(lf, "tank", None), "ready", False):
            tank = {"model": lf.tank, "target": float(settings.get("tank_target_normal")
                                                   or setting_default("tank_target_normal")),
                    "mode": run_mode_key(c.hot_water.run_mode)}
        res = await self.hass.async_add_executor_job(compute_days, p, s, rows, prices, todo, settings, tz, hybrid,
                                                     not own, tank)
        fit_at = c.local_fit.fit_at.isoformat() if getattr(c.local_fit, "fit_at", None) else None
        for k, v in res.items():
            v["fit_at"] = fit_at
        self.days.update(res)
        if len(self.days) > KEEP_DAYS:
            self.days = {k: self.days[k] for k in sorted(self.days)[-KEEP_DAYS:]}
        self.updated_at = dt_util.utcnow().isoformat()
        ok = sum(1 for v in res.values() if v.get("status") != "missing")
        self.message = f"{len(res)} day(s) computed, {ok} compared"
        self._save()

    def panel(self) -> dict:
        return {"version": VERSION, "updated_at": self.updated_at, "message": self.message,
                "days": summary(self.days)}


def tracker(hass, entry):
    return (hass.data.get("wp_optimizer_saving") or {}).get(entry.entry_id)


async def async_setup_saving(hass, entry) -> SavingTracker | None:
    """Start the tracker for this entry (never raises: the measured saving is an extra)."""
    try:
        coord = entry.runtime_data
        t = SavingTracker(hass, entry, coord)
        await t.async_start()
        hass.data.setdefault("wp_optimizer_saving", {})[entry.entry_id] = t

        def _unload() -> None:                       # must return None: a returned value is taken for a coroutine
            t.stop()
            hass.data.get("wp_optimizer_saving", {}).pop(entry.entry_id, None)
        entry.async_on_unload(_unload)
        return t
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Measured saving not started: %s", err)
        return None
