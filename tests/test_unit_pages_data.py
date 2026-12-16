"""The unit pages' data layer (tools/modelbuild/unit_pages/data.py, ADR-0011 decision 16) without the generator:
the rounds and study sets, the scores of two Models of R0 (the build's own scoring, checked against summarize), the
disk cache by the set's hash, and the parameters with their bounds. Needs CoolProp, as the model build."""
import json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild.unit_pages import data as D
from tools.modelbuild import current as CUR

# sources: every round, the current one marked, then the study sets
rounds, studies = D.list_rounds(), D.list_studies()
assert [r["name"] for r in rounds] == sorted(n for n in os.listdir(CUR.ROUNDS)
                                             if os.path.exists(os.path.join(CUR.ROUNDS, n, "round.yaml")))
cur = CUR.current()["round"]
assert [r["name"] for r in rounds if r["current"]] == [cur] and rounds[[r["name"] for r in rounds].index(cur)]["label"].endswith("(current)")
r0 = next(r for r in rounds if r["name"] == "R0")
assert len(r0["sets"]) == 13 and all(os.path.exists(p) for p in r0["sets"].values())
assert studies and all(s["kind"] == "study" and not s["current"] and len(s["sets"]) == 1 for s in studies)
assert D.sources() == rounds + studies and "J" in D.all_series()

# scores: K3 and TC16 (one Model each), fresh in a temporary cache, then from it
tmp = tempfile.mkdtemp()
score = lambda p: D.score_set(p, cache_dir=tmp)
t0 = time.time()
rows, problems = D.scores(["round:R0"], series=["K3", "TC16"], models=["UDZ03KE5", "MXC16J9E8"], score=score)
dt = time.time() - t0
assert not problems, problems
assert sorted((r["series"], r["model"]) for r in rows) == [("K3", "UDZ03KE5"), ("TC16", "MXC16J9E8")], rows
for r in rows:
    assert r["source"] == "R0 (current)" and r["keymark_n"] > 0 and r["keymark_mape"] > 0
    assert r["weighted_mape"] is not None and r["d_keymark"] == 0 and r["d_weighted"] == 0     # R0 is the current round
assert len(os.listdir(tmp)) == 2                                     # one cache file per scored set
t1 = time.time()
again, _ = D.scores(["round:R0"], series=["K3", "TC16"], models=["UDZ03KE5", "MXC16J9E8"], score=score)
assert again == rows and time.time() - t1 < 1.0
assert D.score_set(r0["sets"]["K3"], cache_dir=tmp)["cached"]

# the same numbers as the build's summarize (cycle_model.model --score-only) for K3: per Model all points, weighted
from tools.modelbuild.cycle_model import model as SM
p = r0["sets"]["K3"]; sd = json.load(open(p, encoding="utf-8"))
SM.apply_series("K3"); SM.OPT.clear(); SM.OPT.update(D._score_opt(sd))
s = SM.summarize(SM.load_params(p), SM.load_points(sd["models"]), sd.get("xref", 5.0))
d = D.score_set(p, cache_dir=tmp)["per_model"]["UDZ03KE5"]
assert d["all"] == s["scores"]["UDZ03KE5"], (d["all"], s["scores"]["UDZ03KE5"])
assert d["weighted_hours"] == s["climate_scores"]["hours"]["UDZ03KE5"]
assert d["keymark"]["n"] + d["pan"]["n"] == d["all"]["n"]

# parameters: every fitted parameter of the J set, with the fit's bounds; known clamps read back from make_unpack
prm = D.parameters("J", ["round:R0"])
jset = json.load(open(r0["sets"]["J"], encoding="utf-8"))
assert sorted(x["param"] for x in prm) == sorted(["cv", "e0", "e1", "g"] + jset["free_final"])   # d: fixed in J
assert all(x["source"] == "R0 (current)" for x in prm)
b = {x["param"]: (x["lo"], x["hi"]) for x in prm}
assert b["r0"] == (2.0, 4.5) and b["ks"] == (0.0, 0.5) and b["fs_MDC07J3E5"] == (0.7, 1.8), b
assert D.bound_flag(4.5, 2.0, 4.5) == "at upper" and D.bound_flag(2.04, 2.0, 4.5) == "near lower"
assert D.bound_flag(3.0, 2.0, 4.5) == "" and D.bound_flag(1.0, None, None) == ""

print(f"unit pages data ok (2 Models scored in {dt:.1f} s)")
