"""The hardware files and the fitted model (hardware_config.py, ADR-0001/0002/0004): every shipped file validates (the
YAML subset, a source per value, the Series grid, the maximum frequency never lower when colder), a Model overrides
its Series one level deep, the refrigerant files reproduce NIST reference points, a mismatched fitted model is refused
with a prefilled issue that carries no personal data."""
import copy, importlib, os, shutil, sys, tempfile
from urllib.parse import parse_qs, urlparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.refrigerant")
HC = importlib.import_module("wpo.hardware_config")
CFG = importlib.import_module("wpo.config")

# every shipped file: inside the strict YAML subset (the same result with and without PyYAML) and valid
try:
    from yaml import safe_load
except ImportError:
    safe_load = CFG.parse
for root, _, files in os.walk(HC.DIR):
    for n in files:
        if n.endswith(".yaml"):
            path = os.path.join(root, n)
            assert safe_load(open(path, encoding="utf-8").read()) == CFG.load(path), path
assert HC.validate() == [], HC.validate()
series, models = HC.load_series(), HC.load_models()
assert {"J", "TC", "L", "M", "H", "H5", "TCH", "TCH16", "K", "K3", "TCK", "JS", "JS5", "TC16"} <= set(series) and {"MDC05J3E5", "WDG09LE5"} <= set(models)
assert models["UDZ03KE5"]["series"] == "K3" and "UDZ03KE5" not in series["K"]["models"]   # its own compressor
print("shipped hardware files ok")

# the Auxiliary-load hardware (ADR-0010): rated flow and internal pressure drop per Model, the Unit heaters per Series
for code in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "MXC09J3E8", "MXC12J9E8", "MXC09J3E5", "MXC12J6E5",
             "WDG05LE5", "WDG07LE5", "WDG09LE5"):
    pm = HC.resolve(models[code], series[models[code]["series"]])["pump"]
    assert HC.value(pm["rated_flow_lpm"]) > 10 and HC.value(pm["internal_pressure_drop_kpa"]) > 5, code
    assert HC.value(pm["motor_input_w"]) in (145, 173), code                    # from the Series, merged
for code in ("WDG05LE5", "WDG07LE5", "WDG09LE5", "MDC05J3E5", "MDC07J3E5", "MDC09J3E5"):   # the pump's duty floor
    assert HC.value(models[code]["pump"]["duty_floor"]) == 80, code              # (L: owners' sheet; J: the J5 measured)
assert "duty_floor" not in (models["MXC09J3E8"].get("pump") or {})
assert set(series["J"]["unit_heaters"]) == {"expansion_vessel", "base_pan"}
assert set(series["TC"]["unit_heaters"]) == {"expansion_vessel", "base_pan", "crankcase"}
assert set(series["L"]["unit_heaters"]) == {"base_pan"}                         # the vessel is indoors (owner)
assert HC.value(series["J"]["unit_heaters"]["expansion_vessel"]["power_kw"]) == 0.03
assert HC.value(series["TC"]["unit_heaters"]["crankcase"]["power_kw"]) is None  # unknown: never counted as zero
_e = []
HC.check_unit_heaters({"boiler": {}, "crankcase": {"power_kw": {"value": None}, "on_below_c": {"value": 8, "source": "x"},
                       "off_above_c": {"value": 6, "source": "x"}, "runs": {"value": "sometimes", "source": "x"}},
                       "base_pan": {"power_kw": {"value": None, "note": "n"}, "modes": {"A": {"runs": {"value": "heating"}}}}},
                      "T", _e)
assert any("unknown heater" in x for x in _e) and any("needs a note" in x for x in _e), _e
assert any("on_below_c <= off_above_c" in x for x in _e) and any(".runs: one of" in x for x in _e), _e
assert any("modes.A.runs: a value needs a source" in x for x in _e), _e
print("unit heaters and pump data ok")

# a Model overrides its Series one level deep
r = HC.resolve(models["WDG09LE5"], series["L"])
assert HC.value(r["refrigerant"]) == "R290" and HC.value(r["refrigerant_charge_kg"]) == 1.0
assert abs(HC.plate_area_m2(r["plate_hex"]) - 24 * 117 * 524 / 1e6) < 1e-12
print("Model over Series ok")

