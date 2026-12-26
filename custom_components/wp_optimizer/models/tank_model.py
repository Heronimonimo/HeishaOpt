"""The hot-water tank model (ADR-0012): the tank temperature (HeishaMon TOP10) falls by a standing loss and by use per
hour of the day (the draws), and a Tank run heats it by the run's heat over the tank's heat capacity. Learned in the
Local fit (history/fit_run.py) from the recorder's 5-minute statistics by fit_tank; the plan steps it with
TankModel.step. Pure logic, no Home Assistant.

The interface the plan uses (all temperatures °C, heat kW, time h, hour = local hour of the day):

* ``model.ok``: enough data for a model (else ``model.why``); without it the plan leaves the tank out.
* ``model.step(t, hour, dt_h, running, heat_kw=None, t_out=None, t_max=None)``: the tank temperature after dt_h.
* ``model.fall_kh(hour)``: K/h the tank falls outside a run at that hour (standing loss + use).
* ``model.gain_k(heat_kw, dt_h)``: K a run's heat adds in dt_h.
* A run as measured (never an assumed compressor frequency: runs at a fixed frequency depend on the installation's
  settings, e.g. a quiet mode): ``model.run_heat(t_out)`` (kW into the tank, TOP40), ``model.run_elec(t_out)`` (kW
  electricity, TOP41 when sourced), ``model.run_cop(t_out)`` and ``model.run_hz(t_out)`` (the compressor frequency,
  TOP8), linear between the outdoor bands' medians, else the median over all runs (None: not measured).
  ``model.run_length(t_out)`` (h, a whole run's median). ``model.learned_at(t_out)``: enough runs near this outdoor
  temperature; the plan uses the learned run there and the unit map only elsewhere. Each takes ``mode=`` the run mode
  in force (run_mode_key of the source's state, ADR-0012 decision 10): that mode's own runs when it has min_runs of
  them, else all runs.
* ``model.capacity`` (kWh/K), ``model.loss_k`` (K/h), ``model.use_h`` (24 × K/h), ``model.daily_use_k()``.
* ``model.end_max``: the highest tank temperature a learned run ended at (°C; None: none yet). Above it nothing is
  learned: Tank preloading (ADR-0012 decision 11) plans there with the loss and electricity scaled up.

All temperatures are the tank sensor's (TOP10), not the tank's mean: a tank is layered (cold water comes in at the
bottom, the sensor sits at one height) and the water leaving it is not measured, so the loss, the use per hour, the
capacity and a run's heat are all learned in the sensor's K from the history, and the use is what the sensor shows
falling outside runs beyond the standing loss."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import statistics

from ..config import CFG
from .rounding import rnd

_T = CFG["tank"]
ROW_S = 300.0                    # the 5-minute statistics
ROW_H = ROW_S / 3600.0


@dataclass
class TankModel:
    ok: bool = False                       # enough runs and days: the plan may use it (else why)
    loss_k: float = 0.0                    # K/h: the standing loss
    use_h: list = field(default_factory=lambda: [0.0] * 24)   # K/h per local hour of the day: the draws
    capacity: float | None = None          # kWh/K: the heat per K of tank temperature
    # a run as measured per outdoor band (band_min_runs or more runs): [{"t_out": band centre °C, "heat_kw", "elec_kw",
    # "cop", "hz", "runs"}, ...]; elec_kw / cop / hz None when not measured; run_all: the same over all runs
    run_bands: list = field(default_factory=list)
    run_all: dict | None = None
    # per run mode (run_mode_key): {"bands": [...], "all": {...}} like run_bands / run_all, from that mode's runs
    run_modes: dict = field(default_factory=dict)
    runs: int = 0                          # runs that gave a heat capacity
    days: int = 0                          # days with the tank temperature
    end_max: float | None = None           # °C: the highest tank temperature a learned run ended at
    why: str = ""                          # what is missing (not ok) or the fit's note
    fitted_at: float | None = None

    @property
    def ready(self) -> bool:
        """A usable model: ok and a heat capacity (the plan's gate)."""
        return bool(self.ok and self.capacity and self.capacity > 0)

    def fall_kh(self, hour: float) -> float:
        """K/h the tank falls outside a run at this local hour: the standing loss and that hour's use."""
        return self.loss_k + self.use_h[int(math.floor(hour)) % 24]

    def fall_k(self, hour: float, dt_h: float) -> float:
        """K the tank falls outside a run from this local hour over dt_h, hour by hour of the use profile."""
        k, h, left = 0.0, hour, dt_h
        while left > 1e-9:
            part = min(left, math.floor(h) + 1.0 - h)
            k += self.fall_kh(h) * part
            h, left = h + part, left - part
        return k

    def gain_k(self, heat_kw: float, dt_h: float) -> float:
        """K a run's heat adds to the tank in dt_h."""
        return heat_kw * dt_h / self.capacity if self.capacity else 0.0

    def _runs_of(self, mode: str | None) -> tuple[list, dict | None]:
        """(bands, all) of the run mode's own runs when it has enough of them, else of all runs."""
        rm = self.run_modes.get(mode) if mode else None
        if rm and (rm.get("all") or {}).get("runs", 0) >= _T["min_runs"]:
            return rm.get("bands") or [], rm["all"]
        return self.run_bands, self.run_all

    def _run(self, key: str, t_out: float | None, mode: str | None = None) -> float | None:
        """A run's measured value at this outdoor temperature: linear between the outdoor bands' medians, the nearest
        band beyond them; without bands that have it (or t_out) the median over all runs (of the mode)."""
        bands, alls = self._runs_of(mode)
        pts = sorted((b["t_out"], b[key]) for b in bands if b.get(key) is not None)
        if t_out is None or not pts:
            return (alls or {}).get(key)
        if t_out <= pts[0][0]:
            return pts[0][1]
        for (t0, q0), (t1, q1) in zip(pts, pts[1:]):
            if t_out <= t1:
                return q0 + (q1 - q0) * (t_out - t0) / (t1 - t0)
        return pts[-1][1]

    def run_heat(self, t_out: float | None = None, mode: str | None = None) -> float | None:
        """kW a run gives the tank (measured, TOP40)."""
        return self._run("heat_kw", t_out, mode)

    def run_elec(self, t_out: float | None = None, mode: str | None = None) -> float | None:
        """kW of electricity during a run (measured, TOP41); None without that source."""
        return self._run("elec_kw", t_out, mode)

    def run_cop(self, t_out: float | None = None, mode: str | None = None) -> float | None:
        """A run's COP (measured heat / electricity); None without the electricity."""
        q, e = self.run_heat(t_out, mode), self.run_elec(t_out, mode)
        return q / e if q is not None and e else None

    def run_hz(self, t_out: float | None = None, mode: str | None = None) -> float | None:
        """The compressor frequency during a run (measured, TOP8); None without that source."""
        return self._run("hz", t_out, mode)

    def run_length(self, t_out: float | None = None, mode: str | None = None) -> float | None:
        """h a whole run lasts (median; it depends on how far the tank fell too)."""
        return self._run("length_h", t_out, mode)

    def learned_at(self, t_out: float | None, mode: str | None = None) -> bool:
        """Enough measured runs at this outdoor temperature (a band within band_k) for the plan to use them."""
        bands, alls = self._runs_of(mode)
        if t_out is None:
            return bool(alls and alls.get("runs", 0) >= _T["band_min_runs"])
        return any(abs(b["t_out"] - t_out) <= _T["band_k"] for b in bands)

    def step(self, t: float, hour: float, dt_h: float, running: bool, heat_kw: float | None = None,
             t_out: float | None = None, t_max: float | None = None) -> float:
        """The tank temperature after dt_h from t at this local hour. Outside a run it falls (fall_k); in a run it also
        gains heat_kw (None: the learned run heat at t_out) over the capacity, at most up to t_max (the heat pump
        ends a run at its target)."""
        t1 = t - self.fall_k(hour, dt_h)
        if running:
            q = heat_kw if heat_kw is not None else (self.run_heat(t_out) or 0.0)
            t1 += self.gain_k(q, dt_h)
            if t_max is not None:
                t1 = min(t1, max(t_max, t))
        return t1

    def daily_use_k(self) -> float:
        """K a day of use takes from the tank (the standing loss not counted)."""
        return sum(self.use_h)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "loss_k": rnd(self.loss_k, "parameter"),
                "use_h": [rnd(v, "parameter") for v in self.use_h],
                "capacity": rnd(self.capacity, "parameter"), "run_bands": [_band_out(b) for b in self.run_bands],
                "run_all": _band_out(self.run_all) if self.run_all else None,
                "run_modes": {k: {"bands": [_band_out(b) for b in v.get("bands") or []],
                                  "all": _band_out(v["all"]) if v.get("all") else None}
                              for k, v in self.run_modes.items()},
                "runs": self.runs, "days": self.days, "end_max": rnd(self.end_max, "temperature"),
                "why": self.why, "fitted_at": self.fitted_at}

    @classmethod
    def from_dict(cls, d) -> "TankModel | None":
        """The stored model, None when it is not one (an older store, damaged)."""
        if not isinstance(d, dict):
            return None
        try:
            use = [max(0.0, float(v)) for v in d.get("use_h") or []]
            cap = d.get("capacity")
            m = cls(ok=bool(d.get("ok")), loss_k=float(d.get("loss_k") or 0.0),
                    use_h=use if len(use) == 24 else [0.0] * 24,
                    capacity=None if cap is None else float(cap),
                    run_bands=[_band_in(b) for b in d.get("run_bands") or []],
                    run_all=_band_in(d["run_all"]) if d.get("run_all") else None,
                    run_modes={str(k): {"bands": [_band_in(b) for b in v.get("bands") or []],
                                        "all": _band_in(v["all"]) if v.get("all") else None}
                               for k, v in (d.get("run_modes") or {}).items()},
                    runs=int(d.get("runs") or 0), days=int(d.get("days") or 0), why=str(d.get("why") or ""),
                    end_max=None if d.get("end_max") is None else float(d["end_max"]),
                    fitted_at=d.get("fitted_at"))
        except (TypeError, ValueError, IndexError):
            return None
        m.ok = m.ok and len(use) == 24
        return m


