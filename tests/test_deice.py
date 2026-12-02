"""The manual's deice rule at the real outdoor temperature (coordinator._check_deice_rule, defrost_now):
due after more than 35 min of heating once the outdoor pipe has been below the line for 3 min; not
while defrosting; the clock restarts after a start or a defrost."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.coordinator").WpoCoordinator
D = importlib.import_module("wpo.defrost")

def fresh(start_ts=0.0):
    return types.SimpleNamespace(_start_ts=start_ts, _defrost_end=None, _deice=D.DeiceRule(), defrost_rule={})

T_REAL = 2.0                       # real outdoor: line −8.4 °C; the lowered reading (−2.4 °C) would give −11.9
lim = D.deice_line(T_REAL)
c = fresh()
# 30 min heating with the pipe above the line, then below it
for m in range(0, 31):
    C._check_deice_rule(c, m * 60.0, True, False, lim + 2, T_REAL)
assert not C.defrost_now(c) and c.defrost_rule["below_line_min"] == 0
for m in range(31, 37):            # below the line from minute 31; at minute 34 it has been 3 min, but < 35 min heating
    C._check_deice_rule(c, m * 60.0, True, False, lim - 1, T_REAL)
    if m == 34:
        assert not C.defrost_now(c), c.defrost_rule
assert C.defrost_now(c) and c.defrost_rule["heating_min"] > 35, c.defrost_rule
# at the lowered reading the heat pump would still wait: the pipe is far above its own line
assert lim - 1 > D.deice_line(T_REAL - 4.4)
# a short dip back above the line restarts the 3 minutes
c = fresh()
for m in range(0, 40):
    C._check_deice_rule(c, m * 60.0, True, False, lim - 1 if m != 38 else lim + 1, T_REAL)
assert not C.defrost_now(c) and c.defrost_rule["below_line_min"] == 0.0, c.defrost_rule      # below again since minute 39
# not while defrosting, and the heating clock restarts after the defrost
c = fresh()
C._check_deice_rule(c, 0.0, True, True, lim - 1, T_REAL)
assert not C.defrost_now(c) and c.defrost_rule["defrosting"]
c._defrost_end = 3600.0
for m in range(0, 10):
    C._check_deice_rule(c, 3600.0 + m * 60.0, True, False, lim - 1, T_REAL)
assert not C.defrost_now(c) and c.defrost_rule["heating_min"] < 35
# no real temperature or no pipe: never due
c = fresh()
for m in range(0, 50):
    C._check_deice_rule(c, m * 60.0, True, False, None, T_REAL)
assert not C.defrost_now(c)
print("deice rule tests ok")
