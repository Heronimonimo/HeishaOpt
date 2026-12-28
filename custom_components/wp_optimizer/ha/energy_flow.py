"""The panel's energy-flow schematic (frontend: the Energy flows card on Now & plan): per hour of the last 24 h and the
plan's next hours, and now, the heat pump's split (heat = electricity + air) and the house's energy balance from the
fitted House model (models/energy_balance.py), sent with panel_data as `energy_flow`.

* measured hours: the recorder's hourly statistics (the corrected heat, house heat, water and flow sensors, the
  electricity, the compressor, the room), the weather from the local weather history (Open-Meteo, as the fit uses);
* plan hours: the plan's steps (heat, electricity, weather, room, building mass) in whole hours;
* now: the live values (the radiators' heat from the water node, the room estimate, the building mass, the weather of
  the plan's first step);
* every hour and now: `sky`, Open-Meteo's weather code, rain, snowfall, cloud cover, visibility and snow depth of
  that hour, for the
  drawing only (plan/forecast.py sky_at; None when not known).
The house flows are model estimates (the fitted House model on measured or planned inputs); before the first applied
fit there are none (`fitted` false): the panel then draws the heat pump side only."""
from __future__ import annotations

import logging
import time

from ..config import CFG
from ..models.energy_balance import IN_KEYS, OUT_KEYS, hardware, house_balance, mean_rows, store_levels
from ..models.house_model import local_air, local_hour, mass_rows, outlet_rise, smooth_irr, smooth_irr_rows
from ..models.rounding import rnd
from ..models.units import HOUR_S, PLAN_STEP_S

_LOGGER = logging.getLogger(__name__)

_C = CFG["energy_flow"]
PAST_H = _C["past_h"]             # measured hours shown
WARM_H = _C["warm_h"]             # hours before them for the smoothed sun and the building mass to settle
PLAN_H = _C["plan_h"]             # plan hours shown
_CACHE = "wp_optimizer_energy_flow"   # hass.data: the measured hours, fetched once per hour