_BAND_KINDS = {"t_out": "temperature", "heat_kw": "power_kw", "elec_kw": "power_kw", "cop": "cop", "hz": "frequency_hz",
               "length_h": "duration"}


def run_mode_key(state) -> str | None:
    """The run mode from its source's state (DHW capacity mode TOP145, Smart DHW TOP140): "variable" / "standard"
    when the state says so, else the state itself (lower case; a number as HeishaMon sends it), None when unknown.
    Not mapped further: the numbers' meaning differs between the generations."""
    if state is None:
        return None
    s = str(state).strip().lower()
    if s in ("", "unknown", "unavailable", "none"):
        return None
    for k in ("variable", "standard"):
        if k in s:
            return k
    return s


def _band_out(b: dict) -> dict:
    return {**{k: rnd(b.get(k), kind) for k, kind in _BAND_KINDS.items()}, "runs": b.get("runs", 0)}


def _band_in(b: dict) -> dict:
    return {**{k: None if b.get(k) is None else float(b[k]) for k in _BAND_KINDS}, "runs": int(b.get("runs") or 0)}


def _med(v: list) -> float | None:
    v = [x for x in v if x is not None]
    return statistics.median(v) if v else None


def _band(runs: list[dict], t_out: float | None) -> dict:
    """The median run of these runs ({"heat_kw", "elec_kw", "hz"} each): heat, electricity, COP, frequency."""
    q, e = _med([r["heat_kw"] for r in runs]), _med([r["elec_kw"] for r in runs])
    return {"t_out": t_out, "heat_kw": q, "elec_kw": e, "cop": q / e if q is not None and e else None,
            "hz": _med([r["hz"] for r in runs]), "length_h": _med([r["length_h"] for r in runs]), "runs": len(runs)}


