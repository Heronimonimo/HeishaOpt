"""Measured saving: what HeishaOpt saved on each past day against a plain thermostat on the same day.

The baseline (GLOSSARY: *Measured saving*, *Plain-thermostat baseline*; docs/how-it-works.md) is simulated on the
actual day with the House model and the Water loop model in force, the day's measured weather (outdoor temperature,
wind, sun) and the day's all-in prices:
- a weather-compensated heating curve without optimisation: the water temperature that holds the comfort reference
  (the soft minimum of the comfort band, night reduction included; the plan's own end and its thermostat
  comparison use the same reference) in steady state at the outdoor temperature, with the house's typical wind and
  its internal heat gains but without sun (a curve does not see the sun; the emitters give less when the room warms),
  plus a room influence of ROOM_INFLUENCE K of water per K the room is below the reference;
- the same room-temperature limits: off at or above the soft maximum of the comfort band;
- the heat pump's own limits: the maximum output at the outdoor temperature, below the minimum output on/off at the
  minimum output, the same COP (model, Frequency limits, reference tables) as the plan;
- it starts from the measured room temperature at midnight;
- hot water (ADR-0012 stage 3), only with a ready Tank model and the tank temperature in the rows: the heat pump's own
  reheat, from the measured tank at midnight: a Tank run starts when the tank falls the reheat delta (TOP22) below the
  Normal tank target and heats it to the target, with the learned run's heat and electricity at that outdoor
  temperature (else the unit map's COP), at that step's price; the house gets no heat during it. The tank falls by the
  model's standing loss and its use profile, scaled so the day's use is the measured day's. Without a Tank model hot
  water is left out of both sides, as before.

The actual side is measured: the heat pump's electricity outside hot-water runs × the all-in price, per 5 minutes
(with the tank: the hot-water runs' electricity too, the larger of the heat pump's electricity and TOP41).
So that a model error does not count as saving, the baseline's electricity is scaled by the day's Model factor:
measured ÷ modelled electricity for the heat that was actually delivered (the same model, minute for minute). The
room's end-of-day difference (measured − baseline) × the thermal mass is valued at the baseline's cost per kWh of
heat and credited to (or charged against) the actual day: heat stored for tomorrow is not a loss. The tank's end-of-day
difference likewise, at the baseline runs' cost per kWh of heat. The Model factor scales the house's baseline only (a
run's electricity is measured).

A day is compared only when it is complete (MIN_COVER of its 5-minute rows with room, outdoor, heat and
electricity; every price known), without the hybrid's second heat source, and with a Model factor within
FACTOR_RANGE; otherwise it is stored with status "missing" and the reason. Pure functions here; SavingTracker runs
them nightly in the executor and keeps the days (Store), the panel reads them through `wp_optimizer/panel_data`."""
from __future__ import annotations

from ..config import CFG

import bisect
from datetime import date, datetime, time, timedelta
import logging

from ..plan import tariff
from ..const import PERIODS, SRC_PRICE
from ..plan.inputs import band_at, effective_price, parse_prices
from ..ha.price_source import price_attributes
from .measured_history import FIELDS, HOUSE_HEAT_POWER_ENTITY, fetch_saving_rows
from ..models.house_model import local_air, mass_step, qmin_at, room_step, smooth_irr, water_steady
from ..plan.optimizer import BASELINE_BACKOFF
from ..plan.step_physics import heat_at, qmax_at
from ..models.frequency_limits import ROW_S   # the recorder's 5-minute rows
from ..models.rounding import rnd
from ..models.tank_model import TankModel, run_mode_key

_LOGGER = logging.getLogger(__name__)

