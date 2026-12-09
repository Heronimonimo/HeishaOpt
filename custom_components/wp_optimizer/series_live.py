"""Coordinator mixin: the fitted model in shadow mode. The cycle model (cycle_model.py) with the one parameter set
fitted off this machine on public monitored units (hardware/fitted_model.yaml, read by hardware_config.py) predicts, the way the plan needs it, the electricity and
the compressor frequency for a given heat, flow temperature, flow and outdoor air. Locally only ONE number is
calibrated: the power level (measured ÷ model), the median over the steady 5-minute periods the recorder keeps
(~10 days), refreshed daily. It steers and plans nothing yet: it is compared live with the measured electricity and
frequency, so its accuracy on this unit can be judged before it is used."""
from __future__ import annotations

import logging
import statistics as S
import time as _time

from homeassistant.util import dt as dt_util

from . import cycle_model as RF
from .hardware_config import FittedModel
from .const import SRC_FREQ, SRC_HEAT, SRC_HUMIDITY, SRC_OUTDOOR, SRC_OUTLET
from .measured_history import HEAT_POWER_ENTITY, fetch_rows_5min_series, pump_kw
from .util import _float

_LOGGER = logging.getLogger(__name__)
CAL_S = 86400                # the level is recalibrated daily (on the recorder's last ~10 days)
CAL_RETRY_S = 3600           # without a calibration: try again at most this often
EVAL_S = 60                  # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = 86400              # the live comparison keeps a day
MIN_ROWS = 30                # steady 5-minute periods needed for a level
PRIOR_N = 10                 # the level is pulled toward 1 as if this many periods had ratio 1 (few periods: cautious)
MAX_ROWS = 600               # periods evaluated per calibration (spread over the window)
LEVEL_RANGE = (0.75, 1.30)   # a level outside this is reported, not used
MIN_HEAT_KW = 0.3
MIN_HZ = 16.0
MAX_HZ_SPREAD = 6.0          # Hz: max − min within a 5-minute period (a start, a stop or a defrost is not steady)
MAX_FLOW_STEP_K = 1.0        # K: the outlet moved at most this from the previous period
BANDS = (0.0, 3.0, 6.0, 9.0)  # °C: the outdoor bands the calibration reports
HZ_SEARCH_MAX = 100.0         # Hz: the frequency search's top (the J compressor stays below ~90; at 130 Hz the cycle
                              # leaves its range in mild weather and the search gave up on ordinary loads)


def power_for_heat(p: dict, q: float, flow_t: float, lpm: float, air: float, rh: float | None) -> tuple[float, float] | None:
    """(kW electricity incl. the pump, Hz) for heat q (kW) at outlet flow_t, flow lpm and outdoor air: the plan's way
    round. None when the unit cannot deliver it or the cycle does not solve."""
    ret = flow_t - q / (RF.CW * max(0.5, lpm))
    try:
        hz = RF.hz_for_heat(p, q, ret, lpm, air, rh, hi=HZ_SEARCH_MAX)
        if hz is None:
            return None
        return RF.heating(p, hz, ret, lpm, air, rh, None).power_kw + pump_kw(lpm), hz
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def steady_periods(rows: list[dict], water_off: float = 0.0) -> list[dict]:
    """The recorder's 5-minute rows where the compressor ran the whole period at a steady frequency, heating the house
    (no hot water, no defrost), with the outlet steady since the previous period."""
    out, prev = [], {}
    for r in rows:
        pf = prev.get("flow")
        prev = r
        f, fmin, fmax = r.get("f"), r.get("fmin"), r.get("fmax")
        q, pel, flow, inlet, lpm, air = r.get("q"), r.get("pel"), r.get("flow"), r.get("inlet"), r.get("lpm"), r.get("out")
        if None in (f, fmin, fmax, q, pel, flow, inlet, lpm, air, pf):
            continue
        if fmin < MIN_HZ or fmax - fmin > MAX_HZ_SPREAD or q < MIN_HEAT_KW or pel < 0.1 or lpm < 5:
            continue
        if (r.get("dhw") or 0.0) > 0.0:
            continue
        if r.get("flow_min") is not None and r["flow_min"] < inlet:      # the outlet fell below the inlet: a defrost
            continue
        if abs(flow - pf) > MAX_FLOW_STEP_K:
            continue
        out.append({"ts": r["ts"], "q": q, "pel": pel, "flow": flow - water_off, "lpm": lpm, "out": air,
                    "rh": r.get("rh"), "f": f})
    return out


