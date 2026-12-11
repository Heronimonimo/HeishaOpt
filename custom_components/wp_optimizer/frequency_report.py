"""Steering needs the Model's compressor frequency limits (ADR-0009): the gate and the frequency report.

Steering gate (steering_support): a Model steers (mode on) only when its Model file gives the maximum frequency at
`steering_min_points` grid points of its Series (or `frequency_max_steps`): the heat pump steps its maximum by its own
outdoor reading, and the plan's maximum output and the steering's frequency targets follow from it. Without them the
integration runs in shadow mode (the plan is shown, nothing is sent) and the panel asks for the unit's frequency data.
A unit with neither a Panasonic table nor a Model file is unsupported.

Frequency report: from the recorder's hourly long-term statistics (years, not the ~10 days of 5-minute statistics):
whole running heating hours (the hour's lowest frequency ≥ min_run_hz: no stop; hot water, backup heater and a jump
of the outdoor reading left out), per 1 °C of the unit's OWN outdoor reading (it limits by what it reads) the lowest
and highest hourly mean frequency and how many hours lay within near_hz of them (a level held for hours is a limit; a
single hour may be demand). A defrost lasts minutes, so it barely moves an hourly mean. Only these aggregates, the
Model and the HeishaOpt version go into the prefilled GitHub issue (form frequency_report.yml); the user reviews and
submits it on GitHub, nothing is sent automatically. Pure Python except the mixin's fetch."""
from __future__ import annotations

import logging
import math
from urllib.parse import urlencode

from .config import CFG

_LOGGER = logging.getLogger(__name__)
_C = CFG["frequency_report"]
STEERING_MIN_POINTS = int(_C["steering_min_points"])
DAYS = int(_C["days"])
REFRESH_S = float(_C["refresh_h"]) * 3600.0
MIN_RUN_HZ = float(_C["min_run_hz"])
DHW_KW = float(_C["dhw_kw"])
MAX_JUMP_K = float(_C["max_jump_k"])
NEAR_HZ = float(_C["near_hz"])
MIN_HOURS = int(_C["min_hours"])

REPO = "https://github.com/Heronimonimo/HeishaOpt"
FORMAT = 1
SUPPORTED, NO_LIMITS, UNSUPPORTED = "supported", "no frequency limits", "unsupported"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# ------------------------------------------------------------------------------------------------ the steering gate
def steering_support(model_code: str | None, model: dict | None, has_table: bool,
                     min_points: int = STEERING_MIN_POINTS) -> dict:
    """{state, reason, points}: SUPPORTED when the Model file gives max_hz at min_points grid points or has
    frequency_max_steps with a value; NO_LIMITS when it has a Model file or a Panasonic table but too few; UNSUPPORTED
    without either (no KEYMARK or Panasonic data)."""
    if not model and not has_table:
        return {"state": UNSUPPORTED, "points": 0,
                "reason": f"no Panasonic table and no Model file for {model_code or 'this heat pump'}"}
    steps = [s for s in (model or {}).get("frequency_max_steps") or [] if isinstance(s, dict) and _num(s.get("max_hz"))]
    pts = sum(1 for r in (model or {}).get("frequency_limits") or [] if isinstance(r, dict) and _num(r.get("max_hz")))
    if steps or pts >= min_points:
        return {"state": SUPPORTED, "points": max(pts, len(steps)), "reason": None}
    return {"state": NO_LIMITS, "points": pts,
            "reason": f"the Model file gives the maximum compressor frequency at {pts} of the {min_points} outdoor "
                      "temperatures needed"}


