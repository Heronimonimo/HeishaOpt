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


def rules_for(code, duty=94):
    m = MODELS[code]
    v, why = HR.guard_values(code, HC.deice_condition(HC.resolve(m, SERIES[m["series"]])), -6.0, -0.16)
    return None if v is None else HR.generate(v, duty, curve=CURVE, w_max=42)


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
    for text in (r.text, rules_for(code, None).text):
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
sys.exit(1 if fails else 0)