# the deice condition per Series (service manual, read visually), a Model inherits it; validation catches a bad line
dj = HC.deice_condition(HC.resolve(models["MDC05J3E5"], series["J"]))
assert dj["pipe_line_c"] == [[-20, -26], [5, -6]] and dj["min_heating_min"] == 35 and dj["pipe_below_min"] == 3
assert dj["auto_force_after_h"] == 3 and dj["auto_force_below_outdoor_c"] == 5 and dj["fallback"] == []
dt = HC.deice_condition(series["TC"])
assert dt["fallback"] == [] and dt["min_heating_min"] == 35 and dt["pipe_below_min"] == 3
dl = HC.deice_condition(series["L"])
assert dl["auto_force_after_h"] is None and HC.deice_condition({"deice": {}})["fallback"] == ["min_heating_min", "pipe_below_min"]
# the hottest tank the heat pump heats to by itself (service manual); a Series without a manual: not known
assert {k: HC.value(series[k].get("tank_max_c")) for k in ("H", "J", "K", "L", "TC", "M", "TCK")} == {
    "H": 51, "J": 52, "K": 52, "L": 65, "TC": 52, "M": None, "TCK": None}
errs = []
HC.check_deice({"pipe_line_c": {"value": [[5, -6], [-20, -26]], "source": "x"}, "min_heating_min": {"value": 35},
                "bogus": {"value": 1, "source": "x"}}, "t", errs)
assert any("ascending" in e for e in errs) and any("needs a source" in e for e in errs) and any("unknown key" in e for e in errs), errs
errs = []
HC.check_deice({"pipe_line_c": {"value": [[-20, -6], [5, -26]], "source": "x"}}, "t", errs)
assert any("must not fall" in e for e in errs), errs
print("deice condition ok")

# the refrigerant files (the saturation temperature only, 13 Dec 2026: the integration's water-sensor check): NIST
# Chemistry WebBook saturation pressures (REFPROP; R32 Tillner-Roth and Yokozeki 1997, R290 Lemmon et al. 2009), rounded
# to 4 digits; R410A: bubble-point pressures of Arkema's Forane 410A saturation table (REFPROP)
NIST = {"R32": ((0.0, 0.8131), (20.0, 1.4746), (40.0, 2.4783)), "R290": ((0.0, 0.4745), (20.0, 0.8364), (40.0, 1.3694)),
        "R410A": ((0.0, 0.801), (40.0, 2.426))}
for fl, pts in NIST.items():
    RF.use_fluid(fl)
    for t, mpa in pts:
        assert abs(RF.tsat(mpa) - t) < 0.05, (fl, t, RF.tsat(mpa))
    assert RF.FLUIDS[fl]["header"].get("source"), fl
    assert set(RF.FLUIDS[fl]) == {"tsat", "header"}, fl            # nothing the integration does not use
RF.use_fluid("R32")
print("refrigerant files ok")


def broken(edit) -> list[str]:
    """Validate a copy of the hardware files after edit(directory)."""
    d = tempfile.mkdtemp()
    try:
        shutil.copytree(HC.DIR, os.path.join(d, "hw"))
        edit(os.path.join(d, "hw"))
        return HC.validate(os.path.join(d, "hw"))
    finally:
        shutil.rmtree(d)


def rewrite(path, fn):
    doc = CFG.load(path)
    fn(doc)
    open(path, "w", encoding="utf-8").write(CFG.dump(doc))


def colder_lower(d):
    def f(doc):
        doc["frequency_max_steps"][0]["max_hz"] = 40.0         # the coldest step below the next one: not allowed (R32)
    rewrite(os.path.join(d, "models", "MDC05J3E5.yaml"), f)


