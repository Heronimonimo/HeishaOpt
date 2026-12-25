"""Recipes and Fit-round variants (ADR-0011 decisions 6, 7): config/recipes.yaml checks; each R0 recipe gives the
flag line its study round ran (studies/rounds/NH1, UB1, H1, TCK1); composition with "+"; an override without its
hardware feature, a removed parameter and an unknown key are refused; a round with variants (current.py) resolves
its sets, its default variant and its checks, in a temporary rounds folder."""
import json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import recipes as RC, current as CUR, rounds as R, core
CFG = core.load_module("config")

doc = RC.load()
assert RC.check(doc) == [], RC.check(doc)
assert CFG.parse(open(RC.PATH, encoding="utf-8").read()) == CFG.load(RC.PATH)       # inside the YAML subset
assert len(RC.all_series(doc)) == 19 and sum(len(v) for v in doc["models"].values()) == 46   # the Fittable Models (HS, HS5, HS9, TCH16: 25 Dec 2026)


def norm(line):
    """{flag: value} of a flag line, numbers as floats, --fix as a dict, the model's defaults filled in."""
    t, out, i = line.split(), {"--pin-max": "none", "--max-steps": "grid", "--fan-tie": 0.0}, 0
    while i < len(t):
        k = t[i]
        v = True
        if i + 1 < len(t) and not t[i + 1].startswith("--"):
            v, i = t[i + 1], i + 1
        if k == "--fix":
            v = {a.split("=")[0]: float(a.split("=")[1]) for a in v.split(",")}
        elif k in ("--models", "--free", "--fit-max-models"):
            v = tuple(v.split(",")) if k == "--models" else frozenset(v.split(","))
        elif k == "--cv-range":
            v = tuple(float(x) for x in v.split(","))
        elif isinstance(v, str):
            try:
                v = float(v)
            except ValueError:
                pass
        out[k] = v
        i += 1
    return out


# every R0 set's recipe reproduces its study round's flag line (the Model order of the R0 set)
r0 = CUR.round_doc("R0")
r1h = [x for x in CUR.variant_doc("R1/B")["fitted_max"] if x["series"] in ("H", "H5")]   # the H Series fitted after R0
NEW = ("HS", "HS5", "HS9", "TCH16")                                                      # and those of 25 Dec 2026, in R1/B2
r1h += [x for x in CUR.variant_doc("R1/B2")["fitted_max"] if x["series"] in NEW]
B = {"J": "r0_j", "L": "r0_l", "JS": "r0_fitmax", "JS5": "r0_fitmax", "K": "r0_fitmax"}
for s in r0["sets"]:
    study = R.read(os.path.join(R.ROUNDS, s["round"] + ".yaml"))
    job = next(j for j in study["jobs"] if j["name"] == f"{s['round']}-{s['series']}")
    got = norm(RC.flags(B.get(s["series"], "r0_keymark"), s["series"], doc, verified=lambda c: False))   # as at R0: no split maximum verified yet
    want = norm(job["flags"])
    assert got == want, (s["series"], {k: (got.get(k), want.get(k)) for k in set(got) | set(want) if got.get(k) != want.get(k)})
    with open(os.path.join(CUR.ROUNDS, "R0", s["params"]), encoding="utf-8") as f:
        assert list(json.load(f)["models"]) == RC.series_models(s["series"], doc)

# the shared recipe: one line for all; the L override (its measured defrost size) applied to L only
a_j, a_l = norm(RC.flags("shared", "J", doc)), norm(RC.flags("shared", "L", doc))
assert a_j["--fix"] == {"fw": 3.0, "d": 0.2045} and a_l["--fix"] == {"fw": 3.0, "d": 0.23}
assert a_j["--free"] == {"ks", "r0", "kw", "t0"} and a_j["--pin-max"] == "below" and "--fit-max-models" not in a_j  # J verified
assert norm(RC.flags("shared", "K", doc))["--fit-max-models"] == {"UDZ07KE5", "UDZ09KE5"}   # the K 5 kW verified (18 Dec 2026)
assert norm(RC.flags("shared", "K", doc, verified=lambda c: False))["--fit-max-models"] == {"UDZ07KE5", "UDZ05KE5", "UDZ09KE5"}
assert RC.resolve("shared", "L", doc)["applied"][0]["hardware"]
assert RC.resolve("shared", "J", doc)["applied"] == []

