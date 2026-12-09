"""Table COP × low-load factor (and its fit), the alternative sensor's actual state judged from the
outdoor reading (HeishaMon's reported state can stick), and the bias correction surviving a restart."""
import math, asyncio, importlib, os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.model")
F = importlib.import_module("wpo.fit")
O = importlib.import_module("wpo.optimizer")
HT = importlib.import_module("wpo.reference_tables")
CAP = importlib.import_module("wpo.capacity")
C = importlib.import_module("wpo.coordinator")
T = HT.TABLES["MDC05J3E5"]

# ---- the J monobloc series: 05/07/09 are one machine, per condition three points of one COP curve over the output
assert [t["name"][:12] for t in HT.series_of(T)] == ["WH-MDC05J3E5", "WH-MDC07J3E5", "WH-MDC09J3E5"]
assert HT.series_of(HT.TABLES["MDC07J3E5"]) == HT.series_of(T)                 # the same series from any member
assert HT.series_of(HT.TABLES["UD05JE5"]) == [HT.TABLES["UD03JE5"], HT.TABLES["UD05JE5"]]   # split J: two machines
assert HT.series_of(HT.TABLES["UD07JE5"]) == [HT.TABLES["UD07JE5"], HT.TABLES["UD09JE5"]]
pts = HT.series_points(T, 7.0, 35.0)
assert [round(c, 1) for c, _ in pts] == [5.0, 7.0, 9.0] and pts[0][1] > pts[1][1] > pts[2][1], pts
assert abs(HT.series_cop(T, 7.0, 35.0, 3.0)[0] - pts[0][1]) < 1e-9 and HT.series_cop(T, 7.0, 35.0, 3.0)[1] == pts[0][0]
mid = HT.series_cop(T, 7.0, 35.0, 6.0)[0]
assert abs(mid - (pts[0][1] + pts[1][1]) / 2) < 1e-9                             # linear between the 05 and 07 points
assert HT.series_cop(T, 7.0, 35.0, 12.0)[0] == pts[-1][1]                        # above the 09: its COP
assert HT.series_cop(HT.TABLES["MDC09J3E5"], 7.0, 35.0, 6.0) == HT.series_cop(T, 7.0, 35.0, 6.0)   # owner of any variant: same
cold = HT.series_points(T, -20.0, 35.0)                                          # the 07 limit near the 05 in the cold: merged
assert all(b[0] - a[0] >= HT.MERGE_KW for a, b in zip(cold, cold[1:])), cold

# ---- low-output gain: 1 + a·max(0, 1 − q/q_ref), none at and above the smallest table point
p = M.Params(cop_part=0.12, hz_kw0=0.14, hz_kw1=0.0046)
assert abs(M.part_load(p, 0.0, 5.0) - 1.12) < 1e-9 and M.part_load(p, 5.0, 5.0) == 1.0 == M.part_load(p, 8.0, 5.0)
assert abs(M.part_load(p, 2.5, 5.0) - 1.06) < 1e-9
c3 = M.table_cop(p, T, 7.0, None, 35.0, 3.0)
b3 = M.base_cop(T, 7.0, 35.0, 3.0)
assert abs(c3 - b3[0] * (1 + 0.12 * (1 - 3.0 / b3[1]))) < 1e-9
assert M.table_cop(p, T, 7.0, None, 35.0, 7.0) == M.base_cop(T, 7.0, 35.0, 7.0)[0]   # above 5 kW: no gain

# ---- temperature shape (R1): the table below the anchor, above it the anchor row × exp(slope·(t − anchor)), capped
A, S_, TCAP = M.COP_ANCHOR, M.COP_SLOPE, M.COP_SLOPE_CAP
assert M.base_cop(T, A - 1.0, 35.0, 4.0) == HT.series_cop(T, A - 1.0, 35.0, 4.0)
ra = HT.series_cop(T, A, 35.0, 4.0)
r7 = M.base_cop(T, 7.0, 35.0, 4.0)
assert abs(r7[0] - ra[0] * math.exp(S_ * (7.0 - A))) < 1e-9 and r7[1] == ra[1]
assert M.base_cop(T, TCAP + 5.0, 35.0, 4.0) == M.base_cop(T, TCAP, 35.0, 4.0)       # no extrapolation past the cap
assert abs(M.base_cop(T, A + 1e-9, 35.0, 4.0)[0] - ra[0]) < 1e-6                  # continuous at the anchor

