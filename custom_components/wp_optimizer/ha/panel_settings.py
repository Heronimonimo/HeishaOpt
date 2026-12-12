"""Every setting editable from the panel's Settings tab (no need for Reconfigure / Configure): the setup and Configure
values, the learned values, the sources (entity mappings), the HeishaMon device, the Power limit schedules, the Other
heat sources and the panel's own visibility. The same checks as the config flow; an options change reloads the
integration (the update listener, as after Configure), a learned value is set at once (no reload).

HeishaMon's address and credentials and the rules installation stay in Configure → HeishaMon: the panel never sees a
password."""
from __future__ import annotations

from ..const import (LEARNED_KEYS, NUM_BY_KEY, OPT_DEVICE, OPT_SETTINGS, OPTION_KEYS, REQUIRED_SOURCES, SELECTS,
                     SETUP_KEYS, SOURCE_KEYS, SWITCHES, TIMES, source_domain)
from .panel import OPT_HIDE_PANEL               # the options flow's switch: the sidebar entry hidden
from .settings_migrate import coerce, entry_settings


def kind_of(key: str) -> str | None:
    if key in NUM_BY_KEY:
        return "number"
    if key in SELECTS:
        return "select"
    if key in SWITCHES:
        return "switch"
    if key in TIMES:
        return "time"
    return None


def setting_meta() -> dict:
    """Per editable value setting: its control (dom), range and step or options, unit and place (setup, options,
    learned)."""
    out = {}
    for place, keys in (("setup", SETUP_KEYS), ("options", OPTION_KEYS), ("learned", LEARNED_KEYS)):
        for k in keys:
            dom = kind_of(k)
            if dom is None:
                continue
            m = {"dom": dom, "place": place}
            if dom == "number":
                n = NUM_BY_KEY[k]
                m.update(min=n.min, max=n.max, step=n.step, unit=n.unit or "")
            elif dom == "select":
                m["options"] = list(SELECTS[k][1])
            out[k] = m
    out[OPT_HIDE_PANEL] = {"dom": "switch", "place": "panel"}
    return out


def options_view(entry) -> dict:
    """The entry's own choices for the panel's editors (not the resolved values: those are in panel_data's sources)."""
    o = dict(entry.options or {})
    return {"sources": {k: o.get(k) for k in SOURCE_KEYS if o.get(k)}, "device": o.get(OPT_DEVICE),
            "schedules": list(o.get(_sched_key()) or []),
            "heat_sources": list(o.get(_heat_key()) or []), "hide_panel": bool(o.get(OPT_HIDE_PANEL)),
            "source_info": source_info(), "device_label": source_labels().get(OPT_DEVICE, "HeishaMon device"),
            "schedules_key": _sched_key(), "heat_sources_key": _heat_key()}


_LABELS: dict | None = None


def source_labels() -> dict:
    """The setup's labels of the sources and the HeishaMon device (translations/en.json, the Sources step first)."""
    global _LABELS
    if _LABELS is None:
        import json
        import os
        out = {}
        try:
            with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "translations", "en.json"),
                      encoding="utf-8") as f:
                steps = json.load(f)["config"]["step"]
            for sid in ("sources", "main", "hybrid", "tariff_dynamic"):
                for k, v in (steps.get(sid, {}).get("data") or {}).items():
                    out.setdefault(k, v)
        except (OSError, ValueError, KeyError):
            pass
        _LABELS = out
    return _LABELS


def source_info() -> list[dict]:
    """The sources in the setup's order: key, label, the entity domains it takes, required or not."""
    lab = source_labels()
    out = []
    for k in SOURCE_KEYS:
        dom = source_domain(k)
        out.append({"key": k, "label": lab.get(k, k), "domains": [dom] if isinstance(dom, str) else list(dom),
                    "required": k in REQUIRED_SOURCES})
    return out


def _sched_key() -> str:
    from ..heatpump.power_limit_schedule import OPT_KEY
    return OPT_KEY


