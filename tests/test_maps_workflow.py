"""The maps workflow (tools/modelbuild/README.md "How to update the maps", "How to add a Model"): a round's maps block
becomes one build_maps job per Model, check_model.py says which Models are ready, and publish_maps.py puts a run's maps
on the maps branch (file per Series, manifest entry from the map header, README row, older versions removed, a
re-published version with other bytes refused)."""
import array, json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import rounds as R, check_model as CM, publish_maps as P, core
MF = core.load_module("map_file")

# ---- a maps block: one job per Model, the same as the jobs written out
m3 = R.resolve("MAPS3")
assert [j["name"] for j in m3["jobs"]] == ["MAPS3-MDC05J3E5", "MAPS3-MDC07J3E5", "MAPS3-MDC09J3E5"]
assert all(j["module"] == "build_maps" and "--map-version 2026.12.11-3" in j["flags"] and j["units"] == "159"
           and "--params tools/modelbuild/studies/params/sva19_kmA.json" in j["flags"] for j in m3["jobs"])
with open(os.path.join(ROOT, "custom_components/wp_optimizer/maps/manifest.json")) as f:
    shipped = [e["code"] for e in json.load(f)["maps"]]
assert R.maps_codes("supported", "J") == shipped
try:
    R.maps_jobs("X", {"maps": {"params": "p.json"}}, "J")
    raise AssertionError("a maps block without a version must fail")
except ValueError as e:
    assert "maps.version" in str(e)
print("maps block ok")

# ---- check_model: the shipped J Models are ready; a Model without a fitted parameter set is not, and says why
for c in shipped:
    assert CM.ready(c), (c, [x for x in CM.check(c) if not x[1]])
rows = {k: (ok, d) for k, ok, d in CM.check("WXG12ME8")}       # a Series without a fitted set
assert not CM.ready("WXG12ME8") and not rows["fitted"][0] and rows["fitted"][1].startswith("new Series") and "--round" in rows["fitted"][1]
assert CM.check("NOSUCH1")[0][:2] == ("model file", False)
# the fitted set is the current Fit round's set of the Series (ADR-0011), and the current round is consistent
from tools.modelbuild import current as CUR
assert dict((k, d) for k, _ok, d in CM.check("UDZ03KE5"))["fitted"] == CUR.series_set("K3") == "tools/modelbuild/rounds/R1/params/B/K3.json"
assert CUR.current()["round"] == "R1" and CUR.current()["variant"] == "B2" and not CUR.check(), CUR.check()
HC = core.load_module("hardware_config")
assert not any("params_set" in s for s in HC.load_series().values())    # the current set is the round's, not the Series file's
_cov = sum(len(CUR.set_models(p)) for p in CUR.sets().values())
assert _cov == 46, _cov                                                 # the current round covers every Fittable Model
assert all(CM.ready(c) for c in shipped), [c for c in shipped if not CM.ready(c)]   # every shipped Model is ready
print("check_model ok")