VERSION = 1                 # of the computation: stored with each day (a change recomputes nothing by itself)
STEP_S = CFG["saving"]["step_s"]   # the baseline's simulation step (s)
MIN_COVER = CFG["saving"]["min_cover"]   # share of a day's 5-minute rows that must be complete
# Model factor (measured ÷ modelled electricity) outside this: not compared
FACTOR_RANGE = tuple(CFG["saving"]["factor_range"])
# K of water per K the room is below the reference (a plain thermostat's room influence)
ROOM_INFLUENCE = CFG["saving"]["room_influence"]
NO_HEAT_KWH = CFG["saving"]["no_heat_kwh"]   # both sides below this much heat: a day without heating (saving 0)
KEEP_DAYS = CFG["saving"]["keep_days"]   # days kept
PRICE_KEEP_S = CFG["saving"]["price_keep_s"]   # the price log keeps this much (the night run needs yesterday's)
ON_KW = CFG["saving"]["on_kw"]   # kW: heat or the second heat source above this counts as on
MIN_CHECK_KWH = CFG["saving"]["min_check_kwh"]   # kWh: the model check needs this much
HOURLY_AT, NIGHTLY_AT = CFG["saving"]["hourly_at"], CFG["saving"]["nightly_at"]
# days back the saving is computed (and a "missing" day tried again): the recorder's 5-minute statistics
RECOMPUTE_DAYS = CFG["saving"]["recompute_days"]
REHEAT_DELTA_K = CFG["tank"]["reheat_delta_k"]   # K: the reheat delta when TOP22 is not in the rows
WATER_K = CFG["tank"]["run_water_k"]     # K: a run's water above the tank (the unit map's COP without a learned run)
I = {k: n for n, k in enumerate(FIELDS)}


def _f(r: list, k: str):
    """A row's field; None when the row is shorter (rows of an older layout)."""
    n = I[k]
    return r[n] if n < len(r) else None


def _tank_of(tank: dict | None, ok: list) -> dict | None:
    """The tank for the saving (ADR-0012 stage 3), or None (the old behaviour): a ready Tank model, a Normal tank target
    and the tank temperature measured at the day's start and end."""
    m = (tank or {}).get("model")
    if not isinstance(m, TankModel) or not m.ready or (tank or {}).get("target") is None:
        return None
    ts = [r for r in ok if _f(r, "tank") is not None]
    if len(ts) < 2:
        return None
    d = [abs(_f(r, "tank_delta")) for r in ok if _f(r, "tank_delta") is not None]
    return {"model": m, "target": float(tank["target"]), "mode": tank.get("mode"),
            "delta": max(2.0, d[-1]) if d else REHEAT_DELTA_K, "t0": _f(ts[0], "tank"), "t1": _f(ts[-1], "tank")}


def _measured_use_k(tk: dict, ok: list) -> float:
    """K the tank's use (draws) took on the measured day: its fall outside hot-water rows less the standing loss."""
    fall, hours = 0.0, 0.0
    for a, b in zip(ok, ok[1:]):
        ta, tb = _f(a, "tank"), _f(b, "tank")
        if ta is None or tb is None or (a[I["dhw"]] or 0) > 0 or (b[I["dhw"]] or 0) > 0 or abs(b[0] - a[0] - ROW_S) > 1:
            continue
        fall += ta - tb
        hours += ROW_S / 3600
    return max(0.0, fall - tk["model"].loss_k * hours)


def _run_elec(tk: dict, p, q: float, a: float, y: float, rh) -> float | None:
    """kW of electricity of a reheat run: the learned run's at this outdoor temperature, else the run's heat over the
    unit map's COP at the tank's water temperature."""
    m = tk["model"]
    e = m.run_elec(a, tk["mode"]) if m.learned_at(a, tk["mode"]) else None
    if e is not None and e > 0:
        return e
    try:
        return q / p.unit.cop(q, a, y + WATER_K, rh)
    except Exception:  # noqa: BLE001 - no map value: the learned median (or no run)
        return m.run_elec(None, tk["mode"])


def day_bounds(d: date, tz) -> tuple[float, float]:
    """Local midnight to midnight as unix seconds (23 or 25 h on a clock change)."""
    a = datetime.combine(d, time(0), tz)
    b = datetime.combine(d + timedelta(days=1), time(0), tz)
    return a.timestamp(), b.timestamp()


def price_lookup(prices: list[tuple[float, float, float]]):
    """price(ts) from (start, end, all-in value) intervals; None outside."""
    ps = sorted(prices)

    def at(ts: float) -> float | None:
        lo, hi = 0, len(ps)
        while lo < hi:
            mid = (lo + hi) // 2
            if ps[mid][0] <= ts:
                lo = mid + 1
            else:
                hi = mid
        if lo and ps[lo - 1][0] <= ts < ps[lo - 1][1]:
            return ps[lo - 1][2]
        return None
    return at