def _bands(runs: list[tuple]) -> tuple[list, dict | None]:
    """(per outdoor band with band_min_runs runs, over all) of [(t_out, run), ...]."""
    if not runs:
        return [], None
    band = float(_T["band_k"])
    by: dict[float, list] = {}
    for t_out, x in runs:
        if t_out is not None:
            by.setdefault((math.floor(t_out / band) + 0.5) * band, []).append(x)
    return [_band(v, b) for b, v in sorted(by.items())
            if len(v) >= _T["band_min_runs"]], _band([x for _, x in runs], None)


def _runs(rows: list[dict], on: list[bool], nxt: list[bool]) -> list[tuple[int, int]]:
    """(first, last) row of each Tank run: consecutive rows with the valve on the tank, whole (not at a gap or the
    window's edge, so the tank is known before and after it)."""
    out, i, n = [], 0, len(rows)
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and on[j + 1] and nxt[j]:
            j += 1
        if i > 0 and nxt[i - 1] and j + 1 < n and nxt[j]:
            out.append((i, j))
        i = j + 1
    return out


def _fill(rate: list) -> list[float]:
    """The hours without enough data from the nearest hours with it (around the clock, linear)."""
    have = [h for h in range(24) if rate[h] is not None]
    out = []
    for h in range(24):
        if rate[h] is not None:
            out.append(rate[h])
            continue
        a = min(have, key=lambda x: (h - x) % 24)       # the nearest hour before ...
        b = min(have, key=lambda x: (x - h) % 24)       # ... and after
        da, db = (h - a) % 24, (b - h) % 24
        out.append(rate[a] + (rate[b] - rate[a]) * da / (da + db))
    return out