assert any("above the colder step's" in e for e in broken(colder_lower))
# with frequency_max_steps the maximum lives only there (owner, 21 Dec 2026): a row's max_hz next to them is refused
assert any("max_hz next to frequency_max_steps" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "models", "MDC05J3E5.yaml"), lambda doc: doc["frequency_limits"][0].update(max_hz=68.5))))
assert any("max_hz_confidence next to frequency_max_steps" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "models", "MDC09J3E5.yaml"), lambda doc: doc["frequency_limits"][3].update(max_hz_confidence="low"))))
assert HC.max_monotonic("R32") and HC.max_monotonic("R410A") and HC.max_monotonic(None) and not HC.max_monotonic("R290")


_dip = [{"outdoor_c": -20, "min_hz": 20.0, "max_hz": 30.0, "source": "s"}, {"outdoor_c": 2, "min_hz": 20.0, "max_hz": 49.0, "source": "s"}]
_err = []
HC.check_frequency_limits(_dip, [-20, 2], "x", _err, HC.max_monotonic("R290"))   # an R290 Model (the L) may dip in the cold
assert not _err, _err
HC.check_frequency_limits(_dip, [-20, 2], "x", _err, HC.max_monotonic("R32"))
assert any("never decreases" in e for e in _err), _err
# ADR-0011: a Model file holds Verified limits only: a limit row or step without verified: <date> is refused
assert any("verified: <YYYY-MM-DD> missing" in e and "frequency_limits[0]" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "models", "MDC05J3E5.yaml"), lambda doc: doc["frequency_limits"][0].pop("verified"))))
assert any("verified: <YYYY-MM-DD> missing" in e and "frequency_max_steps[1]" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "models", "MDC07J3E5.yaml"), lambda doc: doc["frequency_max_steps"][1].update(verified="soon"))))
assert all(not m.get("frequency_limits") for c, m in HC.load_model_files().items()
           if c not in ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5", "WDG05LE5", "WDG07LE5", "WDG09LE5", "MDC05H3E5", "UDZ05KE5",
                        "UD07HE5", "UD09JE5", "UDZ07KE5", "UDZ09KE5")), "a Model file with limits that this list does not know"
assert any("needs a source" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "MDC07J3E5.yaml"),
                                                                   lambda doc: doc["capacity_kw"].pop("source"))))
assert any("needs a note" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "WDG05LE5.yaml"),
                                                                 lambda doc: doc["backup_heater"]["stages_kw"].pop("note"))))
assert any("Series grid" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "MDC09J3E5.yaml"),
                                                                lambda doc: doc["frequency_limits"].pop())))
assert any("no file in hardware/refrigerants" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "series", "TC.yaml"), lambda doc: doc["refrigerant"].update(value="R454C"))))
print("validation ok")



# the YAML writer is the parser's inverse (the model build writes the refrigerant and fitted-model files with it)
x = {"a": [1.0, 2.4e-05, -1e-12, 1e22], "s": 'q"uo\\te', "nothing": None, "rows": [{"outdoor_c": -20, "max_hz": 69.0}]}
assert CFG.parse(CFG.dump(x)) == x
# HeishaMon identity lives in heishamon_models.yaml (ADR-0011): aliases checked there, none in a Model file
assert HC.aliases()["MXC09H3E8"] == ["MXC09H3E8", "MXC09H3E5"] and HC.alias_owner()["MXC12H6E5"] == "MXC12H9E8"
assert HC.top92_labels("UX09HE5") == ["WH-SXC09H3E5 9 1ph T-CAP"]          # each label once
assert not any(k in m for m in HC.load_models().values() for k in ("heishamon_codes", "top92_labels"))
_d = tempfile.mkdtemp()
try:
    shutil.copytree(HC.DIR, os.path.join(_d, "hw"))
    _p = os.path.join(_d, "hw", "heishamon_models.yaml")
    with open(_p, "a", encoding="utf-8") as f:
        f.write('  - model: "NOSUCH"\n    codes: ["X1"]\n    source: "x"\n'
                '  - model: "UD16HE8"\n    codes: ["MXC09H3E5"]\n    source: "x"\n')
    _e = [e for e in HC.validate(os.path.join(_d, "hw")) if "aliases" in e]
    assert len(_e) == 2 and "Model file" in _e[0] and "also claimed by MXC09H3E8" in _e[1], _e
finally:
    shutil.rmtree(_d)
print("hardware config tests ok")
