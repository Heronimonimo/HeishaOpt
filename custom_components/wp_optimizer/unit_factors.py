"""Coordinator mixin: the Fitted model on this unit, and the three unit factors (GLOSSARY.md, ADR-0003).

The cycle model (cycle_model.py) with the one parameter set fitted off this machine on public monitored units
(hardware/fitted_model.yaml, read by hardware_config.py) is never fitted locally. Locally it is only scaled:

  Unit heat factor     measured heat ÷ model heat at the measured compressor speed (measured heat = model heat × factor:
                       this unit's meter and installation). Each day one Daily value: the median over that day's steady
                       5-minute periods, house and hot-water tank alike (one machine; the model gets each period's own
                       water temperatures and flow; the measured heat is the Heat power, all water); the factor is the median of the last 30 Daily values, from 7 days with enough
                       periods on, used only within 0.75–1.30 (outside: reported, "check your meters"). No prior.
  Unit defrost factor  the defrosts this unit did ÷ the defrosts the series' rate (defrost_plan.rate) predicts for the
                       same running time and weather. Daily values are (counted, expected); the factor is the ratio of
                       the sums over the last 30 days (counts: a median of daily ratios of a few defrosts is too coarse).
  Unit outdoor offset  per hour of the day, the median of (the unit's own outdoor reading − the outdoor temperature the
                       forecast predicts) over the last 30 days; after a jump (a menu change or a moved sensor) only the
                       days since count. Model-free. The plan looks up Frequency limits at forecast + offset.

The Daily values of the two factors carry the fitted model's version; after an update of the fitted model they are
recomputed from the integration's own 5-minute history (measured_history.ModelHistory, 180 days, with the corrected
outlet, inlet and flow), so the factors are valid at once. Days before those fields were kept come from the
recorder's 5-minute statistics (kept ~7-10 days). The live comparison (shadow) of the model's electricity with the
measured one is always on (the *Series model* switch was removed in step 7; internal_settings.series_shadow)."""
from __future__ import annotations

import logging
import statistics as S
import time as _time
from typing import Callable, Iterable

from . import cycle_model as RF
from . import unit_model as UMOD
from . import unitmap as UM
from . import defrost_plan as DP
from .const import SRC_FREQ, SRC_HEAT, SRC_HUMIDITY, SRC_OUTDOOR, SRC_OUTLET
from .hardware_config import FittedModel
from .measured_history import FIELDS as HIST_FIELDS, HEAT_POWER_ENTITY, fetch_rows_5min_series, pump_kw

_LOGGER = logging.getLogger(__name__)

UPDATE_S = 86400             # the Daily values are added once a day (and at once after an update of the fitted model)
RETRY_S = 3600               # without a factor yet: try again at most this often
EVAL_S = 60                  # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = 86400              # the live comparison keeps a day
WINDOW_DAYS = 30             # the factors use the last 30 Daily values
MIN_DAYS = 7                 # ... and exist from 7 days with enough data on
MIN_PERIODS_DAY = 12         # steady 5-minute periods for a day's Unit heat factor value (an hour of steady heating)
MIN_RUN_H_DAY = 1.0          # running hours for a day's Unit defrost factor value
MIN_EXPECTED = 2.0           # expected defrosts over the window before the defrost factor is used
HEAT_GUARD = (0.75, 1.30)    # a Unit heat factor outside this is reported, not used: check the meters
DEFROST_GUARD = (0.2, 5.0)   # the same for the Unit defrost factor
MIN_HEAT_KW = 0.3
MIN_HZ = 16.0
MAX_HZ_STEP = 6.0            # Hz: between two consecutive 5-minute means (a start, a stop or a step is not steady)
MAX_FLOW_STEP_K = 1.0        # K: the outlet moved at most this from the previous period
MIN_LPM = 5.0
SWITCH_SETTLE_S = 600        # s: the live comparison waits this long after the valve switched (house ↔ tank)
RUN_HZ = 10.0                # a 5-minute mean at or above this counts as running (defrost factor)
JUMP_K = 2.0                 # K: two days in a row this far from the period's median: the outdoor offset jumped
MIN_ROWS_HOUR = 6            # 5-minute rows per hour of the day before that hour has its own offset
REBUILD_FACTOR = UM._U["rebuild_factor_change"]   # the grid is rebuilt when the heat factor moved more than this
HZ_SEARCH_MAX = 100.0        # Hz: the frequency search's top (the J compressor stays below ~90)


