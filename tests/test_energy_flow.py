"""The Energy flows card's data (models/energy_balance.py, ha/energy_flow.py): the house's balance from the House model
closes (in = out + stored) and agrees with the model's own room step; the heat pump's split heat = electricity + air;
the measured hours, the plan's hours and now as frames; no house flows before the first applied fit."""
import asyncio
import importlib
import math
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402
ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.models.house_model")
EB = importlib.import_module("wpo.models.energy_balance")
EF = importlib.import_module("wpo.ha.energy_flow")


def closes(b, tol=1e-6):
    """in = out + stored (the balance as rounded)."""
    return abs(sum(b[k] for k in EB.IN_KEYS) - sum(b[k] for k in EB.OUT_KEYS) - b["stored_kw"]) <= tol



p = M.Params(heat_loss=0.233, heat_loss_wind=0.0015, thermal_mass=19.3, sun_heat_gain=0.004, sun_heat_gain_slow=0.002,
             internal_heat_gain=0.45, mass_coupling=4.4, internal_heat_gain_c1=0.1, internal_heat_gain_s1=-0.05,
             emitter_u=0.27, emitter_n=1.25)

# ---- the balance: every term from the model, stored = in − out, and it closes as rounded
b = EB.house_balance(p, room=21.0, t_out=2.0, wind=20.0, irr=300.0, irr_slow=200.0, hour=12.0, q_emit=4.2,
                     room_change_kh=0.1, t_mass=20.6, target=21.0)
assert abs(b["trans_kw"] - round(0.233 * 19.0, 3)) < 1e-9 and abs(b["wind_kw"] - round(0.0015 * 20 * 19.0, 3)) < 1e-9
assert abs(b["sun_kw"] - round(M.sun_kw(p, 300.0, 200.0), 3)) < 1e-9 and b["emit_kw"] == 4.2
assert abs(b["internal_kw"] - round(0.45 + M.internal_heat_gain_profile(p, 12.0), 3)) < 1e-9
assert closes(b), b
ins = sum(b[k] for k in EB.IN_KEYS)
outs = sum(b[k] for k in EB.OUT_KEYS)
assert abs(ins - outs - b["stored_kw"]) < 1e-9
assert abs(b["stored_air_kw"] - 19.3 * 0.1) < 1e-9 and abs(b["stored_air_kw"] + b["stored_mass_kw"] - b["stored_kw"]) < 1e-9
assert abs(b["stored_kwh"] - round(19.3 * 0 + 4.4 * M.MASS_TAU_H * (20.6 - 21.0), 4)) < 1e-9 and b["stored_kwh"] < 0

# ---- the house as a heat store: empty at the lower hard limit, full at the upper one, the free band on it
c = 19.3 + EB.mass_capacity(p)
st = EB.store_levels(p, -0.5, 21.0, 20.25, 21.75)
assert abs(st["cap"] - round(c * 1.5, 4)) < 1e-3 and abs(st["at"] - round(c * 0.75, 4)) < 1e-3
assert abs(st["kwh"] - round(-0.5 + c * 0.75, 4)) < 1e-3 and 0 < st["kwh"] < st["cap"]
assert EB.store_levels(p, None, 21.0, 20.25, 21.75) is None and EB.store_levels(p, 0.0, 21.0, 21.0, 21.0) is None

# ---- it is the House model's own balance: with the room alone (no building-mass exchange) C·dT/dt = stored
for q, t_out, wind, irr in [(0.0, -3.0, 30.0, 0.0), (5.5, 8.0, 5.0, 450.0), (2.3, 0.5, 14.0, 80.0)]:
    t1 = M.room_step(p, 20.5, q, t_out, wind, irr, 1e-4, 60.0, None, 9.0)
    bb = EB.house_balance(p, room=20.5, t_out=t_out, wind=wind, irr=irr, irr_slow=60.0, hour=9.0, q_emit=q)
    assert abs(p.thermal_mass * (t1 - 20.5) / 1e-4 - bb["stored_kw"]) < 0.002, (q, bb)
    assert closes(bb)
# heat out when the house is warmer than outside, in (negative loss) when it is colder; the sun never negative
warm = EB.house_balance(p, room=21.0, t_out=30.0, wind=10.0, irr=0.0)
assert warm["trans_kw"] < 0 and warm["wind_kw"] < 0 and warm["sun_kw"] == 0 and closes(warm)