# ------------------------------------------------------------------------------------------------ the hourly report
def hourly_limits(rows: list[dict], min_run_hz: float = MIN_RUN_HZ, dhw_kw: float = DHW_KW,
                  max_jump_k: float = MAX_JUMP_K, near_hz: float = NEAR_HZ) -> dict:
    """Hourly statistics rows (measured_history._fetch: f, fmin, hp_out, dhw, heater, hp_jump) -> {bins, hours,
    period}: per 1 °C of the unit's own reading {outdoor_c, hours, min_hz, max_hz, near_min_hours, near_max_hours}."""
    bins: dict[int, list[float]] = {}
    used = []
    for r in rows:
        f, fmin, t = r.get("f"), r.get("fmin"), r.get("hp_out")
        if not (_num(f) and _num(fmin) and _num(t)) or fmin < min_run_hz:
            continue                                  # stopped during the hour (or no data)
        if _num(r.get("dhw")) and r["dhw"] > dhw_kw:
            continue                                  # hot water: its own limits
        if r.get("heater") is True or (_num(r.get("hp_jump")) and r["hp_jump"] > max_jump_k):
            continue                                  # backup heater, or the reading jumped (sensor switch)
        if t > 20:
            continue                                  # no heating limits this warm (cooling, hot water)
        bins.setdefault(round(t), []).append(float(f))
        used.append(r["ts"])
    out = []
    for t in sorted(bins):
        v = bins[t]
        lo, hi = min(v), max(v)
        out.append({"outdoor_c": t, "hours": len(v), "min_hz": round(lo, 1), "max_hz": round(hi, 1),
                    "near_min_hours": sum(1 for x in v if x <= lo + near_hz),
                    "near_max_hours": sum(1 for x in v if x >= hi - near_hz)})
    return {"bins": out, "hours": len(used), "period": (min(used), max(used)) if used else None}


def report(model_code: str | None, version: str | None, res: dict, period_dates: tuple[str, str] | None,
           signature: str | None = None) -> dict:
    return {"heishaopt_frequency_report": FORMAT, "model": model_code or "unknown", "top92": signature,
            "heishaopt_version": version or "unknown",
            "period": list(period_dates) if period_dates else None, "running_hours": res.get("hours", 0),
            "bins": res.get("bins") or []}


def to_yaml(rep: dict) -> str:
    """Compact: one line per 1 °C bin (fits a GitHub link)."""
    def v(x):
        if x is None:
            return "null"
        if isinstance(x, str):
            return '"' + x.replace('"', "'") + '"'
        return f"{x:g}" if isinstance(x, float) else str(x)
    lines = [f"heishaopt_frequency_report: {rep['heishaopt_frequency_report']}", f"model: {v(rep['model'])}",
             f"top92: {v(rep.get('top92'))}", f"heishaopt_version: {v(rep['heishaopt_version'])}",
             "period: " + ("[" + ", ".join(v(p) for p in rep["period"]) + "]" if rep.get("period") else "null"),
             f"running_hours: {rep['running_hours']}",
             "# per 1 C of the unit's own outdoor reading: [outdoor_c, hours, min_hz, max_hz, near_min_hours, "
             "near_max_hours]",
             "bins:"]
    for b in rep["bins"]:
        lines.append(f"  - [{b['outdoor_c']}, {b['hours']}, {b['min_hz']:g}, {b['max_hz']:g}, {b['near_min_hours']}, "
                     f"{b['near_max_hours']}]")
    return "\n".join(lines) + "\n"


def issue_url(rep: dict) -> str:
    body = "```yaml\n" + to_yaml(rep) + "```"
    q = urlencode({"template": "frequency_report.yml", "labels": "frequency-report",
                   "title": f"Frequency report: {rep.get('model') or 'unknown'}", "report": body})
    return f"{REPO}/issues/new?{q}"


