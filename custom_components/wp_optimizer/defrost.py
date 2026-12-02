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
    started: float | None = None                     # first live sample (history before it is replayed)
    _last: tuple | None = None                       # (ts, defrost, q, pel, running, t_out)
    _ev: dict | None = None
    _since: dict | None = None                       # accumulators since the last defrost end
    _rec: dict | None = None                         # recovery window after a defrost
    _pre: dict | None = None                         # heat short during a stop that may precede a defrost
    _forced_at: float | None = None                  # last time the force-defrost switch was on

    def _reset_since(self, complete: bool) -> None:
        self._since = {"run_h": 0.0, "q_h": 0.0, "t_h": 0.0, "complete": complete}

    def sample(self, ts: float, defrost: bool, q_net: float | None, pel: float | None,
               running: bool, t_out: float | None, forced: bool = False, dhw: bool = False) -> dict | None:
        """Feed live values; returns a finished defrost event when one just ended.
        forced: the force-defrost switch is on (a defrost starting within 5 min counts as forced)."""
        done = None
        if forced:
            self._forced_at = ts
        if self.started is None:
            self.started = ts
        if self._since is None:
            self._reset_since(complete=False)
        if self._last is not None:
            t0, d0, q0, p0, r0, o0 = self._last
            dt = max(0.0, min(ts - t0, 900.0)) / 3600.0      # ignore gaps > 15 min
            rec = self._rec
            if rec is not None and not d0:                    # heat short of the pre-defrost level
                rec["event"]["recovery_kwh"] = round(rec["event"].get("recovery_kwh", 0.0)
                                                     + max(0.0, rec["q_pre"] - (q0 or 0.0)) * dt, 3)
                if ts >= rec["until"]:
                    self._rec = None
            if dt > 0 and q0 is None:                     # missing heat value: this stretch is a gap
                if d0 and self._ev is not None:
                    self._ev["partial"] = True
                elif r0 and self._since is not None:
                    self._since["complete"] = False
            if d0 and self._ev is not None:
                self._ev["heat_kwh"] += (q0 or 0.0) * dt
                self._ev["el_kwh"] += (p0 or 0.0) * dt
                self._ev["dur_h"] += dt
                if o0 is not None:
                    self._ev["t_sum"] += o0 * dt
            if not d0 and not r0:                             # stopped: is it the stop before a defrost?
                if self._pre is None:
                    s0 = self._since
                    q_pre = s0["q_h"] / s0["run_h"] if s0 and s0["run_h"] > 0 else 0.0
                    self._pre = {"t0": t0, "kwh": 0.0, "q_pre": q_pre}
                self._pre["kwh"] += max(0.0, self._pre["q_pre"] - (q0 or 0.0)) * dt
            elif r0:
                self._pre = None
            if r0 and not d0:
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
                            "complete": s["complete"],
                            "pre_kwh": self._pre["kwh"] if self._pre and ts - self._pre["t0"] <= 600 else 0.0,
                            "forced": self._forced_at is not None and ts - self._forced_at <= 300,
                            "dhw": dhw}
                self._pre = None
            elif d0 and not defrost and self._ev is not None:   # defrost ends
                ev = self._ev
                dur_min = ev["dur_h"] * 60
                if 1.0 <= dur_min <= 20.0:
                    done = {"ts": ev["ts"], "dur_min": round(dur_min, 1), "heat_kwh": round(ev["heat_kwh"], 3),
                            "el_kwh": round(ev["el_kwh"], 3),
                            "t_out": round(ev["t_sum"] / ev["dur_h"], 1) if ev["dur_h"] > 0 and ev["t_sum"] else ev["t_run"],
                            "run_h": round(ev["run_h"], 3), "q_mean": None if ev["q_mean"] is None else round(ev["q_mean"], 3),
                            "t_run": None if ev["t_run"] is None else round(ev["t_run"], 1),
                            "complete": ev["complete"], "forced": ev["forced"], "dhw": ev["dhw"],
                            "partial": ev.get("partial", False)}
                    self.events = (self.events + [done])[-1000:]
                    if ev["q_mean"] and ev["q_mean"] > 0.3:     # measure the restart for 15 minutes
                        done["recovery_kwh"] = round(ev.get("pre_kwh", 0.0), 3)
                        self._rec = {"event": done, "q_pre": ev["q_mean"], "until": ts + 900}
                self._ev = None
                self._reset_since(complete=True)
        self._last = (ts, defrost, q_net, pel, running, t_out)
        return done

    def to_dict(self) -> dict:
        return {"events": self.events, "exposure": self.exposure, "started": self.started}

    @classmethod
    def from_dict(cls, d: dict | None) -> "DefrostTracker":
        d = d or {}
        return cls(events=list(d.get("events") or []), exposure=dict(d.get("exposure") or {}),
                   started=d.get("started"))