def _iso(ts: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _ts(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso).timestamp()


def fitted(coord) -> bool:
    """A House model fit was applied on this install (0.0: before the time was kept)."""
    return getattr(coord.local_fit, "fit_applied_at", None) is not None


def _band(settings: dict | None, ts: float) -> tuple | None:
    """(free min, reference, free max, hard min, hard max) at this time (plan.inputs.band_at, local time)."""
    if not settings or settings.get("target_temp") is None:
        return None
    from datetime import datetime
    from ..const import PERIODS
    from ..plan.inputs import band_at
    try:
        return band_at(datetime.fromtimestamp(ts).astimezone(), settings, PERIODS)
    except Exception:  # noqa: BLE001 - the store without its limits
        return None


def measured_frames(p, rows: list[dict], target: float | None, is_fitted: bool, hours: int = PAST_H,
                    settings: dict | None = None) -> list[dict]:
    """The last `hours` hourly rows as frames. Row keys: ts (start), room, out, wind, irr (weather_history.apply),
    q (heat into the water, all), q_house (into the house), pel, f, flow, inlet, lpm, boiler. settings: for the
    comfort band and the hard limits of each hour (the store)."""
    rows = sorted(rows, key=lambda r: r["ts"])
    slow = smooth_irr_rows(rows)
    mass = mass_rows(rows)
    out = []
    for i, r in enumerate(rows):
        hw = hardware(r.get("q"), r.get("pel"))
        q_house = r.get("q_house")
        dhw = None if r.get("q") is None or q_house is None else max(0.0, r["q"] - q_house)
        fr = {"ts": _iso(r["ts"]), "kind": "measured", "t_out": rnd(r.get("out"), "temperature"),
              "t_air": None if r.get("out") is None
              else rnd(r["out"] + local_air(p, r.get("irr"), r.get("wind")), "temperature"),
              "wind": rnd(r.get("wind"), "wind"), "irr": None if r.get("irr") is None else round(r["irr"]),
              "rh": None if r.get("rh") is None else round(r["rh"]),
              "room": rnd(r.get("room"), "temperature"), "target": target,
              **hw, "house_kw": rnd(q_house, "power_kw"), "dhw_kw": rnd(dhw, "power_kw"),
              "hz": rnd(r.get("f"), "frequency_hz"), "flow": rnd(r.get("flow"), "temperature"),
              "ret": rnd(r.get("inlet"), "temperature"), "lpm": rnd(r.get("lpm"), "flow_lpm"),
              "boiler_kw": rnd(r.get("boiler"), "power_kw"), "house": None}
        if is_fitted and r.get("room") is not None and r.get("out") is not None:
            a = rows[i - 1].get("room") if i > 0 else None
            b = rows[i + 1].get("room") if i + 1 < len(rows) else None
            ch = ((b - a) / ((rows[i + 1]["ts"] - rows[i - 1]["ts"]) / 3600) if a is not None and b is not None
                  else None)
            fr["house"] = house_balance(p, room=r["room"], t_out=r["out"], wind=r.get("wind"), irr=r.get("irr"),
                                        irr_slow=slow[i], hour=local_hour(r["ts"] + 1800),
                                        q_emit=q_house if q_house is not None else 0.0, q_boiler=r.get("boiler") or 0.0,
                                        room_change_kh=ch, t_mass=mass[i], target=target)
        b = _band(settings, r["ts"] + 3600)
        if b:
            fr["tmin"], fr["tmax"] = rnd(b[0], "temperature"), rnd(b[2], "temperature")
            fr["hmin"], fr["hmax"] = rnd(b[3], "temperature"), rnd(b[4], "temperature")
            if fr["house"]:
                fr["store"] = store_levels(p, fr["house"].get("stored_kwh"), target, b[0], b[2], b[3], b[4])
        out.append(fr)
    return out[-hours:]


def plan_frames(p, steps: list[dict], room0: float | None, irr_slow0: tuple | None, is_fitted: bool,
                hours: int = PLAN_H) -> list[dict]:
    """The plan's steps (true water scale, as the optimiser keeps them) in whole hours, the first hour as far as the
    plan covers it. room0: the room the plan starts from (its first step's start); irr_slow0: (ts, smoothed sun)."""
    if not steps:
        return []
    dt = (steps[1]["ts"] - steps[0]["ts"]) if len(steps) > 1 else PLAN_STEP_S
    per = []
    prev = room0
    fs = None if irr_slow0 is None else irr_slow0[1]
    fts = None if irr_slow0 is None else irr_slow0[0]
    for s in steps:
        t_end = s["t_room"] - (s.get("drop") or 0.0)
        t_start = t_end if prev is None else prev
        prev = t_end
        fs = smooth_irr(fs, s.get("irr") or 0.0, (s["ts"] - fts) / 3600 if fts is not None else dt / 3600)
        fts = s["ts"]
        q = s.get("q") or 0.0
        rec = {"ts": s["ts"], "room": 0.5 * (t_start + t_end), "ch": (t_end - t_start) / (dt / 3600),
               "t_out": s.get("t_out"), "t_air": s.get("t_air_unit") if s.get("t_air_unit") is not None
               else s.get("t_out"),
               "wind": s.get("wind"), "irr": s.get("irr"), "irr_slow": fs, "t_mass": s.get("t_mass"),
               "q": q, "pel": s.get("p_el"), "hz": s.get("hz"), "flow": s.get("flow") if q > 0 else None,
               "ret": (s["flow"] - 2 * outlet_rise(p, q)) if q > 0 and s.get("flow") is not None else None,
               "lpm": s.get("pump_lpm_plan") if q > 0 else None, "boiler": s.get("q_boiler") or 0.0,
               "other": s.get("q_other") or 0.0, "target": s.get("target"), "tmin": s.get("tmin"),
               "tmax": s.get("tmax"),
               "hmin": s.get("hmin"), "hmax": s.get("hmax"), "rh": s.get("rh"), "p_limit": s.get("p_limit"),
               # the tank (ADR-0012): a planned Tank run's heat and the tank after the step, only when the plan holds it
               "tank_q": s.get("tank_q"), "tank_temp": s.get("tank_temp")}
        if is_fitted and rec["t_out"] is not None:
            rec["house"] = house_balance(p, room=rec["room"], t_out=rec["t_out"], wind=rec["wind"], irr=rec["irr"],
                                         irr_slow=fs, hour=local_hour(s["ts"] + dt / 2), q_emit=q,
                                         q_boiler=rec["boiler"], q_other=rec["other"], room_change_kh=rec["ch"],
                                         t_mass=rec["t_mass"], target=rec["target"])
        per.append(rec)
    groups: dict[int, list] = {}
    for rec in per:
        groups.setdefault(int(rec["ts"] // 3600), []).append(rec)
    out = []
    for h in sorted(groups)[:hours]:
        g = groups[h]
        m = mean_rows(g, ("room", "t_out", "t_air", "wind", "irr", "q", "pel", "hz", "flow", "ret", "lpm", "boiler",
                          "target", "tmin", "tmax", "hmin", "hmax", "rh", "tank_q"))
        lims = [r["p_limit"] for r in g if r.get("p_limit")]
        # a Tank run's electricity is in the step's: the heat pump's heat is the house's and the tank's
        hw = hardware(m["q"] if m["tank_q"] is None else m["q"] + m["tank_q"], m["pel"])
        fr = {"ts": _iso(g[0]["ts"]), "kind": "plan", "hours": rnd(len(g) * dt / 3600, "duration"),
              "t_out": rnd(m["t_out"], "temperature"), "t_air": rnd(m["t_air"], "temperature"),
              "wind": rnd(m["wind"], "wind"),
              "irr": None if m["irr"] is None else round(m["irr"]), "room": rnd(m["room"], "temperature"),
              "rh": None if m["rh"] is None else round(m["rh"]),
              "p_limit": rnd(min(lims), "power_kw") if lims else None,
              "target": m["target"], "tmin": rnd(m["tmin"], "temperature"), "tmax": rnd(m["tmax"], "temperature"),
              "hmin": rnd(m["hmin"], "temperature"), "hmax": rnd(m["hmax"], "temperature"),
              **hw, "house_kw": rnd(m["q"], "power_kw"), "dhw_kw": rnd(m["tank_q"], "power_kw"),
              "hz": rnd(m["hz"], "frequency_hz"),
              "flow": rnd(m["flow"], "temperature"), "ret": rnd(m["ret"], "temperature"),
              "lpm": rnd(m["lpm"], "flow_lpm"),
              "boiler_kw": rnd(m["boiler"], "power_kw"), "house": None}
        if g[-1].get("tank_temp") is not None:
            fr["tank_temp"] = rnd(g[-1]["tank_temp"], "temperature")
        hs = [r["house"] for r in g if r.get("house")]
        if hs:
            keys = [k for k in hs[0] if k != "stored_kw"]
            mean = lambda k: sum(x.get(k) or 0.0 for x in hs) / len(hs)
            hb = {k: rnd(mean(k), "energy_kwh") if k == "stored_kwh" else rnd(mean(k), "power_kw") for k in keys}
            hb["stored_kwh"] = hs[-1].get("stored_kwh")       # the heat in the house at the hour's end
            hb["stored_kw"] = rnd(sum(hb[k] for k in IN_KEYS) - sum(hb[k] for k in OUT_KEYS), "power_kw")
            if "stored_air_kw" in hb:
                hb["stored_mass_kw"] = rnd(hb["stored_kw"] - hb["stored_air_kw"], "power_kw")
            fr["house"] = hb
            e = g[-1]                                          # the store at the hour's end, as stored_kwh
            fr["store"] = store_levels(p, hb["stored_kwh"], e["target"], e["tmin"], e["tmax"], e["hmin"], e["hmax"])
        out.append(fr)
    return out


def now_frame(coord, p, is_fitted: bool, now: float | None = None) -> dict:
    """Now: the live corrected values and the house balance on them (the radiators' heat from the live water node,
    else the house heat power; the room estimate; the weather of the plan's first step)."""
    from ..models.house_model import emit
    now = time.time() if now is None else now
    lv = coord.live
    house_q, dhw = getattr(lv, "house_heat_power", None), getattr(lv, "hot_water_heat_power", None)
    plan = getattr(coord.planner, "plan", None)
    st = None
    for s in (plan.steps if plan else []):
        if s["ts"] <= now:
            st = s
    st = st or ((plan.steps[0] if plan and plan.steps else None))
    room = getattr(coord.room_filter, "value", None)
    fr = {"ts": _iso(now), "kind": "now", "house": None, "target": (coord.settings or {}).get("target_temp"),
          "room": rnd(room, "temperature")}
    if st:
        fr.update({"t_out": st.get("t_out"), "wind": st.get("wind"), "irr": st.get("irr"), "rh": st.get("rh"),
                   "tmin": st.get("tmin"), "tmax": st.get("tmax")})
    wx = getattr(lv, "water_x", None)
    # the emitter law only once the Water loop model has learned it (as the plan): until then, or when its fit was
    # not used, the house heat power, not the default law (a default U showed 10.5 kW for 2.6 kW made, Tweakers 21 Dec)
    law = (getattr(coord.local_fit, "water_loop", None) or {}).get("emitter_u") is not None
    radiators = emit(p, wx) if wx is not None and law else None
    fr["radiators_kw"] = rnd(radiators, "power_kw")
    fr["house_kw"], fr["dhw_kw"] = rnd(house_q, "power_kw"), rnd(dhw, "power_kw")
    if getattr(lv, "tank_temp", None) is not None:          # the tank now (ADR-0012), only with its source
        fr["tank_temp"], fr["tank_target"] = rnd(lv.tank_temp,
                                                "temperature"), rnd(getattr(lv, "tank_target", None), "temperature")
    if is_fitted and st and room is not None and st.get("t_out") is not None:
        irs = getattr(coord.planner, "_irr_slow", None)
        tm = getattr(coord, "t_mass", None)
        oh = getattr(coord.other_heat, "kw", None) if getattr(coord, "other_heat", None) else None
        q_emit = radiators if radiators is not None else max(0.0, house_q or 0.0)
        fr["house"] = house_balance(p, room=room, t_out=st["t_out"], wind=st.get("wind"), irr=st.get("irr"),
                                    irr_slow=irs[1] if irs else None, hour=local_hour(now), q_emit=q_emit,
                                    q_boiler=0.0, q_other=oh or 0.0, t_mass=tm[1] if tm else None, target=fr["target"])
        fr["emit_from"] = "radiators" if radiators is not None else "house heat power"
        b = _band(coord.settings, now)
        if b:
            fr["hmin"], fr["hmax"] = rnd(b[3], "temperature"), rnd(b[4], "temperature")
            fr["store"] = store_levels(p, fr["house"].get("stored_kwh"), fr["target"], b[0], b[2], b[3], b[4])
    return fr


def _past_sources(coord, ents: dict) -> tuple[dict, dict]:
    """(the sources for the first fetch, for the house heat fetch): the corrected sensors where they exist."""
    from ..const import SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_OUTLET, SRC_PUMP, SRC_ROOM
    from ..history.measured_history import HEAT_POWER_ENTITY, HOUSE_HEAT_POWER_ENTITY
    src = coord.sources or {}
    a = {SRC_ROOM: src.get(SRC_ROOM), SRC_ELEC: src.get(SRC_ELEC), SRC_FREQ: src.get(SRC_FREQ),
         SRC_HEAT: ents.get("heat_power") or HEAT_POWER_ENTITY,
         SRC_OUTLET: ents.get("corrected_flow_temperature") or src.get(SRC_OUTLET),
         SRC_INLET: ents.get("corrected_return_temperature") or src.get(SRC_INLET),
         SRC_PUMP: ents.get("corrected_flow_rate") or src.get(SRC_PUMP)}
    return {k: v for k, v in a.items() if v}, {SRC_HEAT: ents.get("house_heat_power") or HOUSE_HEAT_POWER_ENTITY}


async def _past_rows(hass, coord, ents: dict) -> list[dict]:
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from ..const import SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_OUTLET, SRC_PUMP, SRC_ROOM
    from ..history.measured_history import _fetch
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=PAST_H + WARM_H)
    a, b = _past_sources(coord, ents)
    rows, _ = await _fetch(hass, a, {SRC_ROOM, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_OUTLET, SRC_INLET, SRC_PUMP},
                           start, end, "hour")
    house, _ = await _fetch(hass, b, {SRC_HEAT}, start, end, "hour")
    hq = {r["ts"]: r.get("q") for r in house}
    for r in rows:
        r["q_house"] = hq.get(r["ts"])
    wx = getattr(coord, "wx_hist", None)
    if wx is not None:
        wx.apply(rows, HOUR_S)
    return rows


async def async_energy_flow(hass, entry, ents: dict | None = None, now: float | None = None) -> dict | None:
    """The `energy_flow` block of panel_data: {fitted, meter, hybrid, frames: [measured…, plan…], now}."""
    coord = getattr(entry, "runtime_data", None)
    if coord is None:
        return None
    now = time.time() if now is None else now
    p = coord.local_fit.params()
    is_fitted = fitted(coord)
    st = coord.settings or {}
    target = st.get("target_temp")
    cache = hass.data.setdefault(_CACHE, {})
    key = (entry.entry_id, int(now // 3600), is_fitted, getattr(coord.local_fit, "fit_applied_at", None))
    past = cache.get("past") if cache.get("key") == key else None
    if past is None:
        try:
            rows = await _past_rows(hass, coord, ents or {})
            past = measured_frames(p, [r for r in rows if r["ts"] < now], target, is_fitted, settings=st)
        except Exception as err:  # noqa: BLE001 - the plan and now still show
            _LOGGER.debug("energy flow: the measured hours not read: %s", err)
            past = []
        cache.update(key=key, past=past)
    plan = getattr(coord.planner, "plan", None)
    steps = [s for s in (plan.steps if plan else []) if s["ts"] + PLAN_STEP_S > now]
    room0 = getattr(coord.room_filter, "value", None)
    fut = plan_frames(p, steps, room0, getattr(coord.planner, "_irr_slow", None), is_fitted)
    frames, nf = past + fut, now_frame(coord, p, is_fitted, now)
    sky_at = getattr(getattr(coord, "forecast", None), "sky_at", None)
    if callable(sky_at):
        for f in frames:
            f["sky"] = sky_at(_ts(f["ts"]))
        nf["sky"] = sky_at(now)
    return {"fitted": is_fitted, "meter": bool(getattr(coord, "meter_on", False)),
            "hybrid": bool(st.get("hybrid")), "hybrid_source": st.get("hybrid_source"),
            "mass_kwh_k": rnd(p.thermal_mass, "parameter"),
            "frames": frames, "now": nf}
