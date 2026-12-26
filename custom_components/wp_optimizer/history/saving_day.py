"""One day's measured saving: the measured day against the plain-thermostat baseline on the same day (saving.py says how
the baseline is made and why). Pure functions; compute_day is the way in."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from ..config import CFG
from ..const import PERIODS
from ..models.frequency_limits import ROW_S   # the recorder's 5-minute rows
from ..models.house_model import local_air, mass_step, qmin_at, room_step, smooth_irr, water_steady
from ..models.rounding import rnd
from ..models.tank_model import TankModel
from ..plan.inputs import band_at
from ..plan.optimizer import BASELINE_BACKOFF
from ..plan.step_physics import heat_at, qmax_at
from .measured_history import FIELDS

_S = CFG["saving"]
VERSION = 1                                # of the computation: stored with each day (a change recomputes nothing)
STEP_S = _S["step_s"]                      # the baseline's simulation step (s)
MIN_COVER = _S["min_cover"]                # share of a day's 5-minute rows that must be complete
FACTOR_RANGE = tuple(_S["factor_range"])   # Model factor (measured ÷ modelled electricity) outside this: not compared
ROOM_INFLUENCE = _S["room_influence"]      # K of water per K the room is below the reference (a plain thermostat's)
NO_HEAT_KWH = _S["no_heat_kwh"]            # both sides below this much heat: a day without heating (saving 0)
ON_KW = _S["on_kw"]                        # kW: heat or the second heat source above this counts as on
MIN_CHECK_KWH = _S["min_check_kwh"]        # kWh: the model check needs this much
REHEAT_DELTA_K = CFG["tank"]["reheat_delta_k"]   # K: the reheat delta when TOP22 is not in the rows
WATER_K = CFG["tank"]["run_water_k"]       # K: a run's water above the tank (the unit map's COP without a learned run)
ROW_H = ROW_S / 3600
I = {k: n for n, k in enumerate(FIELDS)}


class Tank(NamedTuple):
    """The hot-water tank on the day (ADR-0012 stage 3)."""
    model: TankModel
    target: float                          # °C, the Normal tank target
    mode: str | None                       # the run mode
    delta: float                           # K below the target a reheat starts
    start: float                           # °C measured at the day's start ...
    end: float                             # ... and at its end


@dataclass(frozen=True)
class Day:
    """What both sides of the day are worked out with."""
    p: object                              # the House model's Params
    s: object                              # the plan's Settings
    rows: list                             # the complete rows, in time order
    price: object                          # price(ts): the all-in price
    start: float
    end: float
    settings: dict
    tz: object
    typical_wind: float                    # km/h, what the heating curve reckons with
    air_shift: bool
    tank: Tank | None

    def air(self, outdoor: float, irr, wind) -> float:
        """°C at the outdoor unit: the unit map's air and the heat pump's reading."""
        return outdoor + local_air(self.p, irr, wind) if self.air_shift else outdoor


@dataclass(frozen=True)
class Measured:
    """The measured day, kWh and money."""
    electricity: float                     # with the tank's runs, else without any hot water
    cost: float
    heat: float
    tank_electricity: float
    tank_cost: float
    checked: float                         # electricity in the rows the model is checked on ...
    modelled: float                        # ... and what the model says for them


@dataclass(frozen=True)
class Baseline:
    """The plain thermostat's day, kWh and money (the model's, not yet scaled by the Model factor), and the measured
    room against the same reference."""
    electricity: float
    cost: float
    heat: float
    below: float                           # K·h below the reference ...
    below_measured: float                  # ... and of the measured room
    room: float                            # °C on average ...
    room_measured: float
    end_room: float                        # °C


def _f(r: list, k: str):
    """A row's field; None when the row is shorter (rows of an older layout)."""
    n = I[k]
    return r[n] if n < len(r) else None


def _tank_of(tank: dict | None, rows: list) -> Tank | None:
    """The tank for the saving, or None (hot water left out): a ready Tank model, a Normal tank target and the tank
    temperature measured at the day's start and end."""
    m = (tank or {}).get("model")
    if not isinstance(m, TankModel) or not m.ready or (tank or {}).get("target") is None:
        return None
    ts = [r for r in rows if _f(r, "tank") is not None]
    if len(ts) < 2:
        return None
    d = [abs(_f(r, "tank_delta")) for r in rows if _f(r, "tank_delta") is not None]
    return Tank(m, float(tank["target"]), tank.get("mode"), max(2.0, d[-1]) if d else REHEAT_DELTA_K,
                _f(ts[0], "tank"), _f(ts[-1], "tank"))