# ============================================================================================ pure calculations
def history_rows(rows: Iterable[list]) -> list[dict]:
    """The integration's own 5-minute history rows (lists in measured_history.FIELDS order) as dicts."""
    return [dict(zip(HIST_FIELDS, r)) for r in rows]


def _tank(r: dict) -> bool | None:
    """The period's valve: False all on the house, True all on the tank, None switched within it (or unknown)."""
    d = r.get("dhw")
    return None if d is None else (False if d <= 0.0 else (True if d >= 1.0 else None))


def steady_own(rows: list[dict]) -> list[dict]:
    """Steady periods from the own 5-minute history, house or hot-water tank alike (the cycle model is the same
    machine; it gets the period's own water temperatures and flow): the compressor ran this period and the one before
    (both ≥ 16 Hz, within 6 Hz), the valve on the same side all of both (no switch, not the first period after one),
    no defrost in either, heat ≥ 0.3 kW, flow ≥ 5 l/min, the outlet within 1 K of the period before. The heat is the
    Heat power (all water, heat_all); rows from before it was kept: the house heat, house periods only. The water is
    already corrected (sample_water). → {ts, q, f, flow, inlet, lpm, out, rh, tank}"""
    out, prev = [], None
    for r in rows:
        p, prev = prev, r
        if p is None or r["ts"] - p["ts"] > 400:
            continue
        f, pf = r.get("hz"), p.get("hz")
        tank, ptank = _tank(r), _tank(p)
        q = r.get("heat_all") if r.get("heat_all") is not None else (r.get("heat") if tank is False else None)
        flow, inlet, lpm, air = r.get("flow"), r.get("inlet"), r.get("lpm"), r.get("out")
        if None in (f, pf, q, flow, inlet, lpm, air, p.get("flow"), tank) or tank != ptank:
            continue
        if f < MIN_HZ or pf < MIN_HZ or abs(f - pf) > MAX_HZ_STEP or q < MIN_HEAT_KW or lpm < MIN_LPM:
            continue
        if (r.get("dfr") or 0.0) > 0.0 or (p.get("dfr") or 0.0) > 0.0 or r.get("dfr_n"):
            continue
        if abs(flow - p["flow"]) > MAX_FLOW_STEP_K or inlet >= flow:
            continue
        out.append({"ts": r["ts"], "q": q, "f": f, "flow": flow, "inlet": inlet, "lpm": lpm, "out": air, "rh": r.get("rh"),
                    "tank": tank})
    return out


def steady_recorder(rows: list[dict]) -> list[dict]:
    """The same from the recorder's 5-minute statistics (corrected by measured_history.correct_history_rows): the
    compressor within 6 Hz in the period (min/max), no defrost (the outlet never below the inlet), house periods only
    (the fallback for days before the own history kept the water: the Heat power then held the house's heat only)."""
    out, prev = [], {}
    for r in rows:
        pf = prev.get("flow")
        prev = r
        f, fmin, fmax = r.get("f"), r.get("fmin"), r.get("fmax")
        q, flow, inlet, lpm, air = r.get("q"), r.get("flow"), r.get("inlet"), r.get("lpm"), r.get("out")
        if None in (f, fmin, fmax, q, flow, inlet, lpm, air, pf):
            continue
        if fmin < MIN_HZ or fmax - fmin > MAX_HZ_STEP or q < MIN_HEAT_KW or lpm < MIN_LPM:
            continue
        if (r.get("dhw") or 0.0) > 0.0 or (r.get("flow_min") is not None and r["flow_min"] < inlet):
            continue
        if abs(flow - pf) > MAX_FLOW_STEP_K or inlet >= flow:
            continue
        out.append({"ts": r["ts"], "q": q, "f": f, "flow": flow, "inlet": inlet, "lpm": lpm, "out": air, "rh": r.get("rh"),
                    "tank": False})
    return out


def heat_ratio(p: dict, r: dict) -> float | None:
    """Measured heat ÷ the cycle model's heat at the measured compressor speed, return and flow (None: not solvable)."""
    try:
        qm = UMOD.heating(p, r["f"], r["inlet"], r["lpm"], r["out"], r.get("rh"), None).heat_kw
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    return r["q"] / qm if qm > 0.05 else None


