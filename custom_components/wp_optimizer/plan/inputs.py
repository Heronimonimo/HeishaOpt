"""Turn HA states (prices, weather forecast, settings) into optimiser steps.
No Home Assistant imports, so it can be tested on its own."""
from __future__ import annotations

from datetime import datetime, time, timedelta, tzinfo
import math

from ..config import CFG
from ..models.house_model import smooth_irr
from .plan_types import Step
from ..models.rounding import rnd

WIND_TO_KMH = {"m/s": 3.6, "km/h": 1.0, "mph": 1.609344, "kn": 1.852, "ft/s": 1.09728}


def _ts(v) -> float | None:
    if isinstance(v, datetime):
        return v.timestamp()
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def parse_prices(attrs: dict, tz: tzinfo, now: datetime) -> list[tuple[float, float, float]]:
    """Price intervals (start, end, value) from common price-sensor attribute layouts:
    - Nord Pool (HACS): raw_today / raw_tomorrow = [{start, end, value}]
    - ENTSO-e: prices_today / prices_tomorrow (and prices) = [{time, price}]
    - GE-Spot: today_interval_prices / tomorrow_interval_prices = [{time (datetime), value}]
    - EPEX Spot: data = [{start_time, end_time, price_per_kwh}] (yesterday, today and tomorrow)
    - Energi Data Service: raw_today / raw_tomorrow = [{hour (datetime), price}]; its `forecast` (Carnot's
      price forecast, [{hour, price}]) is not a published price and is left out here
    - Zonneplan (HACS zonneplan_one): forecast = [{start_date, price_tax_included: {amount}}] or (its current
      electricity tariff sensor) [{start_date, electricity_price}], the amount in 0.0000001 €/kWh (the sensor's state
      is scaled, its list is not); the price with tax, as its state
    - Octopus Energy (UK, ha/price_source.py adds them from its rate events): rates = [{start, end, value_inc_vat}]
    - generic: prices / forecast / data / rates = [{start|start_time|from|time, end|end_time|till, value|price}]
    - plain lists today / tomorrow = [v, v, ...] from local midnight (24, 96, 23/25, 92/100 values)
    A slot that appears in more than one list counts once. A missing end is the next start (the last one:
    the list's usual slot length). Values in €/MWh are converted to €/kWh."""
    out: list[tuple[float, float, float]] = []

    def take_dicts(items, forecast: bool = False):
        for it in items or []:
            if not isinstance(it, dict):
                continue
            if forecast and "hour" in it and not any(k in it for k in ("start", "start_time", "from", "time")):
                continue                               # Energi Data Service: Carnot's forecast, not a price
            s = _ts(it.get("start", it.get("start_time",
                                           it.get("from", it.get("time", it.get("hour", it.get("start_date")))))))
            e = _ts(it.get("end", it.get("end_time", it.get("till", it.get("end_date")))))
            v = _num(it.get("value", it.get("price", it.get("price_per_kwh", it.get("value_inc_vat")))))
            if v is None and isinstance(it.get("price_tax_included"), dict):   # Zonneplan: 0.0000001 €/kWh
                v = _num(it["price_tax_included"].get("amount"))
                v = v * 1e-7 if v is not None else None
            if v is None and "electricity_price" in it:   # Zonneplan, current electricity tariff sensor: the same unit
                v = _num(it["electricity_price"])
                v = v * 1e-7 if v is not None else None
            if s is not None and v is not None:
                out.append((s, e, v))

    for key in ("raw_today", "raw_tomorrow", "prices_today", "prices_tomorrow", "today_interval_prices",
                "tomorrow_interval_prices", "prices", "forecast", "data", "rates"):
        take_dicts(attrs.get(key), forecast=key == "forecast")
    seen, uniq = set(), []
    for s, e, v in out:                                # ENTSO-e: per-day lists and a combined one
        if s not in seen:
            seen.add(s)
            uniq.append((s, e, v))
    out = uniq
    if not out:
        midnight = datetime.combine(now.astimezone(tz).date(), time(0), tz)
        for key, day in (("today", 0), ("tomorrow", 1)):
            vals = [x for x in (_num(v) for v in (attrs.get(key) or [])) if x is not None]
            if not vals:
                continue
            start = (midnight + timedelta(days=day)).timestamp()
            n = len(vals)
            slot = 900.0 if n > 50 else 3600.0
            for i, v in enumerate(vals):
                out.append((start + i * slot, start + (i + 1) * slot, v))
    out.sort()
    # fill missing ends with the next start; the last one with the usual slot length (15 min or 1 h)
    steps = sorted(b[0] - a[0] for a, b in zip(out, out[1:]) if b[0] > a[0])
    slot = steps[len(steps) // 2] if steps else 3600.0
    fixed = []
    for i, (s, e, v) in enumerate(out):
        if e is None:
            e = out[i + 1][0] if i + 1 < len(out) else s + slot
        fixed.append((s, e, v))
    vals = sorted(abs(v) for _, _, v in fixed)
    if vals and vals[len(vals) // 2] > 5:          # €/MWh
        fixed = [(s, e, v / 1000.0) for s, e, v in fixed]
    return fixed


def price_at(prices: list[tuple[float, float, float]], ts: float) -> float | None:
    for s, e, v in prices:
        if s <= ts < e:
            return v
    return None


def parse_forecast(items: list[dict], wind_unit: str | None):
    """Hourly forecast → sorted [(ts, temp, wind_kmh, irr, rh)] (None where missing)."""
    f = WIND_TO_KMH.get(wind_unit or "km/h", 1.0)
    out = []
    for it in items or []:
        ts = _ts(it.get("datetime"))
        if ts is None:
            continue
        w = _num(it.get("wind_speed"))
        out.append((ts, _num(it.get("temperature")), None if w is None else w * f,
                    _num(it.get("solar_irradiance")), _num(it.get("humidity"))))
    out.sort(key=lambda x: x[0])
    return out


def weather_at(fc, ts: float, current: tuple) -> tuple:
    """(temperature, wind, irradiance, relative humidity): linear interpolation; before the forecast
    use current values, after it hold the last. Humidity is None when nobody provides it."""
    def field(i):
        pts = [(x[0], x[i]) for x in fc if len(x) > i and x[i] is not None]
        cur = current[i - 1] if len(current) >= i else None
        if not pts:
            if cur is None and i in (1, 4):
                return None                          # no outdoor temperature (caller decides) / no humidity
            return cur if cur is not None else 0.0
        if ts <= pts[0][0]:
            if cur is None:
                return pts[0][1]
            # up to an hour before the first forecast point: blend from the current value
            w = max(0.0, min(1.0, (pts[0][0] - ts) / 3600))
            return pts[0][1] + (cur - pts[0][1]) * w
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if t0 <= ts <= t1:
                return v0 + (v1 - v0) * (ts - t0) / (t1 - t0) if t1 > t0 else v0
        return pts[-1][1]
    return field(1), field(2), field(3), field(4)


def start_gaps(starts: list[tuple[float, str]]) -> list[float]:
    """Minutes from each (sorted) start to the next, around the day."""
    return [(b - a) % 1440 or 1440 for (a, _), (b, _) in zip(starts, starts[1:] + starts[:1])]


def convert_centred(times: dict[str, time], transition_min: float, reduction: float) -> dict[str, time]:
    """Start times from before 0.28 (the transition centred on them) as the times that give the same ramps now
    (band_at: warming ends at the start, cooling begins at it): a start into a warmer period moves half the
    transition later, one into a cooler period half earlier. Only the changed ones are returned."""
    down_of = lambda p: reduction if p == "night" else 0.0
    starts = sorted((t.hour * 60 + t.minute, p) for p, t in times.items() if isinstance(t, time))
    if len(starts) < 2 or transition_min <= 0 or reduction <= 0:
        return {}
    half = min(transition_min, min(start_gaps(starts))) / 2.0      # the old cap
    out = {}
    for i, (s, name) in enumerate(starts):
        before, after = down_of(starts[i - 1][1]), down_of(name)
        if after == before:
            continue
        m = int(round(s + (half if after < before else -half))) % 1440
        out[name] = time(m // 60, m % 60)
    return out


def band_at(local: datetime, settings: dict, periods: list[str]) -> tuple[float, float, float, float, float]:
    """(soft min, reference, soft max, hard min, hard max) at this local time. Free between the soft
    edges; the hard edges are the limits. At night the lower side drops by the night reduction (the
    free band widens downwards; the maximum stays). With a day/night transition the drop changes
    linearly over that many minutes: towards a warmer period it ends at that period's start (day start:
    warm by then), towards a cooler one it begins at its start (night start: cooling from then); 0: a step
    at the start time. Capped at half the shortest period, so both ramps fit in it. Until 0.28 the
    transition was centred on the start times (time.convert_centred moves stored times once). The
    reference (the plain-thermostat comparison and the end of the plan) is the soft minimum."""
    red = settings.get("night_reduction", 0.0)
    down_of = lambda p: red if p == "night" else 0.0
    starts = []
    for p in periods:
        t = settings.get(f"{p}_start")
        if isinstance(t, time):
            starts.append((t.hour * 60 + t.minute, p))
    m = local.hour * 60 + local.minute + local.second / 60.0
    if not starts:
        down = down_of(periods[0])
    else:
        starts.sort()
        p = starts[-1][1]                          # before the first start: last period of the day
        for s, name in starts:
            if m >= s:
                p = name
        down = down_of(p)
        # the transition: warming ends at the start, cooling begins at it; capped so both fit in a period
        full = min(max(0.0, settings.get("night_transition_min", 0.0)), min(start_gaps(starts)) / 2.0)
        if full > 0:
            for i, (s, name) in enumerate(starts):
                before, after = down_of(starts[i - 1][1]), down_of(name)
                if after == before:
                    continue
                r0 = s - full if after < before else s  # the ramp's start (minutes of the day)
                d = (m - r0 + 720.0) % 1440.0 - 720.0   # minutes past it (−720..720)
                if 0.0 <= d < full:
                    down = before + (after - before) * d / full
                    break
    tg = settings["target_temp"]
    soft = max(0.0, settings["soft_band"])
    hard = max(soft + 0.05, settings["hard_band"])
    lo, hi = tg - down - soft, tg + soft
    return (rnd(lo, "temperature"), rnd(lo, "temperature"), rnd(hi, "temperature"),
            rnd(tg - down - hard, "temperature"), rnd(tg + hard, "temperature"))


def effective_price(v: float, s: dict) -> float:
    if s.get("price_incl"):
        return v
    return (v + s["markup"] + s["energy_tax"]) * (1 + s["vat"] / 100.0)


def price_breakdown(base: float | None, base_from: str, s: dict) -> dict | None:
    """How the all-in price per kWh now is built (the panel's Settings → Costs and tariff, to check against the bill):
    the base (market or tariff) price, the supplier markup, the energy tax and the VAT, the same rule as
    effective_price. base_from says where the base comes from (an entity, the tariff setting). None without a base."""
    if base is None:
        return None
    if s.get("price_incl"):
        return {"base": base, "base_from": base_from, "incl": True, "all_in": base}
    markup, tax, vat_pct = float(s["markup"]), float(s["energy_tax"]), float(s["vat"])
    ex = base + markup + tax
    return {"base": base, "base_from": base_from, "incl": False, "markup": markup, "energy_tax": tax,
            "ex_vat": ex, "vat_pct": vat_pct, "vat": ex * vat_pct / 100.0, "all_in": effective_price(base, s)}


def fill_irr_slow(steps: list, start: float | None) -> float | None:
    """Set each step's smoothed irradiance, continuing from `start` (the smoothed value at the
    start of the first step; None: start at the first step's irradiance). Returns the value
    at the end of the first step."""
    f, first = start, None
    for st in steps:
        f = smooth_irr(f, st.irr, st.dt_h)
        st.irr_slow = f
        if first is None:
            first = f
    return first


PLAN_LEAD_S = CFG["plan"]["lead_s"]   # a plan made within this of the next step starts at that step


def build_steps(now: datetime, s: dict, prices, fc, current: tuple, tz: tzinfo, periods: list[str],
                known_end: float | None = None, lead_s: float | None = None):
    """Steps from now (floored to the step size; within a minute of the next step, from that step) up to the horizon,
    the last known price, or the end of the hourly forecast, whichever comes first. Past the forecast the weather would
    have to be invented (holding the last hour puts midday sun into the night), so the plan stops there; with no
    forecast at all the current weather is held (a reported fallback)."""
    step_s = int(s["step_min"]) * 60
    # a plan made in the last minute of a step (the scheduled replans run 30 s before each quarter
    # hour) starts at the next step, so its first decision applies exactly on the quarter hour
    t0 = math.floor((now.timestamp() + (PLAN_LEAD_S if lead_s is None else lead_s)) / step_s) * step_s
    end = t0 + s["horizon_h"] * 3600
    known = [x[0] for x in fc or [] if x[1] is not None]
    if known:
        end = min(end, max(known) + 3600)          # each forecast point covers its hour
    steps = []
    t = t0
    while t < end:
        p = price_at(prices, t)
        if p is None:
            break
        out, wind, irr, rh = weather_at(fc, t + step_s / 2, current)
        if out is None:
            break
        lo, tg, hi, hlo, hhi = band_at(datetime.fromtimestamp(t + step_s, tz), s, periods)
        steps.append(Step(ts=t, dt_h=step_s / 3600, price=effective_price(p, s), t_out=out,
                          wind=wind or 0.0, irr=max(0.0, irr or 0.0), tmin=lo, target=tg, tmax=hi, hmin=hlo, hmax=hhi,
                          rh=rh,
                          price_est=known_end is not None and t >= known_end))
        t += step_s
    return steps