def _measured_use_k(tank: Tank, rows: list) -> float:
    """K the tank's use (draws) took on the measured day: its fall outside hot-water rows less the standing loss."""
    fall, hours = 0.0, 0.0
    for a, b in zip(rows, rows[1:]):
        ta, tb = _f(a, "tank"), _f(b, "tank")
        if ta is None or tb is None or (a[I["dhw"]] or 0) > 0 or (b[I["dhw"]] or 0) > 0 or abs(b[0] - a[0] - ROW_S) > 1:
            continue
        fall += ta - tb
        hours += ROW_H
    return max(0.0, fall - tank.model.loss_k * hours)


class Reheat:
    """The baseline's tank: the heat pump's own reheat from the tank measured at midnight, the use profile scaled to the
    measured day's use."""

    def __init__(self, day: Day):
        self.day, self.tank = day, day.tank
        self.temperature, self.running, self.runs = day.tank.start, False, 0
        self.electricity = self.cost = self.heat = 0.0
        use = day.tank.model.daily_use_k() * (day.end - day.start) / 86400
        self.use = _measured_use_k(day.tank, day.rows) / use if use > 0 else 1.0

    def step(self, ts: float, dt: float, air: float, rh, price: float) -> float:
        """One step of dt hours; the share of it a run takes from the house."""
        tank, model = self.tank, self.tank.model
        clock = datetime.fromtimestamp(ts, self.day.tz)
        fall = (model.loss_k + model.use_h[int(clock.hour + clock.minute / 60) % 24] * self.use) * dt
        if not self.running and self.temperature < tank.target - tank.delta:
            self.running = True
            self.runs += 1
        share = self._run(dt, air, rh, price, fall) if self.running else 0.0
        self.temperature -= fall
        return share

    def _run(self, dt: float, air: float, rh, price: float, fall: float) -> float:
        """The run in this step: its share of it, 0 without a run's heat or electricity (the run ends)."""
        tank, model = self.tank, self.tank.model
        heat = model.run_heat(air, tank.mode)
        power = self._power(heat, air, rh) if heat else None
        gain = model.gain_k(heat, dt) if heat and power else 0.0
        if gain <= 0:
            self.running = False
            return 0.0
        share = min(1.0, max(0.0, (tank.target - self.temperature + fall) / gain))
        self.electricity += power * share * dt
        self.cost += power * share * price * dt
        self.heat += heat * share * dt
        self.temperature += gain * share
        self.running = share >= 1.0 and self.temperature - fall < tank.target - 1e-6
        return share

    def _power(self, heat: float, air: float, rh) -> float | None:
        """kW of electricity of a run: the learned run's at this outdoor temperature, else the run's heat over the unit
        map's COP at the tank's water temperature."""
        model, mode = self.tank.model, self.tank.mode
        power = model.run_elec(air, mode) if model.learned_at(air, mode) else None
        if power is not None and power > 0:
            return power
        try:
            return heat / self.day.p.unit.cop(heat, air, self.temperature + WATER_K, rh)
        except Exception:  # noqa: BLE001 - no map value: the learned median (or no run)
            return model.run_elec(None, mode)

    def credit(self) -> tuple[float, float]:
        """The tank's end-of-day difference (measured − baseline) in money and kWh of electricity: at the baseline runs'
        cost per kWh of heat (else a learned run's at the day's mean outdoor temperature and price)."""
        model, mode = self.tank.model, self.tank.mode
        held = model.capacity * (self.tank.end - self.temperature)
        if self.heat > MIN_CHECK_KWH:
            return held * (self.cost / self.heat), held * (self.electricity / self.heat)
        heat, power = model.run_heat(None, mode) or 0.0, model.run_elec(None, mode)
        per_heat = power / heat if heat > 0 and power else 0.0
        prices = [self.day.price(r[0] - ROW_S / 2) for r in self.day.rows]
        return held * (per_heat * sum(prices) / len(prices)), held * per_heat


def _not_comparable(day: Day, sel: list, cover: float, hybrid: bool) -> str | None:
    """Why the day cannot be compared, from its rows alone; None: it can."""
    if cover < MIN_COVER:
        return f"only {cover * 100:.0f} % of the day measured"
    if hybrid and any((r[I["boiler"]] or 0) > ON_KW or (r[I["bact"]] or 0) > ON_KW for r in sel):
        return "the second heat source ran (not compared)"
    for r in day.rows:
        if day.price(r[0] - ROW_S / 2) is None:
            return "no price for " + datetime.fromtimestamp(r[0] - ROW_S, day.tz).strftime("%H:%M")
    return None


