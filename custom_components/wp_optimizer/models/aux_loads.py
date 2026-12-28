"""The Auxiliary loads at runtime (ADR-0010): what the heat pump draws besides the fitted model's electricity, from the Model's
catalogue entry (aux_loads) and the HeishaMon settings that enable them. Pure logic: the integration's parts read the
states and call this.

- Electronics: electronics_kw whenever the unit is on; while the compressor runs they are in the fitted model's
  electricity.
- Unit heaters (unit_heaters): on below on_below_c (the hysteresis band up to off_above_c is not
  followed: a plan step is either below it or not), when they run (always / compressor_off / heating / defrost) and
  when the HeishaMon setting enables them:
    expansion_vessel   TOP109 Anti_Freeze_Mode on (not read: taken as on, the factory setting, and said so)
    base_pan           TOP114 External_Pad_Heater: type A or B picks the mode (not read: unknown, said so)
    crankcase          no setting
  A heater whose power is unknown (null) is never counted as zero: it is listed as missing.
- Pump: the calibrated curve (pump_live), else a passive fit on the unit's own 5-minute history (fit_passive_pump:
  pump running, compressor off, the Electronics and the vessel heater taken out), else none, and said so."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..config import CFG
from .rounding import rnd

PAD_MODES = {"0": None, "1": "A", "2": "B", "disabled": None, "off": None, "type-a": "A", "type a": "A", "a": "A",
             "type-b": "B", "type b": "B", "b": "B"}
PASSIVE_MIN_ROWS = CFG["passive_pump"]["min_rows"]   # 5-minute rows (an hour) before a passive pump fit counts
# the highest flow at least this times the lowest before the cube term is fitted
PASSIVE_MIN_SPAN = CFG["passive_pump"]["min_span"]
PASSIVE_DHW_KW = CFG["fit"]["dhw_max_kw"]   # a row with more hot-water heat than this is left out
PASSIVE_MIN_LPM = CFG["flow_zero"]["max_lpm"]   # l/min: below this the pump is not running


def pad_mode(state) -> str | None:
    """TOP114 External_Pad_Heater as 'A', 'B', 'off' or None (not read / not understood)."""
    if state is None:
        return None
    s = str(state).strip().lower()
    if s in PAD_MODES:
        return PAD_MODES[s] or "off"
    return None


def anti_freeze(state) -> bool | None:
    """TOP109 Anti_Freeze_Mode as True / False, None when not read."""
    if state is None:
        return None
    s = str(state).strip().lower()
    if s in ("1", "on", "true", "enabled"):
        return True
    if s in ("0", "off", "false", "disabled"):
        return False
    return None


@dataclass
class HeaterLoad:
    kw: float = 0.0                                   # what is counted
    missing: list = field(default_factory=list)       # heaters that run here but whose power is unknown
    assumed: list = field(default_factory=list)       # heaters counted on an assumption (their setting not read)


class AuxLoads:
    """The Model's Auxiliary loads with the HeishaMon settings now (anti_freeze: TOP109, pad: TOP114 raw states)."""

    def __init__(self, header_aux: dict | None, anti_freeze_state=None, pad_state=None) -> None:
        a = header_aux or {}
        self.electronics_kw = float(a.get("electronics_kw") or 0.0)
        self.heaters = dict(a.get("unit_heaters") or {})
        self.af = anti_freeze(anti_freeze_state)
        self.pad = pad_mode(pad_state)

    def _rule(self, name: str, h: dict) -> tuple[dict | None, bool]:
        """(the switching rule that applies, whether it is assumed) for a heater by its setting; None: disabled."""
        if name == "expansion_vessel":
            if self.af is False:
                return None, False
            return h, self.af is None
        if h.get("modes"):
            if self.pad == "off":
                return None, False
            if self.pad is None:
                return {"unknown_mode": True}, True
            return h["modes"].get(self.pad), False
        return h, False

    def heaters_kw(self, air: float, compressor_on: bool) -> HeaterLoad:
        """The Unit heaters at this outdoor temperature with the compressor running or not."""
        out = HeaterLoad()
        for name, h in self.heaters.items():
            rule, assumed = self._rule(name, h)
            if rule is None:
                continue
            if rule.get("unknown_mode"):                # base pan, its type not read: it may run
                if any(air < (m.get("on_below_c") if m.get("on_below_c") is not None else -99)
                       for m in (h.get("modes") or {}).values()):
                    out.missing.append(f"{name} (TOP114 not read)")
                continue
            on_below, runs = rule.get("on_below_c"), rule.get("runs")
            if on_below is None or not air < on_below:
                continue
            if runs == "compressor_off" and compressor_on or runs == "heating" and not compressor_on:
                continue
            if runs == "defrost":                       # around defrosts only: not in a plan step's average
                if h.get("power_kw") is None:
                    out.missing.append(name)
                continue
            if h.get("power_kw") is None:
                out.missing.append(name)
                continue
            out.kw += float(h["power_kw"])
            if assumed:
                out.assumed.append(f"{name} (TOP109 not read: taken as on)")
        return out

    def info(self, air: float | None = None) -> dict:
        d = {"electronics_kw": self.electronics_kw, "anti_freeze": self.af, "pad_heater": self.pad,
             "heaters": {n: h.get("power_kw") for n, h in self.heaters.items()}}
        if air is not None:
            on, off = self.heaters_kw(air, True), self.heaters_kw(air, False)
            d["now"] = {"running_kw": rnd(on.kw, "power_kw"), "off_kw": rnd(off.kw, "power_kw"),
                        "missing": sorted(set(on.missing + off.missing)),
                        "assumed": sorted(set(on.assumed + off.assumed))}
        return d


