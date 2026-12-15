"""The frequency log (tools/modelbuild/frequency_log.py, owner 16 Dec 2026): every Series' readings valid, the writer
round-trips through the integration's YAML loader, a round's duplicate readings are added once."""
import os, sys, json, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import frequency_log as FL

assert FL.validate() == [], FL.validate()
logs = FL.load_all()
assert {"J", "JS", "K", "L", "TC"} <= set(logs), sorted(logs)
for s, doc in logs.items():
    for x in doc["readings"]:
        assert x["kind"] in FL.KINDS and x["status"] in FL.STATUSES

# the writer round-trips, and a reading is added once per (model, kind, Hz, outdoor, source)
tmp = tempfile.mkdtemp()
try:
    old = FL.DIR
    FL.DIR = tmp
    r = {"model": "UD09JE5", "kind": "cap", "hz": 95, "outdoor_c": -20, "source": "x.org 1 #2", "status": "verified",
         "summary": 'a "quoted" word; colon: ok'}
    assert FL.add("JS", [r, dict(r)], "FRT", "2026-12-16", "test") == 1
    assert FL.add("JS", [r], "FRT", "2026-12-16", "test") == 0
    doc = FL.load("JS")
    assert doc["readings"][0]["summary"] == r["summary"] and doc["readings"][0]["hz"] == 95
    assert doc["rounds"] == [{"id": "FRT", "date": "2026-12-16", "note": "test"}]
    assert FL.band(-11) == "<=-11" and FL.band(-10.5) == "-10..-4" and FL.band(4) == "-3..+4" and FL.band(12) == ">+9"
finally:
    FL.DIR = old
    shutil.rmtree(tmp)
print("frequency log ok")
