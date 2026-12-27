"""The limits a Unit uses (tools/modelbuild/limits.py, ADR-0011 decisions 11-13): per grid point the maximum verified,
else the round's Fitted maximum, else the Proposal (a known colder step the fit keeps stays the Proposal's); the
minimum verified, else the Proposal; every value with its origin; Steerable only with the minimum and maximum verified;
the map header and the manifest's state from the same call."""
import os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import limits as LIM, map_manifest as MM, core, current as CUR

V = lambda d: {"origin": "verified", "date": d}


def at(res, t):
    return next(r for r in res["rows"] if r["outdoor_c"] == t)


# ---- the shipped files
j5 = LIM.resolve("MDC05J3E5")                                  # the J monobloc: verified 16 Dec 2026 (owner)
assert j5["steerable"] and LIM.state(j5, has_map=True) == LIM.STEERABLE
assert at(j5, -10)["max_hz"] == 58.5 and at(j5, -10)["origin"]["max_hz"] == V("2026-12-16")
assert at(j5, 7)["min_hz"] == 19.5 and at(j5, 7)["origin"]["min_hz"] == V("2026-12-16")
assert at(j5, 7)["min_stable_hz"] is None and at(j5, 7)["origin"]["min_stable_hz"] is None
assert [s["max_hz"] for s in j5["max_steps"]] == [68.5, 58.5, 46.5, 33.5]
assert all(s["origin"] == V("2026-12-16") for s in j5["max_steps"])
assert at(j5, -2)["min_hz_confidence"] == "high" and at(j5, -2)["max_hz_confidence"] == "high"   # the row's and the step's
# the maximum lives only in the steps (owner, 21 Dec 2026): each row's is its step's, with the step's origin and confidence
h5 = LIM.resolve("MDC05H3E5")
assert at(h5, -7)["max_hz"] == 94.0 and at(h5, -7)["max_hz_confidence"] == "low"        # the step up to -4 °C
assert at(h5, -2)["max_hz"] == 84.5 and at(h5, 7)["max_hz"] == 63.5 and at(h5, 12)["max_hz"] == 54.5
assert all(at(h5, t)["origin"]["max_hz"] == V("2026-12-18") for t in (-20, -2, 2, 7))
assert at(h5, 20)["origin"]["max_hz"] == V("2026-12-25")          # the step at +9 °C
j9 = LIM.resolve("MDC09J3E5")
assert at(j9, -2)["max_hz"] == 76.5 and at(j9, -2)["origin"]["max_hz"] == V("2026-12-20")   # the 76.5 Hz step (#53)
assert at(j9, -2)["origin"]["min_hz"] == V("2026-12-16")                                   # the minimum's own date
for code in ("MDC05H3E5", "UD07JE5", "MXC09J3E5"):     # what the fit reads: each row's maximum from the steps too
    rows = LIM.inputs(code)["frequency_limits"]
    steps = LIM.inputs(code)["frequency_max_steps"]
    assert all(r["max_hz"] == LIM.step_at(steps, r["outdoor_c"])["max_hz"] for r in rows), code

l7 = LIM.resolve("WDG07LE5")                                   # the L: verified 16 Dec 2026 too (owner)
assert l7["steerable"] and LIM.state(l7, has_map=True) == LIM.STEERABLE
assert at(l7, -20)["max_hz"] == 77.0 and at(l7, -20)["min_hz"] == 40.0
assert at(l7, -20)["origin"]["max_hz"] == V("2026-12-16") and all(s["origin"] == V("2026-12-16") for s in l7["max_steps"])
t9 = LIM.resolve("MXC09J3E8")                                  # T-CAP J: Proposals only, no fitted maximum in R0
assert not t9["steerable"] and LIM.state(t9, has_map=True) == LIM.SUPPORTED
o = at(t9, -20)["origin"]["max_hz"]
assert o["origin"] == "proposal" and o["source"] == "frequency_log/TC.yaml" and o["date"], o

u7 = LIM.resolve("UD07JE5")                                    # the split J 7: R0 fitted its maximum (UB1 set)
assert at(u7, -20)["max_hz"] == 86.0 and at(u7, -20)["origin"]["max_hz"]["origin"] == "proposal"   # the known step
assert at(u7, -10)["max_hz"] == 63.5 and at(u7, -10)["origin"]["max_hz"] == {"origin": "fitted", "round": CUR.current_spec()}
assert at(u7, -10)["origin"]["min_hz"]["origin"] == "proposal"
assert at(u7, -10)["max_hz_confidence"] == "low" and at(u7, -10)["min_hz_confidence"] == "medium"
assert [(s["up_to_c"], s["origin"]["origin"]) for s in u7["max_steps"]][:2] == [(-11, "proposal"), (-4, "fitted")]
assert LIM.state(u7, has_map=False) == LIM.UNSUPPORTED

