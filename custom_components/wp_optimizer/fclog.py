"""Forecast log: a snapshot of the weather forecast next to the measured weather, about once an hour, so that
how the forecast's error grows with lead time can be fitted later (a correction from the latest measurement
that fades with lead time). One JSON line per snapshot in <config>/wp_optimizer/forecast_log_<entry id>.jsonl,
kept for KEEP_DAYS days. Local only: nothing is sent anywhere.

A line: {"t": unix s, "source": forecast source setting, "fallback": why another source was used or null,
"measured": {"temp", "wind", "wind_unit", "irr", "rh"} (the outdoor sources now, raw),
"current": [temperature, wind km/h, irradiance, rh] (the forecast provider's current values),
"fc": [[unix s, temperature, wind km/h, irradiance, rh], ...] (from an hour back to LEAD_H ahead)}."""
from __future__ import annotations

import json
import os

from .config import CFG

_C = CFG["forecast"]
EVERY_S = _C["log_every_min"] * 60       # a snapshot at most this often
KEEP_DAYS = _C["log_keep_days"]          # lines older than this are dropped (once a day)
LEAD_H = _C["log_lead_h"]                # forecast hours kept per snapshot


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def snapshot(now: float, source: str | None, fallback: str | None, fc: list, current, measured: dict) -> dict:
    end = now + LEAD_H * 3600
    return {"t": round(now), "source": source, "fallback": fallback,
            "measured": {k: (_r(v) if isinstance(v, (int, float)) else v) for k, v in measured.items()},
            "current": None if current is None else [_r(v) for v in current],
            "fc": [[round(x[0])] + [_r(v) for v in (list(x[1:5]) + [None] * 4)[:4]]
                   for x in fc or [] if now - 3600 <= x[0] <= end]}


def write(path: str, line: dict, prune: bool) -> None:
    """Append a line (in the executor); with prune, first drop the lines older than KEEP_DAYS."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if prune and os.path.exists(path):
        cut = line["t"] - KEEP_DAYS * 86400
        keep = []
        with open(path, encoding="utf-8") as f:
            for raw in f:
                try:
                    if json.loads(raw)["t"] >= cut:
                        keep.append(raw)
                except (ValueError, KeyError, TypeError):
                    continue                       # a damaged line (e.g. cut off by a power loss) is dropped
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(keep)
        os.replace(tmp, path)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, separators=(",", ":")) + "\n")