# ---- publish_maps on a scratch maps branch
tmp = tempfile.mkdtemp()
try:
    art, maps = os.path.join(tmp, "artifacts", "build-J-X-A1"), os.path.join(tmp, "maps")
    hw = os.path.join(tmp, "hardware")
    os.makedirs(art); os.makedirs(os.path.join(maps, "J")); os.makedirs(os.path.join(hw, "models"))
    open(os.path.join(hw, "models", "A1.yaml"), "w").write(
        "code: \"A1\"\nfrequency_limits:\n  - outdoor_c: -20\n    min_hz: 16\n    max_hz: 70\n    verified: \"2026-12-16\"\n"
        "  - outdoor_c: 7\n    min_hz: 16\n    max_hz: 60\n    verified: \"2026-12-16\"\n")
    from tools.modelbuild import limits as LIM
    FH = LIM.header("A1", hardware=hw)                   # every limit with its origin (ADR-0011 decision 12)
    V = {"origin": "verified", "date": "2026-12-16"}
    assert FH["frequency_limits"][1] == {"outdoor_c": 7, "min_hz": 16, "max_hz": 60, "min_stable_hz": None,
                                         "origin": {"min_hz": V, "max_hz": V, "min_stable_hz": None}}, FH
    def mk(code, ver, v=1.0, fh=None):
        head = {"format": MF.FORMAT, "code": code, "name": f"WH-{code} test", "model": f"WH-{code}", "series": "J",
                "map_version": ver, "points": 1, "built_at": "2026-12-12T00:00:00Z", "source": {"params": "x/p.json"},
                "interpolation_error_pct": {"other": {"n": 1}}, "order": ["hz"], "axes": {"hz": [30.0]},
                **(FH if fh is None else fh)}
        return MF.write(head, array.array("f", [v, v / 3]))
    open(os.path.join(maps, "J", "A1-2026.1.1-1.map.gz"), "wb").write(mk("A1", "2026.1.1-1"))
    json.dump({"format": 1, "maps": [{"code": "B2", "series": "J", "map_version": "2026.1.1-1", "sha256": "x"}]},
              open(os.path.join(maps, "manifest.json"), "w"))          # the maps index under its old name
    open(os.path.join(maps, "README.md"), "w").write("- `manifest.json`: per map the name\n\n"
                                                     "| Map version | Source | Notes |\n|---|---|---|\n")
    open(os.path.join(art, "A1-2026.2.1-1.map.gz"), "wb").write(mk("A1", "2026.2.1-1"))
    # a map whose frequency limits differ from its Model file: refused, nothing published
    bad = os.path.join(tmp, "bad", "build-J-X-A1"); os.makedirs(bad)
    open(os.path.join(bad, "A1-2026.2.1-1.map.gz"), "wb").write(
        mk("A1", "2026.2.1-1", fh={**FH, "frequency_limits": FH["frequency_limits"][:1]}))
    try:
        P.publish(os.path.dirname(bad), maps, hardware=hw)
        raise AssertionError("a frequency-limit mismatch published")
    except SystemExit as ex:
        assert "frequency_limits" in str(ex) and "Model file" in str(ex), ex
    assert os.path.exists(os.path.join(maps, "manifest.json"))                              # untouched
    out = P.publish(os.path.dirname(art), maps, note="first", run="42", hardware=hw)
    assert out["version"] == "2026.2.1-1" and out["codes"] == ["A1"] and "run 42" in out["message"]
    assert sorted(os.listdir(os.path.join(maps, "J"))) == ["A1-2026.2.1-1.map.gz"]          # the older one removed
    assert not os.path.exists(os.path.join(maps, "manifest.json"))                           # renamed once
    man = json.load(open(os.path.join(maps, "index.json")))
    e = {x["code"]: x for x in man["maps"]}
    assert set(e) == {"A1", "B2"} and e["A1"]["path"] == "J/A1-2026.2.1-1.map.gz" and e["A1"]["series"] == "J"
    assert e["A1"]["built_at"] and e["A1"]["source"] == {"params": "x/p.json"} and len(e["A1"]["sha256"]) == 64
    readme = open(os.path.join(maps, "README.md")).read()
    assert "| 2026.2.1-1 | A1, p.json, run 42 | first |" in readme and "- `index.json`: per map" in readme
    P.publish(os.path.dirname(art), maps, note="again", hardware=hw)                                    # same bytes: fine
    assert readme == open(os.path.join(maps, "README.md")).read()                            # no second row
    open(os.path.join(art, "A1-2026.2.1-1.map.gz"), "wb").write(mk("A1", "2026.2.1-1", 2.0))
    try:
        P.publish(os.path.dirname(art), maps, hardware=hw)
        raise AssertionError("other bytes under a published version must be refused")
    except SystemExit as x:
        assert "already published" in str(x)
    P.publish(os.path.dirname(art), maps, force=True, hardware=hw)
finally:
    shutil.rmtree(tmp)
print("publish_maps ok")

# ---- the maps' current limit: X (current_limit_a) × the manual's kW per A (max_input_kw / max_current_a), Model file only
from tools.modelbuild import aux_loads as AUX, build_maps as BM
_mf = lambda c: BM.read_yaml(os.path.join(BM.HW, "models", f"{c}.yaml"))
for _c, _kw in (("MDC05J3E5", 11 * 2.59 / 12), ("MDC07J3E5", 15 * 3.71 / 17), ("MDC09J3E5", 15 * 3.83 / 17),
                ("WDG05LE5", 12 * 2.93 / 13), ("WDG07LE5", 14.8 * 3.56 / 15.8), ("WDG09LE5", 14.8 * 3.56 / 15.8)):
    _p, _i = AUX.current_limit(_mf(_c))
    assert abs(_p - _kw) < 1e-3 and "warning" not in _i and all(_i["sources"].values()), (_c, _p, _i)
_d = dict(_mf("MDC07J3E5")); _d.pop("max_current_a")
_p, _i = AUX.current_limit(_d)
assert _p is None and "max_current_a" in _i["warning"], _i      # missing: no cut, said in the header
print("map current limit ok")