k3 = LIM.resolve("UDZ03KE5")                                   # fitted in a study (K3M1), not in R0: a Proposal
assert all(r["origin"]["max_hz"]["origin"] == "proposal" for r in k3["rows"])
tck = LIM.resolve("UXZ09KE5")                                  # T-CAP K: the fit does not identify the maximum
assert LIM.has_maximum(tck) and all(r["origin"]["max_hz"]["origin"] == "proposal" for r in tck["rows"] if r["max_hz"])
assert at(LIM.resolve("UDZ07KE5", fitted={"c": 70.0, "m": 60.0, "w": 50.0}), 7)["max_hz"] == 50.0   # a round being built
u5 = LIM.resolve("UDZ05KE5")              # Steerable (18 Dec 2026): #21 and Panasonic's step points (-11, -4, +4 C)
assert [at(u5, t)["max_hz"] for t in (-20, -10, -7, -2, 2, 7, 20)] == [69.5, 63.5, 63.5, 53.5, 53.5, 44.5, 44.5]
assert at(u5, -7)["origin"]["max_hz"]["origin"] == "verified" and [s["up_to_c"] for s in u5["max_steps"]] == [-11, -4, 4, None]
assert LIM.state(u5, has_map=True) == LIM.STEERABLE

# what the fit reads: verified, else proposed, never fitted
assert [r["max_hz"] for r in LIM.inputs("UD07JE5")["frequency_limits"]][2] == 63.5      # the Proposal's (UB1) value
assert LIM.inputs("MDC09J3E5")["frequency_max_steps"][0]["verified"] == "2026-12-16"

# the map header: every value with its origin; the round it names
h = LIM.header("UD07JE5")
assert set(h["frequency_limits"][0]) == {"outdoor_c", "min_hz", "max_hz", "min_stable_hz", "origin"}
assert LIM.round_of_header(h) == CUR.current_spec() and LIM.round_of_header(LIM.header("MDC05J3E5")) is None
assert set(h["frequency_max_steps"][0]) == {"up_to_c", "max_hz", "origin"}

# the manifest entry: its state and the rows as a Unit uses them
mp = {"map_version": "v", "path": "L/x.map.gz", "size": 1, "sha256": "0"}
for code, want in (("MDC07J3E5", "steerable"), ("WDG05LE5", "steerable"), ("MXC09J3E8", "supported")):
    e = MM.entry(code, mp, "sha")
    assert list(e)[list(e).index("aliases") + 1] == "map" and e["map"]["url"].endswith("/sha/L/x.map.gz")
    assert e["state"] == want, (code, e["state"])
    assert e["frequency"]["model_rows"][0]["origin"]["max_hz"]["origin"] == ("verified" if want == "steerable" else "proposal")
assert MM.has_frequency_limits("WDG05LE5") and not MM.has_frequency_limits("WXG12ME8")

