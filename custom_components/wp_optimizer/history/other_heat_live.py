"""Other heat sources (models/other_heat.py): the coordinator's part. A part of WpoCoordinator (coordinator.py, part.py).

* Live (sample_heat_sources, every live update): per source on / off and its heat now (measured: power × COP;
  learned: the fit's kW while on; after it went off its last heat fading out, otherheat.DECAY_H), logged per hour for
  the fit. The total goes with the heat pump's heat into the bias observer and the room filter, so the model-bias
  correction does not learn it as a bias (and the plan does not count it twice: once in the steps, once in the bias).
  A source that is on with its heat unknown (not measured, not learned yet) makes that window a gap for both.
* Plan (apply_other_heat): the heat now fades out over the plan from now (on) or from when it went off; no forecast
  of what people will do. Each step's mean goes into Step.q_other (heat straight into the room).
* Fit (other_heat_rows): each hourly row's {id: (on share, heat kW)} from the own hourly log, the recorder's state
  history for hours the log does not hold (otherheat.BACKFILL_DAYS).
* A source that heats only its own room (own_room; otherheat.own_room_now): while it does, `own_room` names it. Its
  heat stays out of the plan's steps; the live total is a gap for the bias observer and the room filter (the bias holds);
  the planner holds the building mass and starts from min(room, target) (plan/replan.py); the fit leaves those hours
  and its fade-out after them out."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
import logging
import math
import time as _time

from ..models.other_heat import (BACKFILL_DAYS, DECAY_H, OPT_KEY, HeatSourceLog, heat_from_power, heat_now,
                        hourly_from_timeline, is_on, own_room_now, parse_sources, plan_heat, power_kw, row_values)
from ..config import CFG
from ..models.rounding import rnd

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
PANEL_SLOTS = CFG["other_heat"]["panel_slots"]   # the panel draws the first this many sources' heat as their own series
OWN_ROOM_FADE = CFG["other_heat"]["own_room_fade"]   # × DECAY_H: the hours after an own-room source the fit leaves out too


class OtherHeat:
    """The coordinator's part for the Other heat sources (architecture #2: an owned part, no mixin): observed, not
    steered. Its state: the hourly log, what the fit learned, each source's state now and the total heat now."""

    def __init__(self, hass, entry, fit=lambda: None) -> None:
        self.hass, self.entry = hass, entry
        self._fit = fit                        # () -> the coordinator's last fit (its other_heat result), or None
        self.log = HeatSourceLog()             # hourly on time and heat per source (for the fit)
        self.learned: dict = {}                # id → {"kw", "kw_sd", "scale", "scale_sd", "on_hours", "at"} (applied fit)
        self.now: dict = {}                    # id → {"on", "heat_kw", "how", "last_q", "off_since", "elec_kw"}
        self.kw: float | None = None           # the total heat now (sensor.wpo_other_heat)
        self.own_room: list[str] = []          # the names of the sources heating only their own room now (own_room_now)

    def sources(self) -> list[dict]:
        return parse_sources((getattr(self.entry, "options", None) or {}).get(OPT_KEY))

    def sample(self, now: float, t_out: float | None) -> float | None:
        """The Other heat sources' heat now (kW, into the room), logged per hour; None when one is on with its heat
        unknown; 0 without sources. None too while a source heats only its own room (own_room): the bias observer and the
        room filter skip that time."""
        srcs = self.sources()
        total: float | None = 0.0
        shown = 0.0
        own = []
        for src in srcs:
            sid = src["id"]
            st = self.hass.states.get(src["on_entity"])
            on = None if st is None else is_on(src["on_entity"], st.state, dict(st.attributes or {}), src["threshold"])
            elec = None
            if src["power_entity"]:
                pst = self.hass.states.get(src["power_entity"])
                elec = None if pst is None else power_kw(pst.state, (pst.attributes or {}).get("unit_of_measurement"))
            q, how = heat_now(src, on, elec, t_out, self.learned.get(sid))
            prev = self.now.get(sid) or {}
            last_q, off_since = prev.get("last_q"), prev.get("off_since")
            if on:
                off_since = None
                if q is not None and q > 0:
                    last_q = q
            elif on is False and prev.get("on") and off_since is None:
                off_since = now
            if how == "off" and last_q and off_since is not None:   # what it still gives after it went off
                fade = last_q * math.exp(-(now - off_since) / (DECAY_H.get(src["kind"], 1.0) * 3600.0))
                if fade > 0.01:
                    q, how = fade, "fading"
            local = own_room_now(src, on, t_out)
            if local:
                own.append(src["name"])
            self.now[sid] = {"on": on, "heat_kw": None if q is None else rnd(q, "power_kw"), "how": how,
                                "last_q": last_q, "off_since": off_since, "elec_kw": elec, "own_room": local}
            self.log.sample(now, sid, on, heat_from_power(src["kind"], elec, t_out) if src["mode"] == "measured" else None)
            shown = None if shown is None or q is None else shown + q
            if total is not None:
                total = None if q is None and not local else total + (q or 0.0)
        self.own_room = own
        self.kw = (None if shown is None else rnd(shown, "power_kw")) if srcs else None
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
            if h.get("on") and h.get("heat_kw"):
                q_ref, t_ref = h["heat_kw"], now
            elif h.get("last_q") and h.get("off_since") is not None:
                q_ref, t_ref = h["last_q"], h["off_since"]
            else:
                continue
            for k, v in enumerate(plan_heat(q_ref, t_ref, DECAY_H.get(src["kind"], 1.0), ts, dt_s)):
                tot[k] += v
        for st, v in zip(steps, tot):
            st.q_other = rnd(v, "power_kw") if v > 0.005 else 0.0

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
                "own_room": src["own_room"], "own_room_below_c": src["own_room_below_c"], "own_room_now": bool(h.get("own_room")),
                "learned_kw": lr.get("kw"), "learned_kw_sd": lr.get("kw_sd"), "cop_scale": lr.get("scale"),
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
                                    "scale_sd": r.get("scale_sd"), "on_hours": r.get("on_hours"), "at": _time.time()}

    def to_dict(self) -> dict:
        self.log.prune(_time.time())
        return {"log": self.log.to_dict(), "learned": self.learned,
                "now": {k: {"last_q": v.get("last_q"), "off_since": v.get("off_since"), "on": v.get("on")}
                        for k, v in self.now.items()}}

    def load(self, data) -> None:
        if not isinstance(data, dict):
            return
        self.log = HeatSourceLog.from_dict(data.get("log"))
        if isinstance(data.get("learned"), dict):
            self.learned = data["learned"]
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
        back = await self._heat_source_history(srcs, start, end)
        return await self.hass.async_add_executor_job(self._rows_filled, rows, srcs, back)

    def _rows_filled(self, rows: list[dict], srcs: list[dict], back: dict) -> str:
        """rows() on the history read (in the executor: up to 400 days of hours)."""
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
                if s["own_room"] and frac and own_room_now(s, True, r.get("out")):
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
        return "other heat sources: " + ", ".join(
            f"{s['name']} {n[s['id']]} h known" + (f", {own_n[s['id']]} h heating only its own room left out" if own_n[s["id"]] else "")
            for s in srcs)

    async def _heat_source_history(self, srcs: list[dict], start: float, end: float) -> dict:
        """{id: {hour: [on s, seen s, electricity kWh]}} from the recorder's state history (on-entity and power
        sensor); {} when the recorder cannot be read."""
        if end <= start:
            return {}
        try:
            from homeassistant.components.recorder import get_instance, history
            ids = sorted({s["on_entity"] for s in srcs} | {s["power_entity"] for s in srcs if s["power_entity"]})
            t0 = datetime.fromtimestamp(start, timezone.utc)
            t1 = datetime.fromtimestamp(end, timezone.utc)
            rec = get_instance(self.hass)
            if rec is None:
                return {}
            res = await rec.async_add_executor_job(partial(history.get_significant_states, self.hass, t0, t1, ids,
                                                           None, True, False, False, False))
        except Exception as err:  # noqa: BLE001 - the own log alone then
            _LOGGER.warning("Other heat sources: recorder history not read: %s", err)
            return {}
        out = {}
        for s in srcs:
            ev = []
            for st in (res or {}).get(s["on_entity"], []):
                t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
                if t is not None:
                    ev.append((t.timestamp(), "on", is_on(s["on_entity"], st.state, dict(st.attributes or {}), s["threshold"])))
            for st in (res or {}).get(s["power_entity"] or "", []) if s["mode"] == "measured" else ():
                t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
                if t is not None:
                    ev.append((t.timestamp(), "p", power_kw(st.state, (st.attributes or {}).get("unit_of_measurement"))))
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