def heat_daily(p: dict, periods: list[dict], day_of: Callable[[float], str], version: str,
               days: set[str] | None = None) -> dict[str, list]:
    """Daily values of the Unit heat factor: {day: [median ratio, periods, version]} for every day in `days` (all days
    with periods when None); the ratio is None on a day with fewer than MIN_PERIODS_DAY solved periods (kept, so the
    day is not tried again)."""
    by: dict[str, list[float]] = {}
    for r in periods:
        d = day_of(r["ts"])
        if days is not None and d not in days:
            continue
        x = heat_ratio(p, r)
        if x is not None:
            by.setdefault(d, []).append(x)
    out = {d: [None, 0, version] for d in (days or ())}
    out.update({d: [round(S.median(v), 5) if len(v) >= MIN_PERIODS_DAY else None, len(v), version] for d, v in by.items()})
    return out


def defrost_daily(rows: list[dict], series: str, day_of: Callable[[float], str], version: str,
                  days: set[str] | None = None) -> dict[str, list]:
    """Daily values of the Unit defrost factor: {day: [defrosts counted, expected by the series' rate, running hours,
    version]} for every day in `days` (all days in the rows when None); a day counts toward the factor from
    MIN_RUN_H_DAY running hours on."""
    by: dict[str, list[float]] = {}
    for r in rows:
        d = day_of(r["ts"])
        if days is not None and d not in days:
            continue
        acc = by.setdefault(d, [0.0, 0.0, 0.0])
        acc[0] += r.get("dfr_n") or 0
        f, air = r.get("hz"), r.get("out")
        if f is not None and f >= RUN_HZ and air is not None:     # all running time, hot water too (counted too)
            acc[1] += DP.rate(series, air, r.get("rh")) * 5.0 / 60.0
            acc[2] += 5.0 / 60.0
    out = {d: [0, 0.0, 0.0, version] for d in (days or ())}
    out.update({d: [int(v[0]), round(v[1], 4), round(v[2], 3), version] for d, v in by.items()})
    return out


def _valid(v: list) -> bool:
    """A Daily value that counts: a heat value with enough periods, a defrost value with enough running hours."""
    return v[0] is not None if len(v) == 3 else v[2] >= MIN_RUN_H_DAY


def last_days(daily: dict[str, list], today: str, version: str, window: int = WINDOW_DAYS) -> list[tuple[str, list]]:
    """The counting Daily values of the current fitted-model version before today, the latest `window` days."""
    keep = sorted((d, v) for d, v in daily.items() if d < today and v[-1] == version and _valid(v))
    return keep[-window:]


def heat_factor(daily: dict[str, list], today: str, version: str) -> dict:
    """The Unit heat factor from the Daily values: median of the last 30, from MIN_DAYS on; the guard decides use."""
    days = last_days(daily, today, version)
    n = len(days)
    if n < MIN_DAYS:
        return {"value": None, "in_use": False, "days": n, "status": f"learning, {n} of {MIN_DAYS} days"}
    v = round(S.median(x[1][0] for x in days), 4)
    ok = HEAT_GUARD[0] <= v <= HEAT_GUARD[1]
    return {"value": v, "in_use": ok, "days": n,
            "status": "in use" if ok else f"outside {HEAT_GUARD[0]}–{HEAT_GUARD[1]}: check your meters"}


def defrost_factor(daily: dict[str, list], today: str, version: str) -> dict:
    """The Unit defrost factor: defrosts counted ÷ expected over the last 30 Daily values, from MIN_DAYS on."""
    days = last_days(daily, today, version)
    n = len(days)
    counted, expected = sum(x[1][0] for x in days), sum(x[1][1] for x in days)
    if n < MIN_DAYS or expected < MIN_EXPECTED:
        why = f"{n} of {MIN_DAYS} days" if n < MIN_DAYS else f"{expected:.1f} of {MIN_EXPECTED:g} expected defrosts"
        return {"value": None, "in_use": False, "days": n, "counted": counted, "expected": round(expected, 2),
                "status": f"learning, {why}"}
    v = round(counted / expected, 3)
    ok = DEFROST_GUARD[0] <= v <= DEFROST_GUARD[1]
    return {"value": v, "in_use": ok, "days": n, "counted": counted, "expected": round(expected, 2),
            "status": "in use" if ok else f"outside {DEFROST_GUARD[0]}–{DEFROST_GUARD[1]}: check the defrost sensor"}