def typical_wind(rows: list[list]) -> float:
    w = [r[I["wind"]] for r in rows if r[I["wind"]] is not None]
    return sum(w) / len(w) if w else 0.0


def _missing(day: str, reason: str, **kw) -> dict:
    return {"date": day, "status": "missing", "reason": reason, "version": VERSION, **kw}


_r = rnd


def compute_day(p, s, rows: list[list], price, t0: float, t1: float, settings: dict, tz, wind_ref: float,
                hybrid: bool = False, day: str | None = None, air_shift: bool = True, tank: dict | None = None) -> dict:
    """One day's measured saving. rows: the own history's rows (measured_history.FIELDS) of any range; price(ts):
    the all-in price; p, s: the House model's Params and the plan's Settings now. → the day's record.
    tank: {"model": the Tank model, "target": the Normal tank target, "mode": the run mode} for hot water in the
    saving (ADR-0012 stage 3); None, or a model that is not ready: hot water left out (the old behaviour).
    air_shift: the unit map is read at the air at the outdoor unit as in the plan (the outdoor source + the local
    shift, model.local_air, at the row's sun and wind; also the reading the frequency limits go by); off when the
    outdoor source is the heat pump's own sensor (already at the unit). The house side keeps the outdoor source."""

    def air(out, irr, wind):
        return out + local_air(p, irr, wind) if air_shift else out
    day = day or datetime.fromtimestamp(t0, tz).date().isoformat()
    sel = [r for r in rows if t0 < r[0] <= t1]
    n_exp = round((t1 - t0) / ROW_S)
    ok = [r for r in sel if None not in (r[I["room"]], r[I["out"]], r[I["heat"]], r[I["elec"]])]
    cover = len(ok) / max(1, n_exp)
    if cover < MIN_COVER:
        return _missing(day, f"only {cover * 100:.0f} % of the day measured", cover=_r(cover, "ratio"))
    if hybrid and any((r[I["boiler"]] or 0) > ON_KW or (r[I["bact"]] or 0) > ON_KW for r in sel):
        return _missing(day, "the second heat source ran (not compared)", cover=_r(cover, "ratio"))
    for r in ok:
        if price(r[0] - ROW_S / 2) is None:
            return _missing(day, "no price for " + datetime.fromtimestamp(r[0] - ROW_S, tz).strftime("%H:%M"),
                            cover=_r(cover, "ratio"))

    # the measured day: electricity outside hot water × price (with the tank: its runs' too); the model's electricity
    # for the heat delivered
    dt_r = ROW_S / 3600
    tk = _tank_of(tank, sorted(ok, key=lambda r: r[0]))
    el_m = cost_m = heat_m = el_mt = cost_mt = 0.0
    f_meas = f_model = 0.0
    for r in ok:
        share = min(1.0, max(0.0, r[I["dhw"]] or 0.0))
        e, q = max(0.0, r[I["elec"]]), max(0.0, r[I["heat"]])
        pr = price(r[0] - ROW_S / 2)
        el_m += e * (1 - share) * dt_r
        cost_m += e * (1 - share) * pr * dt_r
        if tk is not None and share > 0:              # a run's electricity: HeishaMon's TOP16 leaves it to TOP41
            et = share * max(e, max(0.0, _f(r, "dhw_pel") or 0.0))
            el_mt += et * dt_r
            cost_mt += et * pr * dt_r
        heat_m += q * dt_r
        if share > 0:
            continue
        rh = r[I["rh"]]
        if q > ON_KW:
            res = heat_at(p, s, q, r[I["room"]], air(r[I["out"]], r[I["irr"]], r[I["wind"]]), rh, r[I["irr"]],
                          r[I["wind"]])
            if res is None:
                continue
            mel = res[2]
        else:
            mel = s.off_kw
        f_meas += e * dt_r
        f_model += mel * dt_r
    scale = len(sel) / max(1, len(ok))               # a few rows short: the measured sums to the whole day
    el_m, cost_m, heat_m = el_m * scale, cost_m * scale, heat_m * scale
    el_mt, cost_mt = el_mt * scale, cost_mt * scale
    el_m, cost_m = el_m + el_mt, cost_m + cost_mt

    # the baseline: 15-minute steps with the measured weather of each step
    steps = []
    t, j, ok = t0, 0, sorted(ok, key=lambda r: r[0])
    while t < t1 - 1:
        rs = []
        while j < len(ok) and ok[j][0] <= t + STEP_S:
            rs.append(ok[j])
            j += 1
        steps.append((t, min(STEP_S, t1 - t), rs))
        t += STEP_S
    first = min(ok, key=lambda r: r[0])
    t_room = first[I["room"]]
    tm = t_room if p.mass_coupling else None
    irr_slow = None
    prev = {"out": first[I["out"]], "wind": first[I["wind"]] or 0.0, "irr": first[I["irr"]] or 0.0,
            "rh": first[I["rh"]]}
    el_b = cost_b = heat_b = below_b = below_m = room_b_sum = room_m_sum = 0.0
    n_b = n_m = 0
    # the baseline's tank: the heat pump's own reheat from the tank measured at midnight; the use profile scaled to
    # the measured day's use
    el_bt = cost_bt = heat_bt = 0.0
    runs_bt, trun = 0, False
    if tk is not None:
        yb, tm_ = tk["t0"], tk["model"]
        day_use = tm_.daily_use_k() * (t1 - t0) / 86400
        use_f = _measured_use_k(tk, sorted(ok, key=lambda r: r[0])) / day_use if day_use > 0 else 1.0
    for ts, dts, rs in steps:
        dt = dts / 3600
        w = {}
        for k in ("out", "wind", "irr", "rh"):
            v = [r[I[k]] for r in rs if r[I[k]] is not None]
            w[k] = sum(v) / len(v) if v else prev[k]
        prev = w
        out, wind, irr, rh = w["out"], w["wind"] or 0.0, max(0.0, w["irr"] or 0.0), w["rh"]
        pr = price(ts + dts / 2)
        if pr is None:
            pr = price(ts + 1) or 0.0
        lo, ref, hi, _hlo, _hhi = band_at(datetime.fromtimestamp(ts + dts, tz), settings, PERIODS)
        irr_slow = smooth_irr(irr_slow, irr, dt)
        q = 0.0
        a = air(out, irr, wind)                       # the unit map's air and the heat pump's reading
        if t_room < hi:
            need = max(0.0, (p.heat_loss + p.heat_loss_wind * wind_ref) * (ref - out) - p.internal_heat_gain)
            water = ref + water_steady(p, need) + ROOM_INFLUENCE * max(0.0, ref - t_room)
            q = p.emitter_u * max(0.0, water - t_room) ** p.emitter_n if water > t_room else 0.0
            q = min(q, qmax_at(p, s, a, rh, a))
        if q <= 0:
            pel = s.off_kw
        else:
            qmn = qmin_at(p, a, None, rh, a)
            run = max(q, qmn)
            res = heat_at(p, s, run, t_room, a, rh, irr, wind)
            while res is None and run > qmn:          # the emitters or the capacity limit it: back off
                run = max(qmn, run - BASELINE_BACKOFF)
                res = heat_at(p, s, run, t_room, a, rh, irr, wind)
            if res is None:                           # not even the minimum: the heat pump cannot (counts as off)
                q, pel = 0.0, s.off_kw
            else:
                q = min(q, run)
                on = q / run                          # below the minimum output: on/off at the minimum
                pel = on * res[2] + (1 - on) * s.off_kw
        if tk is not None:                            # a reheat run takes this share of the step from the house
            lh0 = datetime.fromtimestamp(ts, tz)
            hr = lh0.hour + lh0.minute / 60
            fall = (tm_.loss_k + tm_.use_h[int(hr) % 24] * use_f) * dt
            if not trun and yb < tk["target"] - tk["delta"]:
                trun = True
                runs_bt += 1
            frac = 0.0
            if trun:
                qt = tm_.run_heat(a, tk["mode"])
                et = _run_elec(tk, p, qt, a, yb, rh) if qt else None
                g = tm_.gain_k(qt, dt) if qt and et else 0.0
                if g > 0:
                    frac = min(1.0, max(0.0, (tk["target"] - yb + fall) / g))
                    el_bt += et * frac * dt
                    cost_bt += et * frac * pr * dt
                    heat_bt += qt * frac * dt
                    yb += g * frac
                    trun = frac >= 1.0 and yb - fall < tk["target"] - 1e-6
                else:
                    trun = False
            yb -= fall
            q, pel = q * (1 - frac), pel * (1 - frac)
        el_b += pel * dt
        cost_b += pel * pr * dt
        heat_b += q * dt
        below_b += max(0.0, ref - t_room) * dt
        room_b_sum += t_room
        n_b += 1
        for r in rs:
            below_m += max(0.0, ref - r[I["room"]]) * dt_r
            room_m_sum += r[I["room"]]
            n_m += 1
        lh = datetime.fromtimestamp(ts + dts / 2, tz)
        t_room = room_step(p, t_room, q, out, wind, irr, dt, irr_slow, tm, lh.hour + lh.minute / 60)
        tm = None if tm is None else mass_step(tm, t_room, dt)

    last = max(ok, key=lambda r: r[0])
    rec = {"date": day, "version": VERSION, "cover": _r(cover, "ratio"),
           "measured_kwh": _r(el_m, "energy_kwh"), "measured_cost": _r(cost_m, "money"),
           "measured_heat_kwh": _r(heat_m, "energy_kwh"),
           "baseline_model_kwh": _r(el_b, "energy_kwh"), "baseline_heat_kwh": _r(heat_b, "energy_kwh"),
           "room_measured": _r(room_m_sum / max(1, n_m), "temperature"),
           "room_baseline": _r(room_b_sum / max(1, n_b), "temperature"),
           "below_kh_measured": _r(below_m, "temperature"), "below_kh_baseline": _r(below_b, "temperature"),
           "end_room_measured": _r(last[I["room"]], "temperature"), "end_room_baseline": _r(t_room, "temperature")}
    credit_t = credit_t_kwh = 0.0
    if tk is not None:
        # the tank's end-of-day difference (measured − baseline) at the baseline runs' cost per kWh of heat (else a
        # learned run's at the day's mean outdoor temperature and price)
        held_t = tm_.capacity * (tk["t1"] - yb)
        if heat_bt > MIN_CHECK_KWH:
            per_t, per_t_kwh = cost_bt / heat_bt, el_bt / heat_bt
        else:
            q0 = tm_.run_heat(None, tk["mode"]) or 0.0
            e0 = tm_.run_elec(None, tk["mode"])
            per_t_kwh = e0 / q0 if q0 > 0 and e0 else 0.0
            ps = [price(r[0] - ROW_S / 2) for r in ok]
            per_t = per_t_kwh * sum(ps) / len(ps)
        credit_t, credit_t_kwh = held_t * per_t, held_t * per_t_kwh
        rec.update(measured_tank_kwh=_r(el_mt, "energy_kwh"), measured_tank_cost=_r(cost_mt, "money"),
                   baseline_tank_kwh=_r(el_bt, "energy_kwh"), baseline_tank_cost=_r(cost_bt, "money"),
                   baseline_tank_runs=runs_bt, end_tank_measured=_r(tk["t1"], "temperature"),
                   end_tank_baseline=_r(yb, "temperature"), stored_tank_credit=_r(credit_t, "money"))
    if heat_m < NO_HEAT_KWH and heat_b < NO_HEAT_KWH:
        # no heating: with the tank the saving is the hot water's alone
        rec.update(status="no_heating", saving=_r(cost_bt + credit_t - cost_mt, "money"),
                   saving_kwh=_r(el_bt + credit_t_kwh - el_mt, "energy_kwh"),
                   baseline_cost=_r(cost_m - cost_mt + cost_bt, "money"), factor=None, stored_heat_credit=0.0)
        return rec
    if f_model <= MIN_CHECK_KWH or f_meas <= MIN_CHECK_KWH:
        return {**rec, **_missing(day, "too little heating outside hot water to check the model")}
    factor = f_meas / f_model
    if not FACTOR_RANGE[0] <= factor <= FACTOR_RANGE[1]:
        return {**rec, **_missing(day, f"model and meter disagree (measured ÷ modelled electricity {factor:.2f})"),
                "factor": _r(factor, "ratio")}
    base_cost = cost_b * factor
    per_heat = base_cost / heat_b if heat_b > MIN_CHECK_KWH else 0.0
    base_cost += cost_bt                               # the tank's runs: measured electricity, not scaled
    held = p.thermal_mass * (last[I["room"]] - t_room)         # kWh of heat the house holds above the baseline's
    credit = held * per_heat
    # the same in electricity: the baseline's kWh (scaled) less the measured, the held heat at the baseline's kWh of
    # electricity per kWh of heat. With a fixed tariff this is the saving (€ = kWh × the price)
    credit_kwh = held * (el_b * factor / heat_b if heat_b > MIN_CHECK_KWH else 0.0)
    rec.update(status="ok", factor=_r(factor, "ratio"), baseline_kwh=_r(el_b * factor + el_bt, "energy_kwh"),
               baseline_cost=_r(base_cost, "money"),
               stored_heat_credit=_r(credit, "money"), saving=_r(base_cost - cost_m + credit + credit_t, "money"),
               stored_heat_credit_kwh=_r(credit_kwh, "energy_kwh"),
               saving_kwh=_r(el_b * factor + el_bt - el_m + credit_kwh + credit_t_kwh, "energy_kwh"))
    return rec


