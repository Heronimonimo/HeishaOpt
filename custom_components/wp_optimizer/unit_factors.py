"""Coordinator mixin: the fitted unit model on this unit (GLOSSARY.md, ADR-0003, ADR-0008), its grid (the unit map),
the Unit outdoor offset and the live comparison of the model's electricity with the measured one.

The unit model (the Simple model or the fitted Cycle model, hardware/*.yaml, read by hardware_config.py) is never
fitted or scaled locally: no unit level factor (dropped, ADR-0009).

  Unit outdoor offset  per hour of the day, the median of (the unit's own outdoor reading − the outdoor temperature the
                       forecast predicts) over the last 30 days; after a jump (a menu change or a moved sensor) only the
                       days since count. Model-free. The plan looks up Frequency limits at forecast + offset.

The live comparison (shadow) of the model's electricity with the measured one is always on (the *Series model*
switch was removed in step 7; internal_settings.series_shadow)."""
from __future__ import annotations

import logging
import statistics as S
import time as _time
from typing import Callable, Iterable

from . import cycle_model as RF
from . import mapfile as MF
from . import unit_model as UMOD
from . import unitmap as UM
from .const import SRC_FREQ, SRC_HUMIDITY, SRC_OUTDOOR, SRC_OUTLET
from .hardware_config import FittedModel
from .measured_history import FIELDS as HIST_FIELDS, pump_kw

_LOGGER = logging.getLogger(__name__)

UPDATE_S = 86400             # the outdoor offset is updated once a day
RETRY_S = 3600               # without an update yet: try again at most this often
EVAL_S = 60                  # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = 86400              # the live comparison keeps a day
MIN_HEAT_KW = 0.3
MIN_HZ = 16.0
MIN_LPM = 5.0
SWITCH_SETTLE_S = 600        # s: the live comparison waits this long after the valve switched (house ↔ tank)
WINDOW_DAYS = 30             # the outdoor offset uses the last 30 days
JUMP_K = 2.0                 # K: two days in a row this far from the period's median: the outdoor offset jumped
MIN_ROWS_HOUR = 6            # 5-minute rows per hour of the day before that hour has its own offset
HZ_SEARCH_MAX = 100.0        # Hz: the frequency search's top (the J compressor stays below ~90)


# ============================================================================================ pure calculations
def history_rows(rows: Iterable[list]) -> list[dict]:
    """The integration's own 5-minute history rows (lists in measured_history.FIELDS order) as dicts."""
    return [dict(zip(HIST_FIELDS, r)) for r in rows]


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


