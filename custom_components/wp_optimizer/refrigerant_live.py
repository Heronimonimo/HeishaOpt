"""Coordinator mixin: the refrigerant model (cycle_model.py) in the integration, in shadow mode: fitted weekly on all
valid history (the machine hardly changes: refrigerant_fit), compared live with the measured electricity and heat,
reported with its envelope (the range it was fitted on). It does not steer or plan yet."""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, timedelta, timezone

from homeassistant.util import dt as dt_util

from . import cycle_model as RF
from . import refrigerant_fit as RFIT
from .const import (SRC_ELEC, SRC_FAN, SRC_FREQ, SRC_HEAT, SRC_HP_PRESSURE, SRC_HUMIDITY, SRC_INLET, SRC_IRR, SRC_OUTDOOR,
                    SRC_OUTLET, SRC_PUMP, SRC_WIND)
from .measured_history import correct_rows, fetch_refrigerant_rows, pump_kw, seed_from_rows
from .model import local_air
from .util import _float

_LOGGER = logging.getLogger(__name__)
REFIT_S = 7 * 86400          # the refrigerant model is refitted weekly (warm start)
HISTORY_START = datetime(2023, 1, 1, tzinfo=timezone.utc)   # all valid history (the recorder's long-term statistics)
MIN_ROWS = 200               # steady hours needed for a fit
SAMPLE_ROWS = 480            # rows the fit uses, spread over outdoor-temperature bands
PARAMS_FREE = lambda k: RF.PARAMS[k][1] < RF.PARAMS[k][2]   # fitted, not pinned
TRACK_S = 3600               # the live comparison's window
NEEDED = (SRC_FREQ, SRC_ELEC, SRC_HEAT, SRC_OUTLET, SRC_INLET, SRC_PUMP, SRC_HP_PRESSURE)
TABLE_WEIGHT = 0.2           # the service manual's warm full-load points as a light anchor ...
TABLE_BAND = None            # ... not a band: with the water side's outdoor loss free (kwl) the anchor fits best: power for
                             # heat mean 7.6 %, worst 9.1 % over five held-out weeks (±10 % band 8.4 / 9.6; the table route
                             # 8.8 / 10.3); heat at Hz 6.3 % (band 5.8, table route 7.4). A band pins the loss at 0.
RESET_ON_SETUP = ("water_side_loss_kw_per_k",)    # at a setup change these start at their default (water_side_loss_kw_per_k, formerly kwl, was pinned at 0 before version 3)
MODEL_VERSION = 5            # a change in the fit's setup: refit at the next start


