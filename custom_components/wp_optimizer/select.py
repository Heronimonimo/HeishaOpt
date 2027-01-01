"""Choice settings of daily use: the mode (the Model and the hybrid source moved into the setup in step 8)."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import ENTITY_KEYS, OPT_FIRST, SELECTS
from .ha.entity import WpoEntity
from .ha.states import from_before


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    first = (entry.options or {}).get(OPT_FIRST) or {}         # what the setup asked, until the entity has a state
    async_add_entities(WpoSelect(coord, k, name, options, first.get(k, default), icon,
                                 k in first)
                       for k, (name, options, default, icon) in SELECTS.items() if k in ENTITY_KEYS)


class WpoSelect(WpoEntity, SelectEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _asked = False                                 # the setup asked it

    def __init__(self, coordinator, key, name, options, default, icon, asked: bool = False) -> None:
        super().__init__(coordinator, "select", key, name)
        self._attr_options = list(options)
        self._default, self._asked = default, asked
        self._attr_icon = icon

    def _steers(self) -> bool:
        """Mode on is offered only for a Steerable Model: in the Model catalogue with verified minimum and maximum
        frequency (frequency_report.steering_support, ADR-0011); a Supported Model runs in shadow mode."""
        try:
            return self.coordinator.frequency_report.steering_support()["state"] == "steerable"
        except Exception:  # noqa: BLE001 - before the coordinator is ready: offered
            return True

    def _waits(self) -> bool:
        """Mode on waits for the user's confirmation of the risk (a PanaProxy): shadow until then."""
        try:
            return self.coordinator.frequency_report.risk_open()
        except Exception:  # noqa: BLE001 - before the coordinator is ready
            return False

    @property
    def options(self) -> list[str]:
        if self.key == "mode" and not self._steers():
            return [o for o in self._attr_options if o != "on"]
        return self._attr_options

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if self._asked and from_before(last, self.coordinator.entry):
            last = None                            # HeishaOpt was removed and set up again: the setup's answer counts
        # the stored choice, also "on" while the Model is not known yet (the Model sensor may load later): the mode's
        # state shows "shadow" for a chosen "on" while steering is not possible, so the choice is in an attribute
        chosen = (last.attributes.get("chosen") if last else None) if self.key == "mode" else None
        v = (chosen if chosen in self._attr_options else
             last.state if last and last.state in self._attr_options else self._default)
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.key != "mode":
            return None
        return {"chosen": self.coordinator.settings.get(self.key)}   # restored after a restart (not the shown state)

    @property
    def current_option(self) -> str:
        v = self.coordinator.settings[self.key]
        if self.key == "mode" and v == "on" and (not self._steers() or self._waits()):
            return "shadow"            # what it does: no steering (the Model not Steerable, a risk not confirmed)
        return v

    async def async_select_option(self, option: str) -> None:
        self.coordinator.set_setting(self.key, option)
        self.async_write_ha_state()
        if self.key == "mode" and option == "off":
            await self.coordinator.planner.async_replan()      # updates the status to "mode is off"
