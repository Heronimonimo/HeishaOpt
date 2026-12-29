"""Hot water (coord.hot_water; a part of WpoCoordinator, part.py): the tank now, *Plan hot water* (ADR-0012 stage 4: the
Tank target and Force DHW; tank_control.TankSteer) and *Stop the water pump between runs (DHW only)* (the operating
mode; dhw_only.ModePark). live.py calls measure() and update() each tick; what a planned run asks for goes out with
the Controller's other commands, the operating mode and the hand-backs from here."""
from __future__ import annotations

import logging
import time as _time

from homeassistant.util import dt as dt_util

from ..config import setting_default
from ..const import (SRC_FORCE_DHW, SRC_FREQ, SRC_OPERATING_MODE, SRC_ROOM, SRC_STERILIZE, SRC_TANK_DELTA,
                     SRC_TANK_RUN_MODE, SRC_TANK_TARGET, SRC_TANK_TEMP, SRC_TARGET_SET)
from ..ha.panaproxy import NO_RULES
from ..ha.states import RUNNING_HZ, _float, _is_unknown
from ..models.tank_model import run_mode_key
from ..part import Part
from .dhw_only import DHW_ONLY, MIN_LEFT_S, ModePark, ParkNow, mode_number, mode_option
from .pump_live import HP_NO_PLAN_GRACE_S, HP_ON_LEAD_S
from .tank_control import CALM_WAIT_S, START_WAIT_S, TankNow, TankSteer, mode_has_dhw

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")