class RefrigerantMixin:
    refrig_params: dict | None = None
    refrig_fit_at: float | None = None
    refrig_note: str = "not fitted yet"
    refrig_env: dict | None = None
    refrig_score: dict | None = None

    def _refrig_init(self) -> None:
        self._refrig_track: list[tuple[float, float, float, float | None, float | None]] = []
        self._refrig_busy = False
        self._refrig_version = MODEL_VERSION

    def refrig_stored(self) -> dict | None:
        return {"params": self.refrig_params, "at": self.refrig_fit_at, "env": self.refrig_env, "score": self.refrig_score,
                "note": self.refrig_note, "version": self._refrig_version}   # the setup the stored parameters were fitted with

    def refrig_load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        self._refrig_version = data.get("version", 1)
        p = data.get("params")
        p = RF.from_legacy(p) if isinstance(p, dict) else None   # stored with the short names before 0.28
        if p is not None and all(k in p for k in RF.PARAMS if PARAMS_FREE(k) and k not in RF.OPTIONAL_PARAMS):
            self.refrig_params = {**RF.defaults(), **p}      # parameters added later (pinned) take their default
        self.refrig_fit_at = data.get("at")
        self.refrig_env = data.get("env")
        self.refrig_score = data.get("score")
        self.refrig_note = data.get("note") or self.refrig_note

    def _local_air_fn(self):
        p = self.params()
        return lambda irr, wind: local_air(p, irr, wind)

    async def async_fit_refrigerant(self, force: bool = False) -> None:
        """Fit the refrigerant model on all valid history (weekly, or when forced), in the executor."""
        if not self.settings.get("refrigerant_shadow"):
            return                                     # off: refrig_info says so; the stored model stays
        changed = getattr(self, "_refrig_version", MODEL_VERSION) != MODEL_VERSION
        if changed or not self.refrig_params:
            force = True                               # the fit's setup changed, or no model stored: refit now
        if self._refrig_busy or (not force and self.refrig_fit_at and _time.time() - self.refrig_fit_at < REFIT_S):
            return
        missing = [k for k in NEEDED if not self.sources.get(k)]
        if missing:
            self.refrig_note = "needs " + ", ".join(missing)
            return
        self._refrig_busy = True
        try:
            end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
            rows = await fetch_refrigerant_rows(self.hass, self.sources, HISTORY_START, end)
            seed_from_rows(self.flow_zero, rows)
            if self.settings.get("correct_water_temps"):
                self.watercal.correct_rows(rows)           # the true water temperatures (measured_history.WaterCal)
            steady = RFIT.steady_rows(rows, self._local_air_fn())
            n_corr = correct_rows(steady, self.flow_zero)
            if len(steady) < MIN_ROWS:
                self.refrig_note = f"{len(steady)} steady heating hours, {MIN_ROWS} needed"
                return
            sample = RFIT.sample_rows(steady, SAMPLE_ROWS)
            t0 = _time.time()
            self.resolve_table()
            key = getattr(self, "table_key", None)
            table = RFIT.table_points((key,)) if key else []
            start = dict(self.refrig_params) if self.refrig_params else None
            if changed and start:                      # parameters new in this setup start at their default, not the old pin
                for k in RESET_ON_SETUP:
                    start[k] = RF.PARAMS[k][0]
            p, cost = await self.hass.async_add_executor_job(
                lambda: RFIT.fit(sample, start, 30, table=table, table_weight=TABLE_WEIGHT if table else 0.0,
                                 table_band=TABLE_BAND))
            score = await self.hass.async_add_executor_job(RFIT.score, p, sample)
            self.refrig_params = {k: v for k, v in p.items() if k in RF.PARAMS}
            self.refrig_env = {k: [round(a, 1), round(b, 1)] for k, (a, b) in RF.envelope(steady).items()}
            self.refrig_score = {k: round(v, 4) if isinstance(v, float) else v for k, v in score.items()}
            self.refrig_fit_at = _time.time()
            self._refrig_version = MODEL_VERSION
            years = sorted({datetime.fromtimestamp(r["ts"], timezone.utc).year for r in steady})
            self.refrig_note = (f"fitted on {len(sample)} of {len(steady)} steady heating hours ({years[0]}-{years[-1]})"
                                f"{f', service table {key} ({len(table)} points)' + (f' as a ±{TABLE_BAND:.0%} band' if TABLE_BAND else ' as a light anchor') if table else ''}, "
                                f"flow corrected in {n_corr}; power error {score['power_rms'] * 1000:.0f} W rms, "
                                f"heat {score['heat_rms']:.2f} kW rms; {_time.time() - t0:.0f} s")
            self._store.async_delay_save(self._stored, 5)
        except Exception as err:  # noqa: BLE001 - shadow model: never break the integration
            _LOGGER.warning("Refrigerant model fit failed: %s", err)
            self.refrig_note = f"fit failed: {err}"
        finally:
            self._refrig_busy = False

    def refrig_now(self, now: float, running: bool) -> dict | None:
        """The model at this moment's operating point vs the measurement (running only)."""
        p, src, hass = self.refrig_params, self.sources, self.hass
        if not p or not running or not self.settings.get("refrigerant_shadow"):
            return None
        hz, t_ret, lpm = _float(hass, src.get(SRC_FREQ)), _float(hass, src.get(SRC_INLET)), self.flow_lpm(now)
        if t_ret is not None:
            t_ret -= self.water_off(now)                   # the true return (measured_history.WaterCal)
        out = _float(hass, src.get(SRC_OUTDOOR))
        if hz is None or hz < 15 or t_ret is None or not lpm or lpm < 5 or out is None:
            return None
        air = out + local_air(self.params(), _float(hass, src.get(SRC_IRR)), _float(hass, src.get(SRC_WIND)))
        rh, fan = _float(hass, src.get(SRC_HUMIDITY)), _float(hass, src.get(SRC_FAN))
        try:
            pt = RF.heating(p, hz, t_ret, lpm, air, rh, fan if fan and fan > 100 else None)
        except (ValueError, OverflowError, ZeroDivisionError):
            return None
        pw = pt.power_kw + pump_kw(lpm)
        env = self.refrig_env or {}
        return {"power_kw": round(pw, 3), "heat_kw": round(pt.heat_kw, 3), "cop": round(pt.heat_kw / pw, 2) if pw > 0 else None,
                "outlet": round(pt.outlet, 2), "t_cond": round(pt.t_cond, 1), "t_evap": round(pt.t_evap, 1),
                "t_discharge": round(pt.t_dis, 1), "inside_envelope": RF.inside(env, f=hz, out=air, inlet=t_ret, lpm=lpm, rh=rh)}

    def refrig_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Keep an hour of model-vs-measured pairs for the shadow sensor. Switched on without a model (just switched on,
        or none stored): fit it now, at most once an hour, not only with the next daily fit."""
        if (self.settings.get("refrigerant_shadow") and not self.refrig_params and not self._refrig_busy
                and now - getattr(self, "_refrig_try_at", 0.0) > 3600):
            self._refrig_try_at = now
            self.hass.async_create_task(self.async_fit_refrigerant(force=True))
        m = self.refrig_now(now, running)
        self._refrig_track = [t for t in self._refrig_track if now - t[0] < TRACK_S]
        if m and elec_kw is not None:
            self._refrig_track.append((now, m["power_kw"], elec_kw, m["heat_kw"], heat_kw))

    def refrig_info(self) -> dict:
        now = _time.time()
        tr = [t for t in self._refrig_track if now - t[0] < TRACK_S]
        on = bool(self.settings.get("refrigerant_shadow"))
        info = {"status": self.refrig_note if on else "off (experimental: switch *Refrigerant model* on to fit and compare it)",
                "fitted_at": dt_util.utc_from_timestamp(self.refrig_fit_at).isoformat()
                if self.refrig_fit_at else None, "envelope": self.refrig_env, "fit_score": self.refrig_score,
                "flow_sensor": self.flow_zero.info(now), "now": self.refrig_now(now, bool(getattr(self, "_was_running", False)))}
        if tr:
            n = len(tr)
            info["last_hour"] = {"samples": n,
                                 "power_model_kw": round(sum(t[1] for t in tr) / n, 3), "power_measured_kw": round(sum(t[2] for t in tr) / n, 3)}
            hq = [t for t in tr if t[4] is not None]
            if hq:
                info["last_hour"].update(heat_model_kw=round(sum(t[3] for t in hq) / len(hq), 3),
                                         heat_measured_kw=round(sum(t[4] for t in hq) / len(hq), 3))
        if self.refrig_params:
            info["params"] = {k: round(v, 5) for k, v in self.refrig_params.items() if RF.PARAMS[k][1] < RF.PARAMS[k][2]}
        return info
