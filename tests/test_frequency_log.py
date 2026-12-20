"""The frequency log (tools/modelbuild/frequency_log.py, owner 16 Dec 2026): every Series' readings and Proposals valid
(ADR-0011: the limits not verified, one Proposal per Model), the writer round-trips through the integration's YAML
loader, a round's duplicate readings are added once."""
import os, sys, json, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import frequency_log as FL

assert FL.validate() == [], FL.validate()
logs = FL.load_all()
assert {"J", "JS", "K", "L", "TC"} <= set(logs), sorted(logs)
for s, doc in logs.items():
    for x in doc["readings"]:
        assert x["kind"] in FL.KINDS and x["status"] in FL.STATUSES

# Proposals (ADR-0011): every Model with limits not verified has one in its Series' log; the J monobloc and the L
# (verified 16 Dec 2026) none
props = {p["model"]: s for s, doc in logs.items() for p in doc.get("proposals") or []}
assert {"UD07JE5", "UDZ05KE5", "MXC09J3E8", "UXZ09KE5"} <= set(props), sorted(props)
assert props["UD07JE5"] == "JS" and not {"MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "WDG05LE5", "WDG07LE5", "WDG09LE5"} & set(props)
assert len(props) == sum(len(doc.get("proposals") or []) for doc in logs.values())      # one per Model
t9 = next(p for p in logs["TC"]["proposals"] if p["model"] == "MXC09J3E8")
assert t9["date"] and len(t9["frequency_limits"]) == 10
assert all(r["source"] for r in t9["frequency_limits"])
_sm = FL.series_models()
_bad = dict(t9, frequency_limits=t9["frequency_limits"][:-1])                         # a grid point missing
assert any("Series grid" in e for e in FL.check_proposals("TC", [_bad], _sm["TC"]))
assert any("second Proposal" in e for e in FL.check_proposals("TC", [t9, t9], _sm["TC"]))
assert any("not a Model of Series" in e for e in FL.check_proposals("J", [t9], _sm["J"]))
assert any("a date" in e for e in FL.check_proposals("TC", [dict(t9, date=None)], _sm["TC"]))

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
    shutil.copy(os.path.join(old, "TC.yaml"), os.path.join(tmp, "TC.yaml"))            # Proposals survive an add
    assert FL.add("TC", [dict(r, model="MXC09J3E8")], "FRT", "2026-12-16", "test") == 1
    assert FL.load("TC")["proposals"] == logs["TC"]["proposals"]
    assert FL.band(-11) == "<=-11" and FL.band(-10.5) == "-10..-4" and FL.band(4) == "-3..+4" and FL.band(12) == ">+9"
finally:
    FL.DIR = old
    shutil.rmtree(tmp)
# a unit without a Model file (owner, 20 Dec 2026, the EcoFleX of #49): its own log with a unit line, readings only
ef = logs["EF"]
assert ef["unit"] and ef["readings"] and not ef.get("proposals")
assert all(x["model"] is None and "issues/49" in x["source"] for x in ef["readings"])
assert min(x["hz"] for x in ef["readings"] if x["kind"] == "min") == 17.5
tmp = tempfile.mkdtemp()
try:
    old = FL.DIR
    FL.DIR = tmp
    shutil.copy(os.path.join(old, "EF.yaml"), os.path.join(tmp, "EF.yaml"))
    assert not [e for e in FL.validate() if "EF.yaml" in e]
    assert FL.load("EF")["unit"] == ef["unit"]                                          # the unit line round-trips
    FL.add("EF", [dict(r, model="UD09JE5")], "FRT", "2026-12-20", "test")              # a model on a reading: refused
    assert any("EF.yaml: no Model file of Series EF" in e for e in FL.validate())
    d = FL.load("EF"); d["unit"] = None; d["readings"] = [x for x in d["readings"] if x["model"] is None]
    open(os.path.join(tmp, "EF.yaml"), "w", encoding="utf-8").write(FL.dump(d))        # no unit line: refused
    assert any("EF.yaml: no Model file of Series EF" in e for e in FL.validate())
finally:
    FL.DIR = old
    shutil.rmtree(tmp)
print("frequency log ok")
