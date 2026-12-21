"""The heat pump's own heating curve (models/heat_curve.py) from the House model in use: computed after each House
model fit, written to the HeishaMon integration's curve entities in mode on with *Set the heating curve*, only the
points that moved (HCV.changes). A part of WpoCoordinator (part.py): coord.heat_curve."""
from __future__ import annotations

import logging
import time as _time

from ..config import CFG
from ..const import SRC_PUMP
from ..models import heat_curve as HCV
from ..models.rounding import rnd
from ..part import Part

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")


class HeatCurveLive(Part):
    """The heating curve for the heat pump: compute() after a fit, async_update() writes it (mode on)."""

    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.curve: HCV.Curve | None = None    # the heating curve from the last House model fit
        self.info: dict = {}                   # the sensor's attributes (Heating curve)
        self._curve_lpm: float | None = None   # the flow rate while running (for the curve's ΔT)

    def compute(self) -> HCV.Curve | None:
        """The curve for the House model in use (heat loss, internal gain, emitters), the comfort target, the flow
        rate while running, Heat_Delta (TOP23) and the coldest hour of the local weather history; its water points on
        the heat pump's raw scale (+ the water sensors' offset, water_off)."""
        from ..ha.states import _float
        p = self.coord.local_fit.params()
        lpm = _float(self.hass, self.coord.sources.get(SRC_PUMP))
        if lpm is not None and lpm > 3.0:             # running: smoothed; stopped (or no reading): the last value kept
            a = CFG["heat_curve"]["lpm_smoothing"]
            self._curve_lpm = lpm if self._curve_lpm is None else a * self._curve_lpm + (1.0 - a) * lpm
        hd_eid = self.coord.heishamon.entity("heat_delta")
        hd = _float(self.hass, hd_eid) if hd_eid else None
        coldest = self.coord.wx_hist.coldest() if getattr(self.coord, "wx_hist", None) else None
        room = float(self.settings.get("target_temp") or 21.0)
        wo = self.coord.water_off()                    # the model's water is true; the heat pump holds its curve by its raw reading
        self.curve = HCV.compute(coldest, p.heat_loss, p.internal_heat_gain, room, p.emitter_u, p.emitter_n,
                                 self._curve_lpm or HCV.DEFAULT_LPM, hd, wo)
        self.info = {"curve": None if self.curve is None else self.curve.as_dict(), "coldest_outdoor": coldest,
                           "weather_history_days": rnd(self.coord.wx_hist.span_days(), "duration") if getattr(self.coord, "wx_hist", None) else 0,
                           "heat_delta": hd if hd is not None else f"{HCV.DEFAULT_HEAT_DELTA:g} (default)",
                           "flow_lpm": rnd(self._curve_lpm or HCV.DEFAULT_LPM, "flow_lpm"), "room": room,
                           "water_offset_k": rnd(wo, "temperature")}
        return self.curve

    async def async_update(self) -> dict:
        """After a House model fit: compute the curve and, in mode on, write the points that moved ≥ MIN_MOVE_K."""
        c = self.compute()
        if c is None:
            return {}
        ids = {k: self.coord.heishamon.entity(s) for k, s in HCV.ENTITY_SUFFIX.items()}
        if any(v is None for v in ids.values()):
            self.info["written"] = "the HeishaMon heating-curve entities were not found"
            return {}
        from ..ha.states import _float
        cur = {k: _float(self.hass, eid) for k, eid in ids.items()}
        mode_eid = self.coord.heishamon.entity("heating_mode", "sensor")
        st = self.hass.states.get(mode_eid) if mode_eid else None
        direct = st is not None and str(st.state).lower() == "direct"
        # direct mode: the heat pump's Z1_Heat_Curve_Target_High_Temp IS the direct water target, which the steering
        # owns (13 Dec 2026: writing it paused the steering as "changed by someone else"); the cold point's water goes
        # to Target_Low instead, where HeishaOpt's fallback rules find it (HCV.Curve.as_dict)
        todo = HCV.changes(c, cur, direct)
        if direct:
            self.info["target_high_skipped"] = ("direct mode: Target_High is the water target (steering owns it); the "
                                                "cold point's water is kept in Target_Low for the fallback rules")
        if not todo or not self.coord.frequency_report.steering_live() or not self.settings.get("control_curve"):
            self.info["written"] = "nothing moved" if not todo else "not written (mode on and *Set the heating curve* needed)"
            return {}
        for k, v in todo.items():
            await self.hass.services.async_call("number", "set_value", {"entity_id": ids[k], "value": v}, blocking=True)
            self.coord.heishamon.writes.add(_time.time(), "curve")
        _LOGGER.info("Heating curve set from the House model: %s", todo)
        self.info["written"] = {k: v for k, v in todo.items()}
        return todo
