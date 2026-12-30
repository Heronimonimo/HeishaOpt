"""Price forecast to extend the plan past the last known price: EpexPredictor (github.com/b3nn0/EpexPredictor, open
source, a free public server without a key), about 7 days of day-ahead prices per quarter hour for 13 price zones. Its
prices are in euros without taxes; for another currency the European Central Bank's daily reference rate converts
them."""
from __future__ import annotations

import math
import re

from ..config import CFG
from ..models.units import HOUR_S, PRICE_SLOT_S as SLOT_S

URL = "https://epexpredictor.batzill.com/prices_short"
RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
AUTO = "auto"
ZONES = tuple(z for z in CFG["settings_selects"]["price_zone"]["options"] if z != AUTO)
# the zone of a country with one; Denmark and Sweden have several, so there the zone must be chosen
COUNTRY_ZONE = {"NL": "nl", "DE": "de", "LU": "de", "AT": "at", "BE": "be", "FR": "fr", "ES": "es", "PT": "pt"}
SEVERAL_ZONES = ("DK", "SE")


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


def query(zone: str) -> dict:
    return {"region": zone.upper(), "unit": "EUR_PER_KWH"}


def parse(data: dict) -> list[tuple[float, float, float]]:
    """prices_short ({"s": [start], "t": [€/kWh]}) → sorted [(start, end, €/kWh)] per quarter hour, without taxes."""
    s, t = (data or {}).get("s"), (data or {}).get("t")
    if not isinstance(s, list) or not isinstance(t, list) or len(s) != len(t):
        return []
    ok = [(float(a), float(v)) for a, v in zip(s, t) if all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                            and math.isfinite(x) for x in (a, v))]
    return sorted((a, a + SLOT_S, v) for a, v in ok)


def parse_rates(xml: str) -> dict[str, float]:
    """The ECB's daily reference rates: {currency: units per euro}."""
    return {c: float(r) for c, r in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([0-9.]+)['\"]", xml or "")
            if float(r) > 0}


def _hourly(fc: list) -> list:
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
        fc = _hourly(fc)
    extra = [(max(s, known_end), e, to_known(v) if to_known else v) for s, e, v in fc if e > known_end]
    return prices + extra, known_end
