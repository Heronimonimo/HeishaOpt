"""Other heat sources (models/other_heat.py): the coordinator's part. A part of WpoCoordinator (coordinator.py,
part.py).

* Live (sample_heat_sources, every live update): per source on / off and its heat now (measured: power × COP;
  learned: the fit's kW while on; after it went off its last heat fading out, otherheat.DECAY_H), logged per hour for
  the fit. The total goes with the heat pump's heat into the bias observer and the room filter, so the model-bias
  correction does not learn it as a bias (and the plan does not count it twice: once in the steps, once in the bias).
  A source that is on with its heat unknown (not measured, not learned yet) makes that window a gap for both.
* Plan (apply_other_heat): the heat now fades out over the plan from now (on) or from when it went off; no forecast
  of what people will do. Each step's mean goes into Step.q_other (heat straight into the room).
* Fit (other_heat_rows): each hourly row's {id: (on share, heat kW)} from the own hourly log, the recorder's state
  history for hours the log does not hold (otherheat.BACKFILL_DAYS). With a temperature sensor on it: from that sensor's
  long-term statistics, as a share of its heat when hot. Hours in which a source that was on now and then is not known
  are left out of the House model's fit ("other_unknown"): counted as off, its heat went into the house (#118).
* A source that heats only its own room (own_room; models/other_heat.py): while it does, `own_room` names it. Its heat
  stays out of the plan's steps; the live total is a gap for the bias observer and the room filter (the bias holds); the
  planner holds the building mass and starts from min(room, target) (plan/replan.py); the fit leaves those hours and its
  fade-out after them out."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
import time as _time

from ..models.other_heat import (BACKFILL_DAYS, DECAY_H, OPT_KEY, UNKNOWN_MIN_KNOWN_H, HeatSourceLog, heat_from_power,
                        heat_now, hourly_from_timeline, is_on, is_power, on_level, parse_sources,
                                 plan_heat, power_kw, power_level, row_values,
                        tail, temp_c, warm_learn, warm_share)
from ..config import CFG
from ..models.fit import heating_days
from ..models.rounding import rnd

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
PANEL_SLOTS = CFG["other_heat"]["panel_slots"]   # the panel draws the first this many sources' heat as their own series
UNKNOWN_HOLD_S = CFG["other_heat"]["unknown_hold_min"] * 60   # a source whose sensor drops out: as it was this long
# × DECAY_H: the hours after an own-room source the fit leaves out too
OWN_ROOM_FADE = CFG["other_heat"]["own_room_fade"]


class OtherHeat:
    """The coordinator's part for the Other heat sources (architecture #2: an owned part, no mixin): observed, not
    steered. Its state: the hourly log, what the fit learned, each source's state now and the total heat now."""

    def __init__(self, hass, entry, fit=lambda: None) -> None:
        self.hass, self.entry = hass, entry
        self._fit = fit                        # () -> the coordinator's last fit (its other_heat result), or None
        self.log = HeatSourceLog()             # hourly on time and heat per source (for the fit)
        # id → {"kw", "kw_sd", "scale", "scale_sd", "on_hours", "at"} (applied fit)
        self.learned: dict = {}
        self.now: dict = {}                    # id → {"on", "heat_kw", "how", "last_q", "off_since", "elec_kw"}
        self.kw: float | None = None           # the total heat now (sensor.wpo_other_heat)
        # id → what its temperature sensor told the last fit (otherheat.warm_learn)
        self.warm: dict = {}
        self.temps: dict = {}                  # id → {hour: °C}, its temperature sensor's past hours (rows)
        # power sensor (on-entity) → W, above which it says on (otherheat.power_level)
        self.level_w: dict = {}
        self.own_room: list[str] = []          # the names of the sources heating only their own room now

    def sources(self) -> list[dict]:
        return parse_sources((getattr(self.entry, "options", None) or {}).get(OPT_KEY))

    def fit_sources(self) -> list[dict]:
        """The sources for the House model's fit, with what their temperature sensors told (rows() first)."""
        return [{**s, "warm": self.warm.get(s["id"])} for s in self.sources()]

    def _temp(self, src: dict) -> float | None:
        """The source's temperature now (°C), when its on-entity is a temperature sensor."""
        st = self.hass.states.get(src["on_entity"])
        return None if st is None else temp_c(st.state, (st.attributes or {}).get("unit_of_measurement"))

    def _level(self, entity: str, unit: str | None, room: float | None, warm: dict | None = None) -> float | None:
        """Above which the source's own sensor says it is on: W for a power sensor, else °C next to the room."""
        return self.level_w.get(entity) if is_power(unit) else on_level(room, warm)

    def sample(self, now: float, t_out: float | None, room: float | None = None) -> float | None:
        """The Other heat sources' heat now (kW, into the room), logged per hour; None when one is on with its heat
        unknown; 0 without sources. None too while a source heats only its own room (own_room): the bias observer and
        the room filter skip that time."""
        srcs = self.sources()
        total: float | None = 0.0
        shown = 0.0
        own = []
        for src in srcs:
            sid = src["id"]
            st = self.hass.states.get(src["on_entity"])
            lr = self.learned.get(sid) or {}
            on = None if st is None else is_on(src["on_entity"], st.state, dict(st.attributes or {}), self._level(
                src["on_entity"], (st.attributes or {}).get("unit_of_measurement"), room, lr.get("warm")))
            prev, said = self.now.get(sid) or {}, on
            seen = now if on is not None else prev.get("seen")
            gone = st is None or st.state in ("unknown", "unavailable")
            # its switch dropped out for a while: as it was (with a temperature sensor its heat isn't known then)
            if gone and seen is not None and now - seen < UNKNOWN_HOLD_S and (src["own_room"] or not lr.get("warm")):
                on = prev.get("on")
            elec = None
            if src["power_entity"]:
                pst = self.hass.states.get(src["power_entity"])
                elec = None if pst is None else power_kw(pst.state, (pst.attributes or {}).get("unit_of_measurement"))
            t = self._temp(src)
            if t is None and on is not None:           # no temperature sensor (any more): on or off
                lr = {**lr, "warm": None}
            warm = lr.get("warm")
            q, how = heat_now(src, on, elec, t_out, lr, warm_share(t, room, warm) if warm else None)
            last_q, off_since = prev.get("last_q"), prev.get("off_since")
            if on:
                off_since = None
                if q is not None and q > 0:
                    last_q = q
            elif on is False and prev.get("on") and off_since is None:
                off_since = now
            if how == "off" and not warm and last_q and off_since is not None:   # what it still gives after it went off
                fade = last_q * math.exp(-(now - off_since) / (DECAY_H.get(src["kind"], 1.0) * 3600.0))
                if fade > 0.01:
                    q, how = fade, "fading"
            local = src["own_room"] and bool(on)
            if local:
                own.append(src["name"])
            self.now[sid] = {"on": on, "heat_kw": rnd(q, "power_kw"), "how": how, "seen": seen,
                                "last_q": last_q, "off_since": off_since, "elec_kw": elec, "own_room": local,
                             "warm": bool(warm)}
            self.log.sample(now, sid, said, heat_from_power(src["kind"], elec, t_out) if src["mode"] == "measured"
                            else None)
            shown = None if shown is None or q is None else shown + q
            if total is not None:
                total = None if q is None and not local else total + (q or 0.0)
        self.own_room = own
        self.kw = rnd(shown, "power_kw") if srcs else None
        return None if own else total

    def apply(self, steps: list, now: float | None = None) -> None:
        """Each plan step's Other heat (Step.q_other, kW): the heat now fading out from now (on) or from when it went
        off (otherheat.plan_heat; no forecast of use)."""
        srcs = self.sources()
        if not srcs or not steps:
            return
        now = _time.time() if now is None else now
        dt_s = steps[0].dt_h * 3600.0
        ts = [st.ts for st in steps]
        tot = [0.0] * len(steps)
        for src in srcs:
            h = self.now.get(src["id"]) or {}
            if h.get("own_room"):                  # heats only its own room: the plan heats the house as without it
                continue
            tau = DECAY_H.get(src["kind"], 1.0)
            if h.get("how") == "temperature":          # its heat now, fading as its sensor showed it cools
                q_ref, t_ref = h["heat_kw"] or 0.0, now
                tau = ((self.learned.get(src["id"]) or {}).get("warm") or {}).get("tau_h") or tau
            elif h.get("how") == "off" and h.get("warm"):
                continue                               # cold by its own sensor
            elif h.get("on") and h.get("heat_kw"):
                q_ref, t_ref = h["heat_kw"], now
            elif h.get("last_q") and h.get("off_since") is not None:
                q_ref, t_ref = h["last_q"], h["off_since"]
            else:
                continue
            for k, v in enumerate(plan_heat(q_ref, t_ref, tau, ts, dt_s)):
                tot[k] += v
        for st, v in zip(steps, tot):
            st.q_other = rnd(v, "power_kw") if v > 0.005 else 0.0

    async def history_columns(self, rows: list[dict]) -> dict:
        """The sources' past hours for the diagnostics file, in their order: "source_1" its share of the heat (None:
        not known), "source_1_c" its temperature sensor's reading. On copies: the fit's own state stays."""
        o = OtherHeat(self.hass, self.entry)
        o.log = self.log
        rr = [{"ts": r["ts"], "room": r.get("room"), "out": r.get("out"), "q": 0.0} for r in rows]
        await o.rows(rr)
        out = {}
        for i, s in enumerate(o.sources()):
            share = [((r.get("other") or {}).get(s["id"]) or (None,))[0] for r in rr]
            out[f"source_{i + 1}"] = [rnd(v, "ratio") for v in share]
            t = o.temps.get(s["id"])
            if t:
                out[f"source_{i + 1}_c"] = [None if (v := t.get(int(r["ts"]))) is None else rnd(v, "temperature")
                                            for r in rr]
        return {k: v for k, v in out.items() if any(x is not None for x in v)}

    def info(self) -> dict:
        """sensor.wpo_other_heat's attributes: per source its state, heat and what was learned; heat_1..3 and name_1..3
        for the panel's graph."""
        out: dict = {"sources": []}
        fit = self._fit()
        fitted = (getattr(fit, "other_heat", None) or {}) if fit else {}
        for i, src in enumerate(self.sources()):
            h = self.now.get(src["id"]) or {}
            lr = self.learned.get(src["id"]) or {}
            note = None
            if h.get("own_room"):
                note = "heats only its own room now: the plan leaves its heat out and heats the rest of the house"
            elif h.get("how") == "unknown" and h.get("on"):
                note = ("on, its heat not learned yet: the room model pauses its bias correction while it is on"
                        if src["mode"] == "learned" else "on, its power sensor unavailable")
            elif h.get("on") is None:
                note = f"{src['on_entity']} unavailable"
            out["sources"].append({
                "id": src["id"], "name": src["name"], "kind": src["kind"], "mode": src["mode"],
                "on_entity": src["on_entity"], "power_entity": src["power_entity"], "on": h.get("on"),
                "heat_kw": h.get("heat_kw"), "how": h.get("how"), "elec_kw": h.get("elec_kw"),
                "own_room": src["own_room"],
                                   "own_room_now": bool(h.get("own_room")),
                "learned_kw": lr.get("kw"), "by_temperature": bool(lr.get("warm")), "learned_kw_sd": lr.get("kw_sd"),
                                   "cop_scale": lr.get("scale"),
                "last_fit": fitted.get(src["id"]), "note": note})
            if i < PANEL_SLOTS:
                out[f"name_{i + 1}"] = src["name"]
                out[f"heat_{i + 1}"] = h.get("heat_kw")
        return out

    def learn(self, other: dict) -> None:
        """Apply fit: the learned kW (and airco scales) of the sources the fit could identify; others keep theirs."""
        for sid, r in (other or {}).items():
            if not r.get("identified") or (r.get("kw") is None and r.get("scale") is None):
                continue
            self.learned[sid] = {"kw": r.get("kw"), "kw_sd": r.get("kw_sd"), "scale": r.get("scale"),
                                    "scale_sd": r.get("scale_sd"), "on_hours": r.get("on_hours"),
                                 "warm": r.get("warm"), "at": _time.time()}

    def to_dict(self) -> dict:
        self.log.prune(_time.time())
        return {"log": self.log.to_dict(), "learned": self.learned, "level_w": self.level_w,
                "now": {k: {"last_q": v.get("last_q"), "off_since": v.get("off_since"), "on": v.get("on")}
                        for k, v in self.now.items()}}

    def load(self, data) -> None:
        if not isinstance(data, dict):
            return
        self.log = HeatSourceLog.from_dict(data.get("log"))
        if isinstance(data.get("learned"), dict):
            self.learned = data["learned"]
        if isinstance(data.get("level_w"), dict):
            self.level_w = data["level_w"]
        if isinstance(data.get("now"), dict):
            self.now = {k: dict(v) for k, v in data["now"].items() if isinstance(v, dict)}

    async def rows(self, rows: list[dict]) -> str:
        """Each hourly row's "other": {id: (on share, heat kW)} from the own log, else the recorder's state history.
        Returns a note for the fit message."""
        srcs = self.sources()
        if not srcs or not rows:
            return ""
        end = rows[-1]["ts"] + 3600.0
        start = max(rows[0]["ts"], _time.time() - BACKFILL_DAYS * 86400)
        room = {int(r["ts"]) // 3600: r["room"] for r in rows if r.get("room") is not None}
        temps = await self._sensor_history(srcs, rows[0]["ts"], end)
        back = await self._heat_source_history(srcs, start, end, room)
        return await self.hass.async_add_executor_job(self._rows_filled, rows, srcs, back, temps)

    async def _sensor_history(self, srcs: list[dict], start: float, end: float) -> dict:
        """{id: {hour: °C}}: the hourly means of the temperature sensors on sources whose heat is learned, from the
        long-term statistics ({}: none, or not readable: then on / off). Those of the power sensors give level_w."""
        units = {}
        for s in srcs:
            st = self.hass.states.get(s["on_entity"])
            unit = (getattr(st, "attributes", None) or {}).get("unit_of_measurement")
            if is_power(unit) or s["mode"] == "learned" and temp_c(0, unit) is not None:
                units[s["id"]] = (s["on_entity"], unit)
        if not units:
            return {}
        try:
            from .recorder import read_stats, start_ts
            stats = await read_stats(self.hass, datetime.fromtimestamp(start, timezone.utc),
                                     datetime.fromtimestamp(end, timezone.utc), {e for e, _u in units.values()}, "hour")
        except Exception as err:  # noqa: BLE001 - on / off then
            _LOGGER.warning("Other heat sources: statistics not read: %s", err)
            return {}
        out = {}
        for sid, (eid, unit) in units.items():
            if is_power(unit):
                self._learn_level(eid, [(power_kw(r.get("min"), unit), power_kw(r.get("mean"), unit))
                                         for r in stats.get(eid) or ()])
                continue
            t = {int(start_ts(r)): temp_c(r.get("mean"), unit) for r in stats.get(eid) or ()}
            out[sid] = {h: v for h, v in t.items() if v is not None}
        return out

    def _learn_level(self, entity: str, hours: list[tuple[float | None, float | None]]) -> None:
        """hours: [(its lowest, its mean kW), ...]."""
        w = power_level([(1000.0 * lo, 1000.0 * mean) for lo, mean in hours if lo is not None and mean is not None])
        if w is not None:                              # too little history: the level in use stays
            self.level_w[entity] = w

    def _rows_filled(self, rows: list[dict], srcs: list[dict], back: dict, temps: dict | None = None) -> str:
        """rows() on the history read (in the executor: up to 400 days of hours)."""
        self.temps = temps = temps or {}
        room = {int(r["ts"]): r["room"] for r in rows if r.get("room") is not None}
        self.warm = {s["id"]: None if s["own_room"] else warm_learn(temps.get(s["id"]) or {}, room) for s in srcs}
        was_on = {s["id"]: False for s in srcs}
        n = {s["id"]: 0 for s in srcs}
        own_n = {s["id"]: 0 for s in srcs}
        until = {s["id"]: -1.0 for s in srcs}      # own room: its hours and the fade-out after them are left out
        for r in rows:
            h, oth = int(r["ts"]), {}
            drop = False
            for s in srcs:
                b = self.log.hours.get(s["id"], {}).get(h)
                from_rec = b is None or b[1] < 1800
                if from_rec:
                    b = back.get(s["id"], {}).get(h)
                frac, q = row_values(b, s["kind"], r.get("out"), from_rec)
                t = temps.get(s["id"], {}).get(h)
                if self.warm[s["id"]]:                 # a temperature sensor: its share of the heat when hot
                    frac = warm_share(t, r.get("room"), self.warm[s["id"]])
                elif frac is None and t is not None:   # older hours: on by its hourly mean
                    level = on_level(r.get("room"))
                    frac = None if level is None else float(t > level)
                was_on[s["id"]] |= bool(frac)
                if s["own_room"] and frac:
                    until[s["id"]] = h + 3600.0 * (1 + OWN_ROOM_FADE * DECAY_H.get(s["kind"], 1.0))
                if s["own_room"] and h < until[s["id"]]:
                    drop = True
                    own_n[s["id"]] += 1
                    continue
                if frac is not None:
                    oth[s["id"]] = (frac, q)
                    n[s["id"]] += 1
            if drop:                               # like the boiler's hours (fit.drop_boiler_hours): no heat, left out
                r["q"] = None
                r.pop("other", None)
            elif oth:
                r["other"] = oth
        for s in srcs:
            if s["mode"] == "learned" and not self.warm[s["id"]] and not s["own_room"] and s["kind"] == "fuel":
                self._add_tail(rows, s)
        # hours in which a source that was on now and then is not known: not used for the house (with enough hours
        # known)
        ids = [s["id"] for s in srcs if was_on[s["id"]] and n[s["id"]] + own_n[s["id"]] >= UNKNOWN_MIN_KNOWN_H]
        hd = heating_days(rows) if ids else ()         # only what the house model's fit uses (fit.heating_days)
        use = [r for r in rows if int(r["ts"]) // 86400 in hd and r.get("q") is not None and r.get("room") is not None]
        out = [r for r in use if any(i not in (r.get("other") or {}) for i in ids)]
        # else too little would remain: all used
        left = len(out) if len(use) - len(out) >= UNKNOWN_MIN_KNOWN_H else 0
        for r in out if left else ():
            r["other_unknown"] = True
        return "other heat sources: " + ", ".join(
            f"{s['name']} {n[s['id']]} h known" + (" by its temperature" if self.warm[s["id"]] else "")
                                                  + (f", {own_n[s['id']]} h heating only its own room left out"
                                                     if own_n[s["id"]] else "")
            for s in srcs) + (f"; {left} hours in which one was not known left out" if left else "")

    @staticmethod
    def _add_tail(rows: list[dict], s: dict) -> None:
        """The heat a stove without a temperature sensor still gives after it went off (otherheat.tail), in its
        shares."""
        by = {int(r["ts"]): r for r in rows}
        if not by:
            return
        hs = range(min(by), max(by) + 1, 3600)
        f = [((by[h].get("other") or {}).get(s["id"]) or (None,))[0] if h in by else None for h in hs]
        for h, x in zip(hs, tail(f, DECAY_H[s["kind"]])):
            if x is not None:
                by[h]["other"][s["id"]] = (x, by[h]["other"][s["id"]][1])

    async def _heat_source_history(self, srcs: list[dict], start: float, end: float,
                                   room: dict[int, float]) -> dict:
        """{id: {hour: [on s, seen s, electricity kWh]}} from the recorder's state history (on-entity and power
        sensor); {} when the recorder cannot be read. room: {hour: °C}, for a temperature sensor (on_level)."""
        if end <= start:
            return {}
        try:
            from .recorder import state_history
            ids = sorted({s["on_entity"] for s in srcs} | {s["power_entity"] for s in srcs if s["power_entity"]})
            res = await state_history(self.hass, ids, datetime.fromtimestamp(start, timezone.utc),
                                      datetime.fromtimestamp(end, timezone.utc))
        except Exception as err:  # noqa: BLE001 - the own log alone then
            _LOGGER.warning("Other heat sources: recorder history not read: %s", err)
            return {}
        if res is None:                                # no recorder
            return {}
        out = {}
        for s in srcs:
            if s["on_entity"] not in self.level_w:     # a power sensor without long-term statistics: from its states
                seen: dict[int, list] = {}
                for st in res.get(s["on_entity"], []):
                    unit = (st.attributes or {}).get("unit_of_measurement")
                    kw = power_kw(st.state, unit) if is_power(unit) else None
                    if kw is not None:
                        seen.setdefault(int(st.last_updated.timestamp()) // 3600, []).append(kw)
                self._learn_level(s["on_entity"], [(min(v), sum(v) / len(v)) for v in seen.values()])
            ev = []
            for st in res.get(s["on_entity"], []):
                t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
                if t is not None:
                    ev.append((t.timestamp(), "on",
                               is_on(s["on_entity"], st.state, dict(st.attributes or {}), self._level(
                                   s["on_entity"], (st.attributes or {}).get("unit_of_measurement"),
                                   room.get(int(t.timestamp()) // 3600)))))
            for st in res.get(s["power_entity"] or "", []) if s["mode"] == "measured" else ():
                t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
                if t is not None:
                    ev.append((t.timestamp(), "p",
                               power_kw(st.state, (st.attributes or {}).get("unit_of_measurement"))))
            ev.sort(key=lambda e: e[0])
            on, p, tl = None, None, []
            for t, k, v in ev:
                if k == "on":
                    on = v
                else:
                    p = v
                tl.append((t, on, p if s["mode"] == "measured" else None))
            out[s["id"]] = hourly_from_timeline(tl, start, end)
        return out
