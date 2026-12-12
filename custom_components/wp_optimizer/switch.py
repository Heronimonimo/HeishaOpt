"""On/off settings of daily use (steering, hybrid available); the others are in the setup / Configure (step 8)."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.restore_state import RestoreEntity

from .plan import tariff
from .const import ENTITY_KEYS, SWITCHES
from .ha.entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(WpoSwitch(coord, k, *v) for k, v in SWITCHES.items() if k in ENTITY_KEYS)


class WpoSwitch(WpoEntity, SwitchEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key, name, default, icon) -> None:
        super().__init__(coordinator, "switch", key, name)
        self._default = default
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        v = (last.state == "on") if last and last.state in ("on", "off") else self._default
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def available(self) -> bool:
        if self.key == "price_forecast":               # extends a dynamic price list only: unavailable otherwise
            return tariff.is_dynamic(self.coordinator.settings)
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.settings[self.key])

    async def async_turn_on(self, **kwargs) -> None:
        if self.key == "use_alt" and not self.coordinator.settings.get("use_alt"):
            # the boost only with HeishaOpt's defrost guard in HeishaMon's rules (heatpump/defrost_guard.py)
            refused = await self.coordinator.defrost_guard.async_use_alt_gate()
            if refused:
                self.async_write_ha_state()
                raise HomeAssistantError(refused)
        if self.key == "control_pump" and getattr(self.coordinator.pump, "pump_curve", None) is None:
            self.async_write_ha_state()
            raise HomeAssistantError("Pump steering needs this installation's pump calibration first "
                                     "(the calibration runs by itself in a quiet off period, or Calibrate pump)")
        self.coordinator.set_setting(self.key, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_setting(self.key, False)
        self.async_write_ha_state()
