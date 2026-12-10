"""HeishaMon's models (hardware/heishamon_models.yaml, heishamon_models.py): every one of HeishaMon's 91 TOP92 models
resolves to its outdoor / monobloc unit and table, from the 10-byte signature, the Home Assistant aquarea label (a
split's label names the indoor unit) or the indoor code + kW; the catalogue tables (reference_tables_catalogue.py); the
new Series and Model files (K, T-CAP K, J split, T-CAP J E5 and 16 kW) and the owner-reported frequency limits."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
HM = importlib.import_module("wpo.heishamon_models")
RT = importlib.import_module("wpo.reference_tables")
HC = importlib.import_module("wpo.hardware_config")
CFG = importlib.import_module("wpo.config")
TABLES = importlib.import_module("wpo.reference_tables_data").TABLES
CAT = importlib.import_module("wpo.reference_tables_catalogue").CATALOGUE

E = HM.entries()
assert [m["index"] for m in E] == list(range(91)), "one entry per HeishaMon model, index 0-90"
assert len({m["top92_bytes"] for m in E}) == 91 and len({m["outdoor_code"] for m in E}) == 43

# ------------------------------------------------------------------ 1. every label and signature
NO_TABLE = {"UDZ09KE8", "MXC09H3E5"}         # no table published (UDZ09KE8); the 1-phase T-CAP H: the H branch maps it
for m in E:
    want = m.get("same_as") or m["outdoor_code"]
    for raw in (m["top92_label"], m["top92_bytes"], m["top92_bytes"].replace(" ", ""), m["top92_bytes"].lower(),
                "  " + m["top92_label"] + " "):
        assert HM.identify(raw) is not None and HM.outdoor_code(raw) == m["outdoor_code"], (m["index"], raw)
        got = RT.lookup(raw)
        if m["outdoor_code"] in NO_TABLE:
            assert got is None, (m["index"], raw, got)
        else:
            assert got == want and got in TABLES, (m["index"], raw, got, want)
# the label's first code + kW is enough (other wording, other spacing of the phase)
first, kw = E[38]["top92_label"].split()[:2]
assert (first, kw) == ("WH-SDC0509L3E5", "9") and RT.lookup(f"{first} {kw} 1ph something else") == "WDG09LE5"
assert RT.lookup("WH-SDC0509L3E5 5 1 ph") == "WDG05LE5" and RT.lookup("WH-SDC0509L3E5 7 1ph") == "WDG07LE5"
assert RT.lookup("WH-ADC0309J3E5C 3.2 1ph HP - All-In-One Compact") == "UD03JE5"
# the older forms still work: outdoor code anywhere, HeishaMon < 3.9 labels
for raw, want in (("IDU:WH-SDC0305J3E5, ODU:WH-UD05JE5", "UD05JE5"), ("wh-ud09je5-1", "UD09JE5"),
                  ("WH-UQ12HE8 12 3ph T-CAP - Super Quiet", "UQ12HE8"), ("WH-MDC07J3E5 7 1ph HP (new version?)",
                                                                         "MDC07J3E5"),
                  ("garbage", None), ("", None), (None, None),
                  ("00 00 00 00 00 00 00 00 00 00", None)):
    assert RT.lookup(raw) == want, (raw, RT.lookup(raw))
covered = sum(1 for m in E if RT.lookup(m["top92_label"]))
assert covered == 88, covered
print(f"lookup ok: {covered} of 91 HeishaMon models resolve to a table (labels and signatures)")

# ------------------------------------------------------------------ 2. HeishaMon's own errors, noted
corr = {m["index"]: m.get("correction") for m in E if m.get("correction")}
assert set(corr) == {25, 55, 66}, corr
assert "STD" in corr[25] and "3-phase" in corr[55] and "typo" in corr[66]
assert E[25]["outdoor_code"] == "UD12HE5" and E[55]["outdoor_code"] == "WXG09ME8"
print("corrections ok")

# ------------------------------------------------------------------ 3. Model files for the HeishaMon units
series, models = HC.load_series(), HC.load_models()
assert HC.validate() == [], HC.validate()
H_PENDING = set()                             # every HeishaMon unit with a table has a Model file
for code in {m["outdoor_code"] for m in E} - H_PENDING - NO_TABLE:
    assert code in models, code
    mdl = models[code]
    assert HC.value(mdl["reference_table"]) == code and code in TABLES, code
    if "top92_labels" in mdl:                 # (the H monobloc files carry heishamon_codes instead)
        labs = HC.value(mdl.get("top92_labels")) or []
        assert set(labs) == {m["top92_label"] for m in E if m["outdoor_code"] == code}, code
    assert code in (series[mdl["series"]].get("models") or []), code
want = {"K": ["UDZ03KE5", "UDZ05KE5", "UDZ07KE5", "UDZ09KE5"], "TCK": ["UXZ09KE5", "UXZ12KE5", "UXZ09KE8", "UXZ12KE8"],
        "JS": ["UD07JE5", "UD09JE5"], "JS5": ["UD03JE5", "UD05JE5"], "TC16": ["MXC16J9E8"],
        "HS5": ["UD03HE5", "UD05HE5"], "HS": ["UD07HE5", "UD09HE5"],
        "HS12": ["UD09HE8", "UD12HE8", "UD16HE8", "UD12HE5", "UD16HE5"],
        "TCHS": ["UX09HE5", "UX12HE5", "UX09HE8", "UX12HE8", "UQ09HE8", "UQ12HE8"], "TCHS16": ["UX16HE8", "UQ16HE8"]}
for sid, codes in want.items():
    assert series[sid]["models"] == codes and HC.value(series[sid]["refrigerant"]) == ("R410A" if "H" in sid else "R32"), sid
assert {"MXC09J3E5", "MXC12J6E5"} <= set(series["TC"]["models"])
assert HC.value(HC.resolve(models["UDZ03KE5"], series["K"])["refrigerant_charge_kg"]) == 0.9
assert HC.value(HC.resolve(models["UDZ07KE5"], series["K"])["refrigerant_charge_kg"]) == 1.3
assert HC.value(models["MXC16J9E8"]["keymark_certificates"]) == ["011-1W0562", "011-1W0563", "011-1W0564"]
print("Model files ok")

# ------------------------------------------------------------------ 4. catalogue tables
for k, t in CAT.items():
    assert t["source"].startswith("Panasonic Aquarea range 2025/2026 catalogue") and TABLES[k] is t, k
    assert len(t["cap"]) == len(t["pin"]) == len(t["outdoor"]) and all(len(r) == len(t["water"]) for r in t["cap"] + t["pin"])
    for rc, rp in zip(t["cap"], t["pin"]):
        for c, p in zip(rc, rp):
            assert (c is None) == (p is None) and (c is None or 1.0 < c / p < 15.0), (k, c, p)
assert CAT["MXC09J3E5"]["cap"] == TABLES["MXC09J3E8"]["cap"] and CAT["MXC09J3E5"]["pin"] == TABLES["MXC09J3E8"]["pin"]
assert CAT["MXC12J6E5"]["pin"] != TABLES["MXC12J9E8"]["pin"]          # the 1-phase 12 kW differs in the cold
assert CAT["UXZ09KE8"]["cap"] == CAT["UXZ09KE5"]["cap"] and CAT["UXZ09KE8"]["pin"] == CAT["UXZ09KE5"]["pin"]
assert abs(RT.cop(TABLES["MXC16J9E8"], 7, 35) - 16000 / 3540) < 1e-9 and RT.capacity_kw(TABLES["WXG09ME8"], 7, 35) == 9.0
assert list(TABLES) == sorted(TABLES) and {"WXG20ME8", "WXG25ME8", "WXG30ME8", "UXZ16KE8", "UDZ12KE5"} <= set(TABLES)
from tools import extract_catalogue_tables as X                           # noqa: E402
txt = """ WH-UXZ09KE5
 Tamb   HC   IP   COP   HC   IP   COP
 LWC    35   35   35    45   45   45
 -7     9,00 3,00 3,00  8,00 3,20 2,50
 7      9,00 1,80 5,00  On request
