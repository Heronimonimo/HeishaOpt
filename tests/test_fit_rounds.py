"""Fit rounds in YAML (tools/modelbuild/rounds.py, Q26): every round file and base.yaml stay inside the strict YAML subset,
every round resolves into GitHub Actions jobs, run.yaml names an existing round, a historical round reproduces the old
ci_run.json it came from exactly, and a new round only states what differs from base.yaml."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import rounds as R, core
CFG = core.load_module("config")

# every file inside the subset: the same result with the subset parser and with PyYAML (when present)
for root, _, files in os.walk(R.DIR):
    for n in files:
        if n.endswith(".yaml"):
            p = os.path.join(root, n)
            assert CFG.parse(open(p, encoding="utf-8").read()) == CFG.load(p), p

# every round resolves; jobs have what the workflow's matrix uses
names = sorted(n[:-5] for n in os.listdir(R.ROUNDS) if n.endswith(".yaml"))
assert len(names) >= 9, names
for n in names:
    r = R.resolve(n)
    assert r["round"] == n and r["jobs"], n
    for j in r["jobs"]:
        assert set(j) == {"name", "units", "interval", "python", "rows", "outer", "seed", "days", "module", "flags", "extra"}, (n, j)
        assert all(u.isdigit() for u in j["units"].split(",")), (n, j["units"])
    assert {d["interval"] for d in r["data"]} == {j["interval"] for j in r["jobs"]}, n
run = R.read(os.path.join(R.DIR, "run.yaml"))["round"]
assert run in names, run
assert R.ci_outputs().startswith("series=")

# a historical round is the old ci_run.json, job for job (P1: the last one before the YAML files)
old = {"note": "x", "series": "J", "rows": 600, "outer": 1, "data_from": {"60": "2025-10"}, "jobs": [
    {"name": "a", "units": "548,731", "interval": 60, "python": "pypy3.11", "rows": 600, "extra": "eta=0.9:0.9",
     "flags": "--par 4 --newton", "outer": 1}, {"name": "b", "units": "429", "module": "stage2", "flags": ""}]}
doc = R.from_json(old, "T", "abc1234")
assert CFG.parse(CFG.dump(doc)) == doc
assert doc["historical"] and doc["data_from"] == [{"interval": 60, "from": "2025-10"}]
assert doc["jobs"][1]["units"] == [429] and doc["jobs"][1]["module"] == "stage2"

# a new round: base flags, its own additions, per-job drop/add, bounds with readable names, unit labels and sets
base = R.read(os.path.join(R.DIR, "base.yaml"))
p2 = R.resolve("P2")
pool, serial = p2["jobs"]
assert pool["flags"].split()[:2] == ["--par", "4"] and "--par 4" not in serial["flags"] and serial["flags"].endswith("--par 1")
assert "--test-from 2026-11-20" in pool["flags"] and "--test-from " + base["test_from"] not in pool["flags"] and "--hw-free uac,eta" in pool["flags"]
assert pool["extra"].startswith("compressor_efficiency=0.893:0.893")
assert set(R._units(["J", 936], {}).split(",")) == {"159", "548", "607", "731", "936"}
assert set(R._units(["joint"], base["unit_sets"]).split(",")) >= {"607", "354", "644", "429"}
assert R._flags(["--par", "4", "--huber", "2", "--x"], {"drop_flags": ["--huber"], "add_flags": ["--y 1"]}) == "--par 4 --x --y 1"
print("fit round tests ok")