def power_for_heat(p: dict, q: float, flow_t: float, lpm: float, air: float, rh: float | None) -> tuple[float, float] | None:
    """(kW electricity incl. the pump, Hz) for the measured heat q (kW) at outlet flow_t, flow lpm and outdoor air, the
    plan's way round. None when the unit cannot deliver it or the cycle does not solve. p: the model's parameters,
    or the unit map (mapfile.MapUnit: its electricity includes the pump and the electronics)."""
    if isinstance(p, MF.MapUnit):
        hz, e = p.by_heat(q, air, flow_t, rh, lpm=lpm)
        return (e, hz) if e else None
    ret = flow_t - q / (RF.CW * max(0.5, lpm))
    try:
        hz = UMOD.hz_for_heat(p, q, ret, lpm, air, rh, hi=HZ_SEARCH_MAX)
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
    def _unit_factors_init(self) -> None:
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
        self._unit_obj, self._unit_obj_key = None, None
        self._map_busy = False
        self._map_note = "not built yet"
        self.unit_mapfile = None               # the downloaded unit map of this Model (mapfile.MapUnit), not stored
        self._mapfile_note = "no unit map loaded"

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
        """The unit model's version: its kind, fit round, date and code version (the grid carries it: a change of
        model rebuilds it)."""
        found = self.fitted_spec()
        if found and found[1].get("version"):
            return found[1]["version"]
        h = self.fitted_model().header or {}
        return f"{h.get('fit_round', '?')}/{h.get('date', '?')}/{h.get('code_version', '?')}"

    # ---------------------------------------------------------------------------------------------- the outdoor offset
    def _day_of(self, ts: float) -> str:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()

    def _hour_of(self, ts: float) -> int:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour

    def unit_outdoor_offset(self, ts: float | None = None) -> float | None:
        """K to add to the forecast's outdoor temperature for the unit's own reading at that hour (Frequency limits)."""
        o = self.unit_offset or {}
        if o.get("value") is None:
            return None
        h = self._hour_of(ts if ts is not None else _time.time())
        return (o.get("by_hour") or {}).get(h, (o.get("by_hour") or {}).get(str(h), o["value"]))

    def unit_factors_stored(self) -> dict:
        return {"offset": self.unit_offset, "at": self._unit_at, "grid": self.unit_grid}

    def unit_factors_load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        if isinstance(data.get("offset"), dict):
            self.unit_offset = data["offset"]
        self._unit_at = float(data.get("at") or 0.0)
        if UM.usable(data.get("grid")):
            self.unit_grid = data["grid"]

    async def async_update_unit_factors(self, force: bool = False) -> None:
        """The Unit outdoor offset from the own 5-minute history (daily, in the executor), then the unit map. Never
        breaks the integration."""
        if self._unit_busy:
            return
        now = _time.time()
        if not force and now - self._unit_at < UPDATE_S:
            return
        self._resolve_table()                          # (not resolve_table: that schedules this update on a change)
        found = self.fitted_spec()
        self._unit_busy = True
        try:
            own = history_rows(getattr(self, "mhist").rows)
            self.unit_offset = await self.hass.async_add_executor_job(outdoor_offset, own, self._day_of, self._hour_of,
                                                                      self._day_of(now))
            if not found:
                self.hass.async_create_task(self.async_load_unit_mapfile())   # a unit map needs no fitted model
                fm = self.fitted_model()
                self._unit_note = (f"fitted model refused: {'; '.join(fm.problems)}" if not fm.ok else
                                   f"no fitted model for {getattr(self, 'table_key', None) or 'this heat pump (model unknown)'}")
                self._unit_at = now if getattr(self, "table_key", None) else 0.0   # model unknown: retry soon
                return
            self._unit_note = f"series {found[0]} ({self.table_key}), unit model {self.fitted_version()}"
            self._unit_at = now
            self._store.async_delay_save(self._stored, 5)
            self.hass.async_create_task(self.async_update_unit_map(force=force))   # nightly / a changed model
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit outdoor offset failed: %s", err)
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
        mu = self.unit_mapfile
        if mu is not None and mu.head.get("code") == key_t:   # the unit map of this Model (ADR-0009): preferred
            mu.limits, mu.lpm = rows, self._usual_lpm()
            self._unit_obj, self._unit_obj_key = mu, ("map", id(mu))
            return mu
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
        or (force) nightly; stored."""
        if self._map_busy:
            return
        if await self.async_load_unit_mapfile():
            return                                   # the downloaded unit map: no grid to build here
        found = self.fitted_spec()
        if not found:
            self._map_note = "no fitted model for this heat pump: the table or the defaults"
            return
        ver, g = self.fitted_version(), self.unit_grid
        same = UM.usable(g) and g.get("version") == ver and g.get("model") == self.table_key
        if same and not force:
            return
        self._map_busy = True
        try:
            rows = self._limit_rows()
            lo, hi = UM.hz_range(rows)
            d = await self.hass.async_add_executor_job(
                lambda: UM.build(self.fitted_params(found[1]), self._usual_lpm(), lo, hi, pump_kw=pump_kw))
            d.update(version=ver, model=self.table_key)
            if UM.usable(d):
                self.unit_grid = d
                self._map_note = (f"built in {d['build_s']} s ({d['solves']} solves, {d['unsolved']} left out), "
                                  f"{d['lpm']} l/min")
                self._store.async_delay_save(self._stored, 5)
            else:
                self._map_note = f"grid not usable ({d['unsolved']} of {d['solves']} points did not solve): the table"
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit map failed: %s", err)
            self._map_note = f"failed: {err}"
        finally:
            self._map_busy = False

    # ---------------------------------------------------------------------------------------------- the unit map file
    def _mapfile_path(self, entry: dict) -> str:
        return self.hass.config.path(".storage", "wp_optimizer_maps", entry["file"])

    async def async_load_unit_mapfile(self) -> bool:
        """The unit map of this Model (maps/manifest.json): from the local cache, else downloaded once (the release
        asset), accepted only with the manifest's size and SHA-256. True when a map is in use. Never breaks the
        integration: without a map the fitted model's grid, the table or the defaults stay in use."""
        key_t = getattr(self, "table_key", None)
        entry = MF.entry_for(key_t)
        if entry is None:
            self.unit_mapfile, self._mapfile_note = None, f"no unit map for {key_t or 'this heat pump (model unknown)'}"
            return False
        mu = self.unit_mapfile
        if mu is not None and mu.head.get("code") == entry["code"] and mu.head.get("map_version") == entry["map_version"]:
            return True
        import os
        path = self._mapfile_path(entry)
        try:
            data = await self.hass.async_add_executor_job(_read_bytes, path)
            if data is None or MF.verify(data, entry):
                data = await self._download_mapfile(entry)
                await self.hass.async_add_executor_job(_write_bytes, path, data)
            self.unit_mapfile = await self.hass.async_add_executor_job(
                lambda: MF.load(data, entry, lpm=self._usual_lpm(), pump_kw=pump_kw))
            self._unit_obj, self._unit_obj_key = None, None
            self._mapfile_note = f"{entry['name']} map {entry['map_version']} ({os.path.basename(path)})"
            _LOGGER.info("Unit map in use: %s", self._mapfile_note)
            return True
        except Exception as err:  # noqa: BLE001 - never break the integration
            self.unit_mapfile = None
            self._mapfile_note = f"unit map {entry['map_version']} not loaded: {err}"
            _LOGGER.warning("Unit map not loaded (the fitted model's grid or the table stays in use): %s", err)
            return False

    async def _download_mapfile(self, entry: dict) -> bytes:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        session = async_get_clientsession(self.hass)
        async with session.get(entry["url"], timeout=120) as resp:
            resp.raise_for_status()
            data = await resp.read()
        why = MF.verify(data, entry)
        if why:
            raise ValueError(f"download {entry['url']}: {why}")
        return data

    # ---------------------------------------------------------------------------------------------- live comparison
    def fitted_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Daily: the outdoor offset and the unit map. Once a minute while heating steadily (house or tank, not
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
        mu = self.unit_mapfile if (self.unit_mapfile is not None and
                                    self.unit_mapfile.head.get("code") == getattr(self, "table_key", None)) else None
        hass, src = self.hass, self.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_OUTDOOR))
        lpm = self.flow_lpm(now)
        tank = bool(getattr(self, "dhw_now", False))
        if tank != self._track_tank:                   # the valve switched: the water settles first
            self._track_tank, self._track_switch_at = tank, now
        if ((not found and mu is None) or not running or now - self._track_switch_at < SWITCH_SETTLE_S or elec_kw is None or heat_kw is None
                or heat_kw < MIN_HEAT_KW or hz is None or hz < MIN_HZ or flow is None or air is None or not lpm or lpm < MIN_LPM):
            return
        dfr = getattr(self, "_defrost_state", None)
        if dfr is not None and dfr() is not False:
            return
        self._track_at = now
        self._track_busy = True
        args = (mu if mu is not None else self.fitted_params(found[1]), heat_kw, flow - self.water_off(now), lpm, air,
                _float(hass, src.get(SRC_HUMIDITY)))
        self.hass.async_create_task(self._fitted_eval(now, args, elec_kw, hz))

    async def _fitted_eval(self, now: float, args: tuple, elec_kw: float, hz: float) -> None:
        from homeassistant.util import dt as dt_util
        try:
            m = await self.hass.async_add_executor_job(power_for_heat, *args)
            if m:
                self._track_last = {"at": dt_util.utc_from_timestamp(now).isoformat(), "power_kw": round(m[0], 3),
                                    "power_measured_kw": round(elec_kw, 3), "hz": round(m[1], 1),
                                    "hz_measured": round(hz, 1), "heat_kw": round(args[1], 3), "flow": round(args[2], 2),
                                    "lpm": round(args[3], 1), "outdoor": round(args[4], 1),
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
                "unit_model": {**self.unit_model().info(), "note": self._map_note, "map_file": self._mapfile_note},
                "now": last if last and now - dt_util.parse_datetime(last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._track_stats(now - 3600), "last_day": self._track_stats(now - 86400)}

    # ---------------------------------------------------------------------------------------------- sensor attributes
    def unit_outdoor_offset_attrs(self) -> dict:
        o = self.unit_offset or {}
        return {"by_hour": o.get("by_hour") or {}, "days_used": o.get("days", 0), "last_jump": o.get("jump"),
                "alternative_sensor_offset": o.get("alternative"),
                "definition": "the unit's own outdoor reading − the outdoor temperature (the forecast's), per hour of "
                              "the day, over the last 30 days (since the last jump); without the alternative sensor"}


def _read_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _write_bytes(path: str, data: bytes) -> None:
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
