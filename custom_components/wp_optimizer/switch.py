"""On/off settings of daily use (steering, hybrid available); the others are in the setup / Configure (step 8)."""
from __future__ import annotations

import time as _time

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.restore_state import RestoreEntity

from .plan import tariff
from .const import ENTITY_KEYS, SWITCHES
from .ha.entity import ATTR_WRITE_S, WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(WpoSwitch(coord, k, *v) for k, v in SWITCHES.items() if k in ENTITY_KEYS)


class Chosen:
    """The user's choice in Home Assistant's restore data (an ExtraStoredData), next to the state."""

    def __init__(self, on: bool) -> None:
        self.on = on

    def as_dict(self) -> dict:
        return {"on": self.on}


class WpoSwitch(WpoEntity, SwitchEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _shown: bool | None = None         # available as last written by _refresh, and when
    _written: float = 0.0

    def __init__(self, coordinator, key, name, default, icon) -> None:
        super().__init__(coordinator, "switch", key, name)
        self._default = default
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        # the choice itself first: a switch that was unavailable when Home Assistant stopped (Plan hot water without its
        # HeishaMon values) has no on or off in its last state, and fell back to its default after every update
        extra = await self.async_get_last_extra_data()
        kept = (extra.as_dict() if extra is not None else {}).get("on")
        v = (kept if isinstance(kept, bool) else (last.state == "on") if last and last.state in ("on", "off")
             else self._default)
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)
        if self.key == "plan_hot_water":
            self.async_on_remove(self.coordinator.add_listener(self._refresh))

    @callback
    def _refresh(self) -> None:
        """Plan hot water with every reading: whether there is a tank is known only once HeishaMon's values are in.
        Written once at the start, the switch stayed unavailable until someone touched it (#109), and a restart then
        lost the choice. At once when it becomes (un)available, else its attributes at most every ATTR_WRITE_S."""
        now, ok = _time.monotonic(), self.available
        if ok != self._shown or now - self._written >= ATTR_WRITE_S:
            self._shown, self._written = ok, now
            self.async_write_ha_state()

    @property
    def extra_restore_state_data(self) -> Chosen:
        return Chosen(self.is_on)

    @property
    def available(self) -> bool:
        if self.key == "price_forecast":               # extends a dynamic price list only: unavailable otherwise
            return tariff.is_dynamic(self.coordinator.settings)
        # a tank; when it cannot steer (available_reason) switching on says why:
        if self.key == "plan_hot_water":
            # Home Assistant hides an unavailable switch's reason (#108)
            return self.coordinator.local_fit.tank_present()
        return True

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.key != "plan_hot_water":
            return None
        ok, why = self.coordinator.live.tank_steer_available()
        info = self.coordinator.live.tank_steer.info()
        return {"available_reason": why or None, "steering": self.coordinator.live.tank_steering_on(),
                "state": info["state"], "reason": info["reason"], "runs_not_started_today": info["fails_today"],
                "blocked_today": info["blocked"]}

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
        if self.key == "plan_hot_water":
            ok, why = self.coordinator.live.tank_steer_available()
            if not ok:
                self.async_write_ha_state()
                raise HomeAssistantError(f"Plan hot water is not available: {why}")
        self.coordinator.set_setting(self.key, True)
        self.async_write_ha_state()
        if self.key == "plan_hot_water" and hasattr(self.coordinator, "rules"):
            # the HeishaMon rules: the Normal tank target's fallback and rules of your own that write the tank
            self.hass.async_create_task(self.coordinator.rules.check("Plan hot water switched on"))

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_setting(self.key, False)
        self.async_write_ha_state()