def outdoor_offset(rows: list[dict], day_of: Callable[[float], str], hour_of: Callable[[float], int],
                   today: str) -> dict:
    """The Unit outdoor offset from the own 5-minute history: the unit's own reading (hp_out) − the outdoor temperature
    (out), on the periods without the alternative sensor (it lowers the reading on purpose; its own offset is reported
    apart). Daily medians over the last WINDOW_DAYS days; a jump (two days in a row more than JUMP_K from the median
    of the days before) starts a new period. → {value (all hours), by_hour {h: K}, days, jump, alternative}"""
    per_day: dict[str, list[tuple[int, float]]] = {}
    alt_d: list[float] = []
    for r in rows:
        a, b = r.get("hp_out"), r.get("out")
        if a is None or b is None:
            continue
        d = day_of(r["ts"])
        if d >= today:
            continue
        if (r.get("alt") or 0.0) >= 0.5:
            alt_d.append(a - b)
            continue
        per_day.setdefault(d, []).append((hour_of(r["ts"]), a - b))
    days = sorted(per_day)[-WINDOW_DAYS:]
    med = {d: S.median(x for _, x in per_day[d]) for d in days}
    start, jump = 0, None
    for i in range(1, len(days)):
        base = S.median(med[d] for d in days[start:i])
        if abs(med[days[i]] - base) > JUMP_K and i + 1 < len(days) and abs(med[days[i + 1]] - base) > JUMP_K:
            start, jump = i, days[i]
    use = days[start:]
    if not use:
        return {"value": None, "by_hour": {}, "days": 0, "jump": jump, "alternative": None}
    vals = [x for d in use for x in per_day[d]]
    allv = S.median(x for _, x in vals)
    hours: dict[int, list[float]] = {}
    for h, x in vals:
        hours.setdefault(h, []).append(x)
    by_hour = {h: round(S.median(v), 2) if len(v) >= MIN_ROWS_HOUR else round(allv, 2) for h, v in sorted(hours.items())}
    return {"value": round(allv, 2), "by_hour": by_hour, "days": len(use), "jump": jump,
            "alternative": round(S.median(alt_d), 2) if len(alt_d) >= MIN_ROWS_HOUR else None}


def power_for_heat(p: dict, q: float, flow_t: float, lpm: float, air: float, rh: float | None,
                   heat_factor_: float = 1.0) -> tuple[float, float] | None:
    """(kW electricity incl. the pump, Hz) for the measured heat q (kW) at outlet flow_t, flow lpm and outdoor air, the
    plan's way round: the model must make q ÷ the Unit heat factor (measured heat = model heat × factor). None when
    the unit cannot deliver it or the cycle does not solve."""
    qm = q / max(0.05, heat_factor_)
    ret = flow_t - q / (RF.CW * max(0.5, lpm))
    try:
        hz = UMOD.hz_for_heat(p, qm, ret, lpm, air, rh, hi=HZ_SEARCH_MAX)
        if hz is None:
            return None
        return UMOD.heating(p, hz, ret, lpm, air, rh, None).power_kw + pump_kw(lpm), hz
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def _integration_version() -> str:
    import json
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


