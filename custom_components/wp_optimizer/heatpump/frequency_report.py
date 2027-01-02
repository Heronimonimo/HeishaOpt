"""The steering gate and the frequency report (ADR-0009).

Steering gate (steering_support, ADR-0011 decision 13): a Model in the catalogue is Supported (its fitted model and
frequency limits come with it: HeishaOpt plans, shadow mode); it steers (mode on) only when its entry's state is
"steerable": its minimum and maximum frequency are Verified limits (tools/modelbuild/limits.py, catalogue.py). A
Supported Model with mode on runs as shadow and a repair issue says why and how to help (the frequency report). An
entry without a state (a catalogue from before ADR-0011) counts as Supported: steering needs verified limits. A Model
not in the catalogue is Unsupported: no plan and no steering.

Frequency report: from the recorder's hourly long-term statistics (years, not the ~10 days of 5-minute statistics):
whole running heating hours (the hour's lowest frequency ≥ min_run_hz: no stop; hot water, cooling, backup heater and a
jump of the outdoor reading left out; cooling apart, known by its water, which leaves colder than it returns: cooling
goes lower than heating and looked like its minimum, #62; hot water by any signal that has statistics: its heat power
(TOP40), the 3-way valve (TOP20) or the tank temperature's span (TOP10), and the report says which did and how many
hours had none of them: a hot-water run goes to the unit's top frequency in any weather, so an unfiltered one looks like
a heating cap, #20), per 1 °C of the unit's OWN outdoor reading (it limits by what it reads) the lowest and highest
hourly mean frequency and how many hours lay within near_hz of them (a level held for hours is a limit; a single hour
may be demand). A defrost lasts minutes, so it barely moves an hourly mean. Only these aggregates, the unit (the Model;
for an unsupported one HeishaMon's model string and the unit codes in it) and the HeishaOpt version go into the
prefilled GitHub issue (form heat_pump_report.yml, with the Model's accuracy numbers in the same report); the user
reviews and submits it on GitHub, nothing is sent automatically. Pure Python except the part's fetch."""
from __future__ import annotations

import logging
import re
from urllib.parse import urlencode

from ..config import CFG
from ..models.linalg import _ok
from ..models.model_support import DOCS, FIRST_DAYS, REPO
from ..models.rounding import rnd
from ..part import Part

_LOGGER = logging.getLogger(__name__)
_C = CFG["frequency_report"]
DAYS = int(_C["days"])
REFRESH_S = float(_C["refresh_h"]) * 3600.0
DHW_KW = float(CFG["fit"]["dhw_max_kw"])
DHW_TANK_K = float(_C["dhw_tank_k"])
MAX_JUMP_K = float(_C["max_jump_k"])
NEAR_HZ = float(_C["near_hz"])
MIN_HOURS = int(_C["min_hours"])

FORMAT = 1
STEERABLE, SUPPORTED, UNSUPPORTED = "steerable", "supported", "unsupported"
ISSUE = "limits_not_verified"           # the repair issue: mode on chosen for a Supported (not Steerable) Model
# the repair issue: mode on chosen for a Steerable Model not yet tried on a user's unit
UNTESTED = "untested_model_on"
# the repair issue: mode on chosen with a PanaProxy, its risk (no fallback) not confirmed yet: shadow until then
PANA_RISK = "panaproxy_no_safety_net"


# ------------------------------------------------------------------------------------------------ the steering gate
def steering_support(model_code: str | None, entry: dict | None, panaproxy: bool = False) -> dict:
    """{state, reason}: STEERABLE when the catalogue entry says so (its minimum and maximum frequency verified),
    SUPPORTED for any other entry (shadow only; also an entry without a state, from a catalogue before ADR-0011),
    UNSUPPORTED without an entry. panaproxy: the same, marked with link (experimental, no fallback rules)."""
    if panaproxy:
        return {**steering_support(model_code, entry), "link": "panaproxy"}
    if entry and entry.get("state") == STEERABLE:
        return {"state": STEERABLE, "reason": None, "user_validated": bool(entry.get("user_validated"))}
    if entry:
        return {"state": SUPPORTED,
                "reason": f"the frequency limits of {model_code or 'this Model'} are not verified yet: shadow only"}
    return {"state": UNSUPPORTED,
            "reason": f"no fitted model for {model_code or 'this heat pump (model unknown)'}: not supported"}


