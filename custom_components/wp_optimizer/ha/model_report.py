"""The Heat pump report (docs/model-reports.md): one prefilled GitHub issue
(.github/ISSUE_TEMPLATE/heat_pump_report.yml) with two parts, each there once the install has it: how far the fitted
model is off here (this module: the Model, the version and the accuracy numbers of the last day) and the compressor's
frequency limits from the history (heatpump/frequency_report.py). No location, no entity names, no raw data. Opt-in:
HeishaOpt only builds the link; the user opens it, reviews the text and submits the issue on GitHub. Until 2026.12.0b50
these were two buttons and two issues, and the second was often never sent. Pure Python except where noted."""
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


def report(model: str | None, version: str | None, model_version: str | None, elec: dict | None,
           connection: str | None = None) -> dict:
    """The report's fields (format docs/model-reports.md). Frequency limits are not in it: they go through the
    frequency report (heatpump/frequency_report.py), from the unit's own history."""
    return {"heishaopt_model_report": FORMAT, "model": model or "unknown", "heishaopt_version": version or "unknown",
            "model_version": model_version, "connection": connection,
            "electricity_mae_pct": _num((elec or {}).get("abs_err_pct"), "percent"),
            "electricity_bias_pct": _num((elec or {}).get("bias_pct"), "percent"),
            "heat_mae_pct": _num((elec or {}).get("heat_abs_err_pct"), "percent"),
            "heat_bias_pct": _num((elec or {}).get("heat_bias_pct"), "percent")}


def to_yaml(rep: dict) -> str:
    return "\n".join(f"{k}: {_yv(v)}" for k, v in rep.items()) + "\n"


def issue_url(rep: dict) -> str:
    """The new-issue link with the Heat pump report form prefilled with this part only (GitHub fills an issue form's
    field from the query parameter named by its id: `report`)."""
    q = urlencode({"template": "heat_pump_report.yml", "title": f"Heat pump report: {rep.get('model') or 'unknown'}",
                   "report": "```yaml\n" + to_yaml(rep) + "```"})
    return f"{REPO}/issues/new?{q}"


def usable(rep: dict) -> bool:
    """A known Model and at least one accuracy number: without them this part says nothing."""
    return rep.get("model") not in (None, "unknown") and any(rep.get(k) is not None
                                                             for k in ("electricity_bias_pct", "heat_bias_pct"))


def heat_pump_report(c) -> dict:
    """The report of the running coordinator c: {"url", "text" (the form's Report field), "model", "frequency" (which
    parts it has), "support" (frequency_report.support_panel)}; url and text None while neither part is there."""
    m = model_report(c)
    y = m["yaml"] if usable(m["report"]) else None
    s = c.frequency_report.support_panel(y)
    if s.get("url"):
        url, text = s["url"], s["text"]
    else:
        url, text = (m["url"], "```yaml\n" + y + "```") if y else (None, None)
    return {"url": url, "text": text, "model": bool(y), "frequency": bool(s.get("url")), "support": s}


def model_report(c) -> dict:
    """The accuracy part of the running coordinator c: {"report", "yaml", "url"} (the clock only from Home
    Assistant)."""
    import time as _time
    from ..heatpump.unit_live import _integration_version
    from ..models.fitted_unit import VERSION
    from ..models.catalogue import entry_for
    model_version = VERSION if entry_for(getattr(c.local_fit, "model_code", None)) else None
    rep = report(getattr(c.local_fit, "model_code", None), _integration_version(), model_version,
                 c.unit_live._track_stats(_time.time() - 86400) if hasattr(c.unit_live, "_track_stats") else None,
                 c.connection())
    return {"report": rep, "yaml": to_yaml(rep), "url": issue_url(rep)}
