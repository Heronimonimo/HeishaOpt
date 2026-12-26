"""Power limit schedules: Home Assistant `schedule` helpers, each with a kW limit, that lower the power limit while
they are on (e.g. schedule.cooking_hours → 1.5 kW: more room for the cooker in those hours). Pure logic; the
coordinator reads the helpers (plan/replan.Planner).

Linked in the options flow (*Power limit schedules*) and stored in the options as a list ``[{entity_id, kw}]``.

* **Plan**: each plan step's limit is the lowest of *Power limit for the plan* (when > 0) and every linked schedule
  that is on at any moment of the step (a schedule block that starts or ends inside a 15-minute step limits the whole
  step: the plan cannot switch within a step).
* **Live**: the lowest of *Power limit now*, *Power limit for the plan* and every linked schedule that is on now (its
  state).

Where the future on/off comes from (HA 2026.11): the service ``schedule.get_schedule`` (response only, since HA
2025.2) returns a helper's weekly blocks, ``{entity_id: {"monday": [{"from", "to", ...}], ...}}``, for helpers made in
the UI and in YAML alike; ``from``/``to`` are ``datetime.time`` in-process (``"HH:MM:SS"`` over the websocket) and the
end of the day is ``time.max`` (``"24:00:00"`` in storage). That is the public, stable way: the websocket
``schedule/list`` lists only UI helpers, and the entity's ``_config`` is private. When the blocks cannot be read
(an older HA, a service error) the helper's state holds until its ``next_event`` attribute and the opposite state
after it (``"fallback"``): the only switch moment it publishes. A helper that is missing or unavailable is ignored,
with a note in the sensor attributes (no repair issue)."""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta, tzinfo

from ..models.units import DAY_S

OPT_KEY = "power_schedules"           # options: [{entity_id, kw}]
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_links(raw) -> list[dict]:
    """The options' list as [{"entity_id", "kw"}]: entries without a schedule entity or with a limit ≤ 0 are dropped,
    the same helper twice keeps its lowest limit."""
    out: dict[str, float] = {}
    for e in raw or ():
        if not isinstance(e, dict):
            continue
        eid = str(e.get("entity_id") or "").strip()
        try:
            kw = float(e.get("kw"))
        except (TypeError, ValueError):
            continue
        if not eid.startswith("schedule.") or not kw > 0:
            continue
        out[eid] = min(kw, out.get(eid, kw))
    return [{"entity_id": k, "kw": v} for k, v in out.items()]


def _sec(v, end: bool = False) -> float | None:
    """Seconds into the day of a block edge: a time, or "HH:MM[:SS]"; time.max / "24:00" is the day's end."""
    if isinstance(v, dtime):
        if v == dtime.max:
            return DAY_S
        return v.hour * 3600.0 + v.minute * 60.0 + v.second + v.microsecond / 1e6
    if isinstance(v, str):
        try:
            parts = [float(x) for x in v.strip().split(":")]
        except ValueError:
            return None
        if not 2 <= len(parts) <= 3:
            return None
        s = parts[0] * 3600.0 + parts[1] * 60.0 + (parts[2] if len(parts) == 3 else 0.0)
        return min(DAY_S, s) if s >= 0 else None
    return None


def parse_week(conf) -> dict[int, list[tuple[float, float]]] | None:
    """A helper's weekly blocks (one entity's part of the get_schedule response) as {weekday 0 = Monday: [(from s,
    to s), ...]}; None when it is not a schedule's configuration (then the fallback holds)."""
    if not isinstance(conf, dict) or not any(d in conf for d in WEEKDAYS):
        return None
    week: dict[int, list[tuple[float, float]]] = {}
    for i, d in enumerate(WEEKDAYS):
        blocks = []
        for b in conf.get(d) or ():
            if not isinstance(b, dict):
                continue
            a, z = _sec(b.get("from")), _sec(b.get("to"), True)
            if a is None or z is None:
                continue
            if z <= a and z == 0.0:            # "to 00:00" written for the end of the day
                z = DAY_S
            if z > a:
                blocks.append((a, z))
        week[i] = sorted(blocks)
    return week


