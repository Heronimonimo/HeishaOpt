"""HeishaOpt's generated HeishaMon rules in HeishaMon's own rules engine (the host harness of Egyras/HeishaMon,
Examples/Rules/harness: the firmware's rules.cpp compiled with g++, the same validation as an upload, scripted
scenarios with the commands the rules send). Run by the Tests workflow (job heishamon-rules):

    python3 tests/heishamon_harness.py <path to the built harness binary>

Every Series with a deice line must parse; the J's rules (offset -6 K, slope -0.16 K/K) must force a defrost exactly
when the service manual's condition holds on the real outdoor temperature, and not otherwise. Not a test_*.py: the
shard runner has no harness."""
import importlib, os, subprocess, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "modelbuild", "hw")]; sys.modules["wpo"] = pkg
HR = importlib.import_module("wpo.heatpump.heishamon_rules")
HC = importlib.import_module("wpo.hardware_config")

HARNESS = sys.argv[1]
SERIES, MODELS = HC.load_series(), HC.load_models()


CURVE = [(-20, 46), (-10, 40), (15, 25)]      # the fallback's heating curve, in the rules


def rules_for(code, duty=94, **kw):
    m = MODELS[code]
    v, why = HR.guard_values(code, HC.deice_condition(HC.resolve(m, SERIES[m["series"]])), -6.0, -0.16)
    return None if v is None else HR.generate(v, duty, curve=CURVE, w_max=42, **kw)


def run(rules_text, scenario=None):
    d = tempfile.mkdtemp(prefix="hm_")
    rp = os.path.join(d, "rules.txt")
    open(rp, "w").write(rules_text)
    args = [HARNESS, rp, "parse"]
    if scenario is not None:
        sp = os.path.join(d, "scenario.txt")
        open(sp, "w").write(scenario)
        args[2] = sp
    p = subprocess.run(args, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


fails = 0
# every Model with a deice line parses (one per Series), with and without the pump duty
seen = set()
for code in sorted(MODELS):
    sid = MODELS[code].get("series")
    if sid in seen:
        continue
    r = rules_for(code)
    if r is None:
        continue
    seen.add(sid)
    for text in (r.text, rules_for(code, None).text, rules_for(code, tank_normal=48.0, mode_normal=4).text):
        rc, out = run(text)
        print(f"{'ok  ' if rc == 0 else 'FAIL'} parse {code} (Series {sid}, {r.marker})")
        if rc:
            fails += 1
            print(out[-2000:])
assert {"J", "L"} <= seen, seen

# the J: scenarios (reading -6 with the sensor on → real 0 °C → line -10 °C; reading -1 → real 5.95 °C → line -6 °C)
J = rules_for("MDC05J3E5").text
PRE = """silent Alt_External_Sensor {alt}
silent Outside_Temp {out}
silent Defrosting_State 0
silent Compressor_Freq 40
silent Outside_Pipe_Temp {pipe}
silent Z1_Heat_Request_Temp {target}
silent Heatpump_State 1
silent Max_Pump_Duty 94
silent Z1_Heat_Curve_Outside_Low_Temp -10
silent Z1_Heat_Curve_Outside_High_Temp 15
silent Z1_Heat_Curve_Target_Low_Temp 40
silent Z1_Heat_Curve_Target_High_Temp 25
boot
"""
SCEN = {
    # pipe 2 K under the line: forced after more than 35 min of heating, not before; after the defrost the counters
    # start again (the next one again after 36 min)
    "pipe below the line": (dict(alt=1, out=-6, pipe=-12, target=30), """
adv 2159
expectnone
adv 1
expectcmd SetForceDefrost 1
set Defrosting_State 1
adv 600
expectnone
set Defrosting_State 0
adv 2100
expectnone
adv 60
expectcmd SetForceDefrost 1
"""),
    # pipe above the line: the manual's auto force after 3 h of heating below 5 °C (real), not before
    "auto force after 3 h": (dict(alt=1, out=-6, pipe=-9, target=30), """
adv 6000
set Z1_Heat_Request_Temp 31
adv 4799
expectnone
adv 1
expectcmd SetForceDefrost 1
"""),
    # the alternative sensor off: the heat pump judges itself, the guard does nothing
    "sensor off": (dict(alt=0, out=0, pipe=-12, target=30), """
adv 6000
set Z1_Heat_Request_Temp 31
adv 4700
expectnone
"""),
    # warm (real 5.95 °C): line -6 °C, pipe -5 above it, no auto force at or above 5 °C
    "warm": (dict(alt=1, out=-1, pipe=-5, target=30), """
adv 6000
set Z1_Heat_Request_Temp 31
adv 5000
expectnone
"""),
    # HeishaOpt silent for 3 h: the alternative sensor back, then the water target from the heating curve at the real
    # outdoor temperature (5.95 °C on the curve -10/40 .. 15/25: 30.4 → 30)
    "dead-man": (dict(alt=1, out=-1, pipe=-5, target=28), """
adv 10800
expectnone
adv 1
expectcmd SetAltExternalSensor 0
adv 105
expectcmd SetZ1HeatRequestTemperature 30
"""),
    # #52: hours of fallback in direct mode, where the heat pump stores every water target in Target_High. The target
    # stays the curve's at a steady outdoor temperature (before b33 it crept up to the cold point's), follows the
    # weather both ways, and stops at Max flow temperature (42)
    "dead-man for hours": (dict(alt=0, out=6, pipe=-5, target=28), """
silent Z1_Heat_Curve_Target_High_Temp 28
adv 10801
adv 105
expectcmd SetZ1HeatRequestTemperature 30
set Z1_Heat_Request_Temp 30
set Z1_Heat_Curve_Target_High_Temp 30
adv 21600
expectnone
set Outside_Temp -20
adv 1800
expectcmd SetZ1HeatRequestTemperature 42
set Z1_Heat_Request_Temp 42
set Z1_Heat_Curve_Target_High_Temp 42
adv 21600
expectnone
set Outside_Temp 17
adv 1800
expectcmd SetZ1HeatRequestTemperature 25
set Z1_Heat_Request_Temp 25
set Z1_Heat_Curve_Target_High_Temp 25
adv 7200
expectnone
"""),
}
for name, (vals, body) in SCEN.items():
    rc, out = run(J, PRE.format(**vals) + body)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} scenario J: {name}")
    if rc:
        fails += 1
        print(out[-3000:])
