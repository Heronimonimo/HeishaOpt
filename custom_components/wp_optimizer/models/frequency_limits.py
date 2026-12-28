"""The Frequency limits of one Model (GLOSSARY: Frequency limits, Minimum stable frequency; ADR-0004, ADR-0011).

They come only from the Model catalogue, where the model build puts them complete (tools/modelbuild/catalogue.py: each
value a Verified limit or a Proposal; a Model with a gap is refused there). Nothing is learned on site: what the unit's
own history shows goes into the frequency report (heatpump/frequency_report.py), and a Model's limits change only with
an update.

* rows: per point of the Series' outdoor-temperature grid the minimum, the maximum and (null when unknown) the Minimum
  stable frequency. A reading between two points takes the warmer one's.
* steps: the maximum itself, a step function of the reading: [(reading up to and including, Hz), ...], the last one
  (None, Hz) for everything warmer. The heat pump switches between these few fixed maxima.

A reading is the unit's OWN outdoor reading, an alternative outdoor sensor included: the heat pump limits its frequency
by what it reads, not by the weather. min_hz() and max_hz() judge it as every plan limit (capacity.plan_reading).
Pure Python, no Home Assistant."""
from __future__ import annotations

from .capacity import plan_limit, plan_reading


class FrequencyLimits:
    """Made from the "frequency" part of a catalogue entry (of_entry)."""

    def __init__(self, rows: list[dict], max_steps: list[dict]) -> None:
        self.rows = rows
        self.steps = [(None if s["up_to_c"] is None else float(s["up_to_c"]), float(s["max_hz"])) for s in max_steps]
        # (lowest, highest) compressor frequency
        self.range = float(min(r["min_hz"] for r in rows)), max(hz for _up, hz in self.steps)

    def min_hz(self, reading: float | None) -> float:
        """The Minimum stable frequency at the reading, else the minimum there; without a reading the lowest of all."""
        stable = [(r["outdoor_c"], r["min_stable_hz"]) for r in self.rows if r.get("min_stable_hz")]
        points = stable or [(r["outdoor_c"], r["min_hz"]) for r in self.rows]
        at = plan_reading(reading)
        if at is None:
            return float(min(hz for _t, hz in points))
        return float(next((hz for t, hz in points if t >= at), points[-1][1]))

    def max_hz(self, reading: float | None) -> float | None:
        """The maximum frequency at the reading (None without one)."""
        return plan_limit(self.steps, reading)


def of_entry(entry: dict | None) -> FrequencyLimits | None:
    """A catalogue entry's Frequency limits; None for an unsupported Model."""
    known = (entry or {}).get("frequency")
    return FrequencyLimits(known["rows"], known["max_steps"]) if known else None
