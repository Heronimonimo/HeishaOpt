"""HeishaMon's model bytes (TOP92) straight from MQTT, for a Model the HeishaMon integration does not know yet.

The HeishaMon integration (kamaradclimber/heishamon-homeassistant) turns the 10 model bytes into a name from HeishaMon's
own model list; for bytes not in that list its model sensor reads "Unknown model for HeishaMon" and the bytes are lost.
HeishaOpt's catalogue can know such a Model before HeishaMon does (a user's report, heishamon_models.yaml), so HeishaOpt
listens to the same topic, ``<discovery prefix>main/Heat_Pump_Model``, and uses the bytes while the sensor says unknown
(Tweakers 18 Dec 2026: an L All-in-One 9 kW not in HeishaMon's list). The sensor's name wins whenever it has one."""
from __future__ import annotations

import logging

from ..models import catalogue as CAT

_LOGGER = logging.getLogger(__name__)

TOPIC = "main/Heat_Pump_Model"
# the HeishaMon integration's state for bytes not in its list ("Unknown model for HeishaMon")
UNKNOWN = "unknown model"


def is_signature(s) -> bool:
    """True for the 10 model bytes (hex pairs)."""
    return s is not None and bool(CAT._SIG.match(str(s)))


def effective_raw(state, signature: str | None) -> str | None:
    """The model string to identify the Model by: the sensor's state, or the MQTT bytes while it has no name."""
    s = None if state in (None, "", "unknown", "unavailable") else str(state)
    if is_signature(signature) and (s is None or s.strip().lower().startswith(UNKNOWN)):
        return str(signature).strip()
    return s


def topic_for(hass, entity_id: str | None) -> str | None:
    """The model topic of the HeishaMon integration's entry the model sensor belongs to; None: not found."""
    if not entity_id:
        return None
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass).async_get(entity_id)
        entry = hass.config_entries.async_get_entry(reg.config_entry_id) if reg and reg.config_entry_id else None
        prefix = (entry.data or {}).get("discovery_prefix") if entry else None
    except Exception:  # noqa: BLE001 - no registry entry: no topic
        return None
    if not prefix:
        return None
    return f"{str(prefix).rstrip('/')}/{TOPIC}"


class ModelBytes:
    """The latest model bytes seen on MQTT (``signature``); a new signature re-resolves the Model (``on_change``)."""

    def __init__(self, hass, on_change=None) -> None:
        self.hass = hass
        self.signature: str | None = None
        self.topic: str | None = None
        self._on_change = on_change

    def on_message(self, payload) -> None:
        s = (payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)).strip()
        if not is_signature(s) or s == self.signature:
            return
        self.signature = s
        _LOGGER.debug("HeishaMon model bytes from MQTT: %s", s)
        if self._on_change:
            self._on_change()

    async def async_start(self, entity_id: str | None, unsubs: list) -> None:
        """Subscribe when Home Assistant has MQTT and the model sensor's HeishaMon entry is found. Never raises."""
        self.topic = topic_for(self.hass, entity_id)
        if not self.topic:
            return
        try:
            from homeassistant.components import mqtt
            from homeassistant.core import callback
            unsubs.append(await mqtt.async_subscribe(self.hass, self.topic,
                                                     callback(lambda m: self.on_message(m.payload))))
        except Exception as err:  # noqa: BLE001 - no MQTT in Home Assistant: the sensor's name only
            _LOGGER.debug("Model bytes: no MQTT subscription (%s)", err)
            self.topic = None