# ------------------------------------------------------------------------------------------------ the hourly report
DHW_SIGNALS = (("dhw", "heat_power"), ("valve_max", "valve"), ("tank_rng", "tank_temp"))


def hot_water(r: dict, dhw_kw: float = DHW_KW, tank_k: float = DHW_TANK_K) -> bool | None:
    """Whether the hour had hot water: True by any signal, False when at least one signal has a value and none says so,
    None when none has a value (the hour cannot be told apart from heating)."""
    known = False
    for key, _name in DHW_SIGNALS:
        v = r.get(key)
        if not _ok(v):
            continue
        known = True
        if (key == "dhw" and v > dhw_kw) or (key == "valve_max" and v >= 0.5) or (key == "tank_rng" and v >= tank_k):
            return True
    return False if known else None


def cooling(r: dict) -> bool | None:
    """Whether the hour was cooling: the water left colder than it returned on average (a defrost lasts minutes, so the
    mean of an hour with one stays above), None when the outlet or the inlet has no value."""
    out, back = r.get("flow"), r.get("inlet")
    return out < back if _ok(out) and _ok(back) else None


def _per_degree(hours: dict[int, list[float]], near_hz: float) -> list[dict]:
    """{°C: the hourly mean frequencies} -> the report's lines: the lowest and highest, and the hours near them."""
    out = []
    for t in sorted(hours):
        v = hours[t]
        lo, hi = min(v), max(v)
        out.append({"outdoor_c": t, "hours": len(v), "min_hz": rnd(lo, "frequency_hz"),
                    "max_hz": rnd(hi, "frequency_hz"),
                    "near_min_hours": sum(1 for x in v if x <= lo + near_hz),
                    "near_max_hours": sum(1 for x in v if x >= hi - near_hz)})
    return out


def hourly_limits(rows: list[dict], min_run_hz: float, dhw_kw: float = DHW_KW,
                  max_jump_k: float = MAX_JUMP_K, near_hz: float = NEAR_HZ, t_max: float = 20.0,
                  tank_k: float = DHW_TANK_K) -> dict:
    """Hourly statistics rows (recorder.read_rows: f, fmin, hp_out, dhw, valve_max, tank_rng, flow, inlet, heater,
    hp_jump) -> {bins, hours, period, hot_water, cooling}: per 1 °C of the unit's own reading {outdoor_c, hours,
    min_hz, max_hz, near_min_hours, near_max_hours}; hot_water: {by (the signals that had values), left_out_hours,
    unfiltered_hours (used hours none of them covered)}; cooling: {hours, unfiltered_hours (used hours without the
    water's temperatures), bins: the same per °C, as warm as it gets}."""
    bins: dict[int, list[float]] = {}
    cool: dict[int, list[float]] = {}
    used = []
    by: set[str] = set()
    left_out = unfiltered = unchecked = 0
    for r in rows:
        f, fmin, t = r.get("f"), r.get("fmin"), r.get("hp_out")
        if not (_ok(f) and _ok(fmin) and _ok(t)) or fmin < min_run_hz / 2:
            continue                                  # stopped during the hour (or no data)
        cold = cooling(r)
        if fmin < min_run_hz and not cold:
            continue                                  # cooling runs slower than the slowest heating
        by.update(name for key, name in DHW_SIGNALS if _ok(r.get(key)))
        hw = hot_water(r, dhw_kw, tank_k)
        if hw:
            left_out += 1
            continue                                  # hot water: its own limits
        if r.get("heater") is True or (_ok(r.get("hp_jump")) and r["hp_jump"] > max_jump_k):
            continue                                  # backup heater, or the reading jumped (sensor switch)
        if cold:
            cool.setdefault(round(t), []).append(float(f))
            continue                                  # cooling: its own limits
        if t > t_max:
            continue                                  # no heating limits this warm (cooling, hot water)
        bins.setdefault(round(t), []).append(float(f))
        used.append(r["ts"])
        unfiltered += hw is None
        unchecked += cold is None
    return {"bins": _per_degree(bins, near_hz), "hours": len(used), "period": (min(used), max(used)) if used else None,
            "hot_water": {"by": [n for _k, n in DHW_SIGNALS if n in by], "left_out_hours": left_out,
                          "unfiltered_hours": unfiltered},
            "cooling": {"hours": sum(map(len, cool.values())), "unfiltered_hours": unchecked,
                        "bins": _per_degree(cool, near_hz)}}


