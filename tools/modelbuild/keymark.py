"""HP KEYMARK data (EN 14825 part-load bins) per Model, fetched at build time into the cache (never committed).
Placeholder until the source and its terms are settled: points() raises, so the model build reports Keymark as not
available."""
from __future__ import annotations


def points(models, cache: str) -> list[dict]:
    raise NotImplementedError('HP KEYMARK fetch not set up yet')
