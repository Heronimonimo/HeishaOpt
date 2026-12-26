"""Heat-pump errors (step 8): HeishaMon's error topic (TOP44 main/Error, "H62", "F12" or "No error"; through the
HeishaMon integration's error sensor) watched for new codes; shown at the top of the panel and as a repair issue
with the code, its meaning from the service manuals (error_codes.yaml: one list for every Series) and when it was
first and last seen.
 TOP44 is the heat pump's *last* error: it keeps the code after the error is gone. So a code counts as new when the
reading changes to it while HeishaOpt watches (or differs from the last one stored before a restart); a code already
there at the very first start is kept in the history as "present at the first start", without a banner. A new code shows
for SHOW_H hours after it was first seen, or until HeishaMon reports "No error" again (cleared, #45). HeishaOpt never
acts on an error (no steering changes)."""
from __future__ import annotations

import logging
import os
import re
import time as _time

from ..config import CFG, load as _load
from ..ha.states import iso_time

_LOGGER = logging.getLogger(__name__)

SHOW_H = CFG["errors"]["show_h"]          # a new error shows this long in the panel and as a repair issue
KEEP = CFG["errors"]["keep"]              # errors kept in the history (newest last)
_CODE = re.compile(r"^\s*([HF])\s*([0-9A-F]{2})\s*$", re.IGNORECASE)
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "error_codes.yaml")


def _read(path: str = PATH) -> dict:
    try:
        return _load(path) if os.path.exists(path) else {}
    except Exception as err:  # noqa: BLE001 - the meanings are optional; the code still shows
        _LOGGER.warning("Error-code table not read: %s", err)
        return {}


TABLE = _read()                           # read at import (no file I/O in the event loop)


def parse(reading) -> str | None:
    """The error code of a TOP44 reading ('H62'), None for no error (also H00) or an unknown state."""
    m = _CODE.match(str(reading or ""))
    if not m:
        return None
    code = f"{m.group(1).upper()}{m.group(2).upper()}"
    return None if code == "H00" else code


def meaning(code: str, table: dict | None = None) -> dict:
    """{meaning, source} for a code: one list for every Series (the meanings are the same in all the manuals)."""
    t = TABLE if table is None else table
    text = (t.get("codes") or {}).get(code)
    return {"meaning": text or "not in the service manuals' error table", "source": t.get("source")}


class ErrorWatch:
    """The codes seen and since when. history: [{code, first_seen, last_seen, new}], newest last."""

    def __init__(self) -> None:
        self.history: list[dict] = []
        self.reading: str | None = None          # the code HeishaMon reports now (None: no error)
        self._watched = False                    # a reading seen since this start

    def to_dict(self) -> dict:
        return {"history": self.history[-KEEP:]}

    def load(self, d) -> None:
        if isinstance(d, dict) and isinstance(d.get("history"), list):
            self.history = [h for h in d["history"] if isinstance(h, dict) and h.get("code")][-KEEP:]

    def update(self, reading, now: float) -> bool:
        """A new TOP44 reading; True when it is a new error (to show). An unknown state is ignored."""
        s = str(reading or "").strip().lower()
        if s in ("", "unknown", "unavailable", "none"):
            return False
        code = parse(reading)
        first = not self._watched
        self._watched = True
        prev, self.reading = self.reading, code
        last = self.history[-1] if self.history else None
        if code is None:
            if last is not None and not last.get("cleared"):
                last["cleared"] = now                            # HeishaMon reports no error again: the banner goes
            return False
        if first:
            if last is not None and last["code"] == code and not last.get("cleared"):
                last["last_seen"] = now                          # the same as before the restart
                return False
            new = last is not None                               # a different code than stored: it came meanwhile
            self.history.append({"code": code, "first_seen": now, "last_seen": now, "new": new})
            self.history = self.history[-KEEP:]
            return new
        if code == prev and last is not None and last["code"] == code and not last.get("cleared"):
            last["last_seen"] = now
            return False
        self.history.append({"code": code, "first_seen": now, "last_seen": now, "new": True})
        self.history = self.history[-KEEP:]
        return True

    def touch(self, now: float) -> None:
        """Still reported now: its last seen moves on."""
        if self.reading and self.history and self.history[-1]["code"] == self.reading:
            self.history[-1]["last_seen"] = now

    def showing(self, now: float) -> dict | None:
        """The error to show (a new one first seen within SHOW_H hours and not cleared since), or None."""
        h = self.history[-1] if self.history else None
        if h and h.get("new") and not h.get("cleared") and now - float(h.get("first_seen", 0)) < SHOW_H * 3600:
            return h
        return None




