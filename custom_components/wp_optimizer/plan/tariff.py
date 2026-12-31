"""Tariff (GLOSSARY: *Tariff*): where each plan step's electricity price comes from.

* dynamic: the day-ahead prices from EpexPredictor (plan/price_forecast.py; *price_source* "market", the default of a
  new setup where it has prices), or the list of a price sensor (Nord Pool, ENTSO-e, ...), extended by the price
  forecast when that is on;
* fixed: one price per kWh, every step the same;
* two_rate: a normal (peak) and an off-peak price by the clock: one or two off-peak windows a day in local time (a
  window may cross midnight, e.g. 23:00-07:00; start = end: no window), optionally every Saturday and Sunday and the
  public holidays off-peak all day. NL normaal/dal (23-07 and the weekend), BE dag/nacht, FR HP/HC (two windows),
  UK Economy 7 fit this.

Fixed and two-rate need no price sensor; a price sensor that exists anyway is ignored. Their prices are entered on the
same basis as a dynamic price: with *Price already includes tax and VAT* off, markup, energy tax and VAT are added
(inputs.effective_price), so the all-in price is computed alike for every kind.

The settings (settings.yaml, `place: "setup"`) live in the config entry, entry.options["settings"] (const.OPT_SETTINGS),
not in entities; an install without them is "dynamic" (the behaviour before). Pure functions here: plan/replan.py,
history/saving.py and ha/panel.py call them."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
import logging
import math

from ..config import CFG
from ..const import OPT_SETTINGS
from ..models.units import PRICE_SLOT_S as SLOT_S

_LOGGER = logging.getLogger(__name__)

KINDS = ("dynamic", "fixed", "two_rate")
DYNAMIC = "dynamic"
MARKET_SENSOR = "sensor.wpo_market_price"     # the price now without tax, while the prices come from EpexPredictor
# the settings of the tariff, all `place: "setup"` in settings.yaml (stable keys: the setup flow writes them)
KEYS = ("tariff", "tariff_price", "tariff_offpeak_price", "tariff_offpeak_start", "tariff_offpeak_end",
        "tariff_offpeak2_start", "tariff_offpeak2_end", "tariff_offpeak_weekend", "tariff_offpeak_holidays")
TIME_KEYS = ("tariff_offpeak_start", "tariff_offpeak_end", "tariff_offpeak2_start", "tariff_offpeak2_end")
SWITCH_KEYS = ("tariff_offpeak_weekend", "tariff_offpeak_holidays")
PRICE_RANGE = (float(CFG["settings_numbers"]["tariff_price"]["min"]),
               float(CFG["settings_numbers"]["tariff_price"]["max"]))


def kind(s: dict) -> str:
    k = (s or {}).get("tariff")
    return k if k in KINDS else DYNAMIC


def is_dynamic(s: dict) -> bool:
    return kind(s) == DYNAMIC


def from_market(s: dict) -> bool:
    """The dynamic prices come from EpexPredictor, no price sensor is needed."""
    return is_dynamic(s) and (s or {}).get("price_source") == "market"


def needs_sensor(s: dict) -> bool:
    return is_dynamic(s) and not from_market(s)


def _minutes(v) -> float | None:
    """'HH:MM' / 'HH:MM:SS' / datetime.time → minutes past midnight (None: not a time)."""
    if isinstance(v, time):
        return v.hour * 60 + v.minute + v.second / 60
    if isinstance(v, str):
        try:
            t = time.fromisoformat(v.strip())
        except ValueError:
            return None
        return t.hour * 60 + t.minute + t.second / 60
    return None


def hours_fit(start, end, step_min: float = 15.0) -> bool:
    """A plan step (a quarter hour) fits in these hours (hot-water hours, comfort hours), or they are the same time."""
    m0, m1 = _minutes(start), _minutes(end)
    if m0 is None or m1 is None or m0 == m1:
        return True                                    # no hours: any time
    length = (m1 - m0) % 1440
    return any((q * step_min - m0) % 1440 + step_min <= length for q in range(int(1440 / step_min)))


def windows(s: dict) -> list[tuple[float, float]]:
    """The off-peak windows as (start, end) minutes past local midnight; end < start crosses midnight."""
    out = []
    for a, b in (("tariff_offpeak_start", "tariff_offpeak_end"), ("tariff_offpeak2_start", "tariff_offpeak2_end")):
        m0, m1 = _minutes(s.get(a)), _minutes(s.get(b))
        if m0 is not None and m1 is not None and m0 != m1:
            out.append((m0, m1))
    return out


def _in_window(m: float, w: tuple[float, float]) -> bool:
    a, b = w
    return a <= m < b if a < b else (m >= a or m < b)


def offpeak_at(local: datetime, s: dict, holiday=None) -> bool:
    """Off-peak at this local time: in a window, or a weekend / public holiday when those are off-peak all day."""
    if s.get("tariff_offpeak_weekend") and local.weekday() >= 5:
        return True
    if s.get("tariff_offpeak_holidays") and holiday is not None and holiday(local.date()):
        return True
    m = local.hour * 60 + local.minute + local.second / 60
    return any(_in_window(m, w) for w in windows(s))


def raw_price_at(ts: float, s: dict, tz, holiday=None) -> float | None:
    """The tariff's price at ts on the entered basis (before inputs.effective_price); None for dynamic."""
    k = kind(s)
    if k == "fixed":
        return float(s["tariff_price"])
    if k == "two_rate":
        local = datetime.fromtimestamp(ts, tz)
        return float(s["tariff_offpeak_price"] if offpeak_at(local, s, holiday) else s["tariff_price"])
    return None