# ---- the air at the unit (local_air): the table read at station + offset + sun / wind shift
pe = M.Params(air_offset=0.4, air_sun=0.3, air_wind=-0.5, alt_offset=-5.0, alt_sun=0.1, alt_wind=-0.2, cop_part=0.0)
assert M.local_air(M.Params(), 300.0, 40.0) == 0.0                                  # defaults: the station
assert abs(M.local_air(pe, 0.0, M.WIND_REF) - 0.4) < 1e-12 and abs(M.local_air(pe, None, None) - 0.4) < 1e-12
assert abs(M.local_air(pe, 200.0, M.WIND_REF + 10.0) - (0.4 + 0.6 - 0.5)) < 1e-12
assert abs(M.local_air(pe, 100.0, M.WIND_REF, True) - (-4.9)) < 1e-12
assert abs(M.table_cop(pe, T, 7.0, None, 35.0, 3.0, 200.0, M.WIND_REF + 10.0)
           - M.base_cop(T, M.t_eff(6.9, None), 35.0, 3.0)[0]) < 1e-9      # the spot and the wind, not the sun

# ---- fit_local_air: reading − station on sun and wind; the sensor-on hours fitted apart; jumps left out
import random
rnd = random.Random(3)
la_rows = []
for h in range(1440):
    irr, wind, out = max(0.0, rnd.gauss(80, 120)), rnd.uniform(0, 40), rnd.uniform(-2, 12)
    on = h % 14 == 0                                     # ~7 % of hours with the alternative sensor on
    shift = (-5.2 + 0.1 * irr / 100 - 0.2 * (wind - M.WIND_REF) / 10) if on else (0.45 + 0.3 * irr / 100 - 0.55 * (wind - M.WIND_REF) / 10)
    jump = 5.0 if h % 50 == 1 else 0.5                  # switched or a defrost inside the hour
    la_rows.append({"out": out, "irr": irr, "wind": wind, "hp_out": out + shift + rnd.gauss(0, 0.3) - (2.5 if jump > 2 else 0),
                    "hp_jump": jump})
la = F.fit_local_air(la_rows)
assert abs(la["air"]["offset"] - 0.45) < 0.05 and abs(la["air"]["sun"] - 0.3) < 0.05 and abs(la["air"]["wind"] + 0.55) < 0.05, la
assert abs(la["alt"]["offset"] + 5.2) < 0.15 and 90 <= la["alt"]["hours"] <= 105, la
assert F.fit_local_air([r for r in la_rows[:100]])["air"] is None                  # too few hours: the values in use stay
assert F.fit_local_air([{**r, "hp_out": None} for r in la_rows]) == {"air": None, "alt": None}

# ---- heat scale: the net heat where recorded, before that HeishaMon's heat × net / HeishaMon over the hours with both
hrs = [{"ts": k * 3600, "q": 3.0, "dhw": 0.0} for k in range(100)]
net = {k * 3600: 3.15 for k in range(60, 100)}
ratio, n = F.heat_scale(hrs, net)
assert abs(ratio - 1.05) < 1e-9 and n == 40
assert F.heat_scale(hrs, {k * 3600: 3.15 for k in range(90, 100)}) == (1.0, 10)        # too few hours: × 1
assert F.heat_scale(hrs, {k * 3600: 6.0 for k in range(60, 100)})[0] == 1.25            # clamped
assert F.scale_heat(hrs, net, ratio) == 40 and abs(hrs[0]["q"] - 3.15) < 1e-9 and hrs[99]["q"] == 3.15

# ---- the optimiser's COP (a table: always table_cop) at the planned output
s = O.Settings(table=T, flow_max=45)
f, c, pel = O._heat(p, s, 2.5, 21.0, 3.0)
assert abs(c - M.table_cop(p, T, 3.0, None, f, 2.5)) < 1e-9 and abs(pel - 2.5 / c) < 1e-9

# ---- fit: synthetic hours made with a known gain (0.15) and kW per Hz are recovered; output up to 8 kW
random.seed(1)
rows = []
true = M.Params(cop_part=0.15, hz_kw0=0.10, hz_kw1=0.004, hz_c=0.5)
for k in range(300):
    out, flow, q = random.uniform(-3, 10), random.uniform(30, 39), random.uniform(1.5, 8.0)
    hz = M.hz_at(true, q, out)
    cm = M.table_cop(true, T, out, None, flow, q) * random.uniform(0.97, 1.03)
    rows.append({"ts": k * 3600.0, "q": q * random.uniform(0.97, 1.03), "pel": q / cm, "out": out, "flow": flow,
                 "f": hz, "fmin": max(15.0, hz - 2), "dhw": 0.0})