def days_to_compute(stored: dict, today: date) -> list[date]:
    """Local days before today, back to RECOMPUTE_DAYS (the recorder's 5-minute statistics: kept purge_keep_days),
    that are not stored, or stored "missing" (filled when the data arrives)."""
    d = today - timedelta(days=RECOMPUTE_DAYS)
    out = []
    while d < today:
        rec = stored.get(d.isoformat())
        if rec is None or rec.get("status") == "missing":
            out.append(d)
        d += timedelta(days=1)
    return out


def compute_days(p, s, rows: list[list], prices: list, days: list[date], settings: dict, tz,
                 hybrid: bool, air_shift: bool = True, tank: dict | None = None) -> dict[str, dict]:
    """Every day in `days` (the executor job); tank: see compute_day."""
    at, wind_ref, out = price_lookup(prices), typical_wind(rows), {}
    rows = sorted(rows, key=lambda r: r[0])
    ts = [r[0] for r in rows]
    for d in days:
        t0, t1 = day_bounds(d, tz)
        part = rows[bisect.bisect_right(ts, t0):bisect.bisect_right(ts, t1)]
        try:
            out[d.isoformat()] = compute_day(p, s, part, at, t0, t1, settings, tz, wind_ref, hybrid, d.isoformat(),
                                             air_shift,
                                              tank)
        except Exception as err:  # noqa: BLE001 - one bad day must not stop the rest
            _LOGGER.warning("Measured saving for %s failed: %s", d, err)
            out[d.isoformat()] = _missing(d.isoformat(), f"computation failed: {err}")
    return out