# ============================================================================================ the coordinator part
class UnitFactorsMixin:
    unit_daily: dict | None = None

    def _unit_factors_init(self) -> None:
        self.unit_daily = {"heat": {}, "defrost": {}}
        self.unit_offset: dict = {}
        self._unit_busy = False
        self._unit_at = 0.0
        self._unit_note = "not computed yet"
        self._track: list[tuple] = []          # (ts, model kW, measured kW, model Hz, measured Hz)
        self._track_busy = False
        self._track_at = 0.0
        self._track_last: dict | None = None
        self._track_tank, self._track_switch_at = False, 0.0
        self.unit_grid: dict | None = None     # the fitted model's grid (unitmap.build), stored
        self.unit_freq: dict = {"value": None, "status": "not computed yet"}   # the Unit frequency factor (diagnostic)
        self._unit_obj, self._unit_obj_key = None, None
        self._map_busy = False
        self._map_note = "not built yet"

    # ---------------------------------------------------------------------------------------------- the fitted model
    def fitted_model(self) -> FittedModel:
        """The fitted model and the hardware files, read once (a few small files)."""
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

    def fitted_spec(self) -> tuple[str, dict] | None:
        """The unit model of this Model: the Simple model where hardware/simple_model.yaml has it (unless
        internal_settings.simple_model is off), else the fitted Cycle model (ADR-0008)."""
        return self.fitted_model().for_model(getattr(self, "table_key", None),
                                             simple=bool(self.settings.get("simple_model", True)))

    def fitted_params(self, spec: dict) -> dict:
        """The unit model's parameters of this Model; Cycle model: '_newton': solved to convergence as fitted."""
        if spec.get("kind") == "simple":
            return dict(spec["params"])
        return {**RF.defaults(), **spec["params"], "_newton": bool(spec.get("newton", True))}

    def fitted_version(self) -> str:
        """The unit model's version: its kind, fit round, date and code version (the Daily values carry it: a change
        of model recomputes them from the own history)."""
        found = self.fitted_spec()
        if found and found[1].get("version"):
            return found[1]["version"]
        h = self.fitted_model().header or {}
        return f"{h.get('fit_round', '?')}/{h.get('date', '?')}/{h.get('code_version', '?')}"

    # ---------------------------------------------------------------------------------------------- the factors
    def _day_of(self, ts: float) -> str:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()

    def _hour_of(self, ts: float) -> int:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour

    def unit_heat_factor_info(self) -> dict:
        return heat_factor(self.unit_daily["heat"], self._day_of(_time.time()), self.fitted_version())

    def unit_heat_factor(self) -> float | None:
        """The Unit heat factor in use (None: learning, or outside the guard)."""
        f = self.unit_heat_factor_info()
        return f["value"] if f["in_use"] else None

    def unit_defrost_factor_info(self) -> dict:
        return defrost_factor(self.unit_daily["defrost"], self._day_of(_time.time()), self.fitted_version())

    def unit_defrost_factor(self) -> float | None:
        f = self.unit_defrost_factor_info()
        return f["value"] if f["in_use"] else None

    def unit_factors_export(self) -> dict:
        """The unit factors in use for the hardware-data export (frequency_limits.export_yaml): value and days, None
        while learning or outside the guard."""
        out = {}
        for key, info in (("unit_heat_factor", self.unit_heat_factor_info()),
                          ("unit_defrost_factor", self.unit_defrost_factor_info())):
            out[key] = {"value": info["value"], "days": info.get("days")} if info.get("in_use") else None
        return out

    def unit_outdoor_offset(self, ts: float | None = None) -> float | None:
        """K to add to the forecast's outdoor temperature for the unit's own reading at that hour (Frequency limits)."""
        o = self.unit_offset or {}
        if o.get("value") is None:
            return None
        h = self._hour_of(ts if ts is not None else _time.time())
        return (o.get("by_hour") or {}).get(h, (o.get("by_hour") or {}).get(str(h), o["value"]))

    def unit_factors_stored(self) -> dict:
        return {"daily": self.unit_daily, "offset": self.unit_offset, "at": self._unit_at, "grid": self.unit_grid,
                "freq": self.unit_freq}

    def unit_factors_load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        d = data.get("daily")
        if isinstance(d, dict):
            self.unit_daily = {"heat": dict(d.get("heat") or {}), "defrost": dict(d.get("defrost") or {})}
        if isinstance(data.get("offset"), dict):
            self.unit_offset = data["offset"]
        self._unit_at = float(data.get("at") or 0.0)
        if UM.usable(data.get("grid")):
            self.unit_grid = data["grid"]
        if isinstance(data.get("freq"), dict):
            self.unit_freq = data["freq"]

    async def async_update_unit_factors(self, force: bool = False) -> None:
        """Add the missing Daily values (daily; all stored days again after an update of the fitted model) and the
        outdoor offset, in the executor. Never breaks the integration."""
        if self._unit_busy:
            return
        now = _time.time()
        if not force and now - self._unit_at < UPDATE_S:
            return
        self._resolve_table()                          # (not resolve_table: that schedules this update on a change)
        found = self.fitted_spec()
        self._unit_busy = True
        try:
            today, ver = self._day_of(now), self.fitted_version()
            own = history_rows(getattr(self, "mhist").rows)
            self.unit_offset = await self.hass.async_add_executor_job(outdoor_offset, own, self._day_of, self._hour_of,
                                                                      today)
            if not found:
                fm = self.fitted_model()
                self._unit_note = (f"fitted model refused: {'; '.join(fm.problems)}" if not fm.ok else
                                   f"no fitted model for {getattr(self, 'table_key', None) or 'this heat pump (model unknown)'}")
                self._unit_at = now if getattr(self, "table_key", None) else 0.0   # model unknown: retry soon
                return
            sid, spec = found
            p = self.fitted_params(spec)
            cut = self._day_of(now - (WINDOW_DAYS + 1) * 86400)
            want = {self._day_of(r["ts"]) for r in own if cut <= self._day_of(r["ts"]) < today}
            for kind in ("heat", "defrost"):           # keep the window; values of another fitted model are redone
                self.unit_daily[kind] = {d: v for d, v in self.unit_daily[kind].items()
                                         if d >= cut and v[-1] == ver}
            todo_h = want - set(self.unit_daily["heat"])
            own_days = {self._day_of(r["ts"]) for r in own if r.get("flow") is not None and r.get("lpm") is not None}
            periods = steady_own([r for r in own if self._day_of(r["ts"]) in todo_h])
            got = await self.hass.async_add_executor_job(heat_daily, p, periods, self._day_of, ver, todo_h & own_days)
            rec_days = todo_h - own_days
            if rec_days:                               # days before the own history kept the corrected water
                rows = await fetch_rows_5min_series(self.hass, {**self.sources, SRC_HEAT: HEAT_POWER_ENTITY})
                self.correct_history(rows, getattr(self, "flow_corr_since", None))
                got.update(await self.hass.async_add_executor_job(
                    heat_daily, p, steady_recorder(rows), self._day_of, ver, rec_days))
            self.unit_daily["heat"].update(got)
            todo_d = want - set(self.unit_daily["defrost"])
            self.unit_daily["defrost"].update(await self.hass.async_add_executor_job(
                defrost_daily, [r for r in own if self._day_of(r["ts"]) in todo_d], sid, self._day_of, ver, todo_d))
            h, d = self.unit_heat_factor_info(), self.unit_defrost_factor_info()
            self._unit_note = (f"series {sid} ({self.table_key}), fitted model {ver}: heat factor {h['status']}"
                               f"{'' if h['value'] is None else f' ({h['value']:.3f})'}; defrost factor {d['status']}")
            self._unit_at = now
            self._store.async_delay_save(self._stored, 5)
            self.hass.async_create_task(self.async_update_unit_map(force=force))   # nightly / a changed factor
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit factors failed: %s", err)
            self._unit_note = f"failed: {err}"
        finally:
            self._unit_busy = False

    # ---------------------------------------------------------------------------------------------- the unit map
    def _usual_lpm(self) -> float:
        """The pump's usual flow while the compressor runs (the own history's median), else unitmap.DEFAULT_LPM."""
        v = [r["lpm"] for r in history_rows(getattr(self, "mhist").rows)[-12 * 24 * 30:]
             if r.get("lpm") is not None and (r.get("hz") or 0) >= MIN_HZ and r["lpm"] >= MIN_LPM]
        return float(S.median(v)) if len(v) >= 12 else UM.DEFAULT_LPM

    def _limit_rows(self) -> list[dict] | None:
        try:
            lim = self.frequency_limits()
        except Exception:  # noqa: BLE001 - the limits are optional
            return None
        return (lim or {}).get("rows")

    def unit_model(self):
        """The heat pump's numbers in use (unitmap; Params.unit): the fitted model's grid of this Model and version, else
        the reference table, else the defaults."""
        from .model import local_air
        from .reference_tables import TABLES
        rows = self._limit_rows()
        g, key_t = self.unit_grid, getattr(self, "table_key", None)
        key = (id(g), key_t, id(rows), self.fitted_version() if g else None)
        if key == self._unit_obj_key and self._unit_obj is not None:
            return self._unit_obj
        found = self.fitted_spec() if g else None
        if found and UM.usable(g) and g.get("version") == self.fitted_version() and g.get("model") == key_t:
            u = UM.FittedUnit(g, rows, g["version"])
        elif key_t and TABLES.get(key_t):
            u = UM.TableUnit(TABLES[key_t], rows, lambda irr, wind: local_air(self.params_set(), irr, wind))
        else:
            u = UM.DefaultUnit(rows)
        self._unit_obj, self._unit_obj_key = u, key
        return u

    async def async_update_unit_map(self, force: bool = False) -> None:
        """Build the fitted model's grid (unitmap.build) in the executor when there is none for this Model and version,
        when the Unit heat factor moved more than REBUILD_FACTOR, or (force) after the nightly fit; stored."""
        if self._map_busy:
            return
        found = self.fitted_spec()
        if not found:
            self._map_note = "no fitted model for this heat pump: the table or the defaults"
            return
        factor = self.unit_heat_factor() or 1.0
        ver, g = self.fitted_version(), self.unit_grid
        same = UM.usable(g) and g.get("version") == ver and g.get("model") == self.table_key
        if same and not force and abs(g.get("heat_factor", 1.0) / factor - 1.0) <= REBUILD_FACTOR:
            return
        self._map_busy = True
        try:
            rows = self._limit_rows()
            lo, hi = UM.hz_range(rows)
            d = await self.hass.async_add_executor_job(
                lambda: UM.build(self.fitted_params(found[1]), self._usual_lpm(), factor, lo, hi, pump_kw=pump_kw))
            d.update(version=ver, model=self.table_key)
            if UM.usable(d):
                self.unit_grid = d
                self._map_note = (f"built in {d['build_s']} s ({d['solves']} solves, {d['unsolved']} left out), "
                                  f"heat factor {factor:.3f}, {d['lpm']} l/min")
                self._store.async_delay_save(self._stored, 5)
            else:
                self._map_note = f"grid not usable ({d['unsolved']} of {d['solves']} points did not solve): the table"
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit map failed: %s", err)
            self._map_note = f"failed: {err}"
        finally:
            self._map_busy = False

    # ---------------------------------------------------------------------------------------------- live comparison
    def fitted_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Daily: the unit factors. Once a minute while heating steadily (house or tank, not
        in the first minutes after the valve switched): the model's electricity and frequency for the measured Heat
        power (all water), outlet, flow and outdoor air, against the measured ones."""
        if now - self._unit_at > (UPDATE_S if self._unit_at else RETRY_S) and not self._unit_busy:
            self.hass.async_create_task(self.async_update_unit_factors(force=True))
        if not self.settings.get("series_shadow"):
            return
        self._track = [t for t in self._track if now - t[0] < TRACK_S]
        if self._track_busy or now - self._track_at < EVAL_S:
            return
        from .util import _float                     # (Home Assistant only; the pure functions above run without it)
        found = self.fitted_spec()
        hass, src = self.hass, self.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_OUTDOOR))
        lpm = self.flow_lpm(now)
        tank = bool(getattr(self, "dhw_now", False))
        if tank != self._track_tank:                   # the valve switched: the water settles first
            self._track_tank, self._track_switch_at = tank, now
        if (not found or not running or now - self._track_switch_at < SWITCH_SETTLE_S or elec_kw is None or heat_kw is None
                or heat_kw < MIN_HEAT_KW or hz is None or hz < MIN_HZ or flow is None or air is None or not lpm or lpm < MIN_LPM):
            return
        dfr = getattr(self, "_defrost_state", None)
        if dfr is not None and dfr() is not False:
            return
        self._track_at = now
        self._track_busy = True
        args = (self.fitted_params(found[1]), heat_kw, flow - self.water_off(now), lpm, air,
                _float(hass, src.get(SRC_HUMIDITY)), self.unit_heat_factor() or 1.0)
        self.hass.async_create_task(self._fitted_eval(now, args, elec_kw, hz))

    async def _fitted_eval(self, now: float, args: tuple, elec_kw: float, hz: float) -> None:
        from homeassistant.util import dt as dt_util
        try:
            m = await self.hass.async_add_executor_job(power_for_heat, *args)
            if m:
                self._track_last = {"at": dt_util.utc_from_timestamp(now).isoformat(), "power_kw": round(m[0], 3),
                                    "power_measured_kw": round(elec_kw, 3), "hz": round(m[1], 1),
                                    "hz_measured": round(hz, 1), "heat_kw": round(args[1], 3), "flow": round(args[2], 2),
                                    "lpm": round(args[3], 1), "outdoor": round(args[4], 1), "unit_heat_factor": args[6],
                                    "hot_water": bool(getattr(self, "dhw_now", False))}
                self._track.append((now, m[0], elec_kw, m[1], hz))
        except Exception as err:  # noqa: BLE001 - shadow comparison: never break the integration
            _LOGGER.debug("Fitted model evaluation failed: %s", err)
        finally:
            self._track_busy = False

    def _track_stats(self, since: float) -> dict | None:
        tr = [t for t in self._track if t[0] >= since]
        if not tr:
            return None
        e = [100 * (t[1] - t[2]) / t[2] for t in tr if t[2] > 0.05]
        dh = [t[3] - t[4] for t in tr]
        return {"minutes": len(tr), "power_model_kwh": round(sum(t[1] for t in tr) / 60, 3),
                "power_measured_kwh": round(sum(t[2] for t in tr) / 60, 3),
                "abs_err_pct": round(S.median(abs(x) for x in e), 2) if e else None,
                "bias_pct": round(S.median(e), 2) if e else None,
                "hz_bias": round(S.median(dh), 2), "hz_abs": round(S.median(abs(x) for x in dh), 2)}

    def fitted_info(self) -> dict:
        from homeassistant.util import dt as dt_util
        now = _time.time()
        on = bool(self.settings.get("series_shadow"))
        found = self.fitted_spec()
        fm = self.fitted_model()
        last = self._track_last
        return {"status": self._unit_note, "comparison": "on" if on else "off",
                "series": found[0] if found else None, "model": getattr(self, "table_key", None),
                "source": found[1]["source"] if found else None,
                "fitted_model": {"in_use": fm.ok, "version": self.fitted_version(), "header": fm.header,
                                 "problems": fm.problems or None},
                "unit_model_kind": found[1].get("kind") if found else None,
                "simple_model": {"header": fm.simple_header, "problems": fm.simple_problems or None},
                "unit_heat_factor": self.unit_heat_factor(),
                "unit_model": {**self.unit_model().info(), "note": self._map_note},
                "unit_frequency_factor": self.unit_freq,
                "now": last if last and now - dt_util.parse_datetime(last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._track_stats(now - 3600), "last_day": self._track_stats(now - 86400)}

    # ---------------------------------------------------------------------------------------------- sensor attributes
    def unit_heat_factor_attrs(self) -> dict:
        f = self.unit_heat_factor_info()
        days = last_days(self.unit_daily["heat"], self._day_of(_time.time()), self.fitted_version())
        return {"status": f["status"], "in_use": f["in_use"], "days_used": f["days"],
                "daily_values": {d: v[0] for d, v in days}, "periods": {d: v[1] for d, v in days},
                "fitted_model_version": self.fitted_version(), "guard": list(HEAT_GUARD),
                "definition": "measured heat ÷ the fitted model's heat at the measured compressor speed: the median of "
                              "the last 30 daily values (each the median over that day's steady 5-minute periods)"}

    def unit_defrost_factor_attrs(self) -> dict:
        f = self.unit_defrost_factor_info()
        days = last_days(self.unit_daily["defrost"], self._day_of(_time.time()), self.fitted_version())
        return {"status": f["status"], "in_use": f["in_use"], "days_used": f["days"], "counted": f["counted"],
                "expected": f["expected"], "daily_values": {d: [v[0], v[1]] for d, v in days},
                "fitted_model_version": self.fitted_version(),
                "definition": "defrosts counted ÷ defrosts the series' rate predicts for the same running time and "
                              "weather, over the last 30 days"}

    def unit_outdoor_offset_attrs(self) -> dict:
        o = self.unit_offset or {}
        return {"by_hour": o.get("by_hour") or {}, "days_used": o.get("days", 0), "last_jump": o.get("jump"),
                "alternative_sensor_offset": o.get("alternative"),
                "definition": "the unit's own outdoor reading − the outdoor temperature (the forecast's), per hour of "
                              "the day, over the last 30 days (since the last jump); without the alternative sensor"}