# ---- a scratch hardware directory: verified wins per value, a Proposal fills the rest, Steerable needs both verified
d = tempfile.mkdtemp()
try:
    for sub in ("models", "series", "frequency_log"):
        os.makedirs(os.path.join(d, sub))
    open(os.path.join(d, "series", "S.yaml"), "w").write('series: "S"\nfrequency_grid_outdoor_c: [-10, 7]\n')
    open(os.path.join(d, "models", "A1.yaml"), "w").write(
        'code: "A1"\nseries: "S"\nfrequency_limits:\n'
        '  - outdoor_c: -10\n    min_hz: 20.0\n    max_hz: null\n    verified: "2026-12-20"\n    source: "owner"\n'
        '  - outdoor_c: 7\n    min_hz: 20.0\n    max_hz: 40.0\n    verified: "2026-12-20"\n    source: "owner"\n')
    open(os.path.join(d, "frequency_log", "S.yaml"), "w").write(
        'series: "S"\nrounds: []\nproposals:\n  - model: "A1"\n    date: "2026-12-18"\n    frequency_limits:\n'
        '      - outdoor_c: -10\n        min_hz: 18.0\n        max_hz: 60.0\n        min_stable_hz: 22.0\n'
        '        source: "forum"\n        confidence: "medium"\n'
        '      - outdoor_c: 7\n        min_hz: 18.0\n        max_hz: 45.0\n        source: "forum"\nreadings: []\n')
    r = LIM.resolve("A1", hardware=d)
    c, w = at(r, -10), at(r, 7)
    assert (c["min_hz"], c["max_hz"], c["min_stable_hz"]) == (20.0, 60.0, 22.0)
    assert c["origin"]["min_hz"] == V("2026-12-20")
    assert c["origin"]["max_hz"] == {"origin": "proposal", "date": "2026-12-18", "source": "frequency_log/S.yaml"}
    assert c["max_hz_confidence"] == "medium" and "min_hz_confidence" not in c       # per value: the owner's has none
    assert (w["min_hz"], w["max_hz"]) == (20.0, 40.0) and w["origin"]["max_hz"]["origin"] == "verified"
    assert not r["steerable"]                                         # the -10 C maximum is only proposed
    f = LIM.resolve("A1", hardware=d, fitted={"c": 55.0, "m": 50.0, "w": 42.0})
    assert at(f, -10)["max_hz"] == 55.0 and at(f, -10)["origin"]["max_hz"]["origin"] == "fitted"   # fitted over proposed
    assert at(f, 7)["max_hz"] == 40.0                                                            # verified over fitted
    m = LIM.inputs("A1", hardware=d)["frequency_limits"][0]                                     # the fit: no fitted value
    assert (m["min_hz"], m["max_hz"]) == (20.0, 60.0)
    open(os.path.join(d, "models", "A1.yaml"), "a").write("")
    LIM.clear_cache()
    txt = open(os.path.join(d, "models", "A1.yaml")).read().replace("max_hz: null", "max_hz: 65.0")
    open(os.path.join(d, "models", "A1.yaml"), "w").write(txt)
    r = LIM.resolve("A1", hardware=d)
    assert r["steerable"] and LIM.state(r, True) == LIM.STEERABLE and at(r, -10)["max_hz"] == 65.0
finally:
    shutil.rmtree(d)
    LIM.clear_cache()
print("limits ok")

# Panasonic's step pattern (owner, 18 Dec 2026): a Model without steps of its own takes steps at -4 and +4 C from its
# grid maxima; every Model's own steps sit at -11, -4, +4 or +9 C
k7 = LIM.resolve("UDZ07KE5")
assert [(s["up_to_c"], s["origin"].get("placed")) for s in k7["max_steps"]] == [(-4, LIM.PATTERN), (4, LIM.PATTERN), (None, LIM.PATTERN)]
assert [s["max_hz"] for s in k7["max_steps"]] == [at(k7, -7)["max_hz"], at(k7, 2)["max_hz"], at(k7, 7)["max_hz"]]
assert LIM.pattern_steps([{"outdoor_c": t, "max_hz": 50.0, "origin": {}} for t in (-15, -7, 2, 7)], [-15, -7, 2, 7, 12]) is None   # a gap
assert LIM.step_band(-11) == "c" and LIM.step_band(-4) == "c" and LIM.step_band(4) == "m" and LIM.step_band(9) == "w" and LIM.step_band(None) == "w"
for code in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "MDC05H3E5", "WDG05LE5", "WDG07LE5", "WDG09LE5", "UDZ05KE5", "UD07JE5", "UD09JE5"):
    assert {s["up_to_c"] for s in LIM.resolve(code)["max_steps"]} <= {-11, -4, 4, 9, None}, code
# a Proposal whose steps are all known keeps them all, the warmest too, over the round's Fitted maximum (27 Dec 2026)
hs7 = LIM.resolve("UD07HE5")
assert [(s["up_to_c"], s["max_hz"]) for s in hs7["max_steps"]] == [(-11, 63.5), (-4, 61.5), (4, 56.5), (9, 50.5), (None, 45.5)]
assert all(s["origin"]["origin"] == "proposal" for s in hs7["max_steps"]) and not hs7["steerable"]
assert at(hs7, 12)["max_hz"] == 45.5 and at(hs7, 7)["min_hz"] == 19.5
js9 = LIM.resolve("UD09JE5")
assert [(s["up_to_c"], s["max_hz"]) for s in js9["max_steps"]] == [(-11, 98.5), (-4, 73.5), (4, 69.5), (9, 63.5), (None, 57.5)]
assert at(js9, 12)["min_hz"] == 19.5 and not js9["steerable"]
print("panasonic step pattern ok")
