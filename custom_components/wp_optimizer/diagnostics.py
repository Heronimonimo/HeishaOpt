"""Download diagnostics (Settings → Devices & services → HeishaOpt → ⋮ → Download diagnostics), for a bug report
(.github/ISSUE_TEMPLATE/bug_report.yml): the version, the Model and its support, the mode, the health, the last plan and
fit messages, the sources in use and the settings. No location, no history; HeishaMon's address is redacted."""
from __future__ import annotations

REDACT = {"heishamon_host"}


def _clean(v):
    if isinstance(v, dict):
        return {str(k): ("**redacted**" if k in REDACT else _clean(x)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v if isinstance(v, (int, float, str, bool)) or v is None else str(v)


def diagnostics(coord, entry) -> dict:
    """The diagnostics of the running coordinator (pure: also used by the tests)."""
    from .ha.panel import _version
    out: dict = {"version": _version(), "options": _clean(dict(getattr(entry, "options", None) or {}))}
    if coord is None:
        out["loaded"] = False
        return out
    st, det = coord.health()
    support = coord.frequency_report.steering_support()
    fit = coord.local_fit.fit
    out.update({
        "loaded": True,
        "connection": coord.connection(),          # HeishaMon or PanaProxy
        "model": coord.local_fit.model_code, "model_reason": coord.local_fit.model_reason, "support": _clean(support),
        "mode": coord.settings.get("mode"),
        "steering_live": coord.settings.get("mode") == "on" and support.get("state") == "steerable",
        "health": {"state": st, **_clean(det)},
        "plan_message": coord.plan_message,
        "fit": {"message": getattr(fit, "message", None), "ok": getattr(fit, "ok", None),
                "fitted_at": coord.local_fit.fit_at.isoformat() if coord.local_fit.fit_at else None,
                "applied_at": coord.local_fit.fit_applied_at},
        "first_start": coord.first_start,
        "unit_map": _clean(coord.unit_map.unit_map_info()),
        "tank": _clean(coord.local_fit.tank_info()),   # None without a hot-water tank (ADR-0012)
        "sources": _clean(coord.sources),
        "heat_meter": ({"on": True, **coord.meter_offset.info()} if getattr(coord, "meter_on", False) else {"on": False}),
        "settings": _clean({k: v for k, v in coord.settings.items() if not k.startswith("p_")}),
        "learned": _clean({k: v for k, v in coord.settings.items() if k.startswith("p_")}),
    })
    return out


async def async_get_config_entry_diagnostics(hass, entry) -> dict:
    coord = getattr(entry, "runtime_data", None)
    try:
        return diagnostics(coord, entry)
    except Exception as err:  # noqa: BLE001 - a download should never fail outright
        return {"error": str(err), "options": _clean(dict(entry.options or {}))}