def prices(s: dict, tz, start: float, end: float, holiday=None) -> list[tuple[float, float, float]]:
    """[(start, end, price)] in SLOT_S slots from `start` (floored to a slot) to `end`, on the entered basis, like
    inputs.parse_prices gives for a price sensor. Each slot takes its local time at its start, so the off-peak hours
    stay on the clock across a DST change (the 23 h and 25 h days have 92 and 100 slots). [] for dynamic."""
    if is_dynamic(s):
        return []
    out = []
    t = math.floor(start / SLOT_S) * SLOT_S
    while t < end:
        out.append((float(t), float(t + SLOT_S), raw_price_at(t, s, tz, holiday)))
        t += SLOT_S
    return out


# ---------------------------------------------------------------- public holidays (two_rate, tariff_offpeak_holidays)
def _easter(y: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = (h + l_ - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def nl_holidays(y: int) -> set[date]:
    """The Dutch public holidays on which the network operators count off-peak (dal) all day: New Year, Easter
    Monday, King's Day (26 April when the 27th is a Sunday), Ascension, Whit Monday, Christmas and Boxing Day.
    (Good Friday, Easter and Whit Sunday fall in the weekend or are not national days off.)"""
    e = _easter(y)
    king = date(y, 4, 27) if date(y, 4, 27).weekday() != 6 else date(y, 4, 26)
    return {date(y, 1, 1), e + timedelta(days=1), king, e + timedelta(days=39), e + timedelta(days=50),
            date(y, 12, 25), date(y, 12, 26)}


def holiday_checker(country: str | None):
    """date → bool for the country's public holidays: the `holidays` package when Home Assistant has it (it comes with
    the Workday and Holiday integrations), else a built-in list for NL; None when neither knows the country."""
    country = (country or "").upper() or None
    if country:
        try:
            import holidays as _hol  # noqa: PLC0415 - optional
            cal = _hol.country_holidays(country)
            return lambda d: d in cal
        except Exception:  # noqa: BLE001 - not installed or the country unknown to it
            pass
    if country in (None, "NL"):
        cache: dict[int, set] = {}

        def is_nl(d: date) -> bool:
            if d.year not in cache:
                cache[d.year] = nl_holidays(d.year)
            return d in cache[d.year]
        return is_nl
    _LOGGER.info("Tariff: no public-holiday calendar for %s (the `holidays` package is not installed): weekends only",
                 country)
    return None


# ---------------------------------------------------------------- the settings in the config entry
def entry_values(options, defaults: dict) -> dict:
    """The tariff settings from entry.options["settings"] (valid values), else `defaults` (the settings.yaml
    defaults). An install from before the tariff has none: dynamic."""
    stored = dict(((options or {}).get(OPT_SETTINGS) or {}))
    out = {}
    for k in KEYS:
        v = check(k, stored.get(k))
        out[k] = defaults[k] if v is None else v
    return out


def check(key: str, value):
    """A tariff setting's value as stored, or None when it is not valid for the key."""
    if value is None:
        return None
    if key == "tariff":
        return value if value in KINDS else None
    if key in TIME_KEYS:
        m = _minutes(value)
        return None if m is None else f"{int(m // 60):02d}:{int(m % 60):02d}"
    if key in SWITCH_KEYS:
        if isinstance(value, bool):
            return value
        return {"on": True, "true": True, "off": False, "false": False}.get(str(value).lower())
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    lo, hi = PRICE_RANGE
    return min(hi, max(lo, v)) if math.isfinite(v) else None


def missing_sources(required: list, merged: dict, s: dict) -> list[str]:
    """The required sources not found; the price sensor only for dynamic prices that come from one."""
    return [k for k in required if not merged.get(k) and (needs_sensor(s) or k != "price")]


def describe(s: dict, all_in=None) -> str:
    """One line for the plan status and the panel: e.g. 'fixed tariff 0.30 €/kWh' (all-in when all_in is given)."""
    f = all_in or (lambda v: v)
    k = kind(s)
    if k == "fixed":
        return f"fixed tariff {f(float(s['tariff_price'])):.4g} €/kWh"
    if k == "two_rate":
        ws = ", ".join(f"{int(a // 60):02d}:{int(a % 60):02d}-{int(b // 60):02d}:{int(b % 60):02d}"
                       for a, b in windows(s))
        extra = (" and weekends" if s.get("tariff_offpeak_weekend") else "") + \
                (" and public holidays" if s.get("tariff_offpeak_holidays") else "")
        return (f"two-rate tariff {f(float(s['tariff_price'])):.4g} / off-peak "
                f"{f(float(s['tariff_offpeak_price'])):.4g}"
                f" €/kWh ({ws or 'no hours'}{extra})")
    return "dynamic tariff"


def panel_info(s: dict, all_in, tz, holiday, start: float, end: float) -> dict:
    """What the panel needs to price any past or planned hour without a price sensor: the kind, the all-in prices,
    the windows (minutes), and the public holidays between start and end (ISO dates)."""
    k = kind(s)
    out = {"kind": k, "text": describe(s, all_in)}
    if k == DYNAMIC:
        return out
    out.update(price=all_in(float(s["tariff_price"])), offpeak=all_in(float(s["tariff_offpeak_price"])),
               windows=[list(w) for w in windows(s)] if k == "two_rate" else [],
               weekend=bool(s.get("tariff_offpeak_weekend")) and k == "two_rate", holidays=[])
    if k == "two_rate" and s.get("tariff_offpeak_holidays") and holiday is not None:
        d0 = datetime.fromtimestamp(start, tz).date()
        d1 = datetime.fromtimestamp(end, tz).date()
        d, days = d0, []
        while d <= d1:
            if holiday(d):
                days.append(d.isoformat())
            d += timedelta(days=1)
        out["holidays"] = days
    return out


def gas_heat_price(s: dict) -> float:
    """The price of a kWh of heat from the gas boiler: the gas price over what a m³ gives through the boiler."""
    return float(s["hybrid_gas_price"]) / max(0.1, float(s["hybrid_gas_kwh_m3"])
                                              * float(s["hybrid_boiler_eff"]) / 100.0)
