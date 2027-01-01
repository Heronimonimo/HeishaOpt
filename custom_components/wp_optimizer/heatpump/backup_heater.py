"""The backup heater (coord.heater; a part of WpoCoordinator, part.py): whether it is on and what it draws, HeishaOpt's
wish for it with *Steer the backup heater* on (heater_control.HeaterDecider), and the *Heater on outdoor temp*
that would block it meanwhile. live.py measures it each tick and hands the wishes to the Controller."""
from __future__ import annotations

import logging
import math
import time as _time

from ..config import CFG
from ..const import (SRC_ELEC, SRC_HEATER_CAP, SRC_HEATER_ON, SRC_HEATER_OUTDOOR, SRC_HEATER_POWER, SRC_HEATER_SET,
                     SRC_ROOM)
from ..ha.states import _float
from ..part import Part
from .heater_control import DEFAULT_KW, OUTDOOR_FREE_C, OUTDOOR_FREE_TOL_K, HeaterDecider

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
# a heater meter (or the total, compressor still) below this: the heater is not running
HEATER_ON_KW = CFG["live"]["heater_on_kw"]


class BackupHeater(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.now: tuple = (0.0, None)                  # (kW, how): measure()
        self.decider = HeaterDecider()
        # Heater on outdoor temp to set (20 while steered, yours after); None: leave it
        self.outdoor_want: float | None = None
        self.outdoor_user: float | None = None         # your own, put back when steering stops

    def stored(self) -> dict:
        """What must survive a restart (the coordinator's store, among its other keys)."""
        return {"heater_outdoor_user": self.outdoor_user}

    def load(self, data: dict) -> None:
        """The store read back (stored())."""
        v = data.get("heater_outdoor_user")
        self.outdoor_user = float(v) if isinstance(v, (int, float)) else None

    @property
    def want(self) -> bool | None:
        """Free (True) or blocked (False); None: not steered."""
        return self.decider.want

    def kw(self) -> float:
        """The backup heater's power: the capacity set in the installer menu (TOP147), else the Model's
        (models/catalogue.json backup_heater_kw, from its Model file), else heater_control.DEFAULT_KW."""
        cap = _float(self.hass, self.coord.sources.get(SRC_HEATER_CAP))
        if cap is not None and cap > 0:
            return cap
        entry = self.coord.unit_live.catalogue_entry() if hasattr(self.coord.unit_live, "catalogue_entry") else None
        return float((entry or {}).get("backup_heater_kw") or 0.0) or DEFAULT_KW

    def plan_kw(self) -> float:
        """kW of heat the plan may count on from it (0: not steered, or the plan has another second heat source)."""
        steered = self.settings.get("control_heater") and self.coord.sources.get(SRC_HEATER_SET)
        return self.kw() if steered and not self.settings.get("hybrid") else 0.0

    def steps_on(self, step_h: float) -> int:
        """Plan steps it has been free, a part step as a whole one (0: blocked)."""
        return math.ceil(self.decider.free_for(_time.time()) / 3600 / step_h - 0.01) if self.plan_kw() else 0

    def free_now(self) -> bool | None:
        st = self.hass.states.get(self.coord.sources.get(SRC_HEATER_SET) or "")
        v = str(st.state).lower() if st else None
        return True if v == "free" else False if v == "blocked" else None

    def measure(self, running: bool, elec: float | None) -> None:
        """Into now: (kW, how). how: "meter" (the Backup heater power source: a meter on the heater alone), "total" (the
        heat pump's electricity meter you set, while the compressor stands still: then the heater is nearly all it
        measures; its pump and electronics are some tens of W), "setting" (on, but not measured: kw(), TOP147 / the
        Model's), or (0.0, None): off."""
        self.now = self._power(running, elec)

    def _power(self, running: bool, elec: float | None) -> tuple[float, str | None]:
        if self.coord.sources.get(SRC_HEATER_POWER):
            v = self.coord.live._kw(SRC_HEATER_POWER)
            if v is not None:
                return (v, "meter") if v >= HEATER_ON_KW else (0.0, None)
        if not self.is_on():
            return 0.0, None
        if not running and elec is not None and (self.coord.entry.options or {}).get(SRC_ELEC):
            # the meter says what it draws; under HEATER_ON_KW the heater is not really running (19 Dec 2026: "on"
            # with 0.1 kW measured)
            return (elec, "total") if elec >= HEATER_ON_KW else (0.0, None)
        return self.kw(), "setting"

    def is_on(self) -> bool:
        st = self.hass.states.get(self.coord.sources.get(SRC_HEATER_ON) or "")
        return bool(st) and str(st.state).lower() in ("on", "true", "1")

    def update(self, now: float, running: bool, unsafe: bool, step: dict | None, test: bool) -> None:
        """The backup heater's wish (heater_control.HeaterDecider), with *Steer the backup heater* on and a source."""
        self._outdoor_update()
        if not self.settings.get("control_heater") or not self.coord.sources.get(SRC_HEATER_SET) or test:
            self.decider.want, self.decider.reason = None, "not steered"
            self.decider.check(now, False)
            return
        room = (self.coord.room_filter.value if self.coord.room_filter.value is not None
                else _float(self.hass, self.coord.sources.get(SRC_ROOM)))
        hk, how = self.now
        planned = None if not step else step.get("q_heater")
        self.decider.update(now, step, planned, room, hk if how in ("meter", "total") and hk > 0 else self.kw(),
                            self.coord.planner.power_limit_w(), self.coord.live.elec_now, self.is_on(),
                            running, self.coord.live.dhw_now, unsafe)
        was = self.decider.not_started
        self.decider.check(now, self.is_on())
        if self.decider.not_started and not was:
            _LOGGER.warning("Backup heater free and wanted for %.0f minutes, but the heat pump has not started it: "
                            "check its heater delay time and start delta (HeishaMon SET21 / SET22)",
                            (now - self.decider._wanted_off) / 60)

    def _outdoor_update(self) -> None:
        """Heater on outdoor temp: its highest while the heater is steered (so the heat pump's outdoor rule never
        blocks it), your own value back when steering stops (remembered across a restart)."""
        eid = self.coord.sources.get(SRC_HEATER_OUTDOOR)
        cur = _float(self.hass, eid)
        if not eid or cur is None:
            self.outdoor_want = None
            return
        if self.settings.get("control_heater") and self.coord.sources.get(SRC_HEATER_SET):
            free = float(OUTDOOR_FREE_C)
            st = self.hass.states.get(eid)
            mx = (st.attributes or {}).get("max") if st is not None else None
            if isinstance(mx, (int, float)) and not isinstance(mx, bool):
                free = min(free, float(mx))                  # never above what the entity takes
            if cur >= free - OUTDOOR_FREE_TOL_K:
                # high enough: the outdoor rule never blocks (#48: no write)
                self.outdoor_want = None
                return
            if self.outdoor_user is None:
                self.outdoor_user = cur
                self.coord.save_soon()
            self.outdoor_want = free
        elif self.outdoor_user is not None:
            if abs(cur - self.outdoor_user) <= 0.01:
                self.outdoor_user, self.outdoor_want = None, None   # put back
                self.coord.save_soon()
            else:
                self.outdoor_want = self.outdoor_user
        else:
            self.outdoor_want = None

    def info(self) -> dict | None:
        if not self.coord.sources.get(SRC_HEATER_SET):
            return None
        return {"steered": bool(self.settings.get("control_heater")),
                "want": None if self.decider.want is None else ("free" if self.decider.want else "blocked"),
                "now": {True: "free", False: "blocked"}.get(self.free_now()),
                "on": self.is_on(), "kw": self.kw(), "reason": self.decider.reason,
                "not_started": self.decider.not_started,
                "outdoor_temp_setting": _float(self.hass, self.coord.sources.get(SRC_HEATER_OUTDOOR)),
                "outdoor_temp_yours": self.outdoor_user}