def _measure(day: Day, whole: float) -> Measured:
    """The measured day: electricity outside hot water × price (with the tank: its runs' too), and the model's
    electricity for the heat delivered. whole: the day's rows ÷ its complete rows (a few short: the sums of those to the
    whole day)."""
    electricity = cost = heat = tank_electricity = tank_cost = checked = modelled = 0.0
    for r in day.rows:
        hot_water = min(1.0, max(0.0, r[I["dhw"]] or 0.0))
        e, q = max(0.0, r[I["elec"]]), max(0.0, r[I["heat"]])
        price = day.price(r[0] - ROW_S / 2)
        electricity += e * (1 - hot_water) * ROW_H
        cost += e * (1 - hot_water) * price * ROW_H
        if day.tank is not None and hot_water > 0:     # a run's electricity: HeishaMon's TOP16 leaves it to TOP41
            run = hot_water * max(e, max(0.0, _f(r, "dhw_pel") or 0.0))
            tank_electricity += run * ROW_H
            tank_cost += run * price * ROW_H
        heat += q * ROW_H
        model = None if hot_water > 0 else _modelled_power(day, r, q)
        if model is not None:
            checked += e * ROW_H
            modelled += model * ROW_H
    tank_electricity, tank_cost = tank_electricity * whole, tank_cost * whole
    return Measured(electricity=electricity * whole + tank_electricity, cost=cost * whole + tank_cost,
                    heat=heat * whole, tank_electricity=tank_electricity, tank_cost=tank_cost,
                    checked=checked, modelled=modelled)


def _modelled_power(day: Day, r: list, heat: float) -> float | None:
    """kW of electricity the model says for a row's measured heat; None: it cannot give that heat."""
    if heat <= ON_KW:
        return day.s.off_kw
    outdoor, irr, wind = r[I["out"]], r[I["irr"]], r[I["wind"]]
    at = heat_at(day.p, day.s, heat, r[I["room"]], day.air(outdoor, irr, wind), r[I["rh"]], irr, wind)
    return None if at is None else at[2]


def _steps(day: Day) -> list[tuple[float, float, list]]:
    """The baseline's steps: (start, seconds, the rows measured in it)."""
    steps, t, j = [], day.start, 0
    while t < day.end - 1:
        rows = []
        while j < len(day.rows) and day.rows[j][0] <= t + STEP_S:
            rows.append(day.rows[j])
            j += 1
        steps.append((t, min(STEP_S, day.end - t), rows))
        t += STEP_S
    return steps


def _mean_weather(rows: list, before: dict) -> dict:
    """The step's measured weather; a value nothing measured keeps the step before's."""
    weather = {}
    for k in before:
        v = [r[I[k]] for r in rows if r[I[k]] is not None]
        weather[k] = sum(v) / len(v) if v else before[k]
    return weather


def _curve_heat(day: Day, room: float, outdoor: float, air: float, rh, ref: float) -> float:
    """kW the house takes with the water the heating curve asks for, at most the heat pump's maximum."""
    p = day.p
    need = max(0.0, (p.heat_loss + p.heat_loss_wind * day.typical_wind) * (ref - outdoor) - p.internal_heat_gain)
    water = ref + water_steady(p, need) + ROOM_INFLUENCE * max(0.0, ref - room)
    heat = p.emitter_u * max(0.0, water - room) ** p.emitter_n if water > room else 0.0
    return min(heat, qmax_at(p, day.s, air, rh, air))


def _heat_pump(day: Day, heat: float, room: float, air: float, rh, irr: float, wind: float) -> tuple[float, float]:
    """(heat, electricity) in kW, on average over the step, for the heat the curve asks for."""
    p, s = day.p, day.s
    if heat <= 0:
        return heat, s.off_kw
    lowest = qmin_at(p, air, None, rh, air)
    run = max(heat, lowest)
    at = heat_at(p, s, run, room, air, rh, irr, wind)
    while at is None and run > lowest:                 # the emitters or the capacity limit it: back off
        run = max(lowest, run - BASELINE_BACKOFF)
        at = heat_at(p, s, run, room, air, rh, irr, wind)
    if at is None:                                     # not even the minimum: the heat pump cannot (counts as off)
        return 0.0, s.off_kw
    heat = min(heat, run)
    on = heat / run                                    # below the minimum output: on/off at the minimum
    return heat, on * at[2] + (1 - on) * s.off_kw


