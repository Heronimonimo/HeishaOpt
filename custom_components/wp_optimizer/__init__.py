"""HeishaOpt (heat pump optimiser): fits the House and Water loop models on recorder statistics and plans the heating
against prices and the weather forecast. In mode `on` it steers the heat pump through HeishaMon (water target,
alternative outdoor sensor, pump duty, on/off); in mode `shadow` it only shows what it would send."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, REMOVED_ENTITIES, RENAMED_ENTITIES, REPLACED_ENTITIES, forget_alt_default
from .coordinator import WpoCoordinator

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.SENSOR, Platform.BUTTON]
_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)     # set up in the UI only


def _pump_curve_schema():
    import voluptuous as vol
    point = vol.All(vol.Length(min=3, max=4), [vol.Any(None, vol.Coerce(float))])
    return vol.Schema({vol.Required("points"): vol.All(cv.ensure_list, [point])})


def _test_run_schema():
    import voluptuous as vol
    return vol.Schema({vol.Optional("target"): vol.Coerce(float), vol.Optional("hz", default=0.0): vol.Coerce(float),
                       vol.Optional("minutes", default=60): vol.Coerce(float)})


def _running(hass: HomeAssistant) -> WpoCoordinator | None:
    """The coordinator of the entry that runs now (one at most: single_config_entry)."""
    entries = hass.config_entries.async_entries(DOMAIN)
    return next((e.runtime_data for e in entries if e.state is ConfigEntryState.LOADED), None)


def _running_or_error(hass: HomeAssistant) -> WpoCoordinator:
    coord = _running(hass)
    if coord is None:
        from homeassistant.exceptions import ServiceValidationError
        raise ServiceValidationError("HeishaOpt is not running")
    return coord


def _register_actions(hass: HomeAssistant) -> None:
    """The actions (services.yaml), once at startup: an automation that uses one is valid while HeishaOpt reloads."""
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import ServiceValidationError

    async def test_run(call) -> None:
        """The test mode (target, hz, minutes; minutes 0 stops it)."""
        coord = _running_or_error(hass)
        try:
            _LOGGER.info("Test run: %s", coord.test_mode.test_run(call.data.get("target"), call.data["hz"],
                                                                  call.data["minutes"]))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    async def set_pump_curve(call) -> None:
        """The pump curve from points measured by hand (see docs/pump-duty.md)."""
        _LOGGER.info("Pump curve: %s", _running_or_error(hass).pump.set_pump_curve(call.data["points"]))

    async def heishamon_rules(call) -> dict:
        """HeishaOpt's rules for HeishaMon, filled in with this installation's values (heatpump/rules_delivery.py)."""
        coord = _running(hass)
        if coord is None:
            return {"rules": "", "marker": None, "reason": "HeishaOpt is not running"}
        want, why = coord.defrost_guard.guard_rules()
        return {"rules": want.text if want else "", "marker": want.marker if want else None, "reason": why,
                "check": dict(getattr(getattr(coord, "rules", None), "state", None) or {})}

    hass.services.async_register(DOMAIN, "set_pump_curve", set_pump_curve, schema=_pump_curve_schema())
    hass.services.async_register(DOMAIN, "test_run", test_run, schema=_test_run_schema())
    hass.services.async_register(DOMAIN, "heishamon_rules", heishamon_rules, supports_response=SupportsResponse.ONLY)


def _remove_old_entities(hass: HomeAssistant, entry: ConfigEntry) -> list[str]:
    """Drop entities of this entry that the integration no longer provides (else they stay as
    'no longer provided' in the registry and on dashboards)."""
    from homeassistant.helpers import entity_registry as er
    reg, gone = er.async_get(hass), []
    for platform, key in REMOVED_ENTITIES:
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
        if eid is not None:
            reg.async_remove(eid)
            gone.append(eid)
    return gone


def _rename_entities(hass: HomeAssistant, entry: ConfigEntry) -> tuple[list[tuple[str, str]], list[str]]:
    """Entities renamed to the glossary's terms (RENAMED_ENTITIES): the unique id and the entity id move to the new key,
    so the history and statistics stay with the entity. ([(old id, new id)], [old ids skipped: the new id taken])"""
    from homeassistant.helpers import entity_registry as er
    reg, moved, skipped = er.async_get(hass), [], []
    for platform, old_key, new_key in RENAMED_ENTITIES:
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{old_key}")
        if eid is None:
            continue
        new_eid = f"{platform}.wpo_{new_key}"
        if (reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{new_key}") is not None
            or reg.async_get(new_eid)):
            skipped.append(eid)
            continue
        reg.async_update_entity(eid, new_unique_id=f"{entry.entry_id}_{new_key}",
                                new_entity_id=new_eid if eid == f"{platform}.wpo_{old_key}" else eid)
        moved.append((eid, new_eid if eid == f"{platform}.wpo_{old_key}" else eid))
    return moved, skipped


def _renamed_issue(hass: HomeAssistant, moved: list[tuple[str, str]], skipped: list[str]) -> None:
    """A repair issue listing the renamed entity ids, so automations, scripts and cards can follow."""
    if not moved and not skipped:
        return
    from homeassistant.helpers import issue_registry as ir
    lines = [f"{a} → {b}" for a, b in moved] + [f"{a}: not renamed (the new id already exists)" for a in skipped]
    ir.async_create_issue(hass, DOMAIN, "entities_renamed", is_fixable=False, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="entities_renamed",
                          translation_placeholders={"renamed": "\n".join(lines)})


def _replaced_issue(hass: HomeAssistant, gone: list[str]) -> None:
    """A repair issue for removed entities that have successors (REPLACED_ENTITIES)."""
    lines = [f"{eid} → {REPLACED_ENTITIES[key]}" for eid in gone for key in REPLACED_ENTITIES
             if eid.split(".", 1)[-1] in (key, f"wpo_{key}")]
    if not lines:
        return
    from homeassistant.helpers import issue_registry as ir
    ir.async_create_issue(hass, DOMAIN, "entities_replaced", is_fixable=False, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="entities_replaced",
                          translation_placeholders={"replaced": "\n".join(lines)})


def removed_in_use(users: dict[str, list[str]]) -> list[str]:
    """Lines for the repair issue: per removed entity id, the automations and scripts that still use it, and its
    successor where there is one. users: entity id → the automation / script entity ids that reference it."""
    lines = []
    for eid in sorted(users):
        if not users[eid]:
            continue
        key = eid.split(".", 1)[-1].removeprefix("wpo_")
        succ = REPLACED_ENTITIES.get(key)
        lines.append(f"{eid} ({'→ ' + succ if succ else 'removed'}): used by {', '.join(sorted(users[eid]))}")
    return lines


def removed_ids(gone: list[str]) -> list[str]:
    """The removed entities' ids: those just removed (their own ids) and the default ids of all removed ones (an
    automation may keep the id after the entity left in an earlier start)."""
    return sorted(set(gone) | {f"{platform}.wpo_{key}" for platform, key in REMOVED_ENTITIES})


def _removed_in_use_issue(hass: HomeAssistant, gone: list[str]) -> None:
    """After Home Assistant has started (automations and scripts loaded): a repair issue listing automations and
    scripts that reference a removed entity (the step 7 settings, the test mode's entities, older removals); deleted
    when none does."""
    from homeassistant.helpers.start import async_at_started

    async def scan(_hass) -> None:
        from homeassistant.helpers import issue_registry as ir
        try:
            from homeassistant.components.automation import automations_with_entity
            from homeassistant.components.script import scripts_with_entity
        except ImportError:                              # (automation / script not loaded)
            return
        users = {}
        for eid in removed_ids(gone):
            try:
                users[eid] = [*automations_with_entity(hass, eid), *scripts_with_entity(hass, eid)]
            except Exception:  # noqa: BLE001 - a scan never breaks the integration
                users[eid] = []
        lines = removed_in_use(users)
        if not lines:
            ir.async_delete_issue(hass, DOMAIN, "removed_entities_in_use")
            return
        ir.async_create_issue(hass, DOMAIN, "removed_entities_in_use", is_fixable=False, is_persistent=False,
                              severity=ir.IssueSeverity.WARNING, translation_key="removed_entities_in_use",
                              translation_placeholders={"used": "\n".join(lines)})
    async_at_started(hass, scan)


def _heat_power_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Heat power from a build where it meant the heat into the house (0.28 development builds): a repair issue that
    it now includes the hot-water tank, its history before the update is the house's, and the house's own sensor."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    old = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_heat_power")
    if old is None or reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_house_heat_power") is not None:
        return
    from homeassistant.helpers import issue_registry as ir
    ir.async_create_issue(hass, DOMAIN, "heat_power_meaning", is_fixable=False, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="heat_power_meaning",
                          translation_placeholders={"entity": old})


def _restart_pending_issue(hass: HomeAssistant) -> None:
    """A repair issue while the files on disk are a newer version than the code that is loaded: an update by HACS or
    the Marketplace writes the files but Home Assistant keeps the old modules until it restarts, so the update does
    nothing yet (diagnostics.version is the running one). The issue clears itself once the versions match again."""
    from homeassistant.helpers import issue_registry as ir
    from .heatpump.unit_live import version_state
    vs = version_state()
    if not vs["restart_pending"]:
        ir.async_delete_issue(hass, DOMAIN, "restart_pending")
        return
    ir.async_create_issue(hass, DOMAIN, "restart_pending", is_fixable=False, is_persistent=False,
                          severity=ir.IssueSeverity.WARNING, translation_key="restart_pending",
                          translation_placeholders={"running": vs["running"], "on_disk": vs["on_disk"]})


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring an older config entry to ENTRY_VERSION (const.migrate_options): v2 drops the removed weather sources.
    Quietly: the plan's weather comes from Open-Meteo, nothing to do for the user."""
    from .const import ENTRY_VERSION, migrate_options
    if entry.version > ENTRY_VERSION:
        return False                                 # a newer HeishaOpt's entry: not downgraded
    if entry.version < ENTRY_VERSION:
        hass.config_entries.async_update_entry(entry, options=migrate_options(entry.options, entry.version),
                                               version=ENTRY_VERSION)
        _LOGGER.info("Config entry migrated to version %s (weather sources: Open-Meteo only)", ENTRY_VERSION)
    return True


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    _register_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .ha.settings_migrate import async_migrate
    learned = await async_migrate(hass, entry)     # step 8: settings out of the entities (before they are removed)
    opts = forget_alt_default(entry.options)
    if opts is not None:
        hass.config_entries.async_update_entry(entry, options=opts)
    _heat_power_issue(hass, entry)
    _restart_pending_issue(hass)
    gone = _remove_old_entities(hass, entry)
    _replaced_issue(hass, gone)
    _removed_in_use_issue(hass, gone)
    _renamed_issue(hass, *_rename_entities(hass, entry))
    coord = WpoCoordinator(hass, entry)
    coord.learned_migrated = learned
    entry.runtime_data = coord
    await coord.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coord.start()
    entry.async_on_unload(coord.stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    from .ha import reload_soon
    entry.async_on_unload(lambda: reload_soon.cancel(coord))
    from .ha.panel import async_setup_panel
    await async_setup_panel(hass, entry)
    from .history.saving import async_setup_saving
    await async_setup_saving(hass, entry)
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    coord = getattr(entry, "runtime_data", None)
    if coord is not None and getattr(coord, "skip_reload", False):
        # HeishaOpt wrote a setting it already applied (persist_option_setting)
        coord.skip_reload = False
        return
    from .ha import reload_soon
    if coord is not None and reload_soon.take(coord):    # the panel's Settings tab: one reload after the last change
        reload_soon.schedule(hass, entry, coord)
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coord = getattr(entry, "runtime_data", None)
    if coord is not None:
        try:                                         # the alternative sensor off if HeishaOpt switched it on
            await coord.heishamon.async_alt_failsafe("HeishaOpt unloads")
        except Exception as err:                     # noqa: BLE001  never block the unload
            _LOGGER.warning("Alternative sensor fail-safe failed: %s", err)
        try:                                         # the user's operating mode back if HeishaOpt set DHW only
            await coord.hot_water.async_mode_handback("HeishaOpt unloads")
        except Exception as err:                     # noqa: BLE001  never block the unload
            _LOGGER.warning("Operating mode hand-back failed: %s", err)
        try:                                         # the Normal tank target back if Plan hot water steered it
            await coord.hot_water.async_tank_handback("HeishaOpt unloads")
        except Exception as err:                     # noqa: BLE001  never block the unload
            _LOGGER.warning("Tank target hand-back failed: %s", err)
        coord.forecast.clear_issues()
    from .ha.panel import async_remove_panel
    async_remove_panel(hass)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
