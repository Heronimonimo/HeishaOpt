"""Day-ahead price forecast (stroomvoorspeller.nl, NL) to extend the plan past the last known price."""
from __future__ import annotations

import statistics

from .config import CFG
from .inputs import _ts

URL = "https://stroomvoorspeller.nl/data/forecast.json"
MIN_OVERLAP = CFG["forecast"]["price_min_overlap"]   # hours with both a known and a forecast price needed to correct the level


def parse(data: dict) -> list[tuple[float, float, float]]:
    """forecast.json → sorted hourly [(start, end, €/kWh)] (spot price, excl. taxes)."""
    out = []
    for it in (data or {}).get("forecasts") or []:
        s, v = _ts(it.get("time")), it.get("predicted")
        if s is None or not isinstance(v, (int, float)):
            continue
        out.append((s, s + 3600, v / 1000.0 if str(data.get("unit", "EUR/MWh")).upper().endswith("MWH") else v))
    return sorted(out)


def extend(prices: list, fc: list) -> tuple[list, float, float]:
    """Known prices followed by forecast hours after the last known price.
    The forecast is shifted by the median difference with the known prices in the hours both cover,
    which also absorbs a price sensor that includes fixed costs. Returns (prices, known end, shift)."""
    if not prices:
        return prices, 0.0, 0.0
    known_end = max(e for _, e, _ in prices)
    diffs = []
    for s, e, v in fc:
        inside = [pv for ps, pe, pv in prices if ps < e and pe > s]
        if len(inside):
            diffs.append(sum(inside) / len(inside) - v)
    shift = statistics.median(diffs) if len(diffs) >= MIN_OVERLAP else 0.0
    extra = []
    for s, e, v in fc:
        if e <= known_end:
            continue
        extra.append((max(s, known_end), e, v + shift))
    return prices + extra, known_end, shift