# shared2: kw and t0 only with a fitted maximum; the T-CAP overrides (no fitted maximum) each name their hardware
assert norm(RC.flags("shared2", "J", doc))["--free"] == {"ks", "r0"}
assert norm(RC.flags("shared2", "K", doc))["--free"] == {"ks", "r0", "kw", "t0"}
tc = norm(RC.flags("shared2", "TC", doc))
assert "--fit-max-models" not in tc and tc["--pin-max"] == "none" and tc["--free"] == {"ks", "r0"}
assert RC.flags("shared2", "K", doc) == RC.flags("shared", "K", doc)

# composition: free_add adds to the base's free list, options replace; resolving does not change the file
c = RC.resolve("r0_l+tilt_rettw", "L", doc)
assert c["free"] == ["ks", "r0", "asc", "a1"] and c["options"]["sc_mode"] == "rettw" and c["fix"]["d"] == 0.23
assert RC.resolve("r0_l", "L", doc)["options"]["sc_mode"] == "ret"
assert RC.resolve("r0_j+tilt_coil", "J", doc)["options"]["coil_phys"] is True

# refused: an override without hardware, hzs, an unknown key, an unknown option
bad = json.loads(json.dumps(doc))
bad["recipes"]["x1"] = {"base": "shared", "overrides": [{"series": "J", "fix": {"d": 0.3}}]}
bad["recipes"]["x2"] = {"base": "shared", "free_add": ["hzs"]}
bad["recipes"]["x3"] = {"base": "shared", "colour": "red"}
bad["recipes"]["x4"] = {"base": "nope"}
msgs = RC.check(bad, hardware=False)
assert any("x1" in m and "hardware" in m for m in msgs) and any("x2" in m and "hzs" in m for m in msgs), msgs
assert any("x3" in m and "unknown keys" in m for m in msgs) and any("x4" in m for m in msgs), msgs
bad["recipes"]["x5"] = {"base": "shared", "options": {"warp": True}}
try:
    RC.flags("x5", "J", bad)
    raise AssertionError("unknown option accepted")
except ValueError:
    pass

