"""Other heat sources: heat in the house that is not on the heat pump's water loop and that the plan does not steer,
only observes (a wood stove, a fireplace, an airco / split unit, an electric heater). Pure logic; the coordinator's
part is history/other_heat_live.py, the House model fit's in models/fit.py.

Linked in the options flow (*Other heat sources*), stored in the options as a list ``[{name, on_entity, kind,
power_entity, own_room, own_room_below_c}]``:

* ``on_entity``: when it is on: a switch / binary_sensor / input_boolean (state on), a climate entity (``hvac_action``
  heating; without that attribute its state ``heat``), a power sensor clearly above its own standby
  (power_level), or a temperature sensor near a stove: on when it is clearly warmer than usual next to the room sensor
  (on_level). Neither has a threshold to fill in (owner, 26 Dec 2026): both are learned from the sensor's history.
* ``kind``: ``electric`` (an electric heater: COP 1), ``airco`` (COP from a default curve over the outdoor temperature,
  refined by the fit's scale), ``fuel`` (wood, pellets, gas: no electricity, output unknown).
  A temperature sensor on a source whose heat is learned says more than on or off (owner, 25 Dec 2026): how warm it is
  above the room (warm_learn, warm_share), so also how long it still gives heat after the fire is out. Its heat then
  follows that temperature, the plan fades it with the sensor's own cooling time, and its hours come from the sensor's
  long-term statistics. Without one the source is on or off, with a fixed fade-out after it (tail).
* ``power_entity`` (optional, electric and airco): the electricity it uses. Then its heat is measured: power × COP.
  Otherwise the House model fit learns its heat output (kW while on) as a gain term.
* ``own_room`` (optional): it heats only its own room (a stove in the living room, the doors shut: owner, 18 Dec 2026).
  While it is on (and, with ``own_room_below_c``, the outdoor temperature below that) the plan leaves its heat out and
  starts from the lower of the room reading and the comfort target, so the heat pump keeps heating the rest of the house
  as without the stove; the building-mass estimate and the model-bias correction hold, and the House model fit leaves
  those hours (and its heat fading out after them) out. Above the threshold the source counts as before.

The plan does not forecast what people do: while a source is on its heat goes into the live state, and the plan lets
it fade out from now (on) or from when it went off, with the kind's time constant (DECAY_H: a stove's mass keeps
giving heat, an electric heater or airco stops at once, within the step)."""
from __future__ import annotations

import math
import re

from ..config import CFG
from .rounding import rnd

OPT_KEY = "heat_sources"
KINDS = ("electric", "airco", "fuel")
_C = CFG["other_heat"]
POWER_ON_RATIO = _C["power_on_ratio"]  # a power sensor says on at this many times its standby or more
POWER_STANDBY_PCT = _C["power_standby_pct"]
POWER_MIN_HOURS = _C["power_min_hours"]
AIRCO_COP_7 = _C["airco_cop_7"]        # the default airco COP at +7 °C outdoor ...
AIRCO_COP_M7 = _C["airco_cop_m7"]      # ... and at −7 °C (linear in between and beyond, never below 1)
MIN_ON_HOURS = _C["min_on_hours"]      # on-hours in the fit's usable hours needed to learn a source
MAX_KW = _C["max_kw"]                  # kW: the learned heat output is bounded to 0..this
GAIN_NORMAL_KW = tuple(_C["gain_normal_kw"])   # kW: a learned source's usual heat and spread in the House model's fit
SCALE_NORMAL = tuple(_C["scale_normal"])       # ... an airco's scale
SCALE_RANGE = tuple(_C["scale_range"])  # an airco's fitted scale on its default COP curve, bounded
DECAY_H = {"fuel": _C["decay_h_fuel"], "electric": _C["decay_h_electric"], "airco": _C["decay_h_electric"]}
KEEP_DAYS = _C["keep_days"]            # the own hourly log kept this long
BACKFILL_DAYS = _C["backfill_days"]    # the recorder's state history read for hours the own log does not hold
MAX_GAP_S = _C["max_gap_s"]            # a longer gap between live samples is not counted
ON_FRAC = CFG["other_heat"]["on_frac"]   # an hour counts as an on-hour from this share on (for MIN_ON_HOURS)
WARM_DEAD_K = _C["warm_dead_k"]
WARM_BASE_PCT, WARM_HOT_PCT = _C["warm_base_pct"], _C["warm_hot_pct"]
WARM_HOT_MIN_K = _C["warm_hot_min_k"]
WARM_MIN_HOURS = _C["warm_min_hours"]
WARM_TAU_H = tuple(_C["warm_tau_h"])
WARM_TAU_PAIRS = _C["warm_tau_pairs"]
TAIL_MIN = _C["tail_min"]
UNKNOWN_MIN_KNOWN_H = _C["unknown_min_known_h"]

