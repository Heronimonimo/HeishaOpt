"""Defrost advice: force one early when it pays (never after the natural one), not when the heat pump
already defrosts often, prefer cheap moments; and the live deice rule at the real outdoor temperature."""
import importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
DP = importlib.import_module("wpo.defrost_plan")
C = importlib.import_module("wpo.coordinator")
F = importlib.import_module("wpo.frost")

DM = {"rates": {"1": 0.2, "-1": 1.0}, "q_ref": 3.0, "gamma": 1.0, "el_kwh": 0.10, "heat_kwh": -0.22, "dur_min": 8.0}


def steps(t_out, n=96, price=lambda k: 0.30, q=3.0, cop=3.6):
    return [{"ts": k * 900.0, "q_set": q, "cop": cop, "price": price(k), "t_out": t_out} for k in range(n)]


# mild frost, flat price: the ice builds slowly (natural every ~5 h) -> forcing earlier does not pay
st = steps(2.5)
a = DP.plan_defrost(st, 0.0, -3600.0, 4 * 60, DM, 0.09)
print("mild, flat price:", a)
assert a["force_at"] is None and a["natural_at"] == 16 * 900

# colder: the heat pump already defrosts every hour (1.0/h); nothing to gain
st = steps(-1.5)
a = DP.plan_defrost(st, 0.0, -1800.0, 30, DM, 0.09)
print("cold:", a)
assert a["force_at"] is None and any(x["defrost"] == "natural" for x in st)

# the natural one falls in an expensive hour, with a cheap window before it: forced in the window
st = steps(2.5, price=lambda k: 0.10 if 8 <= k < 12 else (0.60 if 14 <= k < 20 else 0.30))
a = DP.plan_defrost(st, 0.0, -3600.0, 4 * 60, DM, 0.09)
print("cheap window before an expensive natural one:", a)
assert a["force_at"] is not None and 8 * 900 <= a["force_at"] < 12 * 900 and a["force_at"] < a["natural_at"]
assert st[int(a["force_at"] // 900)]["defrost"] == "forced"

# long since the last defrost, but little ice (the frost model expects the natural one in 5 h): no forcing
st = steps(2.9, q=2.5)
a = DP.plan_defrost(st, 0.0, -7 * 3600.0, 300, DM, 0.09)
print("7 h since, little ice:", a)
assert a["force_at"] is None and a["ice"] < 0.3

# switched off, or no frost
assert DP.plan_defrost(steps(2.5), 0.0, -3600.0, 240, DM, 0.0)["force_at"] is None
assert DP.plan_defrost(steps(10.0), 0.0, -3600.0, None, DM, 0.09)["force_at"] is None

# ---- live deice rule with the real outdoor temperature
c = types.SimpleNamespace(_below_since=None, _start_ts=0.0, _defrost_end=None, defrost_rule={})
rule = lambda now, pipe, t_real, running=True, dfr=False: C.WpoCoordinator._check_deice_rule(c, now, running, dfr, pipe, t_real)
lim = F.line(3.0)                                     # −7.6 °C at +3 °C real
rule(40 * 60, lim - 0.5, 3.0); assert not c.defrost_rule["due"]          # just below: not yet 3 min
rule(44 * 60, lim - 0.5, 3.0); assert c.defrost_rule["due"], c.defrost_rule
c._below_since, c._start_ts = None, 0.0
rule(20 * 60, lim - 1, 3.0); rule(25 * 60, lim - 1, 3.0); assert not c.defrost_rule["due"]   # < 35 min heating
c._below_since = None
rule(50 * 60, lim + 0.5, 3.0); assert not c.defrost_rule["due"] and c._below_since is None   # above the line
# with a lowered reading (−4.5 K) the heat pump's own line would be lower: the real temperature decides here
assert F.line(3.0 - 4.5) < lim
# a planned early defrost needs ice on the coil: the pipe near the line (30 Nov: pipe −2, line −6.2 → no)
ice = lambda pipe, lim: C.WpoCoordinator.ice_seen(types.SimpleNamespace(defrost_rule={"pipe": pipe, "line_real": lim}))
assert not ice(-2.0, -6.2) and ice(-4.5, -6.2) and not ice(None, -6.2)
print("defrost plan tests ok")
