"""The unit pages' data for points vs model, map slices and map differences
(tools/modelbuild/unit_pages/data.py, ADR-0011 decision 16): one Model of R0 (K3, UDZ03KE5) solved in
a temporary cache. Needs CoolProp, as the model build."""
import json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild.unit_pages import data as D

CODE, KEY = "UDZ03KE5", "round:R0"
tmp = tempfile.mkdtemp()
r0 = next(r for r in D.list_rounds() if r["name"] == "R0")
k3 = r0["sets"]["K3"]
assert D.set_for(KEY, CODE) == k3 and D.set_for(KEY, "NOPE") is None
assert CODE in D.source_models(KEY) and "MDC05J3E5" in D.source_models(KEY)

# points vs model: every public heating point once, the scored ones with the score's own errors
t0 = time.time()
rows, problem = D.points(CODE, KEY, cache_dir=tmp)
dt = time.time() - t0
assert problem is None and rows, problem
srcs, table = D._table_index(CODE)
assert len(rows) == len(table), (len(rows), len(table))                      # each public point listed once
assert {r["source"] for r in rows} == {"KEYMARK", "Panasonic"}
km = [r for r in rows if r["source"] == "KEYMARK"]
assert all(r["subtype"] == srcs[r["src"]]["subtype"] for r in km) and all(r["climate"] for r in km)
scored = [r for r in rows if r["scored"]]
assert scored and all(r["elec_pred_kw"] and r["cop_pred"] and r["err_elec_pct"] is not None for r in scored)
assert all(r["note"].startswith("not scored") and r["err_elec_pct"] is None for r in rows if not r["scored"])
for r in scored:                                                              # the errors as defined
    assert abs(r["err_elec_pct"] - 100 * (r["elec_pred_kw"] / r["elec_kw"] - 1)) < 0.1, r
    assert abs(r["err_cop_pct"] - 100 * (r["cop_pred"] / r["cop"] - 1)) < 0.1, r
    assert (r["err_heat_pct"] is None) == (r["regime"] == "at the point's heat"), r
sc = D.score_set(k3, cache_dir=tmp)["per_model"][CODE]                        # the same points as the Scores view
for g, name in (("keymark", "KEYMARK"), ("pan", "Panasonic")):
    e = [abs(r["err_elec_pct"]) for r in scored if ("pan" if r["source"] == "Panasonic" else "keymark") == g]
    assert len(e) == sc[g]["n"] and abs(sum(e) / len(e) - sc[g]["mape"]) < 0.05, (g, len(e), sc[g])
t1 = time.time()
again, _ = D.points(CODE, KEY, cache_dir=tmp)
assert again == rows and time.time() - t1 < 1.0                              # from the disk cache
w = D.mark_worst(rows, 3)
ranked = sorted((r for r in w if r["worst"]), key=lambda r: r["worst"])
assert [r["worst"] for r in ranked] == [1, 2, 3]
assert abs(ranked[0]["err_elec_pct"]) == max(abs(r["err_elec_pct"]) for r in scored)
assert all(r["worst"] is None for r in D.mark_worst(rows, 0))

# limits at an outdoor temperature, the operating range
lim = [{"outdoor_c": -20, "min_hz": 20, "max_hz": 60}, {"outdoor_c": -7, "min_hz": 18, "max_hz": 70},
       {"outdoor_c": 7, "min_hz": 16, "max_hz": None}]
assert D._hz_at(lim, None, -25) == (20, 60) and D._hz_at(lim, None, 0) == (18, 70)
assert D._hz_at(lim, None, 10) == (16, 70)                                    # unknown maximum: the colder one
assert D._hz_at(lim, [{"up_to_c": -10, "max_hz": 55}, {"up_to_c": None, "max_hz": 65}], -12) == (20, 55)
assert D._hz_at(lim, [{"up_to_c": -10, "max_hz": 55}, {"up_to_c": None, "max_hz": 65}], 0) == (18, 65)
rng = {"outdoor_c": {"min": -20, "max": 35}, "outlet_c": {"min": 20, "max": [{"outdoor_c": -15, "max": 55},
                                                                               {"outdoor_c": -10, "max": 60}]}}
assert D._in_range(rng, -20, 55) and not D._in_range(rng, -20, 56) and D._in_range(rng, -12.5, 57.5)
assert not D._in_range(rng, -12.5, 58) and D._in_range(rng, 0, 60) and not D._in_range(rng, -21, 35)
assert not D._in_range(rng, 0, 15)

# a small grid solved from the set: the capacity above the minimum's heat, cached by the set, the limits and the grid
airs, flows = [-15.0, 2.0, 7.0], [35.0, 55.0]
t0 = time.time()
g = D.model_grid(CODE, KEY, cache_dir=tmp, airs=airs, flows=flows)
gdt = time.time() - t0
assert not g.get("error"), g
assert len(g["rows"]) == 6 and g["basis"].startswith("solved from tools/modelbuild/rounds/R0/params/K3.json")
for r in g["rows"]:
    assert r["in_range"] and r["max_hz"] > r["min_hz"] > 0, r
    assert r["heat_max_kw"] > r["heat_min_kw"] > 0 and 0.5 < r["cop_max"] < 20 and 0.5 < r["cop_min"] < 20, r
    assert abs(r["cop_max"] - r["heat_max_kw"] / r["elec_max_kw"]) < 1e-3