@dataclass
class PassivePump:
    """The pump's electricity from the history: watts = p0 + k · flow³ (the affinity law)."""
    p0_w: float
    k_w: float                                         # W per (l/min)³
    n: int
    rmse_w: float
    lpm_range: tuple
    fitted_at: float | None = None

    def watts_at(self, lpm: float) -> float:
        return max(0.0, self.p0_w + self.k_w * lpm ** 3)

    def to_dict(self) -> dict:
        return {"p0_w": self.p0_w, "k_w": self.k_w, "n": self.n, "rmse_w": self.rmse_w,
                "lpm_range": list(self.lpm_range), "fitted_at": self.fitted_at}

    @classmethod
    def from_dict(cls, d: dict | None) -> "PassivePump | None":
        if not d or d.get("p0_w") is None:
            return None
        return cls(float(d["p0_w"]), float(d.get("k_w") or 0.0), int(d.get("n") or 0), float(d.get("rmse_w") or 0.0),
                   tuple(d.get("lpm_range") or (0.0, 0.0)), d.get("fitted_at"))

    def summary(self) -> str:
        return (f"{self.p0_w:.0f} W + {self.k_w * 1000:.2f} mW·(l/min)³ from {self.n} rows "
                f"({self.lpm_range[0]:.1f}-{self.lpm_range[1]:.1f} l/min, rms {self.rmse_w:.1f} W)")


def fit_passive_pump(rows: list[dict], aux: AuxLoads, now: float | None = None) -> PassivePump | None:
    """The pump's electricity from 5-minute rows with the pump running and the compressor off all slot (fmax < 1 Hz,
    flow ≥ PASSIVE_MIN_LPM, no hot water, an electricity reading): the unit's electricity less the Electronics and the
    Unit heaters that run with the compressor off. None with fewer than PASSIVE_MIN_ROWS rows."""
    pts = []
    for r in rows:
        pel, lpm = r.get("pel"), r.get("lpm")
        if pel is None or lpm is None or lpm < PASSIVE_MIN_LPM:
            continue
        if r.get("fmax") is None or r["fmax"] >= 1 or (r.get("dhw") or 0) > PASSIVE_DHW_KW:
            continue
        air = r.get("out")
        heat = aux.heaters_kw(air, False).kw if air is not None else 0.0
        if air is None and aux.heaters:
            continue                                   # cannot tell whether a heater ran
        w = (pel - aux.electronics_kw - heat) * 1000.0
        if w < 0:
            continue
        pts.append((lpm, w))
    if len(pts) < PASSIVE_MIN_ROWS:
        return None
    lo, hi = min(p[0] for p in pts), max(p[0] for p in pts)
    if hi >= PASSIVE_MIN_SPAN * lo:                   # least squares on w = p0 + k·lpm³, k ≥ 0
        xs, ys = [p[0] ** 3 for p in pts], [p[1] for p in pts]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        k = max(0.0, sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx) if sxx > 0 else 0.0
        p0 = my - k * mx
    else:                                              # one flow: the median, no slope
        k, p0 = 0.0, sorted(p[1] for p in pts)[len(pts) // 2]
    rmse = math.sqrt(sum((p0 + k * x ** 3 - y) ** 2 for x, y in pts) / len(pts))
    return PassivePump(rnd(p0, "power_w"), k, len(pts), rnd(rmse, "power_w"),
                       (rnd(lo, "flow_lpm"), rnd(hi, "flow_lpm")),
                       now)
