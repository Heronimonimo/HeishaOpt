"""The heat pump's own heating curve (models/heat_curve.py) from the House model in use: computed after each House
model fit, written to the HeishaMon integration's curve entities in mode on with *Set the heating curve*, only the
points that moved (HCV.changes). A part of WpoCoordinator (part.py): coord.heat_curve."""
from __future__ import annotations

import logging
import time as _time

from ..config import CFG, setting_default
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
        room = float(self.settings.get("target_temp") or setting_default("target_temp"))
        buf = self.coord.heishamon.buffer_offset()      # the heat pump adds it to its curve's water
        # the model's water is true; the heat pump holds its curve by its raw reading
        wo = self.coord.water_off() - buf
        self.curve = HCV.compute(coldest, p.heat_loss, p.internal_heat_gain, room, p.emitter_u, p.emitter_n,
                                 self._curve_lpm or HCV.DEFAULT_LPM, p.water_resistance, hd, wo)
        self.info = {"curve": None if self.curve is None else self.curve.as_dict(), "coldest_outdoor": coldest,
                           "weather_history_days": rnd(self.coord.wx_hist.span_days(), "duration")
                     if getattr(self.coord, "wx_hist", None) else 0,
                           "heat_delta": hd if hd is not None else f"{HCV.DEFAULT_HEAT_DELTA:g} (default)",
                           "flow_lpm": rnd(self._curve_lpm or HCV.DEFAULT_LPM, "flow_lpm"), "room": room,
                           "water_offset_k": rnd(wo + buf, "temperature"), "buffer_offset_k": buf}
        return self.curve

    def rules_curve(self) -> tuple[list | None, bool]:
        """(the curve's points for the fallback rules on HeishaMon, whether its flow rate is known). The rules put the
        user's pump duty back, so the ΔT is the one at that duty's flow on the calibrated pump curve; else the flow seen
        while running, else the default (not known: installed rules are then not called out of date for their curve)."""
        from ..ha.states import _float
        p = self.coord.local_fit.params_set()
        pump = self.coord.pump
        pc = pump.pump_curve_now()
        duty = getattr(pump, "pump_base", None)
        lpm = pc.flow(duty) if pc is not None and duty else None
        if not lpm or lpm <= CFG["flow_zero"]["max_lpm"]:
            lpm = self._curve_lpm or getattr(self.coord.live, "_lpm_heating", None)
        hd_eid = self.coord.heishamon.entity("heat_delta")
        return HCV.rules_points(p.heat_loss, p.internal_heat_gain, float(self.settings.get("target_temp")
                                                                           or setting_default("target_temp")),
                                p.emitter_u, p.emitter_n, lpm or HCV.DEFAULT_LPM, p.water_resistance,
                                _float(self.hass, hd_eid) if hd_eid else None,
                                self.coord.water_off() - self.coord.heishamon.buffer_offset()), bool(lpm)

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
        # to Target_Low instead, where fallback rules installed before 2026.12.0b33 look for it (HCV.Curve.as_dict)
        todo = HCV.changes(c, cur, direct)
        if direct:
            self.info["target_high_skipped"] = ("direct mode: Target_High is the water target (steering owns it); the "
                                                "cold point's water is kept in Target_Low for the fallback rules")
        if not todo or not self.coord.frequency_report.steering_live() or not self.settings.get("control_curve"):
            self.info["written"] = ("nothing moved" if not todo
                                    else "not written (mode on and *Set the heating curve* needed)")
            return {}
        for k, v in todo.items():
            await self.hass.services.async_call("number", "set_value", {"entity_id": ids[k], "value": v}, blocking=True)
            self.coord.heishamon.writes.add(_time.time(), "curve")
        _LOGGER.info("Heating curve set from the House model: %s", todo)
        self.info["written"] = {k: v for k, v in todo.items()}
        return todo
