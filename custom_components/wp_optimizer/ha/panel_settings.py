"""The panel's Settings tab is where every setting is edited, except what the setup sets (Reconfigure: the HeishaMon
device, the Model, the room, the tariff with its prices or price sensor, the sources, HeishaMon's address, the hybrid,
the other heat sources; the panel shows those read-only). Here: the advanced settings (settings.yaml place "options"),
the learned values (a manual override), the Power limit schedules, the panel's own visibility, and the two HeishaMon
actions (the HeishaMon setup and HeishaOpt's rules). The same checks as the options flow had; an options change reloads
the integration (once, shortly after the last change), a learned value is set at once (no reload). The panel never sees
a password: the HeishaMon actions run here."""
from __future__ import annotations

import math

from ..const import (LEARNED_KEYS, NUM_BY_KEY, OPT_DEVICE, OPT_SETTINGS, OPTION_KEYS, REQUIRED_SOURCES, SELECTS,
                     SETUP_KEYS, SOURCE_KEYS, SWITCHES, TIMES, source_domain)
from ..heatpump.heishamon_rules import OPT_HOST
from ..history import heat_meter
from . import reload_soon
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


def lowest_floor(coord) -> float:
    """°C: the lowest Tank floor that can be set (#146): where the heat pump starts by itself (tank_plan.own_start, from
    its reheat delta now), in whole degrees; a lower one would have no effect."""
    from ..plan.tank_plan import plan_floor
    low = NUM_BY_KEY["tank_floor"].min
    return float(math.ceil(plan_floor(low, getattr(getattr(coord, "live", None), "tank_delta", None)) - 1e-6))


def highest_target(coord) -> float:
    """°C: the highest Normal or Maximum tank target that can be set: what the heat pump heats the tank to by
    itself, where that is known (the manifest's tank_max_c)."""
    own = getattr(getattr(coord, "local_fit", None), "tank_own_max", lambda: None)()
    top = NUM_BY_KEY["tank_target_max"].max
    return top if own is None else min(top, float(own))


def setting_meta(coord=None) -> dict:
    """Per value setting: its control (dom), range and step or options, unit and place (setup: read-only in the panel;
    options and learned: edited there)."""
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
    out["tank_floor"]["min"] = lowest_floor(coord)
    for k in ("tank_target_normal", "tank_target_max"):
        out[k]["max"] = highest_target(coord)
    out[OPT_HIDE_PANEL] = {"dom": "switch", "place": "panel"}
    return out


def options_view(entry) -> dict:
    """The entry's own choices for the panel's editors (not the resolved values: those are in panel_data's sources)."""
    o = dict(entry.options or {})
    return {"sources": {k: o.get(k) for k in SOURCE_KEYS if o.get(k)}, "device": o.get(OPT_DEVICE),
            "host": o.get(OPT_HOST),
            "heat_meter": {k: o.get(k) for k in heat_meter.METER_SOURCES if o.get(k)} if heat_meter.active(o) else None,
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
    """The options stored now; HeishaOpt reloads once, shortly after the last change (ha/reload_soon.py)."""
    reload_soon.store(hass, entry, opts)


async def _reload_first(hass, entry):
    """A change still waiting for its reload: reloaded now, so what follows uses it. The coordinator after that."""
    coord = getattr(entry, "runtime_data", None)
    if coord is not None:
        await reload_soon.now(hass, entry, coord)
    return getattr(entry, "runtime_data", None)


async def set_setting(hass, entry, key: str, value) -> str | None:
    """One advanced or learned value setting, or the panel's visibility; None: done, else why not. Setup values are
    refused (Reconfigure)."""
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
    if key in SETUP_KEYS:
        return f"{key} is set during setup: {RECONFIGURE}"
    if key not in OPTION_KEYS:
        return f"{key} is not a setting the panel can change"
    err = _range_error(key, value)
    if err:
        return err
    v = coerce(key, value)
    if v is None:
        return f"{value!r} is not a valid value for {key}"
    s = entry_settings(entry.options)
    if key == "use_alt" and v and not s.get("use_alt"):
        refused = await _alt_gate(await _reload_first(hass, entry))
        if refused:
            return refused
        s = entry_settings(entry.options)
    if key == "tank_floor" and v < lowest_floor(coord):
        return FLOOR_LOW.format(lowest_floor(coord))
    if key in ("tank_target_normal", "tank_target_max") and v > highest_target(coord):
        return TARGET_HIGH.format(highest_target(coord))
    if key in ("dhw_from", "dhw_until"):
        from ..plan.tank_plan import hours_fit
        if not hours_fit(*({**s, key: v}[k] for k in ("dhw_from", "dhw_until"))):
            return HOURS_SHORT
    if s.get(key) == v:
        return None
    s[key] = v
    opts = dict(entry.options or {})
    opts[OPT_SETTINGS] = s
    _store(hass, entry, opts)
    return None


HOURS_SHORT = ("the hot-water hours are too short: no full quarter hour (such as 12:00 to 12:15) fits in them; "
               "the same time in both means any hour")
FLOOR_LOW = ("the Tank floor cannot be lower than {:.0f} °C: below that the heat pump starts by itself (40 °C less its "
             "reheat delta)")
TARGET_HIGH = "the tank target cannot be higher than {:.0f} °C: your heat pump heats the tank no further by itself"
RECONFIGURE = "Settings → Devices & services → HeishaOpt → Reconfigure"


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
    """The alternative-sensor boost only with HeishaOpt's defrost guard in HeishaMon's rules."""
    if coord is None or not hasattr(coord.defrost_guard, "async_use_alt_gate"):
        return "HeishaOpt is not running, so HeishaMon's defrost guard cannot be checked; try again once it runs."
    return await coord.defrost_guard.async_use_alt_gate()


def set_list(hass, entry, key: str, items) -> str | None:
    """The Power limit schedules, checked like the options flow did (the Other heat sources: setup)."""
    if key == _heat_key():
        return f"{key} is set during setup: {RECONFIGURE}"
    if key != _sched_key():
        return f"{key} is not a list setting"
    if not isinstance(items, list):
        return f"{key} takes a list"
    from ..heatpump.power_limit_schedule import parse_links
    opts = dict(entry.options or {})
    opts[key] = parse_links(items)
    _store(hass, entry, opts)
    return None


HEISHAMON_ACTIONS = ("setup_check", "setup_turn_on", "rules_view", "rules_check", "rules_install")


async def heishamon(hass, entry, action: str, overwrite: bool = False) -> tuple[dict | None, str | None]:
    """The HeishaMon actions (Settings → Advanced): the HeishaMon setup (check, turn on after a confirmation) and
    HeishaOpt's rules (view to copy, check what installing does, install after a confirmation)."""
    await _reload_first(hass, entry)
    if action in ("setup_check", "setup_turn_on"):
        from ..heatpump.heishamon_web import panel_setup
        return await panel_setup(hass, entry, turn_on=action == "setup_turn_on")
    if action in ("rules_view", "rules_check", "rules_install"):
        from ..heatpump.rules_delivery import panel_rules
        return await panel_rules(hass, getattr(entry, "runtime_data", None), action.split("_", 1)[1],
                                 overwrite=overwrite)
    return None, f"{action} is not a HeishaMon action"
