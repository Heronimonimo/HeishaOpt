"""Table COP × low-load factor (and its fit), the alternative sensor's actual state judged from the
outdoor reading (HeishaMon's reported state can stick), and the bias correction surviving a restart."""
import asyncio, importlib, os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.model")
O = importlib.import_module("wpo.optimizer")
HT = importlib.import_module("wpo.hp_tables")
CAP = importlib.import_module("wpo.capacity")
C = importlib.import_module("wpo.coordinator")
T = HT.TABLES["MDC05J3E5"]

# ---- low-load factor: bonus at low speed, none at and above 45 Hz
p = M.Params(cop_part=0.12, hz_kw0=0.14, hz_kw1=0.0046)
assert abs(M.part_load(p, 0.0, 3.0) - 1.12) < 1e-9
lo, hi = M.part_load(p, 2.5, 3.0), M.part_load(p, 7.0, 3.0)        # ~16 Hz, ~45 Hz
assert lo > 1.07 and hi == 1.0, (lo, hi)

# ---- the optimiser's COP with cop_from_table: table × factor
s = O.Settings(table=T, cop_from_table=True, flow_max=45)
f, c, pel = O._heat(p, s, 2.5, 21.0, 3.0)
assert abs(c - HT.cop(T, 3.0, f) * M.part_load(p, 2.5, 3.0)) < 1e-9 and abs(pel - 2.5 / c) < 1e-9

# ---- fit: synthetic hours made with a known bonus (0.15) and kW per Hz are recovered
random.seed(1)
rows = []
for k in range(300):
    out, flow, q = random.uniform(-3, 10), random.uniform(30, 39), random.uniform(1.5, 6.5)
    true = M.Params(cop_part=0.15, hz_kw0=0.10, hz_kw1=0.004, hz_c=0.5)
    hz = M.hz_at(true, q, out)
    cm = HT.cop(T, out, flow) * M.part_load(true, q, out) * random.uniform(0.97, 1.03)
    rows.append({"ts": k * 3600.0, "q": q, "pel": q / cm, "out": out, "flow": flow, "f": hz, "fmin": max(15.0, hz - 2), "dhw": 0.0})
rows.append({**rows[0], "ts": 1e6, "fmin": 0.0, "pel": 5.0})          # a start-stop hour: left out
tab = M.fit_cop_table(rows, T)
print("table fit:", tab)
assert tab["hours"] == 300 and abs(tab["cop_part"] - 0.15) < 0.03 and abs(tab["hz_kw0"] - 0.10) < 0.005
assert abs(tab["hz_c"] - 0.5) < 0.05 and abs(tab["hz_kw1"] - 0.004) < 0.0005, tab
# hours at nearly one speed cannot tell the offset from the slope: a line through zero
narrow = [r for r in rows if 24 <= r["f"] <= 30]
tn = M.fit_cop_table(narrow, T)
assert tn is not None and tn["hz_c"] == 0.0, tn
assert abs(tab["electricity_fitted"] - 1.0) < 0.02 < abs(tab["electricity_table"] - 1.0)
assert M.fit_cop_table(rows[:10], T) is None

# ---- alternative sensor: judged from reading − real (on ≈ −4.5, off ≈ +1), with hysteresis
off = {"off": 1.0, "on": -4.5}
a = CAP.AltState()
assert a.update(-2.0, 3.0, off, "on") == "on"            # −5: on
assert a.update(3.0, 3.0, off, "on") == "off"            # 0 while HeishaMon still says on: off
assert a.update(1.0, 3.0, off, "on") == "off"            # −2: inside the band, stays off
assert a.update(-1.0, 3.0, off, "off") == "on"           # −4: on
assert a.update(None, 3.0, off, "off") == "off" and a.source.startswith("reported")
# polluted offsets (learned with a stuck switch) are pulled back apart
ro = CAP.ReadingOffset({"off": 1.0, "on": -1.78})
assert ro.value["on"] == -3.0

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
