"""Report model accuracy (step 8, docs/support-levels.md "Model reports"): a prefilled GitHub issue from the *Model
report* form (.github/ISSUE_TEMPLATE/model_report.yml, label model-report) with only the local accuracy numbers, the
Model and the HeishaOpt version: no location, no entity names, no raw data. Opt-in: HeishaOpt only builds the link;
the user opens it, reviews the text and submits the issue on GitHub. Pure Python except where noted."""
from __future__ import annotations

import statistics as S
from urllib.parse import urlencode

REPO = "https://github.com/Heronimonimo/HeishaOpt"
FORMAT = 1                                  # heishaopt_model_report (docs/support-levels.md)
LIMIT_KEYS = ("min_hz", "min_stable_hz", "max_hz")


def _num(v, nd=2):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, nd) if f == f else None


def _yv(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def heat_numbers(daily_factors: list[float]) -> tuple[float | None, float | None]:
    """(mean abs error %, bias %) of the model's heat from the daily Unit heat factors (measured = model × factor, so
    the model's error that day is 1/factor − 1)."""
    errs = [100 * (1 / f - 1) for f in daily_factors if isinstance(f, (int, float)) and f > 0]
    if not errs:
        return None, None
    return round(S.fmean(abs(e) for e in errs), 2), round(S.fmean(errs), 2)


def report(model: str | None, version: str | None, fit_round: str | None, daily_factors: list[float],
           elec: dict | None, unit_heat_factor: float | None, limits: list[dict] | None) -> dict:
    """The report's fields (format docs/support-levels.md)."""
    mae, bias = heat_numbers(daily_factors)
    out = {"heishaopt_model_report": FORMAT, "model": model or "unknown", "heishaopt_version": version or "unknown",
           "fitted_model_round": fit_round, "heating_days": len([f for f in daily_factors if f]),
           "electricity_mae_pct": _num((elec or {}).get("abs_err_pct")),
           "electricity_bias_pct": _num((elec or {}).get("bias_pct")),
           "heat_mae_pct": mae, "heat_bias_pct": bias, "unit_heat_factor": _num(unit_heat_factor, 4)}
    rows = []
    for r in limits or []:
        if r.get("origin") != "learned":
            continue
        vals = {k: _num(r.get(k), 1) for k in LIMIT_KEYS if _num(r.get(k), 1) is not None}
        if vals and _num(r.get("outdoor_c"), 1) is not None:
            rows.append({"outdoor_c": _num(r["outdoor_c"], 1), **vals})
    out["frequency_limits"] = rows
    return out


def to_yaml(rep: dict) -> str:
    lines = []
    for k, v in rep.items():
        if k == "frequency_limits":
            if not v:
                continue
            lines.append("frequency_limits:")
            for r in v:
                first = True
                for rk, rv in r.items():
                    lines.append(("  - " if first else "    ") + f"{rk}: {_yv(rv)}")
                    first = False
            continue
        lines.append(f"{k}: {_yv(v)}")
    return "\n".join(lines) + "\n"


def issue_url(rep: dict) -> str:
    """The new-issue link with the Model report form prefilled (GitHub fills an issue form's field from the query
    parameter named by its id: `report`)."""
    body = "```yaml\n" + to_yaml(rep) + "```"
    q = urlencode({"template": "model_report.yml", "labels": "model-report",
                   "title": f"Model report: {rep.get('model') or 'unknown'}", "report": body})
    return f"{REPO}/issues/new?{q}"


class ModelReportMixin:
    """The coordinator's part (Home Assistant only for the clock)."""

    def model_report(self) -> dict:
        import time as _time
        from .unit_factors import _integration_version, last_days
        try:
            days = last_days(self.unit_daily["heat"], self._day_of(_time.time()), self.fitted_version())
            daily = [v[0] for _, v in days if v and isinstance(v[0], (int, float))]
        except Exception:  # noqa: BLE001 - no daily values yet
            daily = []
        try:
            uhf = self.unit_heat_factor_info().get("value")
        except Exception:  # noqa: BLE001
            uhf = None
        try:
            lim = (self.frequency_limits() or {}).get("rows")
        except Exception:  # noqa: BLE001
            lim = None
        try:
            fit_round = (self.fitted_model().header or {}).get("fit_round")
        except Exception:  # noqa: BLE001
            fit_round = None
        rep = report(getattr(self, "table_key", None), _integration_version(), fit_round, daily,
                     self._track_stats(_time.time() - 86400) if hasattr(self, "_track_stats") else None, uhf, lim)
        return {"report": rep, "yaml": to_yaml(rep), "url": issue_url(rep)}