# ---- the heat pump's split
hw = EB.hardware(4.5, 1.2)
assert hw["air_kw"] == 3.3 and hw["cop"] == 3.75 and abs(hw["air_kw"] + hw["elec_kw"] - hw["heat_kw"]) < 1e-9
assert EB.hardware(0.0, 0.012)["air_kw"] is None and EB.hardware(None, 1.0)["cop"] is None

# ---- measured hours: frames with the hardware and the house; the balance closes in every one
H = 3600
t0 = 1_765_000_000 // H * H
rows = []
for k in range(48):
    ts = t0 + k * H
    q = 4.0 + math.sin(k / 3)
    rows.append({"ts": ts, "room": 20.8 + 0.3 * math.sin(k / 5), "out": 1.0 + 3 * math.sin(k / 7), "wind": 15.0,
                 "irr": max(0.0, 300 * math.sin((k % 24 - 6) / 12 * math.pi)), "q": q + (1.5 if k == 30 else 0.0),
                 "q_house": q, "pel": q / 3.6, "f": 40.0, "flow": 33.0, "inlet": 29.0, "lpm": 15.0, "boiler": None})
fr = EF.measured_frames(p, rows, 21.0, True)
assert len(fr) == EF.PAST_H and fr[0]["kind"] == "measured" and fr[-1]["ts"].startswith(
    __import__("datetime").datetime.fromtimestamp(t0 + 47 * H, __import__("datetime").timezone.utc).isoformat()[:13])
for f in fr:
    assert f["house"] and closes(f["house"]) and abs(f["air_kw"] + f["elec_kw"] - f["heat_kw"]) < 0.002
    assert f["house"]["emit_kw"] == round(f["house_kw"], 3) and "stored_kwh" in f["house"]
assert [f for f in fr if f["dhw_kw"] and f["dhw_kw"] > 1][0]["ts"] == fr[30 - 24]["ts"]     # the hot water hour
assert fr[-1]["house"].get("stored_air_kw") is None                                        # no next hour: no split
nf = EF.measured_frames(p, rows, 21.0, False)
assert all(f["house"] is None for f in nf) and all(f["heat_kw"] is not None for f in nf)  # before a fit: hardware only

# ---- plan hours: 15-minute steps in whole hours
steps = []
room = 20.9
for k in range(16):
    room += 0.02
    q = 3.0 if k % 4 else 0.0
    steps.append({"ts": t0 + 48 * H + k * 900, "t_room": room, "drop": 0.0, "q": q, "q_set": q, "p_el": q / 3.5 if q else 0.012,
                  "t_out": 2.0, "t_air_unit": 2.4, "wind": 12.0, "irr": 100.0, "t_mass": 20.7, "hz": 30 if q else 0,
                  "flow": 32.0 if q else None, "pump_lpm_plan": 14.0 if q else None, "q_other": 0.0,
                  "target": 21.0, "tmin": 20.25, "tmax": 22.0, "rh": 84,
                  "p_limit": 1.5 if k >= 8 else None})
p.loop_dt = [[2.0, 2.5], [6.0, 4.5]]
pf = EF.plan_frames(p, steps, 20.9, (t0 + 48 * H - 900, 80.0), True)
assert len(pf) == 4 and all(f["kind"] == "plan" and f["hours"] == 1.0 for f in pf)
for f in pf:
    assert closes(f["house"]) and abs(f["house"]["emit_kw"] - 2.25) < 1e-9 and abs(f["heat_kw"] - 2.25) < 1e-9
    assert f["ret"] < f["flow"] and f["t_air"] == 2.4 and abs(f["house"]["stored_air_kw"] - 19.3 * 0.08) < 1e-6
assert all(f["house"] is None for f in EF.plan_frames(p, steps, 20.9, None, False))
assert EF.plan_frames(p, [], 20.9, None, True) == []
# outside the comfort hours (plan steps with a target but no band): marked, so the panel draws no band there
assert not any(f.get("free") for f in pf + fr)
free = EF.plan_frames(p, [{**s, "band_low": None if k < 8 else 20.7, "band_high": None if k < 8 else 21.3}
                          for k, s in enumerate(steps)], 20.9, None, True)