def _simulate(day: Day, reheat: Reheat | None) -> Baseline:
    """The plain thermostat on the day: 15-minute steps with the measured weather of each, from the measured room."""
    p, first = day.p, day.rows[0]
    room = first[I["room"]]
    mass = room if p.mass_coupling else None
    slow_sun = None
    weather = {"out": first[I["out"]], "wind": first[I["wind"]] or 0.0, "irr": first[I["irr"]] or 0.0,
               "rh": first[I["rh"]]}
    electricity = cost = heat = below = below_measured = rooms = rooms_measured = 0.0
    steps = _steps(day)
    for ts, seconds, rows in steps:
        dt = seconds / 3600
        weather = _mean_weather(rows, weather)
        outdoor, rh = weather["out"], weather["rh"]
        wind, irr = weather["wind"] or 0.0, max(0.0, weather["irr"] or 0.0)
        price = day.price(ts + seconds / 2)
        if price is None:
            price = day.price(ts + 1) or 0.0
        end = datetime.fromtimestamp(ts + seconds, day.tz)
        _lo, ref, high, _hard_lo, _hard_hi = band_at(end, day.settings, PERIODS)
        slow_sun = smooth_irr(slow_sun, irr, dt)
        air = day.air(outdoor, irr, wind)
        q = _curve_heat(day, room, outdoor, air, rh, ref) if room < high else 0.0
        q, power = _heat_pump(day, q, room, air, rh, irr, wind)
        if reheat is not None:
            house = 1 - reheat.step(ts, dt, air, rh, price)
            q, power = q * house, power * house
        electricity += power * dt
        cost += power * price * dt
        heat += q * dt
        below += max(0.0, ref - room) * dt
        rooms += room
        for r in rows:
            below_measured += max(0.0, ref - r[I["room"]]) * ROW_H
            rooms_measured += r[I["room"]]
        clock = datetime.fromtimestamp(ts + seconds / 2, day.tz)
        room = room_step(p, room, q, outdoor, wind, irr, dt, slow_sun, mass, clock.hour + clock.minute / 60)
        mass = None if mass is None else mass_step(mass, room, dt)
    counted = sum(len(rows) for _, _, rows in steps)
    return Baseline(electricity=electricity, cost=cost, heat=heat, below=below, below_measured=below_measured,
                    room=rooms / max(1, len(steps)), room_measured=rooms_measured / max(1, counted), end_room=room)


def compute_day(p, s, rows: list[list], price, t0: float, t1: float, settings: dict, tz, wind_ref: float,
                hybrid: bool = False, day: str | None = None, air_shift: bool = True, tank: dict | None = None) -> dict:
    """One day's measured saving. rows: the own history's rows (measured_history.FIELDS) of any range; price(ts):
    the all-in price; p, s: the House model's Params and the plan's Settings now. → the day's record.
    tank: {"model": the Tank model, "target": the Normal tank target, "mode": the run mode} for hot water in the
    saving (ADR-0012 stage 3); None, or a model that is not ready: hot water left out (the old behaviour).
    air_shift: the unit map is read at the air at the outdoor unit as in the plan (the outdoor source + the local
    shift, house_model.local_air, at the row's sun and wind; also the reading the frequency limits go by); off when the
    outdoor source is the heat pump's own sensor (already at the unit). The house side keeps the outdoor source."""
    sel = [r for r in rows if t0 < r[0] <= t1]
    complete = sorted((r for r in sel if None not in (r[I["room"]], r[I["out"]], r[I["heat"]], r[I["elec"]])),
                      key=lambda r: r[0])
    cover = len(complete) / max(1, round((t1 - t0) / ROW_S))
    name = day or datetime.fromtimestamp(t0, tz).date().isoformat()
    the_day = Day(p=p, s=s, rows=complete, price=price, start=t0, end=t1, settings=settings, tz=tz,
                  typical_wind=wind_ref, air_shift=air_shift, tank=_tank_of(tank, complete))
    reason = _not_comparable(the_day, sel, cover, hybrid)
    if reason is not None:
        return {"date": name, "status": "missing", "reason": reason, "version": VERSION, "cover": rnd(cover, "ratio")}
    measured = _measure(the_day, len(sel) / max(1, len(complete)))
    reheat = None if the_day.tank is None else Reheat(the_day)
    baseline = _simulate(the_day, reheat)
    return {"date": name, "version": VERSION, "cover": rnd(cover, "ratio"),
            **_sides(the_day, measured, baseline, reheat), **_verdict(the_day, measured, baseline, reheat)}