_UNIT = re.compile(r"^(?:(?:WH|KIT)-)?[A-Z]{2,4}\d{2,4}[A-Z0-9]{1,6}$")


def unit_codes(raw: str | None) -> list[str]:
    """The Panasonic unit codes in HeishaMon's model string (TOP92 label, e.g. "WH-SXC09H3E5 9 1ph T-CAP" or
    "WH-UD09JE5 / WH-SDC0709J3E5"): what tells the maintainer the unit when HeishaOpt has no Model for it. The
    10-byte signature has none (it goes into the report as it is)."""
    out: list[str] = []
    for w in re.split(r"[\s/,;()]+", str(raw or "").upper()):
        if _UNIT.match(w) and w not in out:
            out.append(w)
    return out[:4]


# why HeishaOpt has no Model (model_status: the panel's notice and the report; no entity name): "no_sensor" (no
# HeishaMon model sensor in the setup), "no_state" (it reports nothing), "not_recognised" (it reports a string no Model
# matches), "by_hand" (a Model chosen in the setup), "off" (Model none), "auto" (recognised) (#16: an empty report)


def report(model_code: str | None, version: str | None, res: dict, period_dates: tuple[str, str] | None,
           signature: str | None = None, hp_model_setting: str | None = None, model_status: str | None = None,
           tank: bool | None = None, connection: str | None = None) -> dict:
    """The report's fields. For a Model HeishaOpt does not know (no catalogue entry: model None) what IS known names
    the unit: HeishaMon's model string (top92: the 10 bytes or its label), the unit codes in it and a Model chosen by
    hand in the setup (not auto / none)."""
    hand = hp_model_setting if hp_model_setting not in (None, "", "auto", "none") else None
    return {"heishaopt_frequency_report": FORMAT, "model": model_code or None, "top92": signature,
            "unit_codes": unit_codes(signature), "hp_model_setting": hand,
            "model_status": None if model_code else model_status,
            "heishaopt_version": version or "unknown", "connection": connection,
            "period": list(period_dates) if period_dates else None, "running_hours": res.get("hours", 0),
            "tank": tank, "hot_water": res.get("hot_water"), "cooling": res.get("cooling"),
            "cooling_bins": (res.get("cooling") or {}).get("bins") or [], "bins": res.get("bins") or []}


def title(rep: dict) -> str:
    """The issue title: the Model, else the first unit code HeishaMon reports, else its model string."""
    name = rep.get("model") or (rep.get("unit_codes") or [None])[0] or rep.get("hp_model_setting") or rep.get("top92")
    return "Heat pump report: " + (str(name)[:40] if name else "unknown Model")


def _line(b: dict) -> str:
    return (f"  - [{b['outdoor_c']}, {b['hours']}, {b['min_hz']:g}, {b['max_hz']:g}, {b['near_min_hours']}, "
            f"{b['near_max_hours']}]")