def week_overlaps(week: dict[int, list[tuple[float, float]]], t0: float, t1: float, tz: tzinfo) -> bool:
    """Whether a block of the weekly schedule overlaps [t0, t1) (unix seconds), in the local time zone tz (the
    schedule's times are local, so DST is followed)."""
    if t1 <= t0:
        return False
    day = datetime.fromtimestamp(t0, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    while day.timestamp() < t1:
        wd = day.weekday()
        for a, z in week.get(wd, ()):
            # the block in absolute time (local wall clock of this day; across a DST change the wall clock rules)
            bs = (day + timedelta(seconds=a)).timestamp()
            be = (day + timedelta(seconds=z)).timestamp() if z < DAY_S else \
                (day + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            if bs < t1 and be > t0:
                return True
        day = (day + timedelta(days=1, hours=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    return False


def fallback_overlaps(on_now: bool, next_event: float | None, t0: float, t1: float) -> bool:
    """Without the weekly blocks: the state now holds until next_event, the opposite after it (None: it holds)."""
    if next_event is None:
        return on_now and t1 > t0
    if on_now:
        return t0 < next_event and t1 > t0
    return t1 > next_event and t1 > t0


def link_on(link: dict, t0: float, t1: float, tz: tzinfo) -> bool:
    """A resolved link ({"week" | None, "on", "next_event", "ok"}) is on at any moment of [t0, t1)."""
    if not link.get("ok"):
        return False
    if link.get("week") is not None:
        return week_overlaps(link["week"], t0, t1, tz)
    return fallback_overlaps(bool(link.get("on")), link.get("next_event"), t0, t1)


def step_limits(step_ts: list[float], dt_s: float, plan_kw: float, links: list[dict],
                tz: tzinfo) -> list[tuple[float | None, list[str]]]:
    """Per step: (the limit in kW, None: none; the names of what sets it: "plan" and/or schedule entity ids that are
    on in the step and as low as the limit)."""
    out = []
    for ts in step_ts:
        cand = [("plan", plan_kw)] if plan_kw and plan_kw > 0 else []
        cand += [(lk["entity_id"], float(lk["kw"])) for lk in links if link_on(lk, ts, ts + dt_s, tz)]
        if not cand:
            out.append((None, []))
            continue
        lim = min(v for _, v in cand)
        out.append((lim, [n for n, v in cand if v <= lim + 1e-9]))
    return out


def resolve_link(link: dict, state, week_conf=None, now: float | None = None) -> dict:
    """One link with what HA says about its helper: state (a State or None), its get_schedule part (or None).
    → {"entity_id", "kw", "ok", "on", "next_event" (unix s), "week", "blocks_from" ("schedule" | "fallback"),
    "note"}."""
    out = {"entity_id": link["entity_id"], "kw": link["kw"], "ok": False, "on": False, "next_event": None,
           "week": None, "blocks_from": None, "note": None}
    s = None if state is None else str(getattr(state, "state", "")).lower()
    if state is None:
        out["note"] = "not found: ignored"
        return out
    if s not in ("on", "off"):
        out["note"] = f"{s or 'unknown'}: ignored"
        return out
    out.update(ok=True, on=s == "on")
    ne = (getattr(state, "attributes", None) or {}).get("next_event")
    if isinstance(ne, datetime):
        out["next_event"] = ne.timestamp()
    elif isinstance(ne, str):
        try:
            out["next_event"] = datetime.fromisoformat(ne).timestamp()
        except ValueError:
            pass
    week = parse_week(week_conf)
    if week is not None:
        out["week"], out["blocks_from"] = week, "schedule"
    else:
        out["blocks_from"] = "fallback"
        out["note"] = "weekly blocks not readable: its state until next_event, the opposite after it"
    if now is not None and out["next_event"] is not None and out["next_event"] < now:
        out["next_event"] = None
    return out
