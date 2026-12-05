"""Steering the backup heater (switch *Steer the backup heater*, mode on): HeishaMon's SetRoomHeaterState (SET45,
`blocked` / `free`). `free` only allows the heater: the heat pump's own rules (Heater on outdoor temp, its delay and
start/stop deltas) still decide whether it really runs (read back from Internal heater state, TOP60). Pure logic; the
coordinator feeds it the current plan step, the room and the power (live.py). To make the heat pump really start it
when it is free and wanted: while steered, *Heater on outdoor temp* (SET46) is set to its highest (20 °C), so its
outdoor rule never blocks (your own value is put back when steering stops); and the water target goes to outlet +
BOOST_K (at most the maximum water temperature), past its start delta (the heat pump is at full output then anyway).
Still off after VERIFY_S: reported (its heater delay time and start delta, SET21/22, decide the rest).

Free only when the heat pump cannot keep up: it runs at (nearly) the most the step allows (AT_MAX_FRAC of the step's
q_max) and the room is FREE_BELOW_K below the comfort band's lower edge; blocked again once the room is back at the
edge or the heat pump is no longer at its maximum. Within *Power limit now*: free only if the heat pump's
electricity plus the heater's power fits under the limit (the heat pump first: it gives 3-6 kWh of heat per kWh,
the heater 1); when it no longer fits the heater is blocked at once. Otherwise a change at most every DWELL_S.
Hot water, a defrost or no plan: blocked (a defrost: left as it is; the heat pump may use the heater itself)."""
from __future__ import annotations

import re

from .config import CFG

_H = CFG["backup_heater"]
FREE_BELOW_K = _H["free_below_k"]       # K below the lower comfort edge before the heater is freed ...
AT_MAX_FRAC = _H["at_max_frac"]         # ... with the heat pump at this share of the step's maximum or more
DWELL_S = _H["dwell_s"]                 # s between changes (not for blocking for the power limit)
DEFAULT_KW = _H["default_kw"]           # kW when neither the setting nor the model tells
BOOST_K = _H["boost_k"]                 # K: the water target above the outlet while the heater is wanted but off ...
VERIFY_S = _H["verify_s"]               # s: ... and after this long still off: reported (check its delay / start delta)
OUTDOOR_FREE_C = _H["outdoor_free_c"]   # °C: Heater on outdoor temp while steered (the heat pump's rule never blocks)


def model_heater_kw(model: str | None) -> float | None:
    """The backup heater's power from a Panasonic model code: the digit before E5 / E8 (WH-MDC05J3E5: 3 kW,
    WH-MDC12H6E5: 6 kW, WH-MXC12H9E8: 9 kW); None when the code does not carry it."""
    m = re.search(r"([369])E[58]\b", model or "")
    return float(m.group(1)) if m else None


class HeaterDecider:
    def __init__(self) -> None:
        self.want: bool | None = None        # True: free, False: blocked, None: leave it
        self.reason = "not steered"
        self._changed: float | None = None
        self._wanted_off: float | None = None  # since when it is free and wanted but not running
        self.not_started = False

    def check(self, now: float, heater_on: bool) -> None:
        """Free and wanted, but the heat pump has not started it for VERIFY_S: not_started (reported)."""
        if not self.want or heater_on:
            self._wanted_off, self.not_started = None, False
            return
        if self._wanted_off is None:
            self._wanted_off = now
        self.not_started = now - self._wanted_off >= VERIFY_S

    def update(self, now: float, step: dict | None, room: float | None, heater_kw: float, limit_w: float,
               elec_kw: float | None, heater_on: bool, running: bool, dhw: bool, defrost: bool) -> bool | None:
        prev = self.want
        if defrost:
            want, why = prev, "defrost: left as it is"
        elif step is None or dhw:
            want, why = False, "hot water or no plan: blocked"
        else:
            q, qmax, tmin = step.get("q_set") or 0.0, step.get("q_max"), step.get("tmin")
            at_max = running and q > 0 and qmax is not None and q >= AT_MAX_FRAC * qmax
            if room is None or tmin is None:
                want, why = False, "no room temperature or comfort band: blocked"
            elif prev and at_max and room < tmin:
                want, why = True, f"heat pump at its maximum ({q:.1f} kW), room {room:.2f} below {tmin:.2f}: free"
            elif at_max and room < tmin - FREE_BELOW_K:
                want, why = True, f"heat pump at its maximum ({q:.1f} kW), room {room:.2f} below {tmin - FREE_BELOW_K:.2f}: free"
            else:
                want, why = False, "the heat pump keeps up: blocked"
            if want and limit_w > 0:
                hp_kw = max(0.0, (elec_kw or 0.0) - (heater_kw if heater_on else 0.0))
                if hp_kw + heater_kw > limit_w / 1000.0:
                    want, why = False, (f"power limit {limit_w:.0f} W: heat pump {hp_kw * 1000:.0f} W + heater "
                                        f"{heater_kw * 1000:.0f} W does not fit: blocked")
                    self._set(now, want, why, urgent=True)
                    return self.want
        self._set(now, want, why, urgent=False)
        return self.want

    def _set(self, now: float, want: bool | None, why: str, urgent: bool) -> None:
        if want is None or want == self.want:
            self.reason = why
            return
        if not urgent and self._changed is not None and now - self._changed < DWELL_S and self.want is not None:
            self.reason = f"{why} (after {DWELL_S / 60:.0f} min since the last change)"
            return
        first = self.want is None                  # the first wish is no change: it starts no dwell
        self.want, self.reason, self._changed = want, why, (None if first else now)