def _median(v: list[float]) -> float:
    s = sorted(v)
    n = len(s)
    return (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2) if n else math.nan


def fit_defrost(events: list[dict], exposure: dict, min_events: int = 6) -> dict | None:
    """Defrost model from recorded events and running-hour exposure, or None."""
    ev_all = [e for e in events if e.get("t_run") is not None]
    ev = [e for e in ev_all if not e.get("forced")]           # natural defrosts set the rate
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
    # Frost accumulates and every defrost (forced or natural) resets it. So a bin's rate comes
    # from the intervals that ended in a *natural* defrost, normalised to q_ref:
    #     rate_ref = 1 / mean(run_h · (q / q_ref)^γ)
    # Intervals cut short by a forced defrost are simply left out. Bins with too few such
    # intervals fall back to natural defrosts per running hour of exposure (0 if none).
    rates = {}
    for b_str, hours in exposure.items():
        b = int(b_str)
        es = counts.get(b, [])
        iv = [e["run_h"] * (e["q_mean"] / q_ref) ** gamma for e in es
              if e.get("complete") and e.get("run_h", 0) > 0.2 and (e.get("q_mean") or 0) > 0.3]
        if len(iv) >= 2:
            rates[b] = 1.0 / (sum(iv) / len(iv))
            continue
        if hours < 2.0:
            continue
        loads = [e["q_mean"] for e in es if e.get("q_mean")]
        corr = (_median(loads) / q_ref) ** gamma if loads and gamma else 1.0
        rates[b] = len(es) / hours / corr
    if not rates:
        return None
    room = ([e for e in ev_all if not e.get("dhw") and not e.get("partial")]
            or [e for e in ev_all if not e.get("partial")] or ev_all)   # house cost: no hot water, no gaps
    heat = _median([e["heat_kwh"] for e in room])                # forced ones count too
    el = _median([e["el_kwh"] for e in room])
    rec = [e["recovery_kwh"] for e in room if e.get("recovery_kwh") is not None]
    return {"q_ref": round(q_ref, 3), "gamma": round(gamma, 3),
            "rates": {str(b): round(r, 4) for b, r in sorted(rates.items())},
            "heat_kwh": round(heat, 3), "el_kwh": round(el, 3),
            "recovery_kwh": round(_median(rec), 3) if rec else 0.0,
            "dur_min": round(_median([e["dur_min"] for e in ev_all]), 1), "events": len(ev),
            "forced": len(ev_all) - len(ev)}


DEFROST_MAX_T = 6.0                                   # °C: no frost on the coil from this outdoor temperature on
RH_FACTOR_MAX = 6.0                                   # the humidity factor is kept within 1/6 … 6


def humidity_factor(model: dict | None, rh: float | None) -> float:
    """Defrost rate × this for the outdoor relative humidity: exp(rh_beta · (rh − rh_ref) / 10). Measured
    over three winters: at −5…+1 °C 14-23 % of the running hours had a defrost at RH < 80 %, 76-91 % at
    RH ≥ 90 %; fitted, each 10 % RH about doubles the rate. 1 without a humidity value or a fitted beta."""
    if not model or rh is None or not model.get("rh_beta"):
        return 1.0
    f = math.exp(model["rh_beta"] * (rh - model.get("rh_ref", 85.0)) / 10.0)
    return min(RH_FACTOR_MAX, max(1.0 / RH_FACTOR_MAX, f))