def to_yaml(rep: dict) -> str:
    """Compact: one line per 1 °C bin (fits a GitHub link)."""
    def v(x):
        if x is None:
            return "null"
        if isinstance(x, str):
            return '"' + x.replace('"', "'") + '"'
        return f"{x:g}" if isinstance(x, float) else str(x)
    lines = [f"heishaopt_frequency_report: {rep['heishaopt_frequency_report']}", f"model: {v(rep['model'])}",
             f"top92: {v(rep.get('top92'))}",
             "unit_codes: [" + ", ".join(v(u) for u in rep.get("unit_codes") or []) + "]"]
    if rep.get("hp_model_setting"):
        lines.append(f"hp_model_setting: {v(rep['hp_model_setting'])}")
    if rep.get("model_status"):                   # no Model: why (no sensor, no state, not recognised)
        lines.append(f"model_status: {v(rep['model_status'])}")
    lines.append(f"heishaopt_version: {v(rep['heishaopt_version'])}")
    if rep.get("connection"):                     # HeishaMon or PanaProxy
        lines.append(f"connection: {v(rep['connection'])}")
    lines += [
             "period: " + ("[" + ", ".join(v(p) for p in rep["period"]) + "]" if rep.get("period") else "null"),
             f"running_hours: {rep['running_hours']}"]
    if rep.get("tank") is not None:               # HeishaMon's DHW installed (TOP100): no tank, nothing to filter
        lines.append(f"tank: {'true' if rep['tank'] else 'false'}")
    hw = rep.get("hot_water")
    # how hot-water hours were left out (#20): by which signals, and how many
    if hw is not None:
        lines.append("hot_water: {by: [" + ", ".join(v(n) for n in hw.get("by") or []) + "], left_out_hours: "
                     f"{hw.get('left_out_hours', 0)}, unfiltered_hours: {hw.get('unfiltered_hours', 0)}}}")
    cold = rep.get("cooling")
    if cold is not None:                          # cooling hours, apart (#62), and how many could not be checked
        lines.append(f"cooling: {{hours: {cold['hours']}, unfiltered_hours: {cold['unfiltered_hours']}}}")
    lines += [
             "# per 1 C of the unit's own outdoor reading: [outdoor_c, hours, min_hz, max_hz, near_min_hours, "
             "near_max_hours]",
             "bins:"]
    lines += [_line(b) for b in rep["bins"]]
    if rep.get("cooling_bins"):                   # the same while cooling: a unit that never cools has none
        lines += ["cooling_bins:", *map(_line, rep["cooling_bins"])]
    return "\n".join(lines) + "\n"


MAX_URL = 8000      # GitHub refuses longer /issues/new links (~8 KB); one line per 1 °C stays far below it


def report_text(rep: dict | None, model_yaml: str | None = None) -> str:
    """The form's *Report* field: the Model's accuracy numbers (ha/model_report.py) and the frequency limits, each in
    its own ```yaml block (tools/modelbuild/user_reports.py finds its own by the first key); either may be missing."""
    return "\n\n".join("```yaml\n" + y + "```" for y in (model_yaml, to_yaml(rep) if rep else None) if y)


def issue_url(rep: dict, model_yaml: str | None = None) -> str:
    """The prefilled issue (form heat_pump_report.yml, field `report`; model_yaml: the accuracy numbers with it). Over
    MAX_URL (cannot happen with one line per 1 °C, a defence) the bins with the fewest hours are dropped first, so the
    link still opens."""
    rep = dict(rep)
    while True:
        q = urlencode({"template": "heat_pump_report.yml", "title": title(rep), "report": report_text(rep, model_yaml)})
        url = f"{REPO}/issues/new?{q}"
        both = [(part, b) for part in ("bins", "cooling_bins") for b in rep.get(part) or []]
        if len(url) <= MAX_URL or not both:
            return url
        part, drop = min(both, key=lambda x: x[1]["hours"])
        rep[part] = [b for b in rep[part] if b is not drop]