by = {(r["outdoor_c"], r["flow_c"]): r for r in g["rows"]}
assert by[(7.0, 35.0)]["cop_max"] > by[(7.0, 55.0)]["cop_max"] and by[(7.0, 35.0)]["cop_max"] > by[(-15.0, 35.0)]["cop_max"]
t1 = time.time()
assert D.model_grid(CODE, KEY, cache_dir=tmp, airs=airs, flows=flows)["cached"] and time.time() - t1 < 1.0
assert D.model_grid(CODE, "round:R0", cache_dir=tmp, airs=airs, flows=[35.0])["cached"] is False   # another grid
assert D.model_grid("NOPE", KEY, cache_dir=tmp).get("error")

# the difference of two grids and the summary across Models
same = D.grid_diff(g, g)
assert len(same) == 6 and all(r["d_cop_max"] == 0 and r["d_heat_max_pct"] == 0 for r in same)
g2 = json.loads(json.dumps(g))
for r in g2["rows"]:
    r["cop_max"] += 0.1
    r["heat_max_kw"] *= 1.02
g2["rows"][0]["cop_min"] = None
d = D.grid_diff(g, g2)
assert all(abs(r["d_cop_max"] - 0.1) < 1e-6 and abs(r["d_heat_max_pct"] - 2.0) < 1e-3 for r in d)
assert d[0]["d_cop_min"] is None and d[1]["d_cop_min"] == 0
calls = []
def fake_grid(code, key):                                  # A first, then B
    calls.append(key)
    return g if len(calls) == 1 else g2
summ = D.diff_summary("round:R0", "round:R0", [CODE], grid=fake_grid, score=lambda p: D.score_set(p, cache_dir=tmp))
s = summ[0]
assert s["model"] == CODE and abs(s["max_abs_dcop_max"] - 0.1) < 1e-6 and abs(s["max_abs_dheat_max_pct"] - 2.0) < 1e-3
assert s["d_weighted"] == 0 and s["weighted_a"] == sc["weighted_hours"]["mape"], s

# development maps: the folders under the maps directory, the newest file per Model
dm = tempfile.mkdtemp()
os.makedirs(os.path.join(dm, "R0")); os.makedirs(os.path.join(dm, "X"))
for i, fn in enumerate(("R0/UDZ03KE5-dev1.map.gz", "R0/UDZ03KE5-dev2.map.gz", "X/MDC05J3E5-1.map.gz")):
    open(os.path.join(dm, fn), "wb").close()
    os.utime(os.path.join(dm, fn), (1000 + i, 1000 + i))
got = D.dev_maps(dm)
assert sorted(got) == ["R0", "X"] and got["R0"]["UDZ03KE5"].endswith("dev2.map.gz") and list(got["X"]) == ["MDC05J3E5"]
ms = D.map_sources(dm)
assert [s["key"] for s in ms[-2:]] == ["devmap:R0", "devmap:X"] and ms[-1]["kind"] == "devmap"

# frequency limits: limits.resolve with origins, the state from the maps manifest, the Frequency log's readings
from tools.modelbuild import limits as LIM
from tools.modelbuild import frequency_log as FL
assert "MDC05J3E5" in D.all_models() and "WXG09ME5" in D.all_models() and len(D.all_models()) >= 51
v = D.frequency_view("MDC05J3E5", "R0")                                      # verified J monobloc (owner, 16 Dec 2026)
assert v["state"] == "steerable" and v["steerable"] and v["series"] == "J" and v["round"] == "R0"
assert all(r["min_hz_kind"] == "verified" and r["max_hz_kind"] == "verified" for r in v["rows"])
assert all(r["max_hz_origin"].startswith("verified ") for r in v["rows"]) and v["steps"]
assert len(v["readings"]) == len([x for x in FL.load("J")["readings"] if x["model"] == "MDC05J3E5"])
assert set(v["readings"][0]) == set(FL.KEYS)
res = LIM.resolve("MDC05J3E5", "R0")
assert [(r["outdoor_c"], r["min_hz"], r["max_hz"]) for r in v["rows"]] == [(r["outdoor_c"], r["min_hz"], r["max_hz"])
                                                                          for r in res["rows"]]
u = D.frequency_view("UD05JE5", "R0")                                        # fitted maximum; a map since 2026.12.16-1
assert u["state"] == "supported" and u["manifest_state"] == "supported" and u["proposal"]
n = D.frequency_view("UD16HE8", "R0")                                        # no map (no HeishaMon name)
assert n["state"] == "unsupported" and n["manifest_state"] is None
assert all(r["max_hz_kind"] == "verified" for r in u["rows"]) and u["steps"]     # 21 Dec 2026: its own maximum steps (#58)
u3 = D.frequency_view("UD03JE5", "R0")                                       # a fitted maximum, no steps
assert any(r["max_hz_kind"] == "fitted" and r["max_hz_origin"] == "fitted (R0)" for r in u3["rows"])
k = D.frequency_view(CODE, "R0")                                             # a proposal, readings in the K3 log
assert {r["min_hz_kind"] for r in k["rows"]} == {"proposal"} and k["readings"] and k["rounds"]

print(f"unit pages views ok (points of {CODE} in {dt:.1f} s, a 6-cell grid in {gdt:.1f} s)")