rows.append({**rows[0], "ts": 1e6, "fmin": 0.0, "pel": 5.0})          # a start-stop hour: left out
tab = F.fit_cop_table(rows, T)
print("table fit:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in tab.items()})
assert tab["hours"] == 300 and abs(tab["cop_part"] - 0.15) < 0.03 and abs(tab["hz_kw0"] - 0.10) < 0.005
assert abs(tab["hz_c"] - 0.5) < 0.08 and abs(tab["hz_kw1"] - 0.004) < 0.0006, tab
assert tab["series"][0].startswith("WH-MDC05J3E5")
# hours at nearly one speed cannot tell the offset from the slope: a line through zero
narrow = [r for r in rows if 24 <= r["f"] <= 30]
tn = F.fit_cop_table(narrow, T)
assert tn is not None and tn["hz_c"] == 0.0, tn
assert abs(tab["electricity_fitted"] - 1.0) < 0.01 < abs(tab["electricity_table"] - 1.0)     # the gain matters below 5 kW
assert F.fit_cop_table(rows[:10], T) is None

# ---- alternative sensor: at the start judged from reading − real (on ≈ −4.5, off ≈ +1) with hysteresis, then kept
# until a jump of the reading or TOP108 (tests/test_hplink.py)
off = {"off": 1.0, "on": -4.5}
a = CAP.AltState()
assert a.update(-2.0, 3.0, off, "on") == "on"            # −5: on
a = CAP.AltState()
assert a.update(3.0, 3.0, off, "on") == "off"            # 0 while HeishaMon still says on: off
a = CAP.AltState()
assert a.update(1.0, 3.0, off, "on") == "on"             # −2: inside the band: the switch's state
assert a.update(None, 3.0, off, "off") == "on"   # kept

# ---- steering the alternative sensor by the wanted frequency against the frequency limit (MDC05: 35 Hz above a
# reading of 4, 47 Hz up to 4, 59 up to −4)
K = CAP.FREQ_STEPS["MDC05J3E5"]
assert CAP.alt_need(K, 30.0, 8.0, 3.0) is False                  # 30 Hz is within 35 Hz: not needed
assert CAP.alt_need(K, 40.0, 8.0, 3.0) is True                   # 40 Hz needs the 47 Hz step
assert CAP.alt_need(K, 40.0, 12.0, 7.0) is False                 # the sensor would not reach a higher step
assert CAP.alt_need(K, 40.0, 3.8, -1.2) is True                  # reading 3.8: 47 Hz, but 1 K warmer is 35 Hz
assert CAP.alt_need(K, 40.0, 2.0, -3.0) is False                 # well inside the 47 Hz step
assert CAP.alt_need(K, 34.5, 8.0, 3.0) is True                   # within 1 Hz of the limit
assert CAP.alt_need(K, 0.0, 8.0, 3.0) is False and CAP.alt_need(K, 40.0, None, 3.0) is None
# the plan counts on a step only half a degree inside it (MDC05: 47 Hz up to a reading of 4)
assert CAP.plan_limit(K, 3.4) == 47.0 and CAP.plan_limit(K, 4.2) == 35.0 and CAP.plan_limit(K, 4.6) == 35.0
assert CAP.freq_limit(K, 4.2) == 47.0                               # the reading itself would still give 47 Hz
d = CAP.AltDecider()
need = lambda *ts: [(t, t in ts) for t in range(0, 3600 * 2, 900)]
assert d.decide(0, False, need(1800)) is False                    # needed in 30 min: not yet
assert d.decide(0, False, need(900)) is True                      # within 15 min: on
assert d.decide(100, True, need()) is True and "kept on" in d.reason      # at least an hour once on
assert d.decide(100 + CAP.ALT_MIN_ON_S, True, need()) is False    # then off when not needed in the next hour
assert d.decide(0, True, need(3000)) is True                     # needed within the hour: stays on
assert d.decide(0, None, need(0)) is None

# ---- coordinator: the controller sees the judged state; the bias survives a restart
async def main():
    hass = ha_stub.Hass([])
    st = hass.states
    st.set("sensor.knmi_t", 3.0); st.set("sensor.hp_out", 3.0); st.set("switch.alt", "on")
    src = {"room": "sensor.room", "price": "sensor.price", "weather": "weather.w", "outdoor": "sensor.knmi_t",
           "heat_power": "sensor.h", "elec_power": "sensor.e", "outlet": "sensor.o", "outdoor_hp": "sensor.hp_out",
           "alt_sensor": "switch.alt"}
    c = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    await c.async_load()
    c.update_target()
    assert c.alt_reported is None and c.alt.state is None          # off by default: the switch is ignored
    c.settings["use_alt"] = True
    c.update_target()
    assert c.alt_reported == "on" and c.alt.state == "off", (c.alt_reported, c.alt.state)
    st.set("sensor.hp_out", -2.0); c.update_target()
    assert c.alt.state == "on"
    c.observer.bias_kw, c.observer.history = 0.42, [(1.0, 0.1, 0.42)]
    c._store.async_delay_save(c._stored, 0)
    c2 = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    c2._store = c._store
    await c2.async_load()
    assert c2.observer.bias_kw == 0.42 and c2.observer.history == [(1.0, 0.1, 0.42)]

asyncio.run(main())
print("cop/alt tests ok")
