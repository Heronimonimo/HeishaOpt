"""The Cycle-model fit is Series-generic (12 Dec 2026): the Series' hardware comes from its Series file (refrigerant,
displacement, rps per Hz, compressor datasheet, fan curve), per-Model parameters get start values for any Model, the
fan tie and the reference Model are data, and --base adds one Model to a fitted Series. The J keeps its values."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild.cycle_model import model as M, cycle as C, fan_curve as F
from tools.modelbuild import check_model as CM

J = ["MDC05J3E5", "MDC07J3E5", "MDC09J3E5"]
L = ["WDG05LE5", "WDG07LE5", "WDG09LE5"]

# ---- the Series' hardware from the Series file; the J values as the code had them before
assert M.series_of(J) == "J" and M.series_of(L) == "L"
try:
    M.series_of(["MDC05J3E5", "WDG05LE5"])
    raise AssertionError("a fit over two Series must be refused")
except SystemExit:
    pass
hw = M.apply_series("J")
assert hw["fluid"] == "R32" and C.V == 2.4e-5 and C.HZS == 1.0
assert C.DS == dict(te=7.0, tc=55.0, sh=11.0, tl=55.0, rps=57.5, q=6.855, p=2.515), C.DS
assert F.FAN_PTS == [(33.0, 520.0), (47.0, 560.0), (60.0, 670.0)]
assert M.PX.fluid() == "R32"
hw = M.apply_series("L")
assert M.PX.fluid() == "R290"
assert hw["fluid"] == "R290" and C.V == 4.2e-5 and C.HZS == 1.0 and C.DS["rps"] == 60.0 and C.DS["q"] == 8.075, hw
assert F.FAN_PTS == [(33.0, 440.0), (47.0, 490.0), (60.0, 560.0)]     # the L file's fan_curve
assert M.datasheet({"cv": 0.03, "e0": 0.8, "e1": 0.3}) is not None     # H420D7KZ* check value (13 Dec)
M.apply_series("J")

# ---- start values: the J's as listed, any other Model from its Model file
assert M.start_step("fs_MDC07J3E5", J) == (1.1, 0.1) and M.start_step("fm_MDC09J3E5_c", J) == (85.0, 6.0)
assert M.start_step("off_MDC07J3E5", J) == (0.02, 0.02)
s, st = M.start_step("fs_WDG07LE5", L)                          # J applied: no Series fan curve
assert abs(s - 490 / 440) < 1e-12 and st == 0.1, s            # rated fan speed / the reference Model's (the first)
assert abs(M.start_step("fs_WDG09LE5", L)[0] - 560 / 440) < 1e-12
assert M.start_step("fs_NOPE", L) == (1.0, 0.1)                # unknown fan speed: 1.0
fm, _ = M.start_step("fm_WDG07LE5_c", L)
assert fm == max(mx for _o, _mn, mx in C.read_model("WDG07LE5")[1])
assert M.start_step("off_WDG07LE5", L) == (0.02, 0.02)
assert M.model_of("fm_WDG07LE5_c") == "WDG07LE5" and M.model_of("fs_X") == "X" and M.model_of("off_X") == "X"
assert M.model_of("hzs") is None

# ---- the fan tie: old sets (no pair stored) tie the 9J to the 7J; a stored pair any two Models
par = {"fs_MDC07J3E5": 1.3, "fan_tie": 1.0}
assert M.fan_tie_pair(par) == ("MDC07J3E5", "MDC09J3E5")
assert M.rpm(par, 40.0, 0.0, "MDC09J3E5") == M.rpm(par, 40.0, 0.0, "MDC07J3E5")
par = {"fs_WDG07LE5": 1.2, "fan_tie": 1.5, "fan_tie_pair": ["WDG07LE5", "WDG09LE5"]}
assert abs(M.rpm(par, 40.0, 0.0, "WDG09LE5") - 1.5 * M.rpm(par, 40.0, 0.0, "WDG07LE5")) < 1e-9

# ---- --base: the base set fixed, only the new Model's own parameters free
base = M.load_params(os.path.join(ROOT, "tools/modelbuild/studies/params/sva19_kmA.json"))
free, fixed = M.base_split(base, ["MDC05J3E5", "MDC07J3E5"], J,
                           {"ks", "pfac", "fs_MDC07J3E5", "fs_MDC09J3E5", "off_MDC09J3E5"}, {"b": 3.0, "_fixed": ("fw",)})
assert free == {"fs_MDC09J3E5", "off_MDC09J3E5"}, free
assert all(fixed[k] == base[k] for k in base if k not in free and k not in ("_fixed", "fan_tie"))
assert set(M.BASE) | {"fw"} <= set(fixed["_fixed"])
assert fixed["fan_tie"] == 0.0                                  # the base set tied the 9J to the 7J: the new 9J gets its own
names, _unpack = M.make_unpack(free, fixed)
assert names == ["fs_MDC09J3E5", "off_MDC09J3E5"], names       # nothing shared refitted
for bad in ({"ks"}, set()):
    try:
        M.base_split(base, J, J, bad, {}) if not bad else M.base_split(base, ["MDC05J3E5"], J, bad, {})
        raise AssertionError("--base with nothing new to fit must be refused")
    except SystemExit:
        pass

# ---- check_model: which case and the round to write (a current round of only the J set: the L is a new Series)
import json, shutil, tempfile
from tools.modelbuild import current as CUR
_P, _sets = CM.PARAMS, CUR.sets
CM.PARAMS = tempfile.mkdtemp(dir=os.path.join(ROOT, "tools/modelbuild/cycle_model"))
shutil.copy(os.path.join(_P, "sva19_kmA.json"), CM.PARAMS)
CUR.sets = lambda name=None: {"J": os.path.join(CM.PARAMS, "sva19_kmA.json")}
try:
    case, body = CM.fit_plan("WDG07LE5", "SVX")
finally:
    shutil.rmtree(CM.PARAMS)
    CM.PARAMS = _P
assert case == "new Series" and '--models WDG05LE5,WDG07LE5,WDG09LE5' in body and 'round: "SVX"' in body and "--base" not in body
tmp = tempfile.mkdtemp(dir=os.path.join(ROOT, "tools/modelbuild/cycle_model"))    # a J set without the 9J: one Model added
try:
    d = json.load(open(os.path.join(CM.PARAMS, "sva19_kmA.json")))
    d["models"] = ["MDC05J3E5", "MDC07J3E5"]
    json.dump(d, open(os.path.join(tmp, "sva19_kmA.json"), "w"))
    CM.PARAMS = tmp
    CUR.sets = lambda name=None: {"J": os.path.join(tmp, "sva19_kmA.json")}
    assert [r for r in CM.check("MDC09J3E5") if r[0] == "fitted"][0][2].startswith("add Model")
    case, body = CM.fit_plan("MDC09J3E5", "SVX9")
    assert case == "add Model" and "--base tools/modelbuild/cycle_model/" in body and "/sva19_kmA.json" in body, body
    assert "--models MDC05J3E5,MDC07J3E5,MDC09J3E5 " in body and "--km-fix" in body and "--model-fan" in body
    assert "--fan-tie" not in body
finally:
    shutil.rmtree(tmp)
    CM.PARAMS, CUR.sets = _P, _sets
# a set of the current round points back to the study it came from (its flags)
assert CM._study_of("tools/modelbuild/rounds/R0/params/K3.json") == "tools/modelbuild/studies/params/nh1_k3.json"
print("cycle model series-generic fit ok")

# ---- the L fan curve (Series file) and the per-Model air flow (--model-airflow)
M.apply_series("L")
assert F.FAN_PTS == [(33.0, 440.0), (47.0, 490.0), (60.0, 560.0)] and C.FAN_FROM_SERIES
assert M.start_step("fs_WDG09LE5", L) == (1.0, 0.1)              # the curve gives the speed: no rated-rpm ratio on top
sc = M.airflow_scales(L)
assert sc["air_WDG05LE5"] == 1.0 and sc["air_WDG07LE5"] == 1.0 and abs(sc["air_WDG09LE5"] - 1.145 / 0.8933333333333333) < 1e-9
M.apply_series("J")
assert not C.FAN_FROM_SERIES and F.FAN_PTS == F.J_FAN_PTS
print("L fan curve and air flow ok")

# ---- the minimum frequency is a hard floor (default): a point solved below its Model's min_hz is computed at it
M.apply_series("J")
M.OPT.update(dedupe=True, max_steps="file", pin_max="below", pin_max_models=["MDC05J3E5"], km_fix=True, skip_low=True,
             pin_above=1.9, pin_plaus=1.3)
par = M.load_params(os.path.join(ROOT, "tools/modelbuild/studies/params/sva19_kmA.json"))
pts = sorted([x for x in M.load_points(J) if x["src"] in ("kmod", "pan")], key=lambda x: x["q"])[:12]
M.OPT["min_floor"] = False
old = M.residuals(par, pts, 5.0)
M.OPT["min_floor"] = True
new = M.residuals(par, pts, 5.0)
below = 0
for (x, p0, f0, q0), (_x, p1, f1, q1) in zip(old, new):
    mn = C.fminmax(x["lim"], x["ta"])[0]
    if f0 is not None and f0 < mn:
        below += 1
        assert f1 == mn and q1 is not None and x["floor"], (x, f0, f1)
    else:
        assert (p1, f1, q1) == (p0, f0, q0)
assert below > 0, "the lowest-load J points should include some below the minimum"
print("minimum floor ok:", below, "of", len(pts))

# ---- --fit-max-models: fitted fm_<model>_c/m/w, but a known step of the Model file stays an upper bound (owner,
# 15 Dec 2026): the Model keeps its known colder steps; a point under one is capped at it and never pinned
M.apply_series("L")
M.OPT.update(fit_max_models=["WDG07LE5"], pin_max="below", pin_max_models=[], max_steps="file")
pl = M.load_points(L)
assert all(x["steps"] == M.known_cold_steps("WDG07LE5") for x in pl if x["model"] == "WDG07LE5")
assert all(x["src"] != "kmax" for x in pl if M.step_cap(x) is not None)
x5 = next(x for x in pl if x["model"] == "WDG05LE5" and x["ta"] <= -10)     # not freed: the Model file's maximum
assert M.fmax_nominal({"fm_WDG07LE5_c": 81.0}, x5) == C.fminmax(x5["lim"], x5["ta"])[1] == 64.0
x7 = next(x for x in pl if x["model"] == "WDG07LE5" and x["ta"] <= -7)
assert M.fmax_nominal({"fm_WDG07LE5_c": 81.0, "fm_WDG07LE5_m": 70.0, "fm_WDG07LE5_w": 66.0}, x7) == M.step_cap(x7) == 77.0
x7["steps"] = None                                 # without a known step: the fitted band
assert M.fmax_nominal({"fm_WDG07LE5_c": 81.0, "fm_WDG07LE5_m": 70.0, "fm_WDG07LE5_w": 66.0}, x7) == 81.0
M.OPT["fit_max_models"] = []
M.apply_series("J")
# a Model whose file knows no maximum (max_hz null): read as None, its fitted maximum starts at FM_START_UNKNOWN
assert all(mx is None for _o, _mn, mx in C.read_model("UD09HE8")[1])
assert M.start_step("fm_UD09HE8_c", ["UD09HE8"]) == (M.FM_START_UNKNOWN, 12.0)
assert all(mx is not None for _o, _mn, mx in C.read_model("MXC09J3E8")[1])   # known somewhere: the null rows left out
print("fit max models ok")

# ---- the maximum is a hard ceiling (default): a point solved above its Model's maximum is computed at it
M.apply_series("J")
M.OPT.update(dedupe=True, max_steps="file", pin_max="below", pin_max_models=["MDC05J3E5"], km_fix=True, skip_low=False,
             pin_above=1.9, pin_plaus=1.3, fit_max_models=[], min_floor=True)
par = M.load_params(os.path.join(ROOT, "tools/modelbuild/studies/params/sva19_kmA.json"))
pts = sorted([x for x in M.load_points(J) if x["src"] in ("kmod", "pan")], key=lambda x: -x["q"])[:12]
M.OPT["max_ceiling"] = False
old = M.residuals(par, pts, 5.0)
M.OPT["max_ceiling"] = True
new = M.residuals(par, pts, 5.0)
above = 0
for (x, p0, f0, q0), (_x, p1, f1, q1) in zip(old, new):
    cap = M.fmax_ceiling(par, x)
    if f0 is not None and f0 > cap:
        above += 1
        assert f1 == cap and q1 is not None and x["ceil"], (x, f0, f1)
    else:
        assert (p1, f1, q1) == (p0, f0, q0)
print("maximum ceiling ok:", above, "of", len(pts))

# ---- --free fan_sc: one factor on the Series' fan curve (air flow and fan power follow the rpm)
assert abs(M.rpm({"fan_sc": 1.2}, 40.0, 7.0, "MDC05J3E5") - 1.2 * M.rpm({}, 40.0, 7.0, "MDC05J3E5")) < 1e-9
names, unpack = M.make_unpack({"fan_sc"}, {"_fixed": ()})
assert "fan_sc" in names and unpack([0.04, 0.8, 0.3, 0.45, 0.2, 2.0])["fan_sc"] == 1.4    # clamped 0.7-1.4
print("fan curve scale ok")

# ---- --free kleak: speed-independent leak; kleak 0 reproduces the set exactly, > 0 costs most at low Hz + high lift
_pj = M.load_params("tools/modelbuild/studies/params/svk1_j_A.json")
M.apply_series(M.series_of(["MDC07J3E5"]))
_cop = lambda p_, q, ta, tw: q / M.power(p_, q, ta, tw, 0.8, model="MDC07J3E5")[0]
assert _cop(_pj, 2.0, 7, 35) == _cop(dict(_pj, kleak=0.0), 2.0, 7, 35)
_lo = _cop(dict(_pj, kleak=0.03), 3.0, -7, 55) / _cop(_pj, 3.0, -7, 55)
_hi = _cop(dict(_pj, kleak=0.03), 8.0, 7, 35) / _cop(_pj, 8.0, 7, 35)
assert _lo < 0.95 and _hi > 0.98 and _lo < _hi, (_lo, _hi)
assert "kleak" in M.make_unpack({"kleak"}, {"_fixed": ()})[0]
_cap = M.leak_cap(_pj)                          # fit limit: the leak ≤ 15 % of the gross flow at 30 Hz, ratio 7
_un = M.make_unpack({"kleak"}, dict(_pj, _fixed=()))
_th = [_pj[n] for n in _un[0][:-1]] + [0.4]
assert abs(_un[1](_th)["kleak"] - _cap) < 1e-12 and 0.02 < _cap < 0.04, _cap
# the volumetric-efficiency check against the GMCC R32 map (ratio ~6.7): SVK1 J about 0.79 at every Hz
_vc = M.vol_eff_check(_pj)
assert abs(_vc["ratio"] - 6.75) < 0.02 and 0.76 < _vc["model"][30.0] < 0.81 and not _vc["in_band"], _vc
# the refrigerant states (CoolProp HEOS at grid nodes, linear between them) within 1e-5 of the equation of state
from tools.modelbuild.cycle_model import props as PX
for _te, _tc, _tl in ((-7.03, 41.37, 33.2), (2.51, 55.08, 49.9), (-21.9, 30.2, 24.0)):
    _g = (PX.psat(_tc), PX.suction(_te, 5.0), PX.dh_is(_te, 5.0, _tc), PX.h_liq(_tc, _tl))
    _x = (PX._psat(_tc), PX._suction(_te, 5.0), PX._dh_is(_te, 5.0, _tc), PX._h_liq(_tc, _tl))
    assert abs(_g[0] / _x[0] - 1) < 1e-6 and abs(_g[2] / _x[2] - 1) < 1e-5 and abs(_g[3] / _x[3] - 1) < 1e-5, (_g, _x)
    assert all(abs(a / b - 1) < 1e-5 for a, b in zip(_g[1], _x[1])), (_g, _x)
assert _cop(_pj, 3.0, -7, 55) == _cop(dict(_pj, r0=3.0), 3.0, -7, 55)             # --free r0: default 3 = old form
assert _cop(dict(_pj, r0=2.5), 3.0, -7, 55) < _cop(_pj, 3.0, -7, 55)               # peak lower: high ratio costs more
assert M.make_unpack({"r0"}, {"_fixed": ()})[1]([0.04, 0.8, 0.3, 0.45, 0.2, 9.0])["r0"] == 4.5
_res = [({"src": "pan", "model": "A", "ta": 2.0, "p": 1.0}, 1.1, 30.0, None),
        ({"src": "pan", "model": "A", "ta": 2.0, "p": 1.0}, 1.1, 30.0, None),
        ({"src": "kmod", "model": "A", "ta": -7.0, "p": 1.0}, 0.9, 30.0, None),
        ({"src": "pan", "model": "A", "ta": -20.0, "p": 1.0}, 2.0, 30.0, None)]
_cs = M.climate_scores(_res)                    # 2 °C: 320 h shared by the two Panasonic cells; -7 °C: 24 h; -20 °C out
assert _cs["hours"]["pan"] == {"n": 3, "n_out": 1, "mape": 10.0, "bias": 10.0}, _cs
assert abs(_cs["hours"]["all"]["bias"] - (320 * 10 - 24 * 10) / 344) < 0.01 and _cs["energy"]["keymark"]["mape"] == 10.0
# SVK4 options: defaults reproduce; the UA condenser is the LMTD form; e1/e0 bounded
import math as _m
assert M.cond_temp({"b": 3.0}, 7.0, 35.0, 30.0, 5.0) == 35.0 + 3 + 3.0 * (7.0 / 5.0) * 0.5
assert abs(M.cond_temp({"ua": 2.0}, 7.0, 35.0, 30.0, 5.0) - (_m.exp(10 / 7) * 35 - 30) / (_m.exp(10 / 7) - 1)) < 1e-9
assert _cop(dict(_pj, khr=0.0), 8.0, 7, 35) == _cop(_pj, 8.0, 7, 35)
assert _cop(dict(_pj, khr=0.1), 9.0, -7, 35) < _cop(_pj, 9.0, -7, 35)
_un = M.make_unpack({"ua"}, {"_fixed": (), "e1_rel": (0.11, 0.14)})
_pp = _un[1]([0.04, 0.8, 0.5, 0.45, 0.2, 30.0])
assert abs(_pp["e1"] - 0.14 * 0.8) < 1e-12 and _pp["ua"] == 15.0, _pp
for _ex in ({"kcu": 0.0}, {"ts0": 0.0}, {"ush": 0.0}, {"ksc": 0.0}):        # SVK6 terms: 0 reproduces the set
    assert _cop(dict(_pj, **_ex), 3.0, 2, 55) == _cop(_pj, 3.0, 2, 55), _ex
assert _cop(dict(_pj, ush=0.004), 2.0, 7, 55) < _cop(_pj, 2.0, 7, 55)               # shell loss costs heat
assert _cop(dict(_pj, kcu=0.02), 3.0, 2, 55) < _cop(_pj, 3.0, 2, 55)
assert _cop(dict(_pj, kcu=0.02, kcut=1.0), 3.0, 2, 55) != _cop(dict(_pj, kcu=0.02), 3.0, 2, 55)
assert _cop(dict(_pj, frte=2.0), 6.0, 7, 35) < _cop(_pj, 6.0, 7, 35)                # fin-surface frost reaches +7 °C
# --etav-form lin: 1 − cv0 − cv·(r − 1); the default form is untouched without it
_pl = dict(_pj, etav_form="lin", cv0=0.112, cv=0.003)
_rr = lambda te, tc: M.PX.psat(tc) / M.PX.psat(te)
assert abs(M._state(_pl, 7.0, 55.0, 50.0)[1] - (1 - 0.112 - 0.003 * (_rr(7.0, 55.0) - 1))) < 1e-9
assert M._state(dict(_pj, cv0=0.2), 7.0, 55.0, 50.0) == M._state(_pj, 7.0, 55.0, 50.0)
assert "cv0" in M.make_unpack({"cv0"}, {"_fixed": ()})[0]
_de = M.ds_eff(_pj)
assert abs(_de["ratio"] - _rr(M.v9.DS["te"], M.v9.DS["tc"])) < 0.01 and 0.5 < _de["eta_vol_r6.75"] < _de["eta_vol"] < 1, _de
print("leak term ok")

# ---- validate_oem: bias by coarse outdoor / outlet bands (owner, 13 Dec)
from tools.modelbuild import validate_oem as V
rows = [{"run": 1, "pred": 1.1, "elec": 1.0, "air": -10.0 if i < 40 else 5.0, "flow": 30.0 if i < 40 else 50.0, "fac": 1.0}
        for i in range(80)]
cb = V.coarse_bands(rows)
assert cb["by_air4"] == {"-40..-7": {"n": 40, "bias": 10.0}, "2..7": {"n": 40, "bias": 10.0}}, cb["by_air4"]
assert set(cb["by_flow3"]) == {"0..35", "45..90"} and set(cb) == {"by_air4", "by_air4_fac", "by_flow3", "by_flow3_fac"}
print("validation bands ok")
cx = V.cross([{"run": 1, "pred": 1.2, "elec": 1.0, "hz": 60.0, "flow": 50.0, "fac": 1.0} for _ in range(30)] +
             [{"run": 1, "pred": 1.0, "elec": 3.0, "hz": 25.0, "flow": 30.0, "fac": 1.0} for _ in range(30)])
assert cx == {"22..30|0..35": {"n": 30, "bias": -66.7, "energy_pct": 75.0}, "55..90|45..90": {"n": 30, "bias": 20.0, "energy_pct": 25.0}}, cx
print("hz x outlet cross table ok")

# ---- validate_oem: bias trends (slope per 10 units, within-unit, joint with unit fixed effects)
import math as _m, random as _rnd
_rnd.seed(1)
rows = [{"sid": s_, "ts": i * 300, "run": 1, "elec": 1.0, "pred": _m.exp(0.05 * (hz - 50) / 10 + 0.02 * s_), "fac": 1.0,
         "lpm": 12 + _rnd.random(), "dt": 4 + _rnd.random(), "flow": _rnd.uniform(28, 50), "air": _rnd.uniform(-5, 10),
         "heat": 3 + _rnd.random(), "hz": hz, "steady": 1}
        for s_ in (1, 2) for i, hz in enumerate(_rnd.uniform(20, 80) for _ in range(600))]
t = V.trends(rows, boot=5)
assert abs(t["vars"]["hz"]["within_unit_pct_per_10"] - 5.0) < 0.3 and abs(t["joint_all"]["coef"]["hz"]["pct_per_10"] - 5.0) < 0.3, t["vars"]["hz"]
assert abs(t["joint_all"]["coef"]["flow"]["pct_per_10"]) < 0.3
rows[0]["hz"] = -193558.0                       # a glitch sample is left out of its window mean
assert all(0 <= w["hz"] <= 150 for w in V.q15_rows(rows, False))
_r = [{"lpm": 0.9, "heat": 3.0}, {"lpm": 1.0, "heat": 4.0}, {"lpm": 0.95, "heat": 2.0}, {"lpm": 0.0, "heat": 0.0}]
_d = V.lpm_check(_r)                            # m³/h reported → l/min
assert _d["scale"] > 16 and abs(_r[1]["lpm"] - 16.67) < 0.01 and _r[3]["lpm"] == 0.0, (_d, _r)
_r = [{"lpm": 14.0, "heat": 3.0}, {"lpm": 0.5, "heat": 3.0}, {"lpm": 15.0, "heat": 3.0}]
assert V.lpm_check(_r)["running_rows_lpm_dropped"] == 1 and _r[1]["lpm"] is None and _r[0]["lpm"] == 14.0
assert V.raw_glitches({0: {"heatpump_heat": 93830.0}, 1: {"heatpump_heat": 3000.0}})["heatpump_heat"] == 1
_rows = V.rows5({t * 60: {"heatpump_heat": 3000.0 if t else 93830.0, "heatpump_elec": 800.0} for t in range(5)})
assert abs(_rows[0]["heat"] - 3.0) < 1e-9, _rows
print("bias trends ok")
