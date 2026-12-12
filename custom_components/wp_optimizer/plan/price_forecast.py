"""Day-ahead price forecast (stroomvoorspeller.nl, NL) to extend the plan past the last known price."""
from __future__ import annotations

from .inputs import _ts

URL = "https://stroomvoorspeller.nl/data/forecast.json"


def parse(data: dict) -> list[tuple[float, float, float]]:
    """forecast.json → sorted hourly [(start, end, €/kWh)] (spot price, excl. taxes)."""
    out = []
    for it in (data or {}).get("forecasts") or []:
        s, v = _ts(it.get("time")), it.get("predicted")
        if s is None or not isinstance(v, (int, float)):
            continue
        out.append((s, s + 3600, v / 1000.0 if str(data.get("unit", "EUR/MWh")).upper().endswith("MWH") else v))
    return sorted(out)


def extend(prices: list, fc: list, to_known=None) -> tuple[list, float]:
    """Known prices followed by forecast hours after the last known price. The forecast is an absolute
    spot price without taxes, used as it is; `to_known` converts it to the basis of the known prices
    (with *Price already includes tax and VAT*: plus markup and energy tax, times VAT).
    Returns (prices, known end)."""
    if not prices:
        return prices, 0.0
    known_end = max(e for _, e, _ in prices)
    extra = [(max(s, known_end), e, to_known(v) if to_known else v) for s, e, v in fc if e > known_end]
    return prices + extra, known_end