# a round with variants (current.py), in a temporary rounds folder
tmp = tempfile.mkdtemp()
old = CUR.ROUNDS, CUR.CURRENT
try:
    CUR.ROUNDS, CUR.CURRENT = os.path.join(tmp, "rounds"), os.path.join(tmp, "current_round.yaml")
    shutil.copytree(os.path.join(old[0], "R0"), os.path.join(CUR.ROUNDS, "R0"))
    os.makedirs(os.path.join(CUR.ROUNDS, "RX", "params", "A"))
    os.makedirs(os.path.join(CUR.ROUNDS, "RX", "params", "LT"))
    for s in r0["sets"]:
        shutil.copy(os.path.join(old[0], "R0", s["params"]), os.path.join(CUR.ROUNDS, "RX", "params", "A", f"{s['series']}.json"))
    shutil.copy(os.path.join(old[0], "R0", "params", "L.json"), os.path.join(CUR.ROUNDS, "RX", "params", "LT", "L.json"))
    for s in ("H", "H5"):                    # the Series fitted after R0 (17 Dec 2026): from R1/B
        shutil.copy(os.path.join(old[0], "R1", "params", "B", f"{s}.json"), os.path.join(CUR.ROUNDS, "RX", "params", "A", f"{s}.json"))
    for s in NEW:
        shutil.copy(os.path.join(old[0], "R1", "params", "B2", f"{s}.json"), os.path.join(CUR.ROUNDS, "RX", "params", "A", f"{s}.json"))
    rx = {"name": "RX", "kind": "fitted", "date": "2026-12-17", "variants": [
        {"name": "A", "recipe": "shared", "sets": [{"series": s, "params": f"params/A/{s}.json", "recipe": "shared"}
                                                   for s in [x["series"] for x in r0["sets"]] + ["H", "H5", *NEW]],
         "fitted_max": r0["fitted_max"] + r1h},
        {"name": "LT", "recipe": "r0_l+tilt_ua", "partial": True,
         "sets": [{"series": "L", "params": "params/LT/L.json", "recipe": "r0_l+tilt_ua"}]}]}
    with open(os.path.join(CUR.ROUNDS, "RX", "round.yaml"), "w", encoding="utf-8") as f:
        f.write(CFG.dump(rx))
    with open(CUR.CURRENT, "w", encoding="utf-8") as f:
        f.write(CFG.dump({"round": "R0", "variant": "", "date": "2026-12-16", "why": "test"}))
    assert CUR.variants("RX") == ["A", "LT"] and CUR.variants("R0") == []
    assert CUR.default_variant("RX") == "A" and CUR.resolve_spec("RX") == "RX/A" and CUR.resolve_spec("R0") == "R0"
    assert set(CUR.sets("RX")) == set(CUR.sets("RX/A")) and len(CUR.sets("RX/A")) == 19
    assert list(CUR.sets("RX/LT")) == ["L"] and os.path.normpath(CUR.sets("RX/LT")["L"]).endswith(os.path.join("LT", "L.json"))
    assert {k: v for k, v in CUR.fitted_maxima("RX/A").items() if v["series"] not in ("H", "H5", *NEW)} == CUR.fitted_maxima("R0") and CUR.fitted_maxima("RX/LT") == {}
    assert CUR.check() == [], CUR.check()
    try:
        CUR.variant_doc("RX/Q")
        raise AssertionError("unknown variant accepted")
    except KeyError:
        pass
    # problems: a set without its recipe; a full variant short of a Series; a partial variant kept
    rx["variants"][0]["sets"][0].pop("recipe")
    rx["variants"][1]["partial"] = False
    with open(os.path.join(CUR.ROUNDS, "RX", "round.yaml"), "w", encoding="utf-8") as f:
        f.write(CFG.dump(rx))
    msgs = CUR.check()
    assert any("RX/A" in m and "no recipe" in m for m in msgs) and any("RX/LT" in m and "full variant" in m for m in msgs), msgs
    rx["variants"][0]["sets"][0]["recipe"] = "shared"
    rx["variants"][1]["partial"] = True
    with open(os.path.join(CUR.ROUNDS, "RX", "round.yaml"), "w", encoding="utf-8") as f:
        f.write(CFG.dump(rx))
    with open(CUR.CURRENT, "w", encoding="utf-8") as f:
        f.write(CFG.dump({"round": "RX", "variant": "LT", "date": "2026-12-17", "why": "test"}))
    assert any("partial" in m for m in CUR.check())
    with open(CUR.CURRENT, "w", encoding="utf-8") as f:
        f.write(CFG.dump({"round": "RX", "variant": "", "date": "2026-12-17", "why": "test"}))
    assert any("must name one" in m for m in CUR.check())
    with open(CUR.CURRENT, "w", encoding="utf-8") as f:
        f.write(CFG.dump({"round": "RX", "variant": "A", "date": "2026-12-17", "why": "test"}))
    assert CUR.check() == [] and CUR.current_spec() == "RX/A" and CUR.resolve_spec(None) == "RX/A"
finally:
    CUR.ROUNDS, CUR.CURRENT = old
    shutil.rmtree(tmp, ignore_errors=True)
print("recipes and round variants ok")