# DHW only between runs (heatpump/dhw_only.py): HeishaOpt silent for 3 h with the heat pump on DHW only: after the
# water target (31 at 5 °C) and the Normal tank target the operating mode goes back, tried again every 5 minutes
JM = rules_for("MDC05J3E5", tank_normal=48.0, mode_normal=4).text
MODE_PRE = """silent DHW_Target_Temp 40
silent Operating_Mode_State {mode}
""" + PRE
TAKEN = """
adv 10801
adv 105
expectcmd SetZ1HeatRequestTemperature 31
set Z1_Heat_Request_Temp 31
adv 35
expectcmd SetDHWTemp 48
set DHW_Target_Temp 48
"""
COLD, WARM = dict(alt=0, out=5, pipe=-5, target=28), dict(alt=0, out=18, pipe=5, target=28)
MODE_SCEN = {
    "back from DHW only, until it is taken": (3, COLD, TAKEN + """
adv 35
expectcmd SetOperationMode 4
adv 300
expectcmd SetOperationMode 4
set Operating_Mode_State 4
adv 3600
expectnone
"""),
    "another mode is left alone": (0, COLD, TAKEN + """
adv 3600
expectnone
"""),
    "HeishaOpt is back before it is taken": (3, COLD, TAKEN + """
adv 35
expectcmd SetOperationMode 4
set Z1_Heat_Request_Temp 34
adv 3600
expectnone
"""),
    "warm weather: only once it gets colder": (3, WARM, """
adv 10801
adv 105
expectcmd SetZ1HeatRequestTemperature 25
set Z1_Heat_Request_Temp 25
adv 35
expectcmd SetDHWTemp 48
set DHW_Target_Temp 48
adv 1200
expectnone
silent Outside_Temp 10
adv 40
expectcmd SetOperationMode 4
set Operating_Mode_State 4
adv 340
expectnone
"""),
    "HeishaOpt alive: nothing": (3, COLD, """
adv 7200
set Z1_Heat_Request_Temp 29
adv 7200
set Z1_Heat_Request_Temp 28
adv 7200
expectnone
"""),
}
for name, (mode, vals, body) in MODE_SCEN.items():
    rc, out = run(JM, MODE_PRE.format(mode=mode, **vals) + body)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} scenario DHW only: {name}")
    if rc:
        fails += 1
        print(out[-3000:])
