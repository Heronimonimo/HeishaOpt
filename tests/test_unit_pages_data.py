"""The unit pages' data layer (tools/modelbuild/unit_pages/data.py, ADR-0011 decision 16) without the generator:
the rounds and study sets, the scores of two Models of R0 (the build's own scoring, checked against summarize), the
disk cache by the set's hash, and the parameters with their bounds. Needs CoolProp, as the model build."""
import json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild.unit_pages import data as D
from tools.modelbuild import current as CUR

# sources: every round, the current one marked, then the study sets
rounds, studies = D.list_rounds(), D.list_studies()
dirs = sorted(n for n in os.listdir(CUR.ROUNDS) if os.path.exists(os.path.join(CUR.ROUNDS, n, "round.yaml")))
assert [r["name"] for r in rounds] == [x for n in dirs for x in ([n] + [f"{n}/{v}" for v in CUR.variants(n)])]
for r in rounds:                                                 # a round with variants: its name, then each variant
    assert r["sets"] == CUR.sets(r["name"]) and (("/" in r["name"]) == ("partial" in r))
cur, curv = CUR.current()["round"], CUR.current_spec()                      # a round with a kept variant: both marked
assert [r["name"] for r in rounds if r["current"]] == sorted({cur, curv}) and all(r["label"].endswith("current)") for r in rounds if r["current"])
r0 = next(r for r in rounds if r["name"] == "R0")
assert len(r0["sets"]) == 13 and all(os.path.exists(p) for p in r0["sets"].values())
assert studies and all(s["kind"] == "study" and not s["current"] and len(s["sets"]) == 1 for s in studies)
assert D.sources() == rounds + studies and "J" in D.all_series()

# scores: K3 and TC16 (one Model each), fresh in a temporary cache, then from it
tmp = tempfile.mkdtemp()
score = lambda p: D.score_set(p, cache_dir=tmp)
t0 = time.time()
rows, problems = D.scores([f"round:{curv}"], series=["K3", "TC16"], models=["UDZ03KE5", "MXC16J9E8"], score=score)
dt = time.time() - t0
assert not problems, problems
assert sorted((r["series"], r["model"]) for r in rows) == [("K3", "UDZ03KE5"), ("TC16", "MXC16J9E8")], rows
for r in rows:
    assert r["source"] == f"{curv} (current)" and r["keymark_n"] > 0 and r["keymark_mape"] > 0
    assert r["weighted_mape"] is not None and r["d_keymark"] == 0 and r["d_weighted"] == 0     # the current round
assert len(os.listdir(tmp)) == 2                                     # one cache file per scored set
t1 = time.time()
again, _ = D.scores([f"round:{curv}"], series=["K3", "TC16"], models=["UDZ03KE5", "MXC16J9E8"], score=score)
assert again == rows and time.time() - t1 < 1.0
assert D.score_set(CUR.sets(curv)["K3"], cache_dir=tmp)["cached"]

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
prm = D.parameters("J", [f"round:{curv}"])
jset = json.load(open(r0["sets"]["J"], encoding="utf-8"))
assert sorted(x["param"] for x in prm) == sorted(["cv", "e0", "e1", "g"] + jset["free_final"])   # d: fixed in J
assert all(x["source"] == f"{curv} (current)" for x in prm)
b = {x["param"]: (x["lo"], x["hi"]) for x in prm}
assert b["r0"] == (2.0, 4.5) and b["ks"] == (0.0, 0.5) and b["fs_MDC07J3E5"] == (0.7, 1.8), b
assert D.bound_flag(4.5, 2.0, 4.5) == "at upper" and D.bound_flag(2.04, 2.0, 4.5) == "near lower"
assert D.bound_flag(3.0, 2.0, 4.5) == "" and D.bound_flag(1.0, None, None) == ""

# the tilt: a plane through the COP error over outdoor and flow, per source; exact on a synthetic plane
syn = [{"source": "KEYMARK", "outdoor_c": t, "flow_c": w, "err_cop_pct": 1.0 + 0.5 * t - 0.25 * w}
       for t in (-15, -7, 2, 7, 12) for w in (35, 45, 55)]
syn += [{"source": "Panasonic", "outdoor_c": 7, "flow_c": 35, "err_cop_pct": 3.0}] * 3     # too few: left out
tl = D.tilt(syn)
assert set(tl) == {"KEYMARK"} and tl["KEYMARK"]["outdoor"] == 0.5 and tl["KEYMARK"]["flow"] == -0.25, tl
assert tl["KEYMARK"]["r2"] == 1.0 and tl["KEYMARK"]["corners"]["-15/55"] == round(1 - 7.5 - 13.75, 3), tl
assert D.tilt_fit([(7, 35)] * 5, [1, 2, 3, 4, 5]) is None                     # no spread: no plane
# R0's J and L, Series pooled: the owner's reference numbers (16 Dec 2026)
tj, tlr = D.set_tilt(r0["sets"]["J"], cache_dir=tmp), D.set_tilt(r0["sets"]["L"], cache_dir=tmp)
assert (round(tj["KEYMARK"]["outdoor"], 2), round(tj["KEYMARK"]["flow"], 2)) == (0.35, 0.32), tj
assert round(tj["KEYMARK"]["corners"]["7/55"], 1) == 9.8, tj
assert (round(tlr["Panasonic"]["outdoor"], 2), round(tlr["Panasonic"]["flow"], 2)) == (0.39, -0.59), tlr
assert round(tlr["Panasonic"]["corners"]["12/35"], 1) == 15.6 and round(tlr["KEYMARK"]["corners"]["-15/55"], 1) == -9.5
mt, prob = D.model_tilt("WDG07LE5", "round:R0", cache_dir=tmp)
assert prob is None and set(mt) == {"KEYMARK", "Panasonic"}

print(f"unit pages data ok (2 Models scored in {dt:.1f} s)")