# ------------------------------------------------------------------------------------------------ the coordinator part
class FrequencyReportMixin:
    """The steering gate and the report from the recorder (Home Assistant only in the fetch)."""

    _freq_report: dict | None = None
    _freq_report_at: float = 0.0
    _freq_report_busy: bool = False
    _support_logged: str | None = None

    _support_cache: tuple | None = None

    def steering_live(self) -> bool:
        """Mode on and the Model's frequency limits known: HeishaOpt writes to the heat pump (else shadow)."""
        return self.settings.get("mode") == "on" and self.steering_support()["state"] == SUPPORTED

    def steering_support(self) -> dict:
        """The gate for this unit's Model (cached per Model: called on every control tick)."""
        from .reference_tables import TABLES
        code = getattr(self, "table_key", None)
        if self._support_cache is not None and self._support_cache[0] == code:
            return self._support_cache[1]
        try:
            model = (self.fitted_model().models or {}).get(code or "")
        except Exception:  # noqa: BLE001 - the hardware files are optional
            model = None
        st = steering_support(code, model, bool(code and TABLES.get(code)))
        self._support_cache = (code, st)
        if st["state"] != self._support_logged:
            self._support_logged = st["state"]
            if st["state"] != SUPPORTED:
                _LOGGER.info("HeishaOpt does not steer %s (%s: %s); mode on runs as shadow. The panel asks for the "
                                "unit's frequency data.", code or "this heat pump", st["state"], st["reason"])
        return st

    async def async_frequency_report(self, force: bool = False) -> None:
        """Read the recorder's hourly statistics (frequency, the unit's outdoor reading, hot water, heater hours) and
        aggregate them; at most every refresh_h hours."""
        import time as _time
        from .const import SRC_DHW, SRC_FREQ, SRC_HEATER_H, SRC_OUT_HP
        from .measured_history import _fetch
        if self._freq_report_busy or (not force and _time.time() - self._freq_report_at < REFRESH_S
                                      and self._freq_report is not None):
            return
        src = getattr(self, "sources", {}) or {}
        need = [k for k in (SRC_FREQ, SRC_OUT_HP) if not src.get(k)]
        if need:
            self._freq_report = {"missing": need, "hours": 0, "bins": [], "period": None}
            self._freq_report_at = _time.time()
            return
        self._freq_report_busy = True
        try:
            from homeassistant.util import dt as dt_util
            from datetime import timedelta
            end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
            rows, _missing = await _fetch(self.hass, src, {SRC_FREQ, SRC_OUT_HP, SRC_DHW, SRC_HEATER_H},
                                          end - timedelta(days=DAYS), end, "hour")
            res = await self.hass.async_add_executor_job(hourly_limits, rows)
            if res["period"]:
                res["period_dates"] = tuple(dt_util.utc_from_timestamp(t).date().isoformat() for t in res["period"])
            self._freq_report = res
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Frequency report failed: %s", err)
            self._freq_report = {"error": str(err), "hours": 0, "bins": [], "period": None}
        finally:
            self._freq_report_at = _time.time()
            self._freq_report_busy = False

    def _model_raw(self) -> str | None:
        """HeishaMon's model string (TOP92: bytes or label) as the model sensor shows it; no entity name."""
        from .const import SRC_MODEL
        eid = (getattr(self, "sources", {}) or {}).get(SRC_MODEL)
        st = self.hass.states.get(eid) if eid else None
        return None if st is None or st.state in ("unknown", "unavailable", "") else str(st.state)[:80]

    def support_panel(self) -> dict:
        """The panel's box: the gate, the report's numbers and the prefilled issue link (None below min_hours)."""
        from .unit_factors import _integration_version
        st = self.steering_support()
        res = self._freq_report or {}
        out = {**st, "model": getattr(self, "table_key", None), "hours": res.get("hours", 0), "min_hours": MIN_HOURS,
               "missing": res.get("missing"), "error": res.get("error"), "ready": self._freq_report is not None,
               "url": None, "bins": len(res.get("bins") or [])}
        if st["state"] != SUPPORTED and res.get("hours", 0) >= MIN_HOURS:
            rep = report(out["model"], _integration_version(), res, res.get("period_dates"), self._model_raw())
            out["url"] = issue_url(rep)
            out["yaml"] = to_yaml(rep)
        return out
