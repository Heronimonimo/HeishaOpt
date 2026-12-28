"""A damaged part of the Recorder database (issue #8): the statistics read falls back to one sensor at a time, a
sensor whose older statistics cannot be read shortens the whole result to where every sensor reads (a missing
boiler activity is never taken as off), no readable stretch at all stops with a clear RecorderUnreadable, and an
error that is not a database error is still raised."""
import asyncio, importlib, os, sqlite3, sys
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T                    # stand-in HA, the package as "wpo"  # noqa: F401
RC = importlib.import_module("wpo.history.recorder")
CO = importlib.import_module("wpo.const")
rec = sys.modules["homeassistant.components.recorder"]
stats = sys.modules["homeassistant.components.recorder.statistics"]


class Rec:
    async def async_add_executor_job(self, fn, *a):
        return fn(*a)


class Hass(Rec):
    class states:
        @staticmethod
        def get(_eid):
            return None


rec.get_instance = lambda hass: Rec()
END = datetime(2026, 12, 17, tzinfo=timezone.utc)
START = END - timedelta(days=40)
BAD_BEFORE = END - timedelta(days=12)        # sensor.boiler's statistics before this cannot be read
calls = []


def fake(mode):
    def during(hass, start, end, ids, period, units, types):
        calls.append((start, sorted(ids)))
        if mode == "other":
            raise ValueError("not a database problem")
        if "sensor.boiler" in ids and (mode == "all" or (mode == "old" and start < BAD_BEFORE)):
            raise sqlite3.DatabaseError("database disk image is malformed")
        out = {}
        for eid in ids:
            t, rows = start, []
            while t < end:
                rows.append({"start": t, "mean": 21.0, "max": 1.0 if eid == "sensor.boiler" else 21.0})
                t += timedelta(hours=1)
            out[eid] = rows
        return out
    return during


SRC = {CO.SRC_ROOM: "sensor.room", CO.SRC_BOILER_ACTIVE: "sensor.boiler"}
KEYS = {CO.SRC_ROOM, CO.SRC_BOILER_ACTIVE}
run = lambda coro: asyncio.new_event_loop().run_until_complete(coro)

# 1. a healthy database: one read, the whole window
stats.statistics_during_period = fake("ok")
calls.clear(); rep = []
rows, missing = run(RC.read_rows(Hass(), SRC, KEYS, START, END, "hour", rep))
assert len(calls) == 1 and rep == [] and missing == [] and len(rows) == 40 * 24, (len(calls), rep, len(rows))

# 2. sensor.boiler unreadable before BAD_BEFORE: each sensor on its own, the boiler over shorter recent stretches,
#    and every row from before its readable start dropped (not kept with the boiler's activity missing)
stats.statistics_during_period = fake("old")
calls.clear(); rep = []
rows, _ = run(RC.read_rows(Hass(), SRC, KEYS, START, END, "hour", rep))
assert [x["entity"] for x in rep] == ["sensor.boiler"], rep
since = rep[0]["readable_from"]
assert BAD_BEFORE <= since < END and "malformed" in rep[0]["error"], rep
assert rows and all(r["ts"] >= since.timestamp() for r in rows), rows[0]
assert all(r["room"] is not None and r["bact"] is not None for r in rows)        # both sensors in every row kept
note = RC.unreadable_note(rep)
assert "sensor.boiler" in note and "repair" in note and since.strftime("%Y-%m-%d") in note, note
assert RC.unreadable_note([]) == ""

# 3. no readable stretch at all: a clear error naming the sensor and the window (the fit keeps the last model)
stats.statistics_during_period = fake("all")
try:
    run(RC.read_rows(Hass(), SRC, KEYS, START, END, "hour", []))
    raise AssertionError("expected RecorderUnreadable")
except RC.RecorderUnreadable as err:
    msg = str(err)
    assert err.entity_id == "sensor.boiler" and "sensor.boiler" in msg and "repair" in msg and "malformed" in msg, msg
    assert START.strftime("%Y-%m-%d") in msg and END.strftime("%Y-%m-%d") in msg, msg

# 4. not a database error: raised as it is (no fallback hiding a programming error)
stats.statistics_during_period = fake("other")
try:
    run(RC.read_rows(Hass(), SRC, KEYS, START, END, "hour", []))
    raise AssertionError("expected ValueError")
except ValueError:
    pass

# 5. SQLAlchemy's wrapper around sqlite3 counts as a database error too
class DatabaseError(Exception):
    pass
w = DatabaseError("(sqlite3.DatabaseError) database disk image is malformed"); w.orig = sqlite3.DatabaseError("x")
assert RC._db_error(w) and RC._db_error(sqlite3.DatabaseError("x")) and not RC._db_error(ValueError("x"))

stats.statistics_during_period = lambda *a, **k: {}
print("recorder unreadable ok")
