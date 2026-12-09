"""HeishaOpt (heat pump optimiser): fits house and heat pump models on recorder statistics and plans
the heating against prices and the weather forecast. In mode `on` it steers the heat pump through
HeishaMon (water target, alternative outdoor sensor, pump duty, on/off); in mode `shadow` it only shows what it would send."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, REMOVED_ENTITIES, RENAMED_ENTITIES
from .coordinator import WpoCoordinator

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.TIME, Platform.SWITCH, Platform.SENSOR, Platform.BUTTON]
_LOGGER = logging.getLogger(__name__)


def _pump_curve_schema():
    import voluptuous as vol
    from homeassistant.helpers import config_validation as cv
    point = vol.All(vol.Length(min=3, max=4), [vol.Any(None, vol.Coerce(float))])
    return vol.Schema({vol.Required("points"): vol.All(cv.ensure_list, [point])})


async def _set_pump_curve(hass: HomeAssistant, call) -> None:
    """wp_optimizer.set_pump_curve: the pump curve from points measured by hand (see docs/pump-duty.md)."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        coord = getattr(entry, "runtime_data", None)
        if coord is not None:
            _LOGGER.info("Pump curve: %s", coord.set_pump_curve(call.data["points"]))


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
    """Entities renamed to the glossary's terms (RENAMED_ENTITIES): the unique id and the entity id move to the new
    key, so the history and statistics stay with the entity. ([(old id, new id)], [old ids skipped: the new id taken])"""
    from homeassistant.helpers import entity_registry as er
    reg, moved, skipped = er.async_get(hass), [], []
    for platform, old_key, new_key in RENAMED_ENTITIES:
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{old_key}")
        if eid is None:
            continue
        new_eid = f"{platform}.wpo_{new_key}"
        if reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{new_key}") is not None or reg.async_get(new_eid):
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


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _remove_old_entities(hass, entry)
    _renamed_issue(hass, *_rename_entities(hass, entry))
    coord = WpoCoordinator(hass, entry)
    entry.runtime_data = coord
    await coord.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coord.start()
    if not hass.services.has_service(DOMAIN, "set_pump_curve"):
        async def handler(call) -> None:
            await _set_pump_curve(hass, call)
        hass.services.async_register(DOMAIN, "set_pump_curve", handler, schema=_pump_curve_schema())
    if not hass.services.has_service(DOMAIN, "export_hardware_data"):
        from homeassistant.core import SupportsResponse

        async def export(call):
            entries = [e for e in hass.config_entries.async_entries(DOMAIN) if getattr(e, "runtime_data", None)]
            if not entries:
                return {"yaml": ""}
            return {"yaml": await entries[0].runtime_data.async_hardware_export()}
        hass.services.async_register(DOMAIN, "export_hardware_data", export, supports_response=SupportsResponse.ONLY)
    entry.async_on_unload(coord.stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coord = getattr(entry, "runtime_data", None)
    if coord is not None:
        try:                                         # the alternative sensor off if HeishaOpt switched it on
            await coord.async_alt_failsafe("HeishaOpt unloads")
        except Exception as err:                     # noqa: BLE001  never block the unload
            _LOGGER.warning("Alternative sensor fail-safe failed: %s", err)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