# ------------------------------------------------------------------------------------------------ the coordinator part
class FrequencyReport(Part):
    """The steering gate and the report from the recorder (Home Assistant only in the fetch)."""

    _freq_report: dict | None = None
    _freq_report_at: float = 0.0
    _freq_report_busy: bool = False
    _support_logged: str | None = None

    _support_cache: tuple | None = None

    _issue_open: bool | None = None

    def steering_live(self) -> bool:
        """Mode on and the Model Steerable (verified limits): HeishaOpt writes to the heat pump (else shadow). Mode on
        for a Supported Model raises the repair issue (limits not verified), anything else clears it. With a PanaProxy
        only once its risk is confirmed: a mode on chosen while it was shadow only must not start to steer by itself."""
        on = self.settings.get("mode") == "on"
        st = self.steering_support()
        self._limits_issue(on and st["state"] == SUPPORTED, st)
        self._untested_issue(on and st["state"] == STEERABLE and not st.get("user_validated"))
        ask = on and self.risk_open()
        self._pana_issue(ask)
        return on and st["state"] == STEERABLE and not ask

    # a PanaProxy has no fallback for when Home Assistant stops: the user confirms that once (repairs.py; stored)
    pana_ack: bool = False
    _pana_open: bool = False

    def risk_open(self) -> bool:
        """A PanaProxy with a Steerable Model whose risk the user has not confirmed yet."""
        st = self.steering_support()
        return st["state"] == STEERABLE and st.get("link") == "panaproxy" and not self.pana_ack

    def acknowledge_risk(self) -> None:
        """The user confirmed steering through a PanaProxy without a fallback (repairs.py): stored, not asked again."""
        self.pana_ack = True
        self.coord.save_soon()
        ent = getattr(self.coord, "_entities", {}).get("mode")            # it showed shadow until now
        if ent is not None and getattr(ent, "hass", None) is not None:
            ent.async_write_ha_state()

    def _pana_issue(self, want: bool) -> None:
        if want == self._pana_open:
            return
        self._pana_open = want
        try:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            if want:
                ir.async_create_issue(self.hass, DOMAIN, PANA_RISK, is_fixable=True, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=PANA_RISK)
            else:
                ir.async_delete_issue(self.hass, DOMAIN, PANA_RISK)
        except Exception as err:  # noqa: BLE001 - a notice only: never break the control tick
            _LOGGER.debug("PanaProxy issue: %s", err)

    # Mode on for a Steerable Model that has not run on a user's own unit yet (the catalogue's user_validated: an
    # accepted Model report; the L Series at the 2026.12 beta): a select cannot ask for a confirmation, so a fixable
    # repair issue says so the first time; confirming it (repairs.py) stores the Model as acknowledged and the issue is
    # not raised again for it. The panel asks the same before it selects on (heishaopt-panel.js).
    untested_ack: set | None = None
    _untested_open: str | None = None

    def acknowledge_untested(self, code: str | None) -> None:
        """The user confirmed the warning for this Model (repairs.py): stored, never raised again for it."""
        if not code:
            return
        if self.untested_ack is None:
            self.untested_ack = set()
        self.untested_ack.add(code)
        self.coord.save_soon()

    def _untested_issue(self, want: bool) -> None:
        code = getattr(self.coord.local_fit, "model_code", None)
        target = code if want and code and code not in (self.untested_ack or set()) else None
        if target == self._untested_open:
            return
        self._untested_open = target
        try:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            if target is None:
                ir.async_delete_issue(self.hass, DOMAIN, UNTESTED)
                return
            ir.async_create_issue(self.hass, DOMAIN, UNTESTED, is_fixable=True, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key=UNTESTED, data={"model": code},
                                  translation_placeholders={"model": f"WH-{code}", "docs": DOCS,
                                                            "first_days": FIRST_DAYS})
        except Exception as err:  # noqa: BLE001 - a notice only: never break the control tick
            _LOGGER.debug("untested-Model issue: %s", err)

    def _limits_issue(self, want: bool, st: dict) -> None:
        """The repair issue "limits not verified": raised once while mode on runs as shadow for a Supported Model."""
        if want == bool(self._issue_open):
            return
        self._issue_open = want
        try:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            if not want:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE)
                return
            code = getattr(self.coord.local_fit, "model_code", None)
            ir.async_create_issue(self.hass, DOMAIN, ISSUE, is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key=ISSUE,
                                  translation_placeholders={"model": f"WH-{code}" if code else "this heat pump",
                                                            "reason": str(st.get("reason")),
                                                            "docs": DOCS})
        except Exception as err:  # noqa: BLE001 - a notice only: never break the control tick
            _LOGGER.debug("limits issue: %s", err)

    def steering_support(self) -> dict:
        """The gate for this unit's Model (cached per Model: called on every control tick)."""
        from ..models.catalogue import entry_for
        code = getattr(self.coord.local_fit, "model_code", None)
        pana = getattr(self.coord, "panaproxy", None) is not None
        if self._support_cache is not None and self._support_cache[0] == ((code, "PanaProxy") if pana else code):
            return self._support_cache[1]
        st = steering_support(code, entry_for(code), pana)
        self._support_cache = ((code, "PanaProxy") if pana else code, st)
        if st["state"] != self._support_logged:
            self._support_logged = st["state"]
            ent = getattr(self.coord, "_entities", {}).get("mode")   # the Mode select offers "on" only when steerable:
            if ent is not None and getattr(ent, "hass", None) is not None:   # redraw it (its options and state)
                self.hass.loop.call_soon_threadsafe(ent.async_write_ha_state)
            if st["state"] != STEERABLE:
                _LOGGER.info("HeishaOpt does not steer %s (%s); mode on runs as shadow. The panel asks for the "
                             "unit's frequency data.", code or "this heat pump", st["reason"])
        return st

    async def async_frequency_report(self, force: bool = False) -> None:
        """Read the recorder's hourly statistics (frequency, the unit's outdoor reading, hot water, heater hours) and
        aggregate them; at most every refresh_h hours."""
        import time as _time
        from ..const import (SRC_DHW, SRC_FREQ, SRC_HEATER_H, SRC_INLET, SRC_OUT_HP, SRC_OUTLET, SRC_TANK_TEMP,
                             SRC_VALVE)
        from ..history.recorder import last_hour_end, read_rows
        if self._freq_report_busy or (not force and _time.time() - self._freq_report_at < REFRESH_S
                                      and self._freq_report is not None):
            return
        src = getattr(self.coord, "sources", {}) or {}
        need = [k for k in (SRC_FREQ, SRC_OUT_HP) if not src.get(k)]
        if need:
            self._freq_report = {"missing": need, "hours": 0, "bins": [], "period": None}
            self._freq_report_at = _time.time()
            return
        self._freq_report_busy = True
        try:
            from datetime import timedelta
            from homeassistant.util import dt as dt_util
            end = last_hour_end()
            rows, _missing = await read_rows(self.hass, src,
                                             {SRC_FREQ, SRC_OUT_HP, SRC_DHW, SRC_HEATER_H, SRC_TANK_TEMP, SRC_VALVE,
                                              SRC_OUTLET, SRC_INLET},
                                             end - timedelta(days=DAYS), end, "hour")
            limits = self.coord.local_fit.frequency_limits()
            warmest = float(limits.rows[-1]["outdoor_c"]) if limits else 20.0
            res = await self.hass.async_add_executor_job(hourly_limits, rows, self.coord.unit_live.run_hz(), DHW_KW,
                                                         MAX_JUMP_K, NEAR_HZ,
                                                         warmest, DHW_TANK_K)
            if res["period"]:
                res["period_dates"] = tuple(dt_util.utc_from_timestamp(t).date().isoformat() for t in res["period"])
            self._freq_report = res
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Frequency report failed: %s", err)
            self._freq_report = {"error": str(err), "hours": 0, "bins": [], "period": None}
        finally:
            self._freq_report_at = _time.time()
            self._freq_report_busy = False

    def _tank(self) -> bool | None:
        """HeishaMon's DHW installed (TOP100) now: False = no tank (nothing to filter), None = not known."""
        from ..const import SRC_DHW_INSTALLED
        eid = (getattr(self.coord, "sources", {}) or {}).get(SRC_DHW_INSTALLED)
        st = self.hass.states.get(eid) if eid else None
        if st is None or str(st.state).lower() in ("unknown", "unavailable", ""):
            return None
        return str(st.state).lower() in ("on", "1", "true", "yes", "installed")

    def _model_raw(self) -> str | None:
        """HeishaMon's model string (TOP92: bytes or label) as the model sensor shows it; no entity name."""
        from ..const import SRC_MODEL
        eid = (getattr(self.coord, "sources", {}) or {}).get(SRC_MODEL)
        st = self.hass.states.get(eid) if eid else None
        from .model_bytes import effective_raw
        raw = effective_raw(st.state if st is not None else None,
                            # bytes from MQTT while unknown
                            getattr(getattr(self.coord, "model_bytes", None), "signature", None))
        return None if raw is None else raw[:80]

    def model_status(self) -> str:
        """Why HeishaOpt has (no) Model (the statuses above), without the sensor's name."""
        from ..const import SRC_MODEL
        choice = self.settings.get("hp_model") or "auto"
        if choice == "none":
            return "off"
        if choice != "auto":
            return "by_hand"
        if getattr(self.coord.local_fit, "model_code", None):
            return "auto"
        if not (getattr(self.coord, "sources", {}) or {}).get(SRC_MODEL):
            return "no_sensor"
        return "no_state" if self._model_raw() is None else "not_recognised"

    def support_panel(self, model_yaml: str | None = None) -> dict:
        """The panel's box: the gate, the report's numbers and the prefilled issue link (None below min_hours), with the
        Model's accuracy numbers (model_yaml) in the same issue."""
        from .unit_live import _integration_version
        st = self.steering_support()
        res = self._freq_report or {}
        out = {**st, "model": getattr(self.coord.local_fit, "model_code", None), "hours": res.get("hours", 0),
               "min_hours": MIN_HOURS,
               "missing": res.get("missing"), "error": res.get("error"), "ready": self._freq_report is not None,
               "url": None, "bins": len(res.get("bins") or [])}
        # hours where hot water could not be told apart (no hot-water heat, valve or tank statistics) while a tank may
        # be there: the panel says so, a hot-water run there looks like a heating maximum (#20)
        hw = res.get("hot_water") or {}
        out["hot_water_unfiltered"] = (hw.get("unfiltered_hours", 0) if self._tank() is not False else 0)
        # a Steerable Model not yet tried on a user's unit: the panel asks before it selects mode on (until confirmed)
        out["untested"] = bool(st["state"] == STEERABLE and not st.get("user_validated")
                               and out["model"] not in (self.untested_ack or set()))
        out["risk_open"] = self.risk_open()          # a PanaProxy: the panel tells the risk before it selects mode on
        raw = self._model_raw()
        out["top92"], out["units"] = raw, unit_codes(raw)    # the panel names the unit by these when no Model is known
        out["model_status"] = self.model_status()
        if res.get("hours", 0) >= MIN_HOURS:          # every state: a Steerable Model's report checks its limits
            rep = report(out["model"], _integration_version(), res, res.get("period_dates"), raw,
                         self.settings.get("hp_model"), out["model_status"], self._tank(), self.coord.connection())
            out["url"] = issue_url(rep, model_yaml)
            out["text"] = report_text(rep, model_yaml)
        return out