assert [f.get("free") for f in free] == [True, True, None, None]
hours_set = {"target_temp": 21.0, "room_below": 1.0, "comfort_style": "balanced", "comfort_range": 0.3}
timed = EF.measured_frames(p, rows, 21.0, True, settings={**hours_set, "comfort_from": "17:00", "comfort_until": "23:00"})
assert sum(not f.get("free") for f in timed) == 6 and not any(f.get("free") for f in EF.measured_frames(p, rows, 21.0, True, settings=hours_set))


# ---- now and the whole block (the recorder read stubbed)
class NS(types.SimpleNamespace):
    pass


plan = NS(steps=steps)
coord = NS(local_fit=NS(params=lambda: p, fit_applied_at=1.0, water_loop={"emitter_u": p.emitter_u}), settings={"target_temp": 21.0, "room_below": 0.85, "comfort_style": "balanced", "hybrid": False},
           hot_water=NS(temp=None, target=None),
           live=NS(heat_power=3.1, house_heat_power=3.1, hot_water_heat_power=0.0, water_x=10.0),
           planner=NS(plan=plan, _irr_slow=(t0 + 48 * H, 90.0)), room_filter=NS(value=20.95), t_mass=(t0, 20.7),
           other_heat=NS(kw=None), meter_on=False, sources={})
now = EF.now_frame(coord, p, True, t0 + 48 * H + 600)
assert now["kind"] == "now" and now["emit_from"] == "radiators" and abs(now["radiators_kw"] - round(M.emit(p, 10.0), 3)) < 1e-9
assert closes(now["house"]) and now["house"]["emit_kw"] == now["radiators_kw"] and now["t_out"] == 2.0
coord.local_fit.water_loop = {"emitter_u": None}                                     # the emitter law not learned (or not used)
nl = EF.now_frame(coord, p, True, t0 + 48 * H + 600)
assert nl["emit_from"] == "house heat power" and nl["house"]["emit_kw"] == 3.1 and nl["radiators_kw"] is None, nl
coord.local_fit.water_loop = None                                                      # no Water loop fit yet
assert EF.now_frame(coord, p, True, t0 + 48 * H + 600)["house"]["emit_kw"] == 3.1
coord.local_fit.water_loop = {"emitter_u": p.emitter_u}
coord.live.water_x = None
assert EF.now_frame(coord, p, True, t0 + 48 * H + 600)["house"]["emit_kw"] == 3.1    # no water node: the house heat power


async def fake_rows(hass, c, ents):
    return rows
EF._past_rows = fake_rows
hass = NS(data={})
entry = NS(entry_id="e1", runtime_data=coord)
blk = asyncio.run(EF.async_energy_flow(hass, entry, {}, t0 + 48 * H + 600))
assert blk["fitted"] and not blk["meter"] and len(blk["frames"]) == EF.PAST_H + 4
assert [f["kind"] for f in blk["frames"]].index("plan") == EF.PAST_H and blk["now"]["house"]
fh = [f for f in blk["frames"] if f["house"]] + [blk["now"]]
assert fh and all(f.get("store") and 0 < f["store"]["at"] < f["store"]["cap"] for f in fh), [f.get("store") for f in fh]
assert all(f.get("tmin") is not None for f in blk["frames"] if f["kind"] == "measured")
pl = [f for f in blk["frames"] if f["kind"] == "plan"]
assert [f["p_limit"] for f in pl][:3] == [None, None, 1.5] and all(f["rh"] == 84 for f in pl) and blk["now"]["rh"] == 84, [f["p_limit"] for f in pl]
assert all(f["tmin"] < f["target"] < f["tmax"] for f in blk["frames"] + [blk["now"]] if f.get("target"))
coord.local_fit.fit_applied_at = None                                                  # no fit applied yet
blk = asyncio.run(EF.async_energy_flow(hass, entry, {}, t0 + 48 * H + 600))
assert not blk["fitted"] and blk["now"]["house"] is None and all(f["house"] is None for f in blk["frames"])


async def broken(hass, c, ents):
    raise RuntimeError("no recorder")
EF._past_rows = broken
hass.data.clear()
blk = asyncio.run(EF.async_energy_flow(hass, entry, {}, t0 + 49 * H))
assert [f["kind"] for f in blk["frames"]] == ["plan"] * 4 or all(f["kind"] == "plan" for f in blk["frames"])
print("energy flow tests ok")
