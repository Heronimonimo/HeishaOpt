"""What the integration is busy with (fit, plan, pump calibration): shown at once on a button press, and used to
refuse a second press while the first still runs (issue #6)."""
from __future__ import annotations

import time as _time

from homeassistant.util import dt as dt_util
from ..models.rounding import rnd


def _iso(ts: float | None) -> str | None:
    return None if ts is None else dt_util.as_local(dt_util.utc_from_timestamp(ts)).isoformat(timespec="seconds")


class Activity:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}

    def start(self, key: str) -> None:
        j = self.jobs.setdefault(key, {})
        j.update(state="running", started=_time.time())

    def queue(self, key: str) -> None:
        self.jobs.setdefault(key, {})["queued"] = True

    def end(self, key: str, result: str | None) -> None:
        j = self.jobs.setdefault(key, {})
        t0 = j.get("started")
        j.update(state="idle", finished=_time.time(), queued=False,
                 duration_s=None if t0 is None else rnd(_time.time() - t0, "duration"), result=(result or "")[:240])

    def running(self, key: str) -> bool:
        return self.jobs.get(key, {}).get("state") == "running"

    def since(self, key: str) -> str:
        t0 = self.jobs.get(key, {}).get("started")
        return "?" if t0 is None else dt_util.as_local(dt_util.utc_from_timestamp(t0)).strftime("%H:%M")

    def info(self, key: str) -> dict:
        j = self.jobs.get(key, {})
        return {"state": j.get("state", "idle"), "queued": bool(j.get("queued")), "started": _iso(j.get("started")),
                "finished": _iso(j.get("finished")), "duration_s": j.get("duration_s"), "result": j.get("result")}