# the fallback alone, without the defrost guard (no alternative-sensor boost; a K has no deice line, #126): it parses, the
# same dead-man and DHW-only scenarios, and it never forces a defrost
v, _why = HR.fallback_values("UDZ05KE5", -6.0, -0.16)
K = HR.generate(v, 94, curve=CURVE, w_max=42, guard=False).text
KM = HR.generate(v, 94, curve=CURVE, w_max=42, tank_normal=48.0, mode_normal=4, guard=False).text
for text in (K, KM, HR.generate(v, None, curve=CURVE, w_max=42, guard=False).text):
    rc, out = run(text)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} parse the fallback alone")
    fails += rc != 0
only = [("dead-man", K, PRE.format(**SCEN[n][0]) + SCEN[n][1], n) for n in SCEN if n.startswith("dead-man")]
only += [("DHW only", KM, MODE_PRE.format(mode=m, **vals) + body, n) for n, (m, vals, body) in MODE_SCEN.items()]
only += [("no defrost", K, PRE.format(alt=1, out=-6, pipe=-20, target=28) + "\nadv 7200\nexpectnone\n", "pipe far below the line")]
for kind, text, body, name in only:
    rc, out = run(text, body)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} scenario fallback alone, {kind}: {name}")
    if rc:
        fails += 1
        print(out[-3000:])
# the frost valve guard (#143), next to the fallback: HeishaOpt sends a target now and then, so the fallback stays quiet
FV = HR.generate(v, 94, curve=CURVE, w_max=42, tank_normal=48.0, mode_normal=4, guard=False, frost=True).text
FV_PRE = """silent ThreeWay_Valve_State {valve}
silent Main_Hex_Outlet_Temp {hex}
silent Pump_Flow {flow}
""" + MODE_PRE.format(mode=3, alt=0, out=2, pipe=2, target=28).replace("Compressor_Freq 40", "Compressor_Freq {hz}")
STILL = dict(valve=0, hex=10, flow=0, hz=0)
START = """
adv 60
expectnone
adv 60
expectcmd SetPump 1
set Pump_Flow 23
"""
END = """
adv 60
expectcmd SetPump 0
"""
FV_SCEN = {
    # warm at once: still 2 minutes, then off; the next round only once it is cold again
    "a round": (STILL, START + """
set Main_Hex_Outlet_Temp 22
adv 60
expectnone
""" + END + """
set Pump_Flow 0
adv 3600
expectnone
set Main_Hex_Outlet_Temp 10
adv 60
expectcmd SetPump 1
"""),
    "warm after 3 minutes": (STILL, START + "\nadv 120\nexpectnone\nset Main_Hex_Outlet_Temp 15\n" + END),
    # a cold house: 5 minutes, then a pause of 30
    "it stays cold": (STILL, START + "\nadv 240\nexpectnone\n" + END + """
set Pump_Flow 0
adv 1740
expectnone
adv 60
expectcmd SetPump 1
"""),
    "the stop is lost": (STILL, START + "\nset Main_Hex_Outlet_Temp 20\nadv 60\n" + END + END + "\nadv 600\nexpectnone\n"),
    "HeishaMon restarted in a round": (dict(STILL, flow=23, hex=20), "\nadv 120\nexpectnone\n" + END),
    "HeishaMon restarted, the compressor on": (dict(STILL, flow=23, hz=30), "\nadv 3600\nexpectnone\n"),
    "11 °C": (dict(STILL, hex=11), "\nadv 3600\nexpectnone\n"),
    "the compressor on": (dict(STILL, hz=30), "\nadv 3600\nexpectnone\n"),
    "the water flows": (dict(STILL, flow=9), "\nset Heatpump_State 1\nsilent Operating_Mode_State 4\nadv 3600\nexpectnone\n"),
    "the valve on the tank": (dict(STILL, valve=1), "\nadv 3600\nexpectnone\n"),
}
rc, out = run(FV)
print(f"{'ok  ' if rc == 0 else 'FAIL'} parse with the frost valve guard")
fails += rc != 0
for name, (vals, body) in FV_SCEN.items():
    rc, out = run(FV, FV_PRE.format(**vals) + body)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} scenario frost valve guard: {name}")
    if rc:
        fails += 1
        print(out[-3000:])
# ... and the fallback's own scenarios are the same with it in (warm water: no rounds)
for n, (m, vals, body) in MODE_SCEN.items():
    rc, out = run(FV, "silent Main_Hex_Outlet_Temp 25\nsilent Pump_Flow 15\nsilent ThreeWay_Valve_State 0\n" + MODE_PRE.format(mode=m, **vals) + body)
    print(f"{'ok  ' if rc == 0 else 'FAIL'} scenario DHW only with the frost valve guard: {n}")
    if rc:
        fails += 1
        print(out[-3000:])
sys.exit(1 if fails else 0)