def _sides(day: Day, measured: Measured, baseline: Baseline, reheat: Reheat | None) -> dict:
    """The record's values of both sides."""
    out = {"measured_kwh": rnd(measured.electricity, "energy_kwh"), "measured_cost": rnd(measured.cost, "money"),
           "measured_heat_kwh": rnd(measured.heat, "energy_kwh"),
           "baseline_model_kwh": rnd(baseline.electricity, "energy_kwh"),
           "baseline_heat_kwh": rnd(baseline.heat, "energy_kwh"),
           "room_measured": rnd(baseline.room_measured, "temperature"),
           "room_baseline": rnd(baseline.room, "temperature"),
           "below_kh_measured": rnd(baseline.below_measured, "temperature"),
           "below_kh_baseline": rnd(baseline.below, "temperature"),
           "end_room_measured": rnd(day.rows[-1][I["room"]], "temperature"),
           "end_room_baseline": rnd(baseline.end_room, "temperature")}
    if reheat is not None:
        out.update(measured_tank_kwh=rnd(measured.tank_electricity, "energy_kwh"),
                   measured_tank_cost=rnd(measured.tank_cost, "money"),
                   baseline_tank_kwh=rnd(reheat.electricity, "energy_kwh"),
                   baseline_tank_cost=rnd(reheat.cost, "money"), baseline_tank_runs=reheat.runs,
                   end_tank_measured=rnd(day.tank.end, "temperature"),
                   end_tank_baseline=rnd(reheat.temperature, "temperature"),
                   stored_tank_credit=rnd(reheat.credit()[0], "money"))
    return out


def _verdict(day: Day, measured: Measured, baseline: Baseline, reheat: Reheat | None) -> dict:
    """The record's status and saving."""
    tank_credit, tank_credit_kwh = (0.0, 0.0) if reheat is None else reheat.credit()
    runs_kwh, runs_cost = (0.0, 0.0) if reheat is None else (reheat.electricity, reheat.cost)
    if measured.heat < NO_HEAT_KWH and baseline.heat < NO_HEAT_KWH:
        # no heating: with the tank the saving is the hot water's alone
        return {"status": "no_heating", "saving": rnd(runs_cost + tank_credit - measured.tank_cost, "money"),
                "saving_kwh": rnd(runs_kwh + tank_credit_kwh - measured.tank_electricity, "energy_kwh"),
                "baseline_cost": rnd(measured.cost - measured.tank_cost + runs_cost, "money"), "factor": None,
                "stored_heat_credit": 0.0}
    if measured.modelled <= MIN_CHECK_KWH or measured.checked <= MIN_CHECK_KWH:
        return {"status": "missing", "reason": "too little heating outside hot water to check the model"}
    factor = measured.checked / measured.modelled
    if not FACTOR_RANGE[0] <= factor <= FACTOR_RANGE[1]:
        return {"status": "missing", "factor": rnd(factor, "ratio"),
                "reason": f"model and meter disagree (measured ÷ modelled electricity {factor:.2f})"}
    cost, electricity = baseline.cost * factor, baseline.electricity * factor
    # the heat the house holds above the baseline's, at the baseline's cost and electricity per kWh of heat. With a
    # fixed tariff the saving in electricity is the saving (€ = kWh × the price)
    held = day.p.thermal_mass * (day.rows[-1][I["room"]] - baseline.end_room)
    heated = baseline.heat > MIN_CHECK_KWH
    credit, credit_kwh = ((held * (cost / baseline.heat), held * (electricity / baseline.heat)) if heated
                          else (0.0, 0.0))
    cost += runs_cost                                  # the tank's runs: measured electricity, not scaled
    return {"status": "ok", "factor": rnd(factor, "ratio"),
            "baseline_kwh": rnd(electricity + runs_kwh, "energy_kwh"), "baseline_cost": rnd(cost, "money"),
            "stored_heat_credit": rnd(credit, "money"),
            "saving": rnd(cost - measured.cost + credit + tank_credit, "money"),
            "stored_heat_credit_kwh": rnd(credit_kwh, "energy_kwh"),
            "saving_kwh": rnd(electricity + runs_kwh - measured.electricity + credit_kwh + tank_credit_kwh,
                              "energy_kwh")}