def price_value(v: float, unit: str | None) -> float:
    """A price sensor's state per kWh (per MWh, ct/kWh, p/kWh and gr/kWh converted; unknown unit: above 5 is €/MWh)."""
    u = (unit or "").lower()
    if "mwh" in u or (not u and abs(v) > 5):
        return v / 1000.0
    # pence, grosze, öre as cents
    if "ct" in u or "cent" in u or u.split("/")[0] in ("p", "pence", "gbx", "gr", "öre", "øre"):
        return v / 100.0
    return v


def summary(days: dict[str, dict]) -> list[dict]:
    """The stored days for the panel, oldest first."""
    return [days[k] for k in sorted(days)][-KEEP_DAYS:]


class SavingTracker:
    """Runs compute_days every night (and once after start-up for the days not stored yet), logs the price list every
    hour so yesterday's prices are known at night, keeps the days in a Store. Reads the coordinator only."""

    def __init__(self, hass, entry, coord) -> None:
        from homeassistant.helpers.storage import Store
        self.hass, self.entry, self.coord = hass, entry, coord
        self.store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.saving")
        self.days: dict[str, dict] = {}
        self.prices: dict[str, list] = {}
        self.updated_at: str | None = None
        self.message = "not run yet"
        self._unsubs: list = []
        self._running = False

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_call_later, async_track_time_change
        data = await self.store.async_load() or {}
        self.days = data.get("days") or {}
        self.prices = data.get("prices") or {}
        self.updated_at = data.get("updated_at")
        self._unsubs.append(async_track_time_change(self.hass, self._on_hour, minute=HOURLY_AT[0], second=HOURLY_AT[1]))
        self._unsubs.append(async_track_time_change(self.hass, self._on_night, hour=NIGHTLY_AT[0],
                                                    minute=NIGHTLY_AT[1], second=NIGHTLY_AT[2]))
        # after start-up: the days not stored
        self._unsubs.append(async_call_later(self.hass, CFG["saving"]["startup_delay_s"], self._on_night))
        self._log_prices()

    def stop(self) -> None:
        for u in self._unsubs:
            try:
                u()
            except Exception:  # noqa: BLE001
                pass
        self._unsubs = []

    def _save(self) -> None:
        self.store.async_delay_save(lambda: {"days": self.days, "prices": self.prices, "updated_at": self.updated_at},
                                    10)

    def _on_hour(self, _now=None) -> None:
        self._log_prices()

    def _tariff_prices(self, start: float, end: float) -> list[tuple[float, float, float]]:
        """A fixed or two-rate tariff's all-in prices (plan/tariff.py) from start to end."""
        from homeassistant.util import dt as dt_util
        st = self.coord.settings
        hol = getattr(self.coord.planner, "_holiday", None)
        return [(a, b, effective_price(v, st)) for a, b, v in
                tariff.prices(st, dt_util.get_default_time_zone(), start, end, hol[1] if hol else None)]

    def _replace_from(self, t: float) -> None:
        """Drop the logged slots from t on (they are logged anew; a 15-minute tariff slot must not outlive an hourly
        price that replaces it, or the reverse)."""
        self.prices = {k: v for k, v in self.prices.items() if float(k) < t}

    def _log_prices(self) -> None:
        try:
            from homeassistant.util import dt as dt_util
            if not tariff.is_dynamic(self.coord.settings):
                # the tariff's prices as they are now, from the last hour on: a later change of the tariff overwrites
                # the coming hours only, so each past day keeps the prices it had
                now = dt_util.now().timestamp()
                new = self._tariff_prices(now - 3600, now + 86400)
                self._replace_from(new[0][0] if new else now)
                for a, b, v in new:
                    self.prices[str(int(a))] = [b, v]
                self.prices = {k: v for k, v in self.prices.items() if float(k) >= now - PRICE_KEEP_S}
                self._save()
                return
            eid = (self.coord.sources or {}).get(SRC_PRICE)
            st = self.hass.states.get(eid) if eid else None
            if st is None:
                return
            now = dt_util.now()
            new = parse_prices(price_attributes(self.hass, st), dt_util.get_default_time_zone(), now)
            if new:                                   # slots of another layout (a tariff's) from there on are replaced
                self._replace_from(min(x[0] for x in new))
            for s, e, v in new:
                if s >= now.timestamp() - PRICE_KEEP_S:
                    self.prices[str(int(s))] = [e, effective_price(v, self.coord.settings)]
            cut = now.timestamp() - PRICE_KEEP_S
            self.prices = {k: v for k, v in self.prices.items() if float(k) >= cut}
            self._save()
        except Exception as err:  # noqa: BLE001 - a price layout we cannot read: the recorder fills in
            _LOGGER.debug("Measured saving: price log failed: %s", err)

    async def _on_night(self, _now=None) -> None:
        if self._running:
            return
        self._running = True
        try:
            await self.async_run()
        except Exception as err:  # noqa: BLE001 - never disturb the integration
            self.message = f"failed: {err}"
            _LOGGER.warning("Measured saving failed: %s", err)
        finally:
            self._running = False

    async def _recorder_prices(self, start: float, end: float) -> list[tuple[float, float, float]]:
        """Hourly means of the price sensor from the recorder's long-term statistics (all-in, €/kWh); with a fixed or
        two-rate tariff its prices."""
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period
        from homeassistant.util import dt as dt_util
        if not tariff.is_dynamic(self.coord.settings):    # older than the log: the tariff as it is set now
            return self._tariff_prices(start, end)
        eid = (self.coord.sources or {}).get(SRC_PRICE)
        if not eid:
            return []
        st = self.hass.states.get(eid)
        unit = st.attributes.get("unit_of_measurement") if st else None
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end),
            {eid}, "hour", None, {"mean"})
        out = []
        for row in stats.get(eid, []):
            s = row.get("start")
            s = s.timestamp() if hasattr(s, "timestamp") else float(s) / (1000.0 if float(s) > 1e11 else 1.0)
            if row.get("mean") is not None:
                out.append((s, s + 3600, effective_price(price_value(row["mean"], unit), self.coord.settings)))
        return out

    async def async_run(self) -> None:
        from homeassistant.util import dt as dt_util
        c = self.coord
        if getattr(c.local_fit, "fit", None) is None:
            self.message = "waiting for the first House model fit"
            return
        if c.unit_map.unit_model() is None:
            self.message = "no unit map (Model not supported, or its map not loaded yet)"
            return
        tz, now = dt_util.get_default_time_zone(), dt_util.now()
        todo = days_to_compute(self.days, now.date())
        if not todo:
            self.message = "up to date"
            return
        start, _ = day_bounds(todo[0], tz)
        _, end = day_bounds(todo[-1], tz)
        from datetime import timezone
        rows = await fetch_saving_rows(self.hass, c.sources, datetime.fromtimestamp(start, timezone.utc),
                                       datetime.fromtimestamp(end, timezone.utc), HOUSE_HEAT_POWER_ENTITY,
                                       getattr(c, "wx_hist", None))
        logged = [(float(k), v[0], v[1]) for k, v in self.prices.items()]
        lo = min((x[0] for x in logged), default=end)
        rec = []
        if start < lo:                                # older than the price log: the recorder's statistics
            try:
                rec = await self._recorder_prices(start, min(end, lo))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Measured saving: recorder prices failed: %s", err)
        prices = [x for x in rec if x[0] < lo] + logged
        p, s = c.local_fit.params(), c.planner.opt_settings()
        settings = dict(c.settings)
        hybrid = bool(settings.get("hybrid"))
        # Open-Meteo's temperature (weather_history.apply) gets the local shift; the heat pump's own reading, where
        # the history has no hours, is already at the unit
        own = not getattr(getattr(c, "wx_hist", None), "rows", None)
        # hot water (ADR-0012 stage 3): only with a tank and a ready Tank model (else left out, as before)
        lf, tank = c.local_fit, None
        if getattr(lf, "tank_present", lambda: False)() and getattr(getattr(lf, "tank", None), "ready", False):
            tank = {"model": lf.tank, "target": float(settings.get("tank_target_normal") or 48.0),
                    "mode": run_mode_key(getattr(c.live, "tank_run_mode", None))}
        res = await self.hass.async_add_executor_job(compute_days, p, s, rows, prices, todo, settings, tz, hybrid,
                                                     not own, tank)
        fit_at = c.local_fit.fit_at.isoformat() if getattr(c.local_fit, "fit_at", None) else None
        for k, v in res.items():
            v["fit_at"] = fit_at
        self.days.update(res)
        if len(self.days) > KEEP_DAYS:
            self.days = {k: self.days[k] for k in sorted(self.days)[-KEEP_DAYS:]}
        self.updated_at = dt_util.utcnow().isoformat()
        ok = sum(1 for v in res.values() if v.get("status") != "missing")
        self.message = f"{len(res)} day(s) computed, {ok} compared"
        self._save()

    def panel(self) -> dict:
        return {"version": VERSION, "updated_at": self.updated_at, "message": self.message,
                "days": summary(self.days)}


def tracker(hass, entry):
    return (hass.data.get("wp_optimizer_saving") or {}).get(entry.entry_id)


async def async_setup_saving(hass, entry) -> SavingTracker | None:
    """Start the tracker for this entry (never raises: the measured saving is an extra)."""
    try:
        coord = entry.runtime_data
        t = SavingTracker(hass, entry, coord)
        await t.async_start()
        hass.data.setdefault("wp_optimizer_saving", {})[entry.entry_id] = t

        def _unload() -> None:                       # must return None: a returned value is taken for a coroutine
            t.stop()
            hass.data.get("wp_optimizer_saving", {}).pop(entry.entry_id, None)
        entry.async_on_unload(_unload)
        return t
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Measured saving not started: %s", err)
        return None