class HeatPumpErrors:
    """The coordinator's part for heat-pump errors (architecture #2: an owned part, no mixin): the error sensor's
    reading, the repair issue, the sensor's state and attributes. Its state: the ErrorWatch and the issue shown."""

    def __init__(self, hass, sources) -> None:
        self.hass = hass
        self._sources = sources                    # () -> the coordinator's sources {key: entity_id}
        self.watch = ErrorWatch()
        self._issue: str | None = None

    def to_dict(self) -> dict:
        return self.watch.to_dict()

    def load(self, d) -> None:
        self.watch.load(d)

    def touch(self, now: float) -> None:
        """The daily housekeeping: the watch's ages, then the repair issue."""
        self.watch.touch(now)
        self.issue(now)

    def read(self, now: float | None = None) -> bool:
        """Read the error sensor; True when a new error appeared."""
        from ..const import SRC_ERROR
        eid = (self._sources() or {}).get(SRC_ERROR)
        st = self.hass.states.get(eid) if eid else None
        if st is None:
            return False
        now = _time.time() if now is None else now
        new = self.watch.update(st.state, now)
        if new:
            code = self.watch.history[-1]["code"]
            m = meaning(code)
            _LOGGER.warning("Heat pump error %s: %s (source: %s)", code, m["meaning"], m["source"])
        self.issue(now)
        return new

    def issue(self, now: float) -> None:
        """The repair issue while an error shows; deleted when the show time is over."""
        from homeassistant.helpers import issue_registry as ir
        from ..const import DOMAIN
        h = self.watch.showing(now)
        key = f"{h['code']}@{h['first_seen']}" if h else None
        if key == self._issue:
            return
        self._issue = key
        if h is None:
            ir.async_delete_issue(self.hass, DOMAIN, "heat_pump_error")
            return
        m = meaning(h["code"])
        from homeassistant.util import dt as dt_util
        since = dt_util.as_local(dt_util.utc_from_timestamp(h["first_seen"]))
        ir.async_create_issue(self.hass, DOMAIN, "heat_pump_error", is_fixable=False, is_persistent=False,
                              severity=ir.IssueSeverity.ERROR, translation_key="heat_pump_error",
                              translation_placeholders={"code": h["code"], "meaning": m["meaning"],
                                                        "source": m["source"] or "unknown",
                                                        "first_seen": f"{since:%Y-%m-%d %H:%M}"})

    def state(self, now: float | None = None) -> str:
        now = _time.time() if now is None else now
        h = self.watch.showing(now)
        return h["code"] if h else "ok"

    def attrs(self, now: float | None = None) -> dict:
        now = _time.time() if now is None else now
        h = self.watch.showing(now)
        out = {"reported": self.watch.reading or "no error", "show_h": SHOW_H}
        if h is not None:
            m = meaning(h["code"])
            out.update(code=h["code"], meaning=m["meaning"], source=m["source"],
                       first_seen=iso_time(h["first_seen"]), last_seen=iso_time(h["last_seen"]))
        out["history"] = [{"code": e["code"], "meaning": meaning(e["code"])["meaning"],
                           "first_seen": iso_time(e["first_seen"]), "last_seen": iso_time(e["last_seen"]),
                           "seen": "appeared" if e.get("new") else "present at the first start",
                           **({"cleared": iso_time(e["cleared"])} if e.get("cleared") else {})}
                          for e in reversed(self.watch.history)]
        return out
