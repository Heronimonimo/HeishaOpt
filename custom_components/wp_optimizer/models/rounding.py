"""The one rounding rule: every value HeishaOpt shows or stores is rounded by its kind of quantity, with the decimals
of settings.yaml `rounding` (temperature, power_kw, frequency_hz, ...). Pure Python."""
from __future__ import annotations

from ..config import CFG

DIGITS: dict[str, int] = {k: int(v) for k, v in CFG["rounding"].items()}


def rnd(value: float | None, kind: str) -> float | None:
    """value rounded to the decimals of its kind; None stays None. An unknown kind is an error (KeyError)."""
    return None if value is None else round(value, DIGITS[kind])