def rate_per_h(model: dict, t_out: float, q: float, rh: float | None = None) -> float:
    """Expected defrosts per running hour at this outdoor temperature, heat output and humidity. None from
    DEFROST_MAX_T on (frosting maps and the measured hours: the coil stays above freezing; the hourly
    detection does flag some compressor starts there as defrosts, up to +18 °C)."""
    if not model or q <= 0 or t_out >= DEFROST_MAX_T:
        return 0.0
    if model.get("pipe"):                             # physics: pipe drift towards the manual's line
        from .frost import rate_per_h as pipe_rate
        pm = model["pipe"]
        own = pm.get("form") == "continuous" and pm.get("beta") is not None     # humidity fitted in the pipe model
        return pipe_rate(pm, t_out, q, rh) * (1.0 if own else humidity_factor(model, rh))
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
        elif upper and t_out < 0:                     # colder than seen: keep the coldest known rate
            r = rates[min(upper)]
        else:                                         # warmer than seen: no defrosts
            r = 0.0
    r = r * (q / model["q_ref"]) ** model["gamma"] if model["q_ref"] > 0 else r
    return r * humidity_factor(model, rh)


# ---------------------------------------------------------------- learning from history
def is_defrost_state(state) -> bool:
    return str(state).lower() not in ("off", "inactive", "false", "0", "unknown", "unavailable", "none", "")


def _is_press(value, ts, cur) -> bool:
    """Buttons store the press time as their state: count a press as 'on' for 5 minutes."""
    try:
        from datetime import datetime
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return 0 <= ts - t <= 300


def replay(timeline: list[tuple[float, str, object]], until: float | None = None) -> DefrostTracker:
    """Rebuild events and exposure from recorded state changes.
    timeline: sorted (ts, key, value) with keys pump, outlet, inlet, elec_kw, freq, heat_kw, defrost, t_out."""
    tr = DefrostTracker()
    cur: dict = {}

    def f(v):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    for ts, key, value in timeline:
        if until is not None and ts >= until:
            break
        if key == "defrost":
            cur[key] = is_defrost_state(value)
        elif key == "valve":
            cur[key] = value
        elif key == "force":
            cur[key] = str(value).lower() in ("on", "true", "1") or (key == "force" and _is_press(value, ts, cur))
        else:
            cur[key] = f(value)
        freq, heat = cur.get("freq"), cur.get("heat_kw")
        running = (freq > 1) if freq is not None else (heat is not None and heat > 0.2)
        q = net_heat_kw(cur.get("pump"), cur.get("outlet"), cur.get("inlet"))
        if q is None:
            q = heat
        tr.sample(ts, bool(cur.get("defrost")), q, cur.get("elec_kw"), running, cur.get("t_out"),
                  bool(cur.get("force")), str(cur.get("valve", "")).lower() == "tank")
    return tr


def _mostly_running(r: dict, f_run: float = 10.0) -> bool:
    """The compressor ran (most of) the hour. Not "all hour": a defrost stops it twice."""
    f = r.get("f")
    if f is not None:
        return f >= f_run
    return r.get("fmin") is not None and r["fmin"] > 0


