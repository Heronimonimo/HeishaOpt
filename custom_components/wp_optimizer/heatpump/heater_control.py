"""Steering the backup heater (switch *Steer the backup heater*, mode on): HeishaMon's SetRoomHeaterState (SET45,
`blocked` / `free`). `free` only allows the heater: the heat pump's own rules (Heater on outdoor temp, its delay and
start/stop deltas) still decide whether it really runs (read back from Internal heater state, TOP60). Pure logic; the
coordinator feeds it the current plan step, the room and the power (heatpump/live.py). To make the heat pump really
start it when it is free and wanted: while steered, *Heater on outdoor temp* (SET46) is set to its highest (20 °C), so
its outdoor rule never blocks (your own value is put back when steering stops); and the water target goes to outlet +
BOOST_K (at most the maximum water temperature), past its start delta (the heat pump is at full output then anyway).
Still off after VERIFY_S: reported (its heater delay time and start delta, SET21/22, decide the rest).

Free in the steps where the plan uses it (optimizer.py: a second heat source whose heat costs the full electricity
price, weighed against the heat pump's other hours and a colder room). Without it in the plan (a hybrid's second heat
source has that place): free only with the heat pump at (nearly) the most the step allows (AT_MAX_FRAC of its q_max)
and the room below its lowest temperature. Within *Power limit now*: free only if the heat pump's
electricity plus the heater's power fits under the limit (the heat pump first: it gives 3-6 kWh of heat per kWh,
the heater 1); when it no longer fits the heater is blocked at once. Otherwise a change at most every DWELL_S.
Hot water, a defrost or no plan: blocked (a defrost: left as it is; the heat pump may use the heater itself)."""
from __future__ import annotations


from ..config import CFG

_H = CFG["backup_heater"]
HEATER_MIN_ON, HEATER_MIN_OFF = _H["min_on_min"], _H["min_off_min"]      # min: in the plan, at least this long on / off
AT_MAX_FRAC = _H["at_max_frac"]         # not in the plan: free with the heat pump at this share of its maximum or more
DWELL_S = _H["dwell_s"]                 # s between changes (not for blocking for the power limit)
DEFAULT_KW = _H["default_kw"]           # kW when neither the setting nor the model tells
BOOST_K = _H["boost_k"]                 # K: the water target above the outlet while the heater is wanted but off ...
VERIFY_S = _H["verify_s"]               # s: ... and after this long still off: reported (check its delay / start delta)
OUTDOOR_FREE_C = _H["outdoor_free_c"]   # °C: Heater on outdoor temp while steered (the heat pump's rule never blocks)
OUTDOOR_FREE_TOL_K = _H["outdoor_free_tol_k"]   # K: this close below it already never blocks: no write


class HeaterDecider:
    def __init__(self) -> None:
        self.want: bool | None = None        # True: free, False: blocked, None: leave it
        self.reason = "not steered"
        self._changed: float | None = None
        self._wanted_off: float | None = None  # since when it is free and wanted but not running
        self.not_started = False

    def free_for(self, now: float) -> float:
        """s it has been free (0: blocked or not steered)."""
        return max(1.0, now - (self._changed or 0.0)) if self.want else 0.0

    def check(self, now: float, heater_on: bool) -> None:
        """Free and wanted, but the heat pump has not started it for VERIFY_S: not_started (reported)."""
        if not self.want or heater_on:
            self._wanted_off, self.not_started = None, False
            return
        if self._wanted_off is None:
            self._wanted_off = now
        self.not_started = now - self._wanted_off >= VERIFY_S

    def update(self, now: float, step: dict | None, planned: float | None, room: float | None, heater_kw: float,
               limit_w: float, elec_kw: float | None, heater_on: bool, running: bool, dhw: bool,
               defrost: bool) -> bool | None:
        prev = self.want
        if defrost:
            want, why = prev, "defrost: left as it is"
        elif step is None or dhw:
            want, why = False, "hot water or no plan: blocked"
        else:
            want, why = self._planned(planned, running) if planned is not None else self._short(step, room, running)
            if want and limit_w > 0:
                hp_kw = max(0.0, (elec_kw or 0.0) - (heater_kw if heater_on else 0.0))
                if hp_kw + heater_kw > limit_w / 1000.0:
                    want, why = False, (f"power limit {limit_w:.0f} W: heat pump {hp_kw * 1000:.0f} W + heater "
                                        f"{heater_kw * 1000:.0f} W does not fit: blocked")
                    self._set(now, want, why, urgent=True)
                    return self.want
        self._set(now, want, why, urgent=False)
        return self.want

    @staticmethod
    def _planned(planned: float, running: bool) -> tuple[bool, str]:
        """planned: kW of it in the plan's step."""
        if planned <= 0:
            return False, "not in the plan now: blocked"
        return (True, f"in the plan ({planned:.1f} kW): free") if running else (False, "heat pump off: blocked")

    @staticmethod
    def _short(step: dict, room: float | None, running: bool) -> tuple[bool, str]:
        """Without it in the plan: does the heat pump fall short?"""
        q, qmax = step.get("q_set") or 0.0, step.get("q_max")
        low = step.get("hmin") if step.get("hmin") is not None else step.get("tmin")
        if room is None or low is None:
            return False, "no room temperature: blocked"
        if running and q > 0 and qmax is not None and q >= AT_MAX_FRAC * qmax and room < low:
            return True, f"heat pump at its maximum ({q:.1f} kW), room {room:.2f} below {low:.2f}: free"
        return False, "the heat pump keeps up: blocked"

    def _set(self, now: float, want: bool | None, why: str, urgent: bool) -> None:
        if want is None or want == self.want:
            self.reason = why
            return
        if not urgent and self._changed is not None and now - self._changed < DWELL_S and self.want is not None:
            self.reason = f"{why} (after {DWELL_S / 60:.0f} min since the last change)"
            return
        first = self.want is None                  # the first wish is no change: it starts no dwell
        self.want, self.reason, self._changed = want, why, (None if first else now)
