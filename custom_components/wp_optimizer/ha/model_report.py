"""Report model accuracy (step 8, docs/model-reports.md "Model reports"): a prefilled GitHub issue from the *Model
report* form (.github/ISSUE_TEMPLATE/model_report.yml, label model-report) with only the local accuracy numbers, the
Model and the HeishaOpt version: no location, no entity names, no raw data. Opt-in: HeishaOpt only builds the link;
the user opens it, reviews the text and submits the issue on GitHub. Pure Python except where noted."""
from __future__ import annotations
from ..models.model_support import REPO

from urllib.parse import urlencode
from ..models.rounding import rnd

FORMAT = 1                                  # heishaopt_model_report (docs/model-reports.md)
LIMIT_KEYS = ("min_hz", "min_stable_hz", "max_hz")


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
           limits: list[dict] | None) -> dict:
    """The report's fields (format docs/model-reports.md)."""
    out = {"heishaopt_model_report": FORMAT, "model": model or "unknown", "heishaopt_version": version or "unknown",
           "map_version": map_version,
           "electricity_mae_pct": _num((elec or {}).get("abs_err_pct"), "percent"),
           "electricity_bias_pct": _num((elec or {}).get("bias_pct"), "percent")}
    rows = []
    for r in limits or []:
        if r.get("origin") != "learned":
            continue
        vals = {k: _num(r.get(k), "frequency_hz") for k in LIMIT_KEYS if _num(r.get(k), "frequency_hz") is not None}
        if vals and _num(r.get("outdoor_c"), "temperature") is not None:
            rows.append({"outdoor_c": _num(r["outdoor_c"], "temperature"), **vals})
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


def model_report(c) -> dict:
    """The Model report of the running coordinator c: {"report", "yaml", "url"} (the clock only from Home Assistant)."""
    import time as _time
    from ..heatpump.unit_live import _integration_version
    try:
        lim = (c.local_fit.frequency_limits() or {}).get("rows")
    except Exception:  # noqa: BLE001
        lim = None
    from ..models.unit_map import entry_for
    map_version = ((entry_for(getattr(c.local_fit, "model_code", None)) or {}).get("map") or {}).get("version")
    rep = report(getattr(c.local_fit, "model_code", None), _integration_version(), map_version,
                 c.unit_map._track_stats(_time.time() - 86400) if hasattr(c.unit_map, "_track_stats") else None, lim)
    return {"report": rep, "yaml": to_yaml(rep), "url": issue_url(rep)}
