"""The day-ahead prices and their forecast from EpexPredictor (github.com/b3nn0/EpexPredictor, open source, a free
public server without a key): about 7 days per quarter hour for 13 price zones, the published prices as far as they are
known and its forecast after them. The dynamic tariff's prices (tariff.from_market), or what extends a price sensor past
its last known price. Its prices are in euros without taxes; for another currency the European Central Bank's daily
reference rate converts them."""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from ..config import CFG
from ..models.units import HOUR_S, PRICE_SLOT_S as SLOT_S

URL = "https://epexpredictor.batzill.com/prices"
RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
AUTO = "auto"
ZONES = tuple(z for z in CFG["settings_selects"]["price_zone"]["options"] if z != AUTO)
# the zone of a country with one; Denmark and Sweden have several, so there the zone must be chosen
COUNTRY_ZONE = {"NL": "nl", "DE": "de", "LU": "de", "AT": "at", "BE": "be", "FR": "fr", "ES": "es", "PT": "pt"}
SEVERAL_ZONES = ("DK", "SE")
AUCTION_H = 13        # local hour from which tomorrow's prices are published


def zone_for(setting: str | None, country: str | None, time_zone: str | None = None) -> str | None:
    """The price zone: the chosen one, with *auto* the one of Home Assistant's country (without a country the
    Netherlands by its time zone, as until b47); None: not known."""
    if setting in ZONES:
        return setting
    if country:
        return COUNTRY_ZONE.get(str(country).upper())
    return "nl" if time_zone == "Europe/Amsterdam" else None


def available(country: str | None, time_zone: str | None = None) -> bool:
    """EpexPredictor has prices for this country: the setup turns the forecast on there."""
    return zone_for(AUTO, country, time_zone) is not None or str(country).upper() in SEVERAL_ZONES


def query(zone: str, now: datetime) -> dict:
    """From yesterday's midnight on: whole hours, and yesterday's prices as published."""
    start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"region": zone.upper(), "unit": "EUR_PER_KWH", "startTs": start.isoformat()}


def _start(v) -> float | None:
    try:
        return datetime.fromisoformat(v).timestamp()
    except (TypeError, ValueError):
        return None


def parse(data: dict) -> tuple[list[tuple[float, float, float]], float]:
    """{"prices": [{"startsAt", "total"}], "knownUntil": the last published quarter's start} → (sorted [(start, end,
    €/kWh)] per quarter hour without taxes, the end of the published prices; 0: none known)."""
    data = data if isinstance(data, dict) else {}
    out = []
    for x in data.get("prices") or []:
        a, v = (_start(x.get("startsAt")), x.get("total")) if isinstance(x, dict) else (None, None)
        if a is not None and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out.append((a, a + SLOT_S, float(v)))
    known = _start(data.get("knownUntil"))
    return sorted(out), 0.0 if known is None else known + SLOT_S


def due(known_end: float, now: datetime) -> bool:
    """The auction's prices for tomorrow are out (from 13:00) but not in the prices fetched last."""
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return now.hour >= AUCTION_H and known_end <= midnight.timestamp()


def behind(known_end: float, now: datetime) -> bool:
    """The published prices are a day late: the server cannot be reached, or answers with old prices."""
    then = now - timedelta(days=1)                       # the day whose prices were out then: from 13:00 the next day
    out = (then + timedelta(days=then.hour >= AUCTION_H)).replace(hour=0, minute=0, second=0, microsecond=0)
    return known_end <= out.timestamp()


def newest_end(now: datetime) -> float:
    """The end of tomorrow: no prices are published past it."""
    return (now + timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def better(prices: list, known_end: float, kept: list, kept_known: float, now: float) -> bool:
    """These prices replace the kept ones: more published prices; or as many (or the kept published ones are used up)
    and reaching at least as far."""
    return known_end > kept_known or (prices[-1][1] >= kept[-1][1] and (known_end == kept_known or kept_known <= now))


def fill(prices: list, start: float, end: float, tz) -> list:
    """The prices with every quarter hour from start to end that has none estimated: the average of all the prices at
    that local hour of the day (over 85 days of real prices a week or more gave the best order of cheap and dear
    hours), so that there is always something to plan with."""
    have = {s for s, _, _ in prices}
    missing = [t for t in range(int(start // SLOT_S * SLOT_S), math.ceil(end), SLOT_S) if t not in have]
    if not prices or not missing:
        return prices
    hour, hours = lambda t: datetime.fromtimestamp(t, tz).hour, {}
    for s, _, v in prices:
        hours.setdefault(hour(s), []).append(v)
    mean = sum(v for _, _, v in prices) / len(prices)
    avg = {h: sum(v) / len(v) for h, v in hours.items()}
    return sorted(prices + [(float(t), float(t + SLOT_S), avg.get(hour(t), mean)) for t in missing])


def parse_rates(xml: str) -> dict[str, float]:
    """The ECB's daily reference rates: {currency: units per euro}."""
    return {c: float(r) for c, r in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([0-9.]+)['\"]", xml or "")
            if float(r) > 0}


def hourly(fc: list) -> list:
    """Per hour the average of its quarter hours."""
    hours: dict = {}
    for s, _, v in fc:
        hours.setdefault(s // HOUR_S * HOUR_S, []).append(v)
    return [(h, h + HOUR_S, sum(v) / len(v)) for h, v in sorted(hours.items())]


def extend(prices: list, fc: list, to_known=None) -> tuple[list, float]:
    """Known prices followed by the forecast after the last known price, per hour when the known prices are per hour.
    The forecast is an absolute spot price without taxes; `to_known` converts it to the basis of the known prices
    (another currency; with *Price already includes tax and VAT* plus markup and energy tax, times VAT).
    Returns (prices, known end)."""
    if not prices:
        return prices, 0.0
    known_end = max(e for _, e, _ in prices)
    if min(e - s for s, e, _ in prices) >= HOUR_S:
        fc = hourly(fc)
    extra = [(max(s, known_end), e, to_known(v) if to_known else v) for s, e, v in fc if e > known_end]
    return prices + extra, known_end