def _heat_key() -> str:
    from ..models.other_heat import OPT_KEY
    return OPT_KEY


def _store(hass, entry, opts: dict) -> None:
    """The options as Configure stores them: the update listener reloads the integration."""
    hass.config_entries.async_update_entry(entry, options=opts)


async def set_setting(hass, entry, key: str, value) -> str | None:
    """One value setting (setup, options or learned) or the panel's visibility; None: done, else why not."""
    coord = getattr(entry, "runtime_data", None)
    if key == OPT_HIDE_PANEL:
        if not isinstance(value, bool):
            return "hide_panel takes true or false"
        opts = dict(entry.options or {})
        opts[OPT_HIDE_PANEL] = value
        _store(hass, entry, opts)
        return None
    if key in LEARNED_KEYS:
        if coord is None:
            return "HeishaOpt is not running"
        err = _range_error(key, value)
        if err:
            return err
        await coord.async_set_learned({key: value})
        return None
    if key not in SETUP_KEYS and key not in OPTION_KEYS:
        return f"{key} is not a setting the panel can change"
    err = _range_error(key, value)
    if err:
        return err
    v = coerce(key, value)
    if v is None:
        return f"{value!r} is not a valid value for {key}"
    s = entry_settings(entry.options)
    if key == "use_alt" and v and not s.get("use_alt"):
        refused = await _alt_gate(coord)
        if refused:
            return refused
    if s.get(key) == v:
        return None
    s[key] = v
    opts = dict(entry.options or {})
    opts[OPT_SETTINGS] = s
    _store(hass, entry, opts)
    return None


def _range_error(key: str, value) -> str | None:
    if key in NUM_BY_KEY:
        n = NUM_BY_KEY[key]
        try:
            v = float(value)
        except (TypeError, ValueError):
            return f"{key} takes a number"
        if not (n.min <= v <= n.max):
            return f"{key}: {v:g} is outside {n.min:g} … {n.max:g}"
    return None


async def _alt_gate(coord) -> str | None:
    """The alternative-sensor boost only with HeishaOpt's defrost guard in HeishaMon's rules (as Configure)."""
    if coord is None or not hasattr(coord.defrost_guard, "async_use_alt_gate"):
        return "HeishaOpt is not running, so HeishaMon's defrost guard cannot be checked; try again once it runs."
    return await coord.defrost_guard.async_use_alt_gate()


def set_source(hass, entry, key: str, entity_id: str | None) -> str | None:
    """One source (entity mapping) or the HeishaMon device; None or "" clears it (auto-discovery takes over)."""
    opts = dict(entry.options or {})
    if key == OPT_DEVICE:
        if entity_id:
            from homeassistant.helpers import device_registry as dr
            if dr.async_get(hass).async_get(entity_id) is None:
                return f"device {entity_id} not found"
            opts[OPT_DEVICE] = entity_id
        else:
            opts.pop(OPT_DEVICE, None)
        _store(hass, entry, opts)
        return None
    if key not in SOURCE_KEYS:
        return f"{key} is not a source"
    if entity_id:
        dom = source_domain(key)
        doms = [dom] if isinstance(dom, str) else list(dom)
        if entity_id.split(".", 1)[0] not in doms:
            return f"{key} takes an entity of {', '.join(doms)}"
        if hass.states.get(entity_id) is None:
            return f"{entity_id} does not exist"
        opts[key] = entity_id
    else:
        opts.pop(key, None)
    _store(hass, entry, opts)
    return None


def set_list(hass, entry, key: str, items) -> str | None:
    """The Power limit schedules or the Other heat sources, checked like the config flow."""
    if not isinstance(items, list):
        return f"{key} takes a list"
    opts = dict(entry.options or {})
    if key == _sched_key():
        from ..heatpump.power_limit_schedule import parse_links
        opts[key] = parse_links(items)
    elif key == _heat_key():
        from ..models.other_heat import clean_sources
        opts[key] = clean_sources(items)
    else:
        return f"{key} is not a list setting"
    _store(hass, entry, opts)
    return None
