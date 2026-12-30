"""Step 8: the setup and expert settings live in the config entry (entry.options["settings"]), the learned model values
(p_*) in the integration's store; only the settings of daily use are entities (const.PLACE, docs/settings-placement.md).

* coerce(): a stored or entered value checked against its definition in settings.yaml (range, options, type);
* entry_settings(): the setup and options settings of a config entry, every key present (defaults filled in);
* migrate(): once, at the first start after the update: the values the old entities had (Home Assistant's restore
  data) go into the entry's options and the learned values into the store, so nothing the user set is lost.

Home Assistant imports stay inside the functions so the module can be tested with the stubs in tests/ha_stub.py."""
from __future__ import annotations

import logging

from ..const import (DOMAIN, LEARNED_KEYS, NUM_BY_KEY, OPT_FIRST, OPT_SETTINGS, OPTION_KEYS, SELECTS, SETUP_KEYS,
                    SWITCHES, TIMES, platform_of, style_from_band)

_LOGGER = logging.getLogger(__name__)

OLD_HARD_BAND = 0.5                            # K: its default; another one was the user's choice
ENTRY_KEYS = (*SETUP_KEYS, *OPTION_KEYS)       # the settings kept in the config entry


def default(key: str):
    if key in NUM_BY_KEY:
        return NUM_BY_KEY[key].default
    if key in SELECTS:
        return SELECTS[key][2]
    if key in SWITCHES:
        return SWITCHES[key][1]
    if key in TIMES:
        return TIMES[key][1]
    raise KeyError(key)


def coerce(key: str, value):
    """The value as the setting takes it (a number clipped to its range and rounded to its step's precision, a select
    option, a bool), or None when it is not a valid value."""
    if value is None:
        return None
    from ..plan import tariff
    if key in tariff.KEYS:                         # the tariff's own checks (times "HH:MM", prices in range)
        return tariff.check(key, value)
    if key in TIMES:
        m = tariff._minutes(value)
        return None if m is None else f"{int(m // 60):02d}:{int(m % 60):02d}"
    if key in NUM_BY_KEY:
        n = NUM_BY_KEY[key]
        try:
            v = float(value)
        except (TypeError, ValueError):
            return None
        if v != v:                                 # NaN
            return None
        return min(n.max, max(n.min, v))
    if key in SELECTS:
        return value if isinstance(value, str) and value in SELECTS[key][1] else None
    if key in SWITCHES:
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value in ("on", "off", "true", "false"):
            return value in ("on", "true")
        return None
    return None


def entry_settings(options) -> dict:
    """{key: value} of the setup and options settings: the entry's values where valid, else the defaults."""
    stored = dict((options or {}).get(OPT_SETTINGS) or {})
    out = {}
    for k in ENTRY_KEYS:
        v = coerce(k, stored.get(k))
        out[k] = default(k) if v is None else v
    return out


def _old_state(hass, reg, entry, platform: str, key: str):
    """The state string the old entity had before this start (restore data), or None."""
    from .states import stored_state
    eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}") if reg is not None else None
    st = stored_state(hass, eid or f"{platform}.wpo_{key}")
    if st is None:
        return None
    s = getattr(st, "state", None)
    return None if s in (None, "unknown", "unavailable", "") else s


def migrate(hass, entry) -> tuple[dict | None, dict]:
    """(new options or None when nothing changes, learned values from the old p_* entities). Every setup and options
    key missing in the entry gets the old entity's value, else its default; the entities themselves are removed
    afterwards with the other REMOVED_ENTITIES."""
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass)
    except Exception:  # noqa: BLE001 - no registry (tests): the default entity ids
        reg = None
    options = dict(entry.options or {})
    have = dict(options.get(OPT_SETTINGS) or {})
    moved, new = {}, dict(have)
    for k in ENTRY_KEYS:
        if coerce(k, have.get(k)) is not None:
            continue
        v = coerce(k, _old_state(hass, reg, entry, platform_of(k), k))
        if v is not None:
            moved[k] = v
        new[k] = default(k) if v is None else v
    learned = {}
    for k in LEARNED_KEYS:
        v = coerce(k, _old_state(hass, reg, entry, "number", k))
        if v is not None:
            learned[k] = v
    if moved:
        _LOGGER.warning("Settings moved from entities into the setup / the panel's Settings tab (step 8), values kept: "
                        "%s",
                        ", ".join(f"{k}={v}" for k, v in sorted(moved.items())))
    if new == have:
        return None, learned
    options[OPT_SETTINGS] = new
    return options, learned


def _style_notice(hass, style: str) -> None:
    """A repair issue: what became of the bands and the night reduction."""
    try:
        from homeassistant.helpers import issue_registry as ir
    except ImportError:                            # (tests)
        return
    ir.async_create_issue(hass, DOMAIN, "comfort_style", is_fixable=False, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="comfort_style",
                          translation_placeholders={"style": style.capitalize()})


def bands_to_style(hass, entry) -> dict | None:
    """Once, at the first start after the update: the comfort style nearest to the old free band, and hard limits the
    user had chosen as the lowest room temperature; before the old entities are removed. The new options; None: nothing
    to take over."""
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass)
    except Exception:  # noqa: BLE001 - no registry (tests): the default entity ids
        reg = None
    old = {}
    for key in ("soft_band", "hard_band"):
        try:
            old[key] = float(_old_state(hass, reg, entry, "number", key))
        except (TypeError, ValueError):
            pass
    options = dict(entry.options or {})
    if "soft_band" not in old or options.get(OPT_FIRST):
        return None
    options[OPT_FIRST] = {"comfort_style": style_from_band(old["soft_band"])}
    if old.get("hard_band") not in (None, OLD_HARD_BAND):
        options[OPT_SETTINGS] = {**(options.get(OPT_SETTINGS) or {}),
                                 "room_below": coerce("room_below", old["hard_band"])}
    _LOGGER.warning("The comfort bands became a comfort style: %s", options[OPT_FIRST]["comfort_style"])
    return options


async def async_migrate(hass, entry) -> dict:
    """Run migrate() and write the entry's options when they change; the learned values found (for the store)."""
    options, learned = migrate(hass, entry)
    if options is not None:
        hass.config_entries.async_update_entry(entry, options=options)
    options = bands_to_style(hass, entry)
    if options is not None:
        hass.config_entries.async_update_entry(entry, options=options)
        _style_notice(hass, options[OPT_FIRST]["comfort_style"])
    return learned