def fit_tank(rows: list[dict], hour_of, *, dhw_on_kw: float, now: float | None = None) -> TankModel:
    """The tank model from 5-minute rows (sorted by ts, the period's start) with tank (°C, TOP10), dhw (kW of hot-water
    heat, TOP40), out (°C) and, where sourced, dhw_pel (kW of hot-water electricity, TOP41) and f (the compressor
    frequency, TOP8) and mode (the run mode's state); hour_of(ts): the local hour of the day. A row counts as a Tank run
    while its hot-water heat is above dhw_on_kw (the 3-way valve on the tank).

    * Outside runs (and settle_rows after one): the fall per 5 minutes, per hour of the day. The standing loss is the
      mean of the loss_hours slowest hours (the night without draws); each hour's use is its fall above that,
      smoothed around the clock, never below 0.
    * Per whole run: the heat capacity = its heat / (the rise + what the tank lost meanwhile by the model above), the
      median over the runs that rose at least run_min_k; its heat, electricity and frequency (the medians of its rows
      after the first, the start's ramp) and length per outdoor band of band_k, over all runs and per run mode (the
      mode of the run's first row)."""
    m = TankModel(fitted_at=now)
    rows = sorted((r for r in rows if r.get("ts") is not None), key=lambda r: r["ts"])
    n = len(rows)
    tank = [r.get("tank") for r in rows]
    m.days = len({int(r["ts"] // 86400) for r, t in zip(rows, tank) if t is not None})
    on = [(r.get("dhw") or 0.0) > dhw_on_kw for r in rows]
    nxt = [k + 1 < n and abs(rows[k + 1]["ts"] - rows[k]["ts"] - ROW_S) < 1.0 for k in range(n)]
    runs = _runs(rows, on, nxt)
    # outside runs: the fall per hour of the day
    quiet = [not o for o in on]
    for k in range(n):
        if on[k]:
            for j in range(k + 1, min(n, k + 1 + int(_T["settle_rows"]))):
                quiet[j] = False
    s = [0.0] * 24
    c = [0] * 24
    for k in range(n - 1):
        if not (nxt[k] and quiet[k] and quiet[k + 1]) or tank[k] is None or tank[k + 1] is None:
            continue
        d = tank[k] - tank[k + 1]
        if -d > _T["rise_max_k"]:                      # another heater (an element, sterilization by it)
            continue
        h = int(math.floor(hour_of(rows[k]["ts"] + ROW_S))) % 24   # between the two periods' middles
        s[h] += d / ROW_H
        c[h] += 1
    rate = [s[h] / c[h] if c[h] >= _T["hour_min_rows"] else None for h in range(24)]
    known = sorted(v for v in rate if v is not None)
    nl = int(_T["loss_hours"])
    if len(known) < max(nl, 6):
        m.why = f"too few hours outside Tank runs ({len(known)} hours of the day with data)"
        return m
    m.loss_k = max(0.0, sum(known[:nl]) / nl)
    full = [max(0.0, v - m.loss_k) for v in _fill(rate)]
    m.use_h = [max(0.0, 0.25 * full[h - 1] + 0.5 * full[h] + 0.25 * full[(h + 1) % 24]) for h in range(24)]
    # whole runs: the heat capacity and the heat
    caps, heat = [], []
    for i, j in runs:
        t0 = tank[i - 1]
        after = [(tank[k], k) for k in range(j + 1, min(n, j + 1 + int(_T["settle_rows"]))) if tank[k] is not None]
        if t0 is None or not after:
            continue
        t1, k1 = max(after)
        e = sum(max(0.0, rows[k].get("dhw") or 0.0) for k in range(i - 1, k1 + 1)) * ROW_H
        # what the tank lost meanwhile, by the unsmoothed hours (a run often follows a draw at once)
        lost = sum(m.loss_k + full[int(math.floor(hour_of(rows[k]["ts"]))) % 24] for k in range(i, k1 + 1)) * ROW_H
        if t1 - t0 >= _T["run_min_k"] and e > 0:
            caps.append(e / (t1 - t0 + lost))
            m.end_max = t1 if m.end_max is None else max(m.end_max, t1)
        body = [rows[k] for k in range(i + 1 if j > i else i, j + 1)]
        outs = [rows[k]["out"] for k in range(i, j + 1) if rows[k].get("out") is not None]
        heat.append((statistics.fmean(outs) if outs else None,
                     {"heat_kw": _med([r["dhw"] for r in body]), "elec_kw": _med([r.get("dhw_pel") for r in body]),
                      "hz": _med([r.get("f") for r in body]), "length_h": (j - i + 1) * ROW_H,
                      "mode": run_mode_key(rows[i].get("mode"))}))
    m.runs = len(caps)
    m.run_bands, m.run_all = _bands(heat)
    for mode in sorted({x["mode"] for _, x in heat if x["mode"]}):
        b, a = _bands([(t, x) for t, x in heat if x["mode"] == mode])
        m.run_modes[mode] = {"bands": b, "all": a}
    lo, hi = _T["capacity_range"]
    if caps:
        m.capacity = statistics.median(caps)
    if m.runs < _T["min_runs"] or m.days < _T["min_days"]:
        m.why = f"{m.runs} Tank runs in {m.days} days: needs {_T['min_runs']} runs and {_T['min_days']} days"
    elif not lo <= m.capacity <= hi:
        m.why = f"heat capacity {m.capacity:.2f} kWh/K outside {lo}–{hi}: the tank temperature or hot-water heat is off"
    else:
        m.ok = True
        m.why = f"{m.runs} Tank runs in {m.days} days"
    return m