"""
t = X.parse(txt)["UXZ09KE5"]
assert t == {"water": [35, 45], "outdoor": [-7, 7], "cap": [[9000, 8000], [9000, None]], "pin": [[3000, 3200], [1800, None]]}, t
try:
    X.parse(txt.replace("5,00", "4,00"))
    raise AssertionError("a COP that does not match HC / IP must be refused")
except ValueError:
    pass
print("catalogue tables ok")

# ------------------------------------------------------------------ 5. owner-reported frequency limits
FL = importlib.import_module("wpo.frequency_limits")
grid = series["TC"]["frequency_grid_outdoor_c"]
for code, mdl in models.items():
    for r in mdl.get("frequency_limits") or []:
        if r.get("min_hz") is not None or r.get("max_hz") is not None:
            src = r.get("source") or ""
            assert src and "documented by Panasonic" not in src, (code, r)
            assert FL.confidence(r, "min_hz") in FL.CONFIDENCE and FL.confidence(r, "max_hz") in FL.CONFIDENCE
rows = {r["outdoor_c"]: r for r in FL.resolve(models["MXC12J9E8"]["frequency_limits"], None, None, grid)}
assert rows[2]["min_hz"] == 35.0 and rows[7]["min_hz"] == 19.0 and rows[-20]["min_hz"] == 35.0
assert rows[7]["confidence"]["max_hz"] == "low" and rows[7]["confidence"]["min_hz"] == "high"
e5 = {r["outdoor_c"]: r for r in models["MXC09J3E5"]["frequency_limits"]}
assert e5[2]["min_hz"] == 35.0 and FL.confidence(e5[2], "min_hz") == "medium"          # one level below the E8
assert FL.confidence(models["MXC16J9E8"]["frequency_limits"][0], "min_hz") == "low"
l7 = {r["outdoor_c"]: r for r in models["WDG07LE5"]["frequency_limits"]}
assert l7[-10]["max_hz"] == 77.0 and l7[-7]["max_hz"] == 68.0 and l7[20]["min_hz"] == 19.0 and "62-63" in l7[-2]["note"]
j5 = {r["outdoor_c"]: r for r in models["MDC05J3E5"]["frequency_limits"]}
assert [j5[g]["max_hz"] for g in grid] == [68.5, 68.5, 58.5, 58.5, 46.5, 46.5, 33.5, 33.5, 33.5, 33.5]
assert FL.confidence(j5[7], "max_hz") == "high" and FL.confidence(j5[-15], "max_hz") == "medium"
assert {models[c]["frequency_limits"][0]["min_hz"] for c in ("WDG05LE5", "UDZ05KE5", "UD03JE5", "WXG09ME8")} == {16.0, 19.5, 15.0}
assert FL.confidence(models["UDZ03KE5"]["frequency_limits"][0], "min_hz") == "low"
# a low-confidence value yields to the unit's own once it has MIN_HOURS there
lr = [{"outdoor_c": g, "min_hz": 25.0, "max_hz": None, "min_stable_hz": None, "hours": FL.MIN_HOURS} for g in grid]
r = {x["outdoor_c"]: x for x in FL.resolve(models["UDZ03KE5"]["frequency_limits"], None, lr, grid)}
assert r[2]["min_hz"] == 25.0 and r[2]["origin"]["min_hz"] == FL.ORIGIN_LEARNED
r = {x["outdoor_c"]: x for x in FL.resolve(models["UDZ05KE5"]["frequency_limits"], None, lr, grid)}
assert r[2]["min_hz"] == 19.5                                                             # high: not after 3 h
h = {c: models[c]["frequency_limits"][0] for c in ("MDC05H3E5", "UD05HE5", "UD09HE8")}
assert [h[c]["min_hz"] for c in h] == [16.0, 18.0, 17.0] and FL.confidence(h["UD09HE8"], "min_hz") == "low"
ux = {r["outdoor_c"]: r for r in models["UX09HE5"]["frequency_limits"]}
assert ux[7]["min_hz"] == 35.0 and ux[2]["min_hz"] is None and FL.confidence(ux[7], "min_hz") == "low"
print("frequency limits ok")
