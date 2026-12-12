"""The base of the coordinator's parts (coord.planner, coord.live, coord.local_fit, ...): each part owns its state and
methods and reaches the coordinator (coord), Home Assistant (hass), the config entry (entry) and the settings dict
(settings, the coordinator's own object) through the attributes set here. State that two parts both write stays on the
coordinator (docs/modules.md, AGENTS.md "Code layout")."""
from __future__ import annotations


class Part:
    def __init__(self, coord) -> None:
        self.coord = coord
        self.hass = coord.hass
        self.entry = coord.entry
        self.settings = coord.settings