def calibrate(p: dict, periods: list[dict]) -> dict:
    """The power level (median measured ÷ model, pulled toward 1 by PRIOR_N) and how well the model does with it."""
    sample = periods[::max(1, len(periods) // MAX_ROWS)]
    ev = []
    for r in sample:
        m = power_for_heat(p, r["q"], r["flow"], r["lpm"], r["out"], r["rh"])
        if m and m[0] > 0:
            ev.append((r, m[0], m[1]))
    n = len(ev)
    if n < MIN_ROWS:
        return {"n": n, "level": None, "note": f"{n} steady 5-minute periods solved, {MIN_ROWS} needed"}
    med = S.median(r["pel"] / pm for r, pm, _ in ev)
    level = (n * med + PRIOR_N) / (n + PRIOR_N)
    err = [100 * (level * pm - r["pel"]) / r["pel"] for r, pm, _ in ev]
    dh = [hz - r["f"] for r, _, hz in ev]
    bands = {}
    for (r, pm, hz), e in zip(ev, err):
        b = next((f"<{x:g}" for x in BANDS if r["out"] < x), f">={BANDS[-1]:g}")
        bands.setdefault(b, []).append((e, hz - r["f"]))
    return {"n": n, "level": round(level, 4), "median_ratio": round(med, 4),
            "abs_err_pct": round(S.median(abs(e) for e in err), 2), "bias_pct": round(S.median(err), 2),
            "hz_bias": round(S.median(dh), 2), "hz_abs": round(S.median(abs(x) for x in dh), 2),
            "by_outdoor": {b: {"n": len(v), "abs_err_pct": round(S.median(abs(e) for e, _ in v), 2),
                               "bias_pct": round(S.median(e for e, _ in v), 2), "hz_bias": round(S.median(h for _, h in v), 2)}
                           for b, v in bands.items() if len(v) >= 10},
            "from": dt_util.utc_from_timestamp(min(r["ts"] for r, _, _ in ev)).isoformat(),
            "to": dt_util.utc_from_timestamp(max(r["ts"] for r, _, _ in ev)).isoformat()}


def _integration_version() -> str:
    import json
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


class SeriesMixin:
    series_cal: dict | None = None
    series_note: str = "not calibrated yet"

    def _series_init(self) -> None:
        self._series_track: list[tuple] = []        # (ts, model kW × level, measured kW, model Hz, measured Hz)
        self._series_busy = False
        self._series_eval_busy = False
        self._series_eval_at = 0.0
        self._series_try_at = 0.0
        self._series_last: dict | None = None

    def fitted_model(self) -> FittedModel:
        """The fitted model and the hardware files, read once (in the executor at the first use: a few small files)."""
        fm = getattr(self, "_fitted_model", None)
        if fm is None:
            fm = self._fitted_model = FittedModel()
            if not fm.ok:
                _LOGGER.warning("Fitted model refused (the reference tables stay in use): %s", "; ".join(fm.problems))
                self._fitted_model_issue(fm)
        return fm

    def _fitted_model_issue(self, fm: FittedModel) -> None:
        """A repair issue for a refused fitted model, with a prefilled GitHub issue (versions and the mismatch only)."""
        try:
            from homeassistant.helpers import issue_registry as ir
            from .const import DOMAIN
            url = fm.issue_url_for(getattr(self, "table_key", None), _integration_version())
            ir.async_create_issue(self.hass, DOMAIN, "fitted_model_refused", is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key="fitted_model_refused",
                                  learn_more_url=url, translation_placeholders={"problems": "; ".join(fm.problems)})
        except Exception as err:  # noqa: BLE001 - a diagnostic: never break the integration
            _LOGGER.debug("Repair issue for the fitted model failed: %s", err)

    def series_spec(self) -> tuple[str, dict] | None:
        return self.fitted_model().for_model(getattr(self, "table_key", None))

    def _series_params(self, spec: dict) -> dict:
        """The fitted parameters of this Model; '_newton': solved to convergence as fitted (per call, cycle_model)."""
        return {**RF.defaults(), **spec["params"], "_newton": bool(spec.get("newton", True))}

    def series_level(self) -> float | None:
        lv = (self.series_cal or {}).get("level")
        return lv if lv is not None and LEVEL_RANGE[0] <= lv <= LEVEL_RANGE[1] else None

    def series_stored(self) -> dict:
        return {"cal": self.series_cal, "note": self.series_note}

    def series_load(self, data: dict | None) -> None:
        if isinstance(data, dict):
            self.series_cal = data.get("cal") if isinstance(data.get("cal"), dict) else None
            self.series_note = data.get("note") or self.series_note

    async def async_calibrate_series(self, force: bool = False) -> None:
        """The local power level from the recorder's 5-minute statistics (daily, or when forced), in the executor."""
        if not self.settings.get("series_shadow") or self._series_busy:
            return
        at = (self.series_cal or {}).get("at") or 0.0
        if not force and _time.time() - at < CAL_S:
            return
        self.resolve_table()
        found = self.series_spec()
        if not found:
            fm = self.fitted_model()
            self.series_note = (f"fitted model refused: {'; '.join(fm.problems)}" if not fm.ok else
                                f"no fitted model for {getattr(self, 'table_key', None) or 'this heat pump (model unknown)'}")
            return
        sid, spec = found
        self._series_busy = True
        try:
            # the integration's own heat power (flow × ΔT with the corrected sensors; negative while defrosting), as the
            # live comparison uses; the flow (and the net heat recorded before the live flow correction) corrected for
            # the flow sensor's zero. HeishaMon's heat only where no net heat was recorded yet (a new installation).
            rows = await fetch_rows_5min_series(self.hass, {**self.sources, SRC_HEAT: HEAT_POWER_ENTITY})
            heat_src = "heat power"
            if sum(1 for r in rows if r.get("q") is not None) < 4 * MIN_ROWS:
                rows = await fetch_rows_5min_series(self.hass, self.sources)
                heat_src = "heishamon"
            else:
                for r in rows:
                    r["q_net"] = True
            # the one correction (measured_history.correct_history_rows): the flow sensor's zero, and the water sensors'
            # offset of each row's own day on outlet, inlet and lowest outlet (before: only the outlet, by today's offset)
            self.correct_history(rows, getattr(self, "flow_corr_since", None))
            periods = steady_periods(rows)
            p = self._series_params(spec)
            res = await self.hass.async_add_executor_job(calibrate, p, periods)
            res.update(series=sid, model=self.table_key, at=_time.time(), periods_steady=len(periods), periods_all=len(rows),
                       heat=heat_src)
            if res.get("level") is not None:
                self.series_cal = res
                self.series_note = (f"series {sid} ({self.table_key}): level {res['level']:.3f} from {res['n']} steady "
                                    f"5-minute periods; {res['abs_err_pct']:.1f} % per period, Hz {res['hz_bias']:+.1f}")
                if not LEVEL_RANGE[0] <= res["level"] <= LEVEL_RANGE[1]:
                    self.series_note += f" (outside {LEVEL_RANGE}: not used, check the meters)"
            else:
                self.series_note = f"series {sid}: {res.get('note')}"
                if self.series_cal:
                    self.series_cal["at"] = _time.time()      # keep the last level, retry tomorrow
            self._store.async_delay_save(self._stored, 5)
        except Exception as err:  # noqa: BLE001 - shadow model: never break the integration
            _LOGGER.warning("Series model calibration failed: %s", err)
            self.series_note = f"calibration failed: {err}"
        finally:
            self._series_busy = False

    def series_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Once a minute while heating steadily: the model's electricity and frequency for the measured heat, outlet,
        flow and outdoor air, against the measured ones (evaluated in the executor)."""
        if not self.settings.get("series_shadow"):
            return
        if not self.series_cal and not self._series_busy and now - self._series_try_at > CAL_RETRY_S:
            self._series_try_at = now
            self.hass.async_create_task(self.async_calibrate_series(force=True))
        self._series_track = [t for t in self._series_track if now - t[0] < TRACK_S]
        if self._series_eval_busy or now - self._series_eval_at < EVAL_S:
            return
        found = self.series_spec()
        hass, src = self.hass, self.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_OUTDOOR))
        lpm = self.flow_lpm(now)
        if (not found or not running or getattr(self, "dhw_now", False) or elec_kw is None or heat_kw is None
                or heat_kw < MIN_HEAT_KW or hz is None or hz < MIN_HZ or flow is None or air is None or not lpm or lpm < 5):
            return
        dfr = getattr(self, "_defrost_state", None)
        if dfr is not None and dfr() is not False:
            return
        self._series_eval_at = now
        self._series_eval_busy = True
        p = self._series_params(found[1])
        args = (p, heat_kw, flow - self.water_off(now), lpm, air, _float(hass, src.get(SRC_HUMIDITY)))
        self.hass.async_create_task(self._series_eval(now, args, elec_kw, hz))

    async def _series_eval(self, now: float, args: tuple, elec_kw: float, hz: float) -> None:
        try:
            m = await self.hass.async_add_executor_job(power_for_heat, *args)
            if m:
                lv = self.series_level() or 1.0
                self._series_last = {"at": dt_util.utc_from_timestamp(now).isoformat(), "power_kw": round(lv * m[0], 3),
                                     "power_unscaled_kw": round(m[0], 3), "power_measured_kw": round(elec_kw, 3),
                                     "hz": round(m[1], 1), "hz_measured": round(hz, 1), "heat_kw": round(args[1], 3),
                                     "flow": round(args[2], 2), "lpm": round(args[3], 1), "outdoor": round(args[4], 1)}
                self._series_track.append((now, lv * m[0], elec_kw, m[1], hz))
        except Exception as err:  # noqa: BLE001 - shadow model: never break the integration
            _LOGGER.debug("Series model evaluation failed: %s", err)
        finally:
            self._series_eval_busy = False

    def _series_stats(self, since: float) -> dict | None:
        tr = [t for t in self._series_track if t[0] >= since]
        if not tr:
            return None
        e = [100 * (t[1] - t[2]) / t[2] for t in tr if t[2] > 0.05]
        dh = [t[3] - t[4] for t in tr]
        return {"minutes": len(tr), "power_model_kwh": round(sum(t[1] for t in tr) / 60, 3),
                "power_measured_kwh": round(sum(t[2] for t in tr) / 60, 3),
                "abs_err_pct": round(S.median(abs(x) for x in e), 2) if e else None,
                "bias_pct": round(S.median(e), 2) if e else None,
                "hz_bias": round(S.median(dh), 2), "hz_abs": round(S.median(abs(x) for x in dh), 2)}

    def series_info(self) -> dict:
        now = _time.time()
        on = bool(self.settings.get("series_shadow"))
        found = self.series_spec()
        fm = self.fitted_model()
        info = {"status": self.series_note if on else "off (switch *Series model* on to calibrate and compare it)",
                "series": found[0] if found else None, "model": getattr(self, "table_key", None),
                "source": found[1]["source"] if found else None,
                "fitted_model": {"in_use": fm.ok, "header": fm.header, "problems": fm.problems or None},
                "level_in_use": self.series_level(), "calibration": self.series_cal,
                "now": self._series_last if self._series_last and now - dt_util.parse_datetime(
                    self._series_last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._series_stats(now - 3600), "last_day": self._series_stats(now - 86400)}
        return info