def defrost_hours(rows: list[dict], drop_k: float = 3.0) -> set[int]:
    """Hours (ts // 3600) from long-term statistics that contained a defrost: the compressor ran
    most of the hour and the lowest outlet temperature fell well below the mean inlet temperature."""
    out = set()
    for r in rows:
        omin, inl = r.get("flow_min"), r.get("inlet")
        if _mostly_running(r) and omin is not None and inl is not None and omin < inl - drop_k:
            out.add(int(r["ts"]) // 3600)
    return out


GAMMA_LOAD = 0.0                                      # the hourly table does not scale with output (see fit_defrost_hourly)


def fit_defrost_hourly(rows: list[dict], drop_k: float = 3.0) -> dict | None:
    """Defrost rate per 2 K outdoor band and the humidity factor, fitted jointly by maximum likelihood on
    the hourly statistics of all winters: P(defrost in an hour) = 1 − exp(−rate), with
    rate = band rate × (q / q_ref)^GAMMA_LOAD × exp(rh_beta · (RH − rh_ref) / 10).

    The load is not used: in hourly data every load measure reacts to the defrost itself (HeishaMon's heat
    counts the reversed run as positive heat, the compressor runs at up to 58 Hz in it, and at ~1 defrost
    an hour the previous hour has one too, also after subtracting the miscounted heat), so a fitted
    exponent came out 2-4 and predicted unseen days 2-4× worse; even a fixed proportional scaling did
    worse than none. Each band's rate holds at its typical output. Tested: fitted on three winters up to
    22 Nov 2026, it predicted the next 8 days within 1.7 defrosts a day (3.5 with the old table, 5.4
    without humidity). The output effect comes from the pipe model (fitted per running interval, where the
    load is clean). No defrosts from DEFROST_MAX_T on: the hourly detection there flags compressor starts."""
    by_ts = {int(r["ts"]): r for r in rows}
    hrs = []
    for r in rows:
        prev = by_ts.get(int(r["ts"]) - 3600)
        if prev is None or prev.get("q") is None or prev["q"] <= 0.3 or (prev.get("dhw") is not None and prev["dhw"] > 0.05):
            continue
        if not _mostly_running(r) or r.get("out") is None or r["out"] >= DEFROST_MAX_T or r.get("q") is None \
                or r["q"] <= 0.3 or r.get("flow_min") is None or r.get("inlet") is None \
                or (r.get("dhw") is not None and r["dhw"] > 0.05):
            continue
        hrs.append(r)
    if len(hrs) < 48:
        return None
    dh = defrost_hours(hrs, drop_k)
    ys = [1 if int(r["ts"]) // 3600 in dh else 0 for r in hrs]
    if sum(ys) < 6:
        return None
    clean = [r["q"] for r, y in zip(hrs, ys) if not y]
    q_ref = _median(clean or [r["q"] for r in hrs])
    with_rh = [(r, y) for r, y in zip(hrs, ys) if r.get("rh") is not None]
    use_rh = len(with_rh) >= 48 and sum(y for _, y in with_rh) >= 6
    rh_ref = sum(r["rh"] for r, _ in with_rh) / len(with_rh) if use_rh else 85.0
    counts: dict[int, list] = {}
    for r, y in zip(hrs, ys):
        c = counts.setdefault(bin_of(r["out"]), [0, 0]); c[0] += 1; c[1] += y
    keep = {b for b, (n, _) in counts.items() if n >= 6}
    pts = [(bin_of(r["out"]), 0.0,
            (r["rh"] - rh_ref) / 10.0 if use_rh and r.get("rh") is not None else 0.0, y)
           for r, y in zip(hrs, ys) if bin_of(r["out"]) in keep]
    lb = {b: math.log(max(0.005, (counts[b][1] + 0.5) / (counts[b][0] + 1))) for b in keep}
    beta = 0.0
    for _ in range(300):                               # gradient ascent on the log-likelihood
        gb = {b: 0.0 for b in keep}
        nb = {b: 0 for b in keep}
        gbeta = 0.0
        for b, lq, x, y in pts:
            lam = math.exp(lb[b] + lq + beta * x)
            p = 1.0 - math.exp(-lam)
            d = (y * math.exp(-lam) / max(p, 1e-9) - (1 - y)) * lam
            gb[b] += d; nb[b] += 1; gbeta += d * x
        for b in keep:
            lb[b] = max(-9.0, min(2.0, lb[b] + 0.5 * gb[b] / nb[b]))
        if use_rh:
            beta = max(0.0, min(1.5, beta + 0.5 * gbeta / len(pts)))
    # each band's rate holds at that band's typical output (colder bands run harder); stored at q_ref so the
    # plan's rate = rates[b] × (q / q_ref)^γ = band rate × (q / q_band)^γ
    q_band = {b: _median([r["q"] for r, y in zip(hrs, ys) if not y and bin_of(r["out"]) == b] or [q_ref]) for b in keep}
    out = {"q_ref": round(q_ref, 3), "gamma": GAMMA_LOAD,
           "rates": {str(b): round(math.exp(lb[b]) * (q_ref / q_band[b]) ** GAMMA_LOAD, 4) for b in sorted(keep)},
           "q_band": {str(b): round(q_band[b], 2) for b in sorted(keep)},
           "hours": len(hrs), "defrost_hours": sum(ys)}
    if use_rh:
        out.update(rh_beta=round(beta, 3), rh_ref=round(rh_ref, 1), rh_hours=len(with_rh))
    return out


def combine(exact: dict | None, hourly: dict | None) -> dict | None:
    """One model: exact events (replayed history + live) where there are enough, rates and load
    exponent from the long hourly history otherwise; per-defrost heat/electricity from events. The
    humidity factor always comes from the hourly history (the recorded defrosts are too few days)."""
    hum = {k: hourly[k] for k in ("rh_beta", "rh_ref", "rh_hours") if hourly and k in hourly}
    if exact and exact["events"] >= 20 or not hourly:
        if exact:
            exact = {**exact, **hum, "source": "recorded defrosts" + (" + humidity from hourly statistics" if hum else "")}
        return exact
    m = {**hourly, "source": "hourly statistics" + (" + recorded defrosts" if exact else "")}
    if exact:
        m.update(heat_kwh=exact["heat_kwh"], el_kwh=exact["el_kwh"], dur_min=exact["dur_min"], events=exact["events"],
                 recovery_kwh=exact.get("recovery_kwh", 0.0))
        if exact["events"] >= 10 and exact["gamma"] > 0:
            m["gamma"] = round((exact["gamma"] * exact["events"] + hourly["gamma"] * 10) / (exact["events"] + 10), 3)
    else:   # nothing measured per defrost yet: assumed values, replaced as soon as defrosts are recorded
        m.update(heat_kwh=-0.3, el_kwh=0.1, dur_min=6.0, recovery_kwh=0.1, events=0, assumed=True)
    return m


class DefrostLedger:
    """Expected against actual defrosts per hour, for the accuracy of the defrost model: the expected
    count is the model's rate (at the live outdoor temperature, heat output and humidity) integrated over
    the running time, the actual count one per defrost start. Kept for KEEP_H hours."""

    KEEP_H = 8 * 24

    def __init__(self, data: dict | None = None) -> None:
        self.hours: dict[int, list[float]] = {}
        for k, v in ((data or {}).get("hours") or {}).items():
            try:
                self.hours[int(k)] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                pass

    def _h(self, ts: float) -> list[float]:
        h = int(ts) // 3600
        cur = self.hours.setdefault(h, [0.0, 0.0])
        for k in [k for k in self.hours if k < h - self.KEEP_H]:
            del self.hours[k]
        return cur

    def expected(self, ts: float, rate_per_h: float, dt_s: float) -> None:
        if rate_per_h > 0 and 0 < dt_s <= 300:
            self._h(ts)[0] += rate_per_h * dt_s / 3600.0

    def actual(self, ts: float) -> None:
        self._h(ts)[1] += 1.0

    def stats(self, now: float) -> dict:
        h0 = int(now) // 3600

        def tot(n):
            e = sum(v[0] for k, v in self.hours.items() if h0 - n < k <= h0)
            a = sum(v[1] for k, v in self.hours.items() if h0 - n < k <= h0)
            return round(e, 2), int(a)
        e3, a3 = tot(3)
        e24, a24 = tot(24)
        e7, a7 = tot(7 * 24)
        days = []
        for d in range(7):                            # whole days back from now, with at least one expected or actual
            e = sum(v[0] for k, v in self.hours.items() if h0 - 24 * (d + 1) < k <= h0 - 24 * d)
            a = sum(v[1] for k, v in self.hours.items() if h0 - 24 * (d + 1) < k <= h0 - 24 * d)
            if e + a >= 0.5:
                days.append(abs(e - a))
        return {"actual_per_h_3h": round(a3 / 3, 2), "expected_per_h_3h": round(e3 / 3, 2),
                "actual_24h": a24, "expected_24h": e24, "actual_7d": a7, "expected_7d": e7,
                "ratio_7d": round(a7 / e7, 2) if e7 >= 1 else None,
                "mean_abs_error_per_day_7d": round(sum(days) / len(days), 1) if days else None,
                "days_compared": len(days)}

    def to_dict(self) -> dict:
        return {"hours": {str(k): [round(v[0], 3), v[1]] for k, v in self.hours.items()}}