# ---- the column rules (map_file.column, through build_map with a solver passed in): at-limit fill above the
#      current limit; heat that stops rising ends the column; above the limit at the lowest Hz: no column
ax1 = {"rh": [80], "lpm": [12], "air": [7.0], "ret": [30.0], "hz": [20.0, 40.0, 60.0, 80.0]}
lin = lambda hz, air, ret, rh, lpm: (hz / 10.0, hz / 20.0)                          # heat 0.1·Hz, elec 0.05·Hz
col = list(BM.build_map(ax1, 2.5, lin))                                             # limit 2.5 kW: crossed at 50 Hz
assert col == [2.0, 1.0, 4.0, 2.0, 5.0, 2.5, 5.0, 2.5], col
col = list(BM.build_map({**ax1, "hz": [60.0, 80.0]}, 2.5, lin))                      # above the limit at the lowest Hz
assert all(x != x for x in col), col
flat = lambda hz, air, ret, rh, lpm: (min(hz, 40.0) / 10.0, hz / 20.0)              # heat stops rising at 40 Hz
col = list(BM.build_map({**ax1, "hz": [20.0, 40.0, 60.0]}, None, flat))
assert col[:4] == [2.0, 1.0, 4.0, 2.0] and all(x != x for x in col[4:]), col
none = lambda hz, air, ret, rh, lpm: (float("nan"), float("nan")) if hz > 50 else (hz / 10.0, hz / 20.0)
col = list(BM.build_map(ax1, None, none))                                           # no solve: the column ends
assert col[:4] == [2.0, 1.0, 4.0, 2.0] and all(x != x for x in col[4:]), col
# the axes' order (rh, lpm, air, ret, hz; hz fastest) and the lookup reading what build_map wrote
ax2 = {"rh": [50, 100], "lpm": [6, 18], "air": [-10.0, 10.0], "ret": [20.0, 40.0], "hz": [20.0, 40.0, 60.0]}
f2 = lambda hz, air, ret, rh, lpm: (0.1 * hz * (1 + 0.01 * air), 0.03 * hz + 0.001 * ret + 0.0001 * rh + 0.001 * lpm)
v2 = BM.build_map(ax2, None, f2)
u2 = MF.MapUnit({"order": ["rh", "lpm", "air", "ret", "hz"], "axes": ax2}, v2)
for pt in ((30.0, -10.0, 20.0, 50, 6), (50.0, 0.0, 30.0, 75, 12), (60.0, 10.0, 40.0, 100, 18)):
    got, want = u2.at_return(*pt), f2(*pt)
    assert all(abs(g - w) < 1e-4 for g, w in zip(got, want)), (pt, got, want)
_pw = BM.M.power
try:
    BM.M.power = lambda par, q, air, tw, rh, sh, **k: (0.01, q, 0.0)            # a cell with COP far above the cap
    BM._init(os.path.join(ROOT, "tools/modelbuild/studies/params/svp3_j_a.json"), 20.0)
    q, e = BM.point("MDC07J3E5", 30.0, 30.0, 15.0, 80.0, 12.0)
    assert abs(e - q / 20.0) < 1e-12, (q, e)                                   # heat kept, elec = heat / 20
    BM._init(os.path.join(ROOT, "tools/modelbuild/studies/params/svp3_j_a.json"), None)
    assert BM.point("MDC07J3E5", 30.0, 30.0, 15.0, 80.0, 12.0)[1] == 0.01       # no cap configured: unchanged
finally:
    BM.M.power = _pw
assert BM.read_yaml(os.path.join(ROOT, "tools/modelbuild/config/maps.yaml"))["cop_cap"] == 20
print("map column rules and COP cap ok")

# ---- config/aux_loads.yaml (ADR-0010): the EN 14511-3:2022 Annex F constants reproduce the limits of its Figure F.1
import math as _m
_ax = BM.read_yaml(os.path.join(ROOT, "tools/modelbuild/config/aux_loads.yaml"))
_pe = _ax["pump_efficiency"]
_eta = lambda p: 0.35844 * p * _pe["c20"] / ((1.7 * p + 17 * (1 - _m.exp(-0.3 * p))) * _pe["eei"])
assert abs(_eta(1.0) - 0.1250) < 5e-4 and abs(_eta(2500.0) - 0.4474) < 5e-4, (_eta(1.0), _eta(2500.0))
assert _ax["pump_share_flow"] in ("rated", "point") and _ax["keymark_heaters_on"] == ["expansion_vessel"]
print("aux loads config ok")
