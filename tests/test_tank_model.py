"""The hot-water tank model (models/tank_model.py, ADR-0012): on synthetic 5-minute rows of a known tank (standing loss,
use per hour of the day, heat capacity, run heat by the outdoor temperature) the fit finds them back; the model steps
the tank as the plan will; too little data gives no model; the three tank sources are discovered from HeishaMon."""
import importlib, math, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
TM = importlib.import_module("wpo.models.tank_model")
D = importlib.import_module("wpo.ha.discovery")

CAP, LOSS = 0.25, 0.3                                  # kWh/K (about 215 l), K/h
USE = {7: 6.0, 8: 2.0, 12: 0.5, 13: 0.5, 19: 3.0, 20: 1.0}   # K/h of draws per hour of the day
TARGET, DELTA = 48.0, 5.0
T0 = 1_800_000_000 - 1_800_000_000 % 86400
hour_of = lambda ts: (ts % 86400) / 3600.0             # noqa: E731  UTC as the local time


def t_out(ts):
    h, d = hour_of(ts), int((ts - T0) // 86400)
    return 3.0 + 6.0 * math.sin(2 * math.pi * (h - 9) / 24) + (d % 5 - 2) * 2.0


def run_kw(t):
    return 2.0 + 0.08 * t                               # the run heat rises with the outdoor temperature


def run_cop(t):
    return 2.2 + 0.05 * t                               # a run's COP (measured: TOP40 / TOP41)


RUN_HZ = 35.0                                           # a fixed run frequency (an installation's setting)


def simulate(days=12, quantize=False, modes=None):
    """1-minute simulation of the heat pump's own reheat (a run below the target − delta, to the target), as 5-minute
    means like the recorder's statistics."""
    t, running, rows, acc = 45.0, False, [], []
    for m in range(days * 1440):
        ts = T0 + m * 60
        h = int(hour_of(ts))
        if not running and t < TARGET - DELTA:
            running = True
        mode = modes[int((ts - T0) // 86400) % len(modes)] if modes else None   # (state, kW) by day
        q = (mode[1] if mode else run_kw(t_out(ts))) if running else 0.0
        t += (q / CAP - LOSS - USE.get(h, 0.0)) / 60.0
        if running and t >= TARGET:
            running = False
        acc.append((round(t) if quantize else t, q, t_out(ts), q / run_cop(t_out(ts)) if q else 0.0, RUN_HZ if q else 0.0))
        if len(acc) == 5:
            rows.append({"ts": ts - 240, "tank": sum(a[0] for a in acc) / 5, "dhw": sum(a[1] for a in acc) / 5,
                         "out": sum(a[2] for a in acc) / 5, "dhw_pel": sum(a[3] for a in acc) / 5,
                         "f": sum(a[4] for a in acc) / 5, "mode": mode[0] if mode else None})
            acc = []
    return rows


rows = simulate()
m = TM.fit_tank(rows, hour_of, dhw_on_kw=0.3, now=1.0)
use_day = sum(USE.values())
print(f"fit: ok {m.ok} ({m.why}); loss {m.loss_k:.3f} K/h (true {LOSS}); use {m.daily_use_k():.1f} K/day (true {use_day}); "
      f"capacity {m.capacity:.3f} kWh/K (true {CAP}); runs {m.runs}; runs per band {m.run_bands}")
assert m.ok and m.ready and m.days >= 11 and m.runs >= 12, m
assert abs(m.loss_k - LOSS) < 0.06, m.loss_k
assert abs(m.daily_use_k() - use_day) < 0.1 * use_day, m.daily_use_k()
assert m.use_h[7] > 3.0 and m.use_h[19] > 1.5 and max(m.use_h[0:5]) < 0.3, [round(v, 2) for v in m.use_h]
assert abs(m.capacity - CAP) < 0.1 * CAP, m.capacity
# the highest tank temperature a learned run ended at (Tank preloading: above it nothing is learned), kept when stored
assert m.end_max is not None and 40.0 < m.end_max < 70.0, m.end_max
assert abs(TM.TankModel.from_dict(m.to_dict()).end_max - m.end_max) < 0.01, (m.end_max, m.to_dict()["end_max"])
# a run as measured per outdoor band (the first row's ramp left out): heat, electricity, COP and the frequency
for t in (-2.0, 3.0, 8.0):
    assert abs(m.run_heat(t) - run_kw(t)) < 0.25, (t, m.run_heat(t), run_kw(t))
    assert abs(m.run_heat(t) / m.run_elec(t) - run_cop(t)) < 0.15 and abs(m.run_hz(t) - RUN_HZ) < 0.5, (t, m.run_elec(t), m.run_hz(t))
    assert abs(m.run_elec(t) - run_kw(t) / run_cop(t)) < 0.1 and m.learned_at(t)
assert m.run_heat(None) == m.run_all["heat_kw"] > 0 and m.run_all["runs"] >= 12 and m.learned_at(None)
assert not m.learned_at(40.0)                           # no runs measured near 40 °C outdoors: the fitted model there
# without the electricity and frequency sources: the heat only, no COP or frequency
mh = TM.fit_tank([{k: v for k, v in r.items() if k not in ("dhw_pel", "f")} for r in rows], hour_of, dhw_on_kw=0.3)
assert mh.ok and mh.run_heat(3.0) and mh.run_elec(3.0) is None and mh.run_hz(3.0) is None

# TOP10 is read in whole degrees: the fit still finds the tank roughly
mq = TM.fit_tank(simulate(quantize=True), hour_of, dhw_on_kw=0.3)
print(f"whole degrees: ok {mq.ok}; loss {mq.loss_k:.3f} K/h; use {mq.daily_use_k():.1f} K/day; capacity {mq.capacity:.3f} kWh/K")
assert mq.ok and abs(mq.capacity - CAP) < 0.15 * CAP and abs(mq.daily_use_k() + 24 * mq.loss_k - use_day - 24 * LOSS) < 0.2 * (use_day + 24 * LOSS)

# the model steps the tank as the plan will: a fall outside runs (the use hour by hour), a gain in a run, capped
assert abs(m.fall_k(6.5, 1.0) - (0.5 * m.fall_kh(6) + 0.5 * m.fall_kh(7))) < 1e-9
t1 = m.step(45.0, 3.0, 0.25, False)
assert abs(t1 - (45.0 - m.fall_kh(3) * 0.25)) < 1e-9
t2 = m.step(45.0, 3.0, 0.25, True, heat_kw=3.0)
assert abs(t2 - (t1 + 3.0 * 0.25 / m.capacity)) < 1e-9
assert m.step(47.5, 3.0, 0.25, True, heat_kw=3.0, t_max=48.0) == 48.0
assert m.step(45.0, 3.0, 0.25, True, t_out=3.0) > t1          # the learned run heat when none is given
# stored and restored as it is; a damaged store is no model
m2 = TM.TankModel.from_dict(m.to_dict())
assert m2.ok and abs(m2.capacity - m.capacity) < 1e-3 and abs(m2.daily_use_k() - m.daily_use_k()) < 0.05
assert len(m2.run_bands) == len(m.run_bands) and abs(m2.run_elec(3.0) - m.run_elec(3.0)) < 0.05 and m2.run_hz(3.0) == RUN_HZ
assert TM.TankModel.from_dict(None) is None and TM.TankModel.from_dict({"use_h": "x"}) is None
assert not TM.TankModel.from_dict({"ok": True, "use_h": [0.1] * 5}).ok
# per run mode (ADR-0012 decision 10): variable (low power, long) and standard (high power, short) on alternate days
rm = TM.fit_tank(simulate(days=14, modes=[("Variable", 1.5), ("1", 4.0)]), hour_of, dhw_on_kw=0.3)
assert rm.ok and set(rm.run_modes) == {"variable", "1"}, rm.run_modes
assert abs(rm.run_heat(3.0, mode="variable") - 1.5) < 0.1 and abs(rm.run_heat(3.0, mode="1") - 4.0) < 0.15
assert rm._run("length_h", None, "variable") > 2 * rm._run("length_h", None, "1"), (rm._run("length_h", None, "variable"), rm._run("length_h", None, "1"))
assert rm.run_heat(3.0, mode="standard") == rm.run_heat(3.0) == rm.run_heat(3.0, mode=None)   # an unseen mode: all runs
assert TM.run_mode_key("Variable") == "variable" and TM.run_mode_key("unavailable") is None and TM.run_mode_key(1) == "1"
r2 = TM.TankModel.from_dict(rm.to_dict())
assert abs(r2.run_heat(3.0, mode="1") - rm.run_heat(3.0, mode="1")) < 0.01 and abs(r2._run("length_h", None, "variable") - rm._run("length_h", None, "variable")) < 0.06
print("tank model ok")

# too little data: no model, and why
few = TM.fit_tank(rows[:2 * 288], hour_of, dhw_on_kw=0.3)
assert not few.ok and not few.ready and "needs" in few.why, few.why
none = TM.fit_tank([{**r, "dhw": 0.0} for r in rows], hour_of, dhw_on_kw=0.3)   # no runs (no hot-water heat)
assert not none.ok and none.runs == 0, none
empty = TM.fit_tank([{"ts": r["ts"], "tank": None, "dhw": None, "out": None} for r in rows], hour_of, dhw_on_kw=0.3)
assert not empty.ok and empty.days == 0 and "too few hours" in empty.why
assert TM.fit_tank([], hour_of, dhw_on_kw=0.3).ok is False
print("no model without enough data ok")

# discovery: the tank temperature (TOP10), the tank target (the writable SET11 number before a TOP9 sensor) and the
# reheat delta (TOP22); none of them without the entities
E = D.Ent
cur = [E("sensor.aquarea_dhw_temperature", "aquarea", "entry-TOP10"),
       E("sensor.aquarea_dhw_target_temperature", "aquarea", "entry-TOP9"),
       E("number.aquarea_dhw_target_temperature", "aquarea", "entry-SET11"),
       E("sensor.aquarea_dhw_heat_delta", "aquarea", "entry-TOP22"),
       E("sensor.aquarea_dhw_power_consumption", "aquarea", "entry-TOP41"),
       E("sensor.aquarea_dhw_capacity_mode", "aquarea", "entry-TOP145"),
       E("switch.aquarea_force_dhw", "aquarea", "entry-SET10")]
src, notes = D.discover(cur)
assert src["tank_temp"] == "sensor.aquarea_dhw_temperature", src
assert src["tank_target"] == "number.aquarea_dhw_target_temperature", src
assert src["tank_delta"] == "sensor.aquarea_dhw_heat_delta", src
assert src["tank_elec"] == "sensor.aquarea_dhw_power_consumption", src
assert src["tank_run_mode"] == "sensor.aquarea_dhw_capacity_mode" and src["force_dhw"] == "switch.aquarea_force_dhw", src
src, _ = D.discover([E("select.aquarea_smart_dhw", "aquarea", "entry-TOP140")])   # K / L: Smart DHW
assert src.get("tank_run_mode") == "select.aquarea_smart_dhw", src
src, _ = D.discover([cur[1]])                           # an older HeishaMon: the target as a sensor
assert src.get("tank_target") == "sensor.aquarea_dhw_target_temperature" and "tank_temp" not in src, src
by_name = [E(f"sensor.panasonic_heat_pump_main_{n}", "aquarea", f"x{i}") for i, n in
           enumerate(("dhw_temp", "dhw_target_temp", "dhw_heat_delta"))]
src, _ = D.discover(by_name)
assert (src.get("tank_temp"), src.get("tank_target"), src.get("tank_delta")) == (
    "sensor.panasonic_heat_pump_main_dhw_temp", "sensor.panasonic_heat_pump_main_dhw_target_temp",
    "sensor.panasonic_heat_pump_main_dhw_heat_delta"), src
src, notes = D.discover([])
assert not {"tank_temp", "tank_target", "tank_delta"} & set(src) and notes["tank_temp"] == "not found in HeishaMon"
print("tank sources discovered ok")