class HotWater(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        # the tank now (shown on the panel); None without its source
        self.temp: float | None = None                 # °C (TOP10)
        self.target: float | None = None               # °C, the Tank target (TOP9 / SET11)
        self.delta: float | None = None                # K, the reheat delta (TOP22; HeishaMon: negative)
        self.run_mode: str | None = None               # the run mode's state (TOP145 / TOP140), read only
        self.steer = TankSteer()                       # Plan hot water
        self.park = ModePark()                         # DHW only between runs
        self._why: str | None = None                   # why Plan hot water is not available, as last logged

    def stored(self) -> dict:
        """What must survive a restart (the coordinator's store, among its other keys)."""
        return {"dhw_only": self.park.to_dict()}

    def load(self, data: dict) -> None:
        """The store read back (stored())."""
        self.park.load(data.get("dhw_only"))
        # the Tank target steered before a restart: handed back if no longer on (stored among the link's values)
        self.steer.steered = bool((data.get("hplink") or {}).get("tank_by_us"))

    def measure(self) -> None:
        src, hass = self.coord.sources, self.hass
        self.temp, self.target = _float(hass, src.get(SRC_TANK_TEMP)), _float(hass, src.get(SRC_TANK_TARGET))
        self.delta = _float(hass, src.get(SRC_TANK_DELTA))
        st = hass.states.get(src.get(SRC_TANK_RUN_MODE) or "")   # read only (ADR-0012 decision 10)
        self.run_mode = None if st is None or _is_unknown(st) else str(st.state)

    def update(self, now: float, step: dict | None, live: bool):
        """Each tick, in any mode: the operating mode first, then the Tank run. What the Controller should send for the
        tank (a TankWant), None while Plan hot water does not steer."""
        self._park_update(now, step, live)
        return self._tank_update(now, live)

    # ------------------------------------------------------------------ Plan hot water
    def available(self) -> tuple[bool, str]:
        """(Plan hot water can steer, why not): a tank (DHW installed on), the Tank target as a writable number (SET11),
        Force DHW (SET10) and an operating mode (TOP4) that includes hot water; HeishaOpt never changes that mode."""
        lf, src = self.coord.local_fit, self.coord.sources
        if not self.coord.pump.tank_installed():
            return (False, "no hot-water tank: HeishaMon's DHW installed (TOP100) does not say Installed (enable it in "
                           "HA)")
        if not lf.tank_present():
            return False, "no tank temperature source (TOP10)"
        miss = [n for k, n in ((SRC_TANK_TARGET, "the Tank target (SET11)"), (SRC_FORCE_DHW, "Force DHW (SET10)"),
                               (SRC_OPERATING_MODE, "the operating mode (TOP4)")) if not src.get(k)]
        if miss:
            return False, "missing source: " + ", ".join(miss)
        if not str(src[SRC_TANK_TARGET]).startswith(("number.", "input_number.")):
            return False, "the Tank target source is not writable (HeishaMon's number SET11)"
        st = self.hass.states.get(src[SRC_OPERATING_MODE])
        has = mode_has_dhw(None if st is None else st.state)
        if has is None:
            return False, "the operating mode is not known yet"
        if not has:
            return False, f"the operating mode ({st.state}) has no hot water; HeishaOpt never changes it"
        if lf.tank is None or not lf.tank.ready:
            return False, "the Tank model is not learned yet"
        return True, ""

    def _why_log(self) -> None:
        """The log says when Plan hot water becomes (un)available and why (#108): a warning while it is switched on."""
        if not self.coord.local_fit.tank_present():
            return
        ok, why = self.available()
        if why == self._why or "not known yet" in why:      # after a start: wait for HeishaMon
            return
        first, self._why = self._why is None, why
        if ok:
            if not first:
                _LOGGER.info("Plan hot water is available again")
        else:
            _LOGGER.log(logging.WARNING if self.settings.get("plan_hot_water") else logging.INFO,
                        "Plan hot water is not available: %s", why)

    def steering_on(self, live: bool | None = None) -> bool:
        """Plan hot water steers now: switched on, available, mode on and the Model steered (not shadow)."""
        if not self.settings.get("plan_hot_water") or self.settings.get("mode") != "on":
            return False
        live = self.coord.frequency_report.steering_live() if live is None else live
        return bool(live) and self.available()[0]

    # ------------------------------------------------------------------ DHW only between runs (heatpump/dhw_only.py)
    def park_unavailable(self, live: bool | None = None) -> str:
        """Why *Stop the water pump between runs (DHW only)* may not change the operating mode now; "": it may."""
        s, src = self.settings, self.coord.sources
        if not s.get("control_dhw_only"):
            return "switched off"
        if not (self.coord.frequency_report.steering_live() if live is None else live):
            return "HeishaOpt does not steer (mode on, with a Model it can steer)"
        if not self.coord.pump.tank_installed():
            return "no hot-water tank: HeishaMon's DHW installed (TOP100) does not say Installed"
        if (not s.get("control_target") or not src.get(SRC_TARGET_SET)
            or getattr(self.coord.live, "zone1", None) in ("curve", "room", "wait", "range")):
            return "HeishaOpt does not steer the water target, so the rules cannot tell whether it is alive"
        if getattr(self.coord, "panaproxy", None) is not None:
            return f"{NO_RULES}, which put the operating mode back when Home Assistant stops"
        st = self.hass.states.get(src.get(SRC_OPERATING_MODE) or "")
        opts = (st.attributes.get("options") if st is not None else None) or []
        if not str(src.get(SRC_OPERATING_MODE) or "").startswith("select.") or mode_option(opts, DHW_ONLY) is None \
                or mode_option(opts, self.park.saved or self.park.normal) is None:
            return "the operating mode source is not HeishaMon's select (SET9)"
        return self.coord.rules.mode_why or ""

    def _park_update(self, now: float, step: dict | None, live: bool) -> None:
        """Send the operating mode ModePark asks for. The mode to put back is on disk before the command goes out."""
        if not self.park.ours and not self.settings.get("control_dhw_only"):
            self.park.reason, self.park.foreign = "switched off", None
            return
        pump, src = self.coord.pump, self.coord.sources
        st = self.hass.states.get(src.get(SRC_OPERATING_MODE) or "")
        ster = self.hass.states.get(src.get(SRC_STERILIZE) or "")
        special = self.force_on() is True or (ster is not None and str(ster.state).lower() in ("on", "1", "true"))
        room, hard = _float(self.hass, src.get(SRC_ROOM)), (step or {}).get("hmin")
        urgent = ("test mode" if self.settings.get("test_mode") else
                  "pump calibration" if pump.pump_cal is not None or pump.pump_cal_asked else
                  f"the room {room:.1f} °C is below its hard minimum" if room is not None and hard is not None
                  and room < hard else None)
        why = self.park_unavailable(live)
        if self.park.ours and why and self.settings.get("control_dhw_only") and self.settings["mode"] == "on" \
                and now - self.coord._started < HP_NO_PLAN_GRACE_S:
            why = ""                                 # just restarted: the Model, zone 1 and the rules are not read yet
        n = ParkNow(now=now, mode=mode_number(None if st is None else st.state), unavailable=why,
                    plan=step is not None, stop=step is not None and pump._plan_off_for(now, MIN_LEFT_S),
                    heat_soon=step is not None and not pump._plan_off_for(now, HP_ON_LEAD_S),
                    busy="the compressor still runs" if self.coord.live._was_running else
                         "a defrost, or its state unknown" if self.coord.live._defrost_state() is not False else None,
                    tank_run=bool(self.coord.live.dhw_now) or special, urgent=urgent)
        before = self.park.to_dict()
        mode = self.park.decide(n, lead_s=HP_ON_LEAD_S, grace_s=HP_NO_PLAN_GRACE_S,
                                pause_s=60.0 * float(self.settings.get("override_pause_min") or 60))
        call = self.coord.heishamon.command("mode", mode)
        if call is not None:
            _LOGGER.info("Operating mode %s (%s)", call[2]["option"], self.park.reason)
            self.coord.write_log.add(now, "mode", f"operating mode {call[2]['option']}: {self.park.reason}",
                                     call[2]["option"])
            self.coord.heishamon.count_command(now, "mode", mode)
            self.hass.async_create_task(self._save_then_call(call))
        elif self.park.to_dict() != before:
            self.coord.save_soon()

    async def _save_then_call(self, call: tuple) -> None:
        await self.coord._store.async_save(self.coord._stored())
        await self.hass.services.async_call(call[0], call[1], call[2], blocking=False)

    async def async_mode_handback(self, why: str) -> bool:
        """The user's operating mode back when HeishaOpt unloads in DHW only. True: a command was sent."""
        if not self.park.ours or (call := self.coord.heishamon.command("mode", self.park.saved)) is None:
            return False
        _LOGGER.info("Operating mode %s set back (%s)", call[2]["option"], why)
        self.coord.heishamon.count_command(_time.time(), "mode", self.park.saved)
        await self.hass.services.async_call(call[0], call[1], call[2], blocking=True)
        self.park._done(why)
        await self.coord._store.async_save(self.coord._stored())
        return True

    def force_on(self) -> bool | None:
        st = self.hass.states.get(self.coord.sources.get(SRC_FORCE_DHW) or "")
        if st is None or _is_unknown(st):
            return None
        return str(st.state).lower() in ("on", "1", "true", "yes")

    def _tank_update(self, now: float, live: bool):
        """TankSteer's wish now (heatpump/tank_control.py): a TankWant while Plan hot water steers, else None. Switched
        off (or no longer available, or not mode on) after steering, the Normal tank target is handed back here at once,
        in any mode (like the alternative sensor's fail-safe: the tank must not stay at the floor)."""
        ts = self.steer
        if not self.coord.sources.get(SRC_TANK_TARGET):
            return None
        enabled = self.steering_on(live)
        self._why_log()
        if not enabled and not ts.steered:
            ts.decide(TankNow(now=now, planned=None, valve_tank=self.coord.live.dhw_now), enabled=False,
                      floor=0, normal=0, min_run_s=0)
            return None
        s, hass, src = self.settings, self.hass, self.coord.sources
        step = self.coord.planner.current_step()
        planned = None if step is None or "tank" not in step else bool(step["tank"])
        lt = dt_util.now()
        run_kw = (step or {}).get("tank_pel") or None
        if run_kw is None and self.coord.local_fit.tank is not None:
            run_kw = self.coord.local_fit.tank.run_elec((step or {}).get("t_out"), run_mode_key(self.run_mode))
        hard = (step or {}).get("hmin") if (step or {}).get("hmin") is not None else (step or {}).get("tmin")
        n = TankNow(now=now, planned=planned, valve_tank=self.coord.live.dhw_now, target=self.target,
                    force_on=self.force_on(), room=_float(hass, src.get(SRC_ROOM)), hard_min=hard,
                    limit_w=self.coord.planner.power_limit_w(), run_kw=run_kw, day=lt.date().isoformat(), hour=lt.hour,
                    defrost=self.coord.live._defrost_state() is not False, run_end=(step or {}).get("tank_end"),
                    tank=self.temp, delta=self.delta)
        hz = _float(hass, src.get(SRC_FREQ))
        n.compressor = None if hz is None else hz >= RUNNING_HZ
        fails, calm = ts.fails_today, ts.calm_fails
        w = ts.decide(n, enabled=enabled, floor=float(s["tank_floor"]), normal=float(s["tank_target_normal"]),
                      min_run_s=float(s["tank_min_run"]) * 60.0, top=s.get("tank_target_max"))
        if ts.calm_fails > calm:
            _LOGGER.info("Plan hot water: the heat pump did not start the planned Tank run by itself within %.0f min "
                         "of the raised Tank target: Force DHW", CALM_WAIT_S / 60)
        if ts.fails_today > fails:
            # the next plan leaves the runs out while blocked (planner.tank_input)
            _LOGGER.warning("Plan hot water: a planned Tank run did not start (Force DHW sent, the three-way valve not "
                            "on the tank within %.0f min; %d today%s)", START_WAIT_S / 60, ts.fails_today,
                            ", no more runs planned today: the Normal tank target is handed back" if ts.blocked else "")
        if enabled:
            return w
        # the Normal tank target back (and our Force DHW off) after Plan hot water stopped steering
        if w.target is not None and (self.target is None or round(self.target) != round(w.target)):
            self.coord.heishamon.send(now, "tank", float(round(w.target)), "Plan hot water off")
        if w.force is False:
            self.coord.heishamon.send(now, "force", False, "Plan hot water off")
        return None

    async def async_tank_handback(self, why: str) -> bool:
        """The Normal tank target back when Plan hot water steered the Tank target (it may stand at the Tank floor) and
        HeishaOpt unloads. True: a command was sent."""
        ts = self.steer
        eid = (getattr(self.coord, "_sources", None) or {}).get(SRC_TANK_TARGET)
        if not ts.steered or not eid:
            return False
        ts.steered = False
        normal = float(round(float(self.settings.get("tank_target_normal")
                             or setting_default("tank_target_normal"))))
        st = self.hass.states.get(eid)
        try:
            if st is not None and round(float(st.state)) == normal:
                return False
        except (TypeError, ValueError):
            pass
        _LOGGER.info("Normal tank target %.0f °C set back (%s): Plan hot water steered the Tank target", normal, why)
        self.coord.heishamon.writes.add(_time.time(), "tank")
        await self.hass.services.async_call("number", "set_value", {"entity_id": eid, "value": normal}, blocking=True)
        return True