_POWER_UNITS = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
_TEMP_UNITS = {"°C", "°F", "K"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "source"


def parse_sources(raw) -> list[dict]:
    """The options' list as [{"id", "name", "on_entity", "power_entity", "kind", "mode", "own_room",
    "own_room_below_c"}]: entries without an on-entity are dropped; mode "measured" with a power sensor for an electric
    heater or airco, else "learned"."""
    out, ids = [], set()
    for i, e in enumerate(raw or ()):
        if not isinstance(e, dict) or not e.get("on_entity"):
            continue
        name = str(e.get("name") or e["on_entity"]).strip()
        kind = e.get("kind") if e.get("kind") in KINDS else "fuel"
        sid = _slug(name)
        while sid in ids:
            sid += f"_{i + 1}"
        ids.add(sid)
        power = e.get("power_entity") or None
        out.append({"id": sid, "name": name, "on_entity": str(e["on_entity"]), "power_entity": power, "kind": kind,
                    "mode": "measured" if power and kind in ("electric", "airco") else "learned",
                    "own_room": bool(e.get("own_room")), "own_room_below_c": _num(e.get("own_room_below_c"))})
    return out


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def own_room_now(src: dict, on: bool | None, t_out: float | None) -> bool:
    """The source heats only its own room now: own_room set, on, and colder outside than own_room_below_c (no threshold:
    always; outdoor unknown: counts as below)."""
    if not src.get("own_room") or not on:
        return False
    below = src.get("own_room_below_c")
    return below is None or t_out is None or t_out < below


def clean_sources(raw) -> list[dict]:
    """The list as stored: entries with a name and an on-entity, a known kind."""
    out = []
    for e in raw or ():
        if isinstance(e, dict) and e.get("on_entity"):
            out.append({"name": str(e.get("name") or e["on_entity"]), "on_entity": e["on_entity"],
                        "kind": e.get("kind") if e.get("kind") in KINDS else "fuel",
                        "power_entity": e.get("power_entity") or None,
                        "own_room": bool(e.get("own_room")), "own_room_below_c": _num(e.get("own_room_below_c"))})
    return out


def power_kw(state: str | None, unit: str | None) -> float | None:
    """A power reading in kW (W, kW, MW; no unit: W)."""
    try:
        v = float(state)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return max(0.0, v * _POWER_UNITS.get(unit or "W", 0.001))


def on_level(room: float | None, warm: dict | None = None) -> float | None:
    """The temperature (°C) above which a temperature sensor on a source says it is on: WARM_HOT_MIN_K over its usual
    level next to the room sensor (warm_learn; before that is learned: over the room). None: the room is not known."""
    return None if room is None else room + (warm["base_k"] if warm else 0.0) + WARM_HOT_MIN_K


def power_level(hours: list[tuple[float, float]]) -> float | None:
    """The power (W) above which a power sensor says its source is on, from its hours [(lowest, mean), ...]: halfway (in
    ratio) between its standby and the most it uses, and at least POWER_ON_RATIO times the standby: one that was never
    on stays off. The standby from the lowest readings: a source that is on most of the time has hardly an hour of
    standby (heat pumps in 7 shared files: their hourly means gave 700-1200 W). None: too little history."""
    if len(hours) < POWER_MIN_HOURS:
        return None
    low = _pct([lo for lo, _mean in hours], POWER_STANDBY_PCT) + 1.0          # + 1 W: a standby of 0
    high = max(mean for _lo, mean in hours) + 1.0
    return max(math.sqrt(low * high), POWER_ON_RATIO * low) - 1.0


def is_on(entity_id: str, state: str | None, attrs: dict | None, level: float | None = None) -> bool | None:
    """Whether the on-entity says the source heats (None: unknown or unavailable). level: above which a temperature
    sensor (on_level, °C) or a power sensor (power_level, W) says so; None: not known yet."""
    s = "" if state is None else str(state).strip().lower()
    if s in ("", "unknown", "unavailable", "none"):
        return None
    attrs = attrs or {}
    domain = entity_id.split(".", 1)[0]
    if domain in ("switch", "binary_sensor", "input_boolean", "fan", "light"):
        return s == "on"
    if domain == "climate":
        act = attrs.get("hvac_action")
        if act is not None:
            return str(act).lower() == "heating"
        return s == "heat"
    try:
        v = float(s)
    except ValueError:
        return s in ("on", "heat", "heating", "true")
    unit = attrs.get("unit_of_measurement")
    if unit in _POWER_UNITS:
        return None if level is None else v * _POWER_UNITS[unit] * 1000.0 > level
    if unit in _TEMP_UNITS:
        return None if level is None else temp_c(v, unit) > level
    return v > 0.0


def is_power(unit: str | None) -> bool:
    return unit in _POWER_UNITS


def temp_c(state, unit: str | None) -> float | None:
    """A temperature reading in °C; None: not a temperature, or no value."""
    if unit not in _TEMP_UNITS:
        return None
    v = _num(state)
    if v is None:
        return None
    return (v - 32.0) / 1.8 if unit == "°F" else v - 273.15 if unit == "K" else v


def warm_learn(temps: dict[int, float], rooms: dict[int, float]) -> dict | None:
    """What a temperature sensor on a source tells, from its and the room's hourly means: {"base_k": its usual level
    above the room (the source cold), "hot_k": how far above that it is when hot, "tau_h": its cooling time constant or
    None (too few cooling hours)}. None: too little history, or never warm."""
    d = {h: temps[h] - rooms[h] for h in temps if h in rooms}
    if len(d) < WARM_MIN_HOURS:
        return None
    base = _pct(list(d.values()), WARM_BASE_PCT)
    warm = [v - base for v in d.values() if v - base > WARM_DEAD_K]
    if not warm or max(warm) < WARM_HOT_MIN_K:
        return None
    out = {"base_k": base, "hot_k": max(WARM_HOT_MIN_K, _pct(warm, WARM_HOT_PCT)), "tau_h": None}
    # cooling: hours falling for the second hour in a row, by least squares on x(next) = r · x
    n, sxy, sxx = 0, 0.0, 0.0
    for h in d:
        if h - 3600 not in d or h + 3600 not in d:
            continue
        a, b, c = (d[k] - base for k in (h - 3600, h, h + 3600))
        if a > b > c > WARM_DEAD_K:
            n, sxy, sxx = n + 1, sxy + b * c, sxx + b * b
    if n >= WARM_TAU_PAIRS:
        out["tau_h"] = min(WARM_TAU_H[1], max(WARM_TAU_H[0], -1.0 / math.log(min(sxy / sxx, 0.999))))
    return out


def _pct(v: list[float], pct: float) -> float:
    v = sorted(v)
    x = (len(v) - 1) * pct / 100.0
    k = int(x)
    return v[k] + (v[min(k + 1, len(v) - 1)] - v[k]) * (x - k)


def warm_share(t: float | None, room: float | None, warm: dict) -> float | None:
    """The source's heat as a share of its heat when hot (above 1 when hotter), from its temperature above the room."""
    if t is None or room is None:
        return None
    x = t - room - warm["base_k"]
    return x / warm["hot_k"] if x > WARM_DEAD_K else 0.0


def tail(fracs: list[float | None], tau_h: float) -> list[float | None]:
    """The hourly on shares of a source without a temperature sensor with the heat it still gives after it went off
    (its mass: fading with tau_h, as in the plan). None: the hour is not known; no fade-out carries over it."""
    out, left = [], 0.0                                # left: the share it still gives at the start of the hour
    for k, f in enumerate(fracs):
        if f is None:
            out.append(None)
            left = 0.0
            continue
        nxt = fracs[k + 1] if k + 1 < len(fracs) else None
        off, start = 1.0 - f, left
        if f > 0:
            start = 0.0 if nxt else 1.0                # on into the next hour: the off part came before it, else after
        x = f + start * tau_h * (1.0 - math.exp(-off / tau_h))
        out.append(x if x >= TAIL_MIN else 0.0)
        left = 1.0 if f > 0 and (nxt or off <= 0) else start * math.exp(-off / tau_h)
        if left < TAIL_MIN:
            left = 0.0
    return out


def airco_cop(t_out: float | None) -> float:
    """The default airco COP at this outdoor temperature: linear through −7 and +7 °C, never below 1."""
    if t_out is None:
        t_out = 0.0
    return max(1.0, AIRCO_COP_M7 + (AIRCO_COP_7 - AIRCO_COP_M7) * (t_out + 7.0) / 14.0)


def heat_from_power(kind: str, elec_kw: float | None, t_out: float | None, scale: float = 1.0) -> float | None:
    """The heat (kW) of an electric source from its electricity: × 1 (electric heater), × the airco COP × scale."""
    if elec_kw is None or kind not in ("electric", "airco"):
        return None
    return elec_kw if kind == "electric" else elec_kw * airco_cop(t_out) * scale


def heat_now(src: dict, on: bool | None, elec_kw: float | None, t_out: float | None,
             learned: dict | None, share: float | None = None) -> tuple[float | None, str]:
    """(heat kW now, how): "measured" from the power sensor, "learned" from the fit's kW while on, "off", or
    (None, "unknown") when it is on and its heat is not known (not measured, not learned yet). share (warm_share, a
    temperature sensor on it): "temperature", the learned kW when hot × the share, whether it is on or cooling down."""
    learned = learned or {}
    if src["mode"] == "measured" and elec_kw is not None:
        scale = learned.get("scale") or 1.0
        return heat_from_power(src["kind"], elec_kw, t_out, scale), "measured"
    if learned.get("warm") and learned.get("kw") is not None:
        return (None, "unknown") if share is None else (float(learned["kw"]) * share,
                                                        "temperature" if share > 0 else "off")
    if on is None:
        return None, "unknown"
    if not on:
        return 0.0, "off"
    if learned.get("kw") is not None:
        return float(learned["kw"]), "learned"
    return None, "unknown"


def plan_heat(q_ref: float, t_ref: float, tau_h: float, step_ts: list[float], dt_s: float) -> list[float]:
    """Per step the mean heat (kW) of q_ref fading with time constant tau_h from t_ref (now while it is on, the
    moment it went off after): q_ref · exp(−(t − t_ref)/τ), the step's mean. Before t_ref it holds q_ref."""
    out = []
    tau = max(1e-6, tau_h * 3600.0)
    for ts in step_ts:
        a, b = ts - t_ref, ts + dt_s - t_ref
        if b <= 0:
            out.append(q_ref)
            continue
        hold = max(0.0, -a)                      # the part of the step before t_ref
        a = max(0.0, a)
        fade = tau * (math.exp(-a / tau) - math.exp(-b / tau))
        out.append(q_ref * (hold + fade) / dt_s)
    return out


class HeatSourceLog:
    """Per source an hourly log: [on seconds, seconds seen, heat kWh from its power sensor (None without one)], from the
    live samples; the House model fit reads it (and the recorder's state history for hours it does not hold)."""

    def __init__(self) -> None:
        self.hours: dict[str, dict[int, list]] = {}
        self._last: dict[str, tuple[float, bool | None, float | None]] = {}

    def sample(self, now: float, sid: str, on: bool | None, heat_kw: float | None) -> None:
        prev = self._last.get(sid)
        self._last[sid] = (now, on, heat_kw)
        if prev is None:
            return
        t0, on0, q0 = prev
        dt = now - t0
        if dt <= 0 or dt > MAX_GAP_S or on0 is None:
            return
        while t0 < now:                          # split at hour boundaries
            h = int(t0 // 3600 * 3600)
            t1 = min(now, h + 3600.0)
            b = self.hours.setdefault(sid, {}).setdefault(h, [0.0, 0.0, None])
            b[0] += (t1 - t0) if on0 else 0.0
            b[1] += t1 - t0
            if q0 is not None:
                b[2] = (b[2] or 0.0) + q0 * (t1 - t0) / 3600.0
            t0 = t1

    def prune(self, now: float) -> None:
        cut = now - KEEP_DAYS * 86400
        for sid in list(self.hours):
            self.hours[sid] = {h: v for h, v in self.hours[sid].items() if h >= cut}

    def to_dict(self) -> dict:
        return {sid: [[h, round(v[0]), round(v[1]), None if v[2] is None else rnd(v[2], "energy_kwh")]
                      for h, v in sorted(d.items())]
                for sid, d in self.hours.items()}

    @classmethod
    def from_dict(cls, data) -> "HeatSourceLog":
        log = cls()
        for sid, rows in (data or {}).items():
            try:
                log.hours[str(sid)] = {int(r[0]): [float(r[1]), float(r[2]), None if r[3] is None else float(r[3])]
                                       for r in rows}
            except (TypeError, ValueError, IndexError):
                continue
        return log


def hourly_from_timeline(events: list[tuple[float, bool | None, float | None]], start: float,
                         end: float) -> dict[int, list]:
    """Hourly [on s, seen s, heat kWh] from a step timeline [(ts, on, heat kW), ...] (sorted; each value holds until the
    next event; on None: not seen) over [start, end)."""
    out: dict[int, list] = {}
    ev = sorted(events, key=lambda e: e[0])
    for k, (t, on, q) in enumerate(ev):
        t0 = max(t, start)
        t1 = min(ev[k + 1][0] if k + 1 < len(ev) else end, end)
        if on is None:
            continue
        while t0 < t1:
            h = int(t0 // 3600 * 3600)
            t2 = min(t1, h + 3600.0)
            b = out.setdefault(h, [0.0, 0.0, None])
            b[0] += (t2 - t0) if on else 0.0
            b[1] += t2 - t0
            if q is not None:
                b[2] = (b[2] or 0.0) + q * (t2 - t0) / 3600.0
            t0 = t2
    return out


def row_values(bucket: list | None, kind: str, t_out: float | None, airco_heat_from_cop: bool = False) -> tuple:
    """(on share of the hour, the mean heat kW from the power sensor or None) of one hourly bucket; an hour seen for
    less than half is not known (None, None). airco_heat_from_cop: the bucket holds electricity (the recorder
    backfill), turned into heat at this hour's outdoor temperature."""
    if not bucket or bucket[1] < 1800:
        return None, None
    frac = min(1.0, bucket[0] / bucket[1])
    q = None if bucket[2] is None else bucket[2] * 3600.0 / bucket[1]
    if q is not None and airco_heat_from_cop:
        q = heat_from_power(kind, q, t_out)
    return frac, q
