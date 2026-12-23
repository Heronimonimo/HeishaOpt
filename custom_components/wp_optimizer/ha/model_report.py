"""Report model accuracy (step 8, docs/model-reports.md "Model reports"): a prefilled GitHub issue from the *Model
report* form (.github/ISSUE_TEMPLATE/model_report.yml, label model-report) with only the local accuracy numbers, the
Model and the HeishaOpt version: no location, no entity names, no raw data. Opt-in: HeishaOpt only builds the link;
the user opens it, reviews the text and submits the issue on GitHub. Pure Python except where noted."""
from __future__ import annotations
from ..models.model_support import REPO

from urllib.parse import urlencode
from ..models.rounding import rnd

FORMAT = 1                                  # heishaopt_model_report (docs/model-reports.md)


def _num(v, kind: str):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return rnd(f, kind) if f == f else None


def _yv(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def report(model: str | None, version: str | None, map_version: str | None, elec: dict | None,
           connection: str | None = None) -> dict:
    """The report's fields (format docs/model-reports.md). Frequency limits are not in it: they go through the
    frequency report (heatpump/frequency_report.py), from the unit's own history."""
    return {"heishaopt_model_report": FORMAT, "model": model or "unknown", "heishaopt_version": version or "unknown",
            "map_version": map_version, "connection": connection,
            "electricity_mae_pct": _num((elec or {}).get("abs_err_pct"), "percent"),
            "electricity_bias_pct": _num((elec or {}).get("bias_pct"), "percent"),
            "heat_mae_pct": _num((elec or {}).get("heat_abs_err_pct"), "percent"),
            "heat_bias_pct": _num((elec or {}).get("heat_bias_pct"), "percent")}


def to_yaml(rep: dict) -> str:
    return "\n".join(f"{k}: {_yv(v)}" for k, v in rep.items()) + "\n"


def issue_url(rep: dict) -> str:
    """The new-issue link with the Model report form prefilled (GitHub fills an issue form's field from the query
    parameter named by its id: `report`)."""
    body = "```yaml\n" + to_yaml(rep) + "```"
    q = urlencode({"template": "model_report.yml", "labels": "model-report",
                   "title": f"Model report: {rep.get('model') or 'unknown'}", "report": body})
    return f"{REPO}/issues/new?{q}"


def model_report(c) -> dict:
    """The Model report of the running coordinator c: {"report", "yaml", "url"} (the clock only from Home Assistant)."""
    import time as _time
    from ..heatpump.unit_live import _integration_version
    from ..models.unit_map import entry_for
    map_version = ((entry_for(getattr(c.local_fit, "model_code", None)) or {}).get("map") or {}).get("version")
    rep = report(getattr(c.local_fit, "model_code", None), _integration_version(), map_version,
                 c.unit_map._track_stats(_time.time() - 86400) if hasattr(c.unit_map, "_track_stats") else None,
                 c.connection())
    return {"report": rep, "yaml": to_yaml(rep), "url": issue_url(rep)}
