"""Defrost recording and a load-dependent defrost model.

During a defrost the cycle runs in reverse and takes heat from the water circuit (and so
from the house). Frost grows faster at higher load (higher compressor frequency, colder
evaporator), so defrosts come more often at high power.

Tracker (live): integrates net heat (pump flow × 4.18 × (outlet − inlet), negative during
defrost) and electricity, records every defrost (duration, heat removed, electricity, outdoor
temperature) with the running hours and mean load since the previous one, and keeps the
running hours per outdoor-temperature bin (exposure, also when no defrost happens).

Model (fit):
    defrosts per running hour = r(T_out) · (Q / Q_ref)^γ
r per 2 K outdoor bin (zero where there was exposure but no defrost), γ from the intervals
between defrosts: log(1 / run_h) = log r_bin + γ · log(Q / Q_ref).
Per defrost: heat taken from the circuit (kWh) and electricity (kWh), medians.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

BIN = 2.0
CP = 4.186 / 60.0          # kW per (L/min · K)


def bin_of(t_out: float) -> int:
    return int(math.floor(t_out / BIN))


def net_heat_kw(pump_lpm: float | None, outlet: float | None, inlet: float | None,
                offset: float = 0.0) -> float | None:
    """Heat into the water circuit: flow × cp × (outlet − inlet − sensor offset). Negative
    during defrost (outlet below inlet; the pump flow is higher then, which is included)."""
    if pump_lpm is None or outlet is None or inlet is None:
        return None
    return CP * pump_lpm * (outlet - inlet - offset)


@dataclass
class DeltaTOffset:
    """Outlet − inlet reading while the pump circulates with the compressor off (no heat is
    made then): that difference is sensor offset and is subtracted from the net heat.
    Exponential average with a time constant of `tau_h` hours of such operation."""
    offset: float = 0.0
    hours: float = 0.0
    tau_h: float = 6.0
    _last: float | None = None

    def sample(self, ts: float, pump_lpm: float | None, outlet: float | None, inlet: float | None,
               running: bool, defrost: bool) -> None:
        idle = (not running and not defrost and pump_lpm is not None and pump_lpm > 3
                and outlet is not None and inlet is not None and abs(outlet - inlet) < 1.5)
        if idle and self._last is not None:
            dt = max(0.0, min(ts - self._last, 300.0)) / 3600
            # running mean at first, then an exponential average over tau_h hours
            a = dt / (self.hours + dt) if self.hours < self.tau_h else dt / self.tau_h
            self.offset += min(1.0, a) * ((outlet - inlet) - self.offset)
            self.hours += dt
        self._last = ts if idle else None


@dataclass
class DefrostTracker:
    events: list = field(default_factory=list)       # dicts, newest last
    exposure: dict = field(default_factory=dict)     # bin -> running hours
    _last: tuple | None = None                       # (ts, defrost, q, pel, running, t_out)
    _ev: dict | None = None
    _since: dict | None = None                       # accumulators since the last defrost end

    def _reset_since(self, complete: bool) -> None:
        self._since = {"run_h": 0.0, "q_h": 0.0, "t_h": 0.0, "complete": complete}

    def sample(self, ts: float, defrost: bool, q_net: float | None, pel: float | None,
               running: bool, t_out: float | None) -> dict | None:
        """Feed live values; returns a finished defrost event when one just ended."""
        done = None
        if self._since is None:
            self._reset_since(complete=False)
        if self._last is not None:
            t0, d0, q0, p0, r0, o0 = self._last
            dt = max(0.0, min(ts - t0, 900.0)) / 3600.0      # ignore gaps > 15 min
            if d0 and self._ev is not None:
                self._ev["heat_kwh"] += (q0 or 0.0) * dt
                self._ev["el_kwh"] += (p0 or 0.0) * dt
                self._ev["dur_h"] += dt
                if o0 is not None:
                    self._ev["t_sum"] += o0 * dt
            elif r0 and not d0:
                s = self._since
                s["run_h"] += dt
                s["q_h"] += (q0 or 0.0) * dt
                if o0 is not None:
                    s["t_h"] += o0 * dt
                    b = str(bin_of(o0))
                    self.exposure[b] = self.exposure.get(b, 0.0) + dt
            if not d0 and defrost:                            # defrost starts
                s = self._since
                self._ev = {"ts": ts, "heat_kwh": 0.0, "el_kwh": 0.0, "dur_h": 0.0, "t_sum": 0.0,
                            "run_h": s["run_h"], "q_mean": s["q_h"] / s["run_h"] if s["run_h"] > 0 else None,
                            "t_run": s["t_h"] / s["run_h"] if s["run_h"] > 0 else t_out,
                            "complete": s["complete"]}
            elif d0 and not defrost and self._ev is not None:   # defrost ends
                ev = self._ev
                dur_min = ev["dur_h"] * 60
                if 1.0 <= dur_min <= 20.0:
                    done = {"ts": ev["ts"], "dur_min": round(dur_min, 1), "heat_kwh": round(ev["heat_kwh"], 3),
                            "el_kwh": round(ev["el_kwh"], 3),
                            "t_out": round(ev["t_sum"] / ev["dur_h"], 1) if ev["dur_h"] > 0 and ev["t_sum"] else ev["t_run"],
                            "run_h": round(ev["run_h"], 3), "q_mean": None if ev["q_mean"] is None else round(ev["q_mean"], 3),
                            "t_run": None if ev["t_run"] is None else round(ev["t_run"], 1),
                            "complete": ev["complete"]}
                    self.events = (self.events + [done])[-1000:]
                self._ev = None
                self._reset_since(complete=True)
        self._last = (ts, defrost, q_net, pel, running, t_out)
        return done

    def to_dict(self) -> dict:
        return {"events": self.events, "exposure": self.exposure}

    @classmethod
    def from_dict(cls, d: dict | None) -> "DefrostTracker":
        d = d or {}
        return cls(events=list(d.get("events") or []), exposure=dict(d.get("exposure") or {}))


def _median(v: list[float]) -> float:
    s = sorted(v)
    n = len(s)
    return (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2) if n else math.nan


def fit_defrost(events: list[dict], exposure: dict, min_events: int = 6) -> dict | None:
    """Defrost model from recorded events and running-hour exposure, or None."""
    ev = [e for e in events if e.get("t_run") is not None]
    if len(ev) < min_events:
        return None
    full = [e for e in ev if e.get("complete") and e.get("run_h", 0) > 0.2 and (e.get("q_mean") or 0) > 0.3]
    q_ref = _median([e["q_mean"] for e in full]) if full else 3.0
    # γ: within-bin regression of log(1/run_h) on log(q/q_ref)
    gamma = 0.0
    by_bin: dict[int, list] = {}
    for e in full:
        by_bin.setdefault(bin_of(e["t_run"]), []).append(e)
    xs, ys = [], []
    for b, es in by_bin.items():
        if len(es) < 3:
            continue
        mx = sum(math.log(e["q_mean"] / q_ref) for e in es) / len(es)
        my = sum(math.log(1 / e["run_h"]) for e in es) / len(es)
        for e in es:
            xs.append(math.log(e["q_mean"] / q_ref) - mx)
            ys.append(math.log(1 / e["run_h"]) - my)
    den = sum(x * x for x in xs)
    if len(xs) >= 6 and den > 0.05:
        gamma = max(0.0, min(3.0, sum(x * y for x, y in zip(xs, ys)) / den))
    # rate per bin at q_ref: events / exposure, corrected for the bin's mean load
    counts: dict[int, list] = {}
    for e in ev:
        counts.setdefault(bin_of(e["t_run"]), []).append(e)
    rates = {}
    for b_str, hours in exposure.items():
        b = int(b_str)
        es = counts.get(b, [])
        if hours < 2.0:
            continue
        loads = [e["q_mean"] for e in es if e.get("q_mean")]
        corr = (_median(loads) / q_ref) ** gamma if loads and gamma else 1.0
        rates[b] = len(es) / hours / corr
    if not rates:
        return None
    heat = _median([e["heat_kwh"] for e in ev])
    el = _median([e["el_kwh"] for e in ev])
    return {"q_ref": round(q_ref, 3), "gamma": round(gamma, 3),
            "rates": {str(b): round(r, 4) for b, r in sorted(rates.items())},
            "heat_kwh": round(heat, 3), "el_kwh": round(el, 3),
            "dur_min": round(_median([e["dur_min"] for e in ev]), 1), "events": len(ev)}


def rate_per_h(model: dict, t_out: float, q: float) -> float:
    """Expected defrosts per running hour at this outdoor temperature and heat output."""
    if not model or q <= 0:
        return 0.0
    rates = {int(b): r for b, r in model["rates"].items()}
    b = bin_of(t_out)
    if b in rates:
        r = rates[b]
    else:                                             # interpolate between known bins, else 0
        lower = [k for k in rates if k < b]
        upper = [k for k in rates if k > b]
        if lower and upper:
            lo, hi = max(lower), min(upper)
            r = rates[lo] + (rates[hi] - rates[lo]) * (b - lo) / (hi - lo)
        else:
            r = 0.0
    return r * (q / model["q_ref"]) ** model["gamma"] if model["q_ref"] > 0 else r
