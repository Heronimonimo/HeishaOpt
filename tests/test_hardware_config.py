"""The hardware files and the fitted model (hardware_config.py, ADR-0001/0002/0004): every shipped file validates (the
YAML subset, a source per value, the Series grid, the maximum frequency never lower when colder), a Model overrides
its Series one level deep, the refrigerant files reproduce NIST reference points, a mismatched fitted model is refused
with a prefilled issue that carries no personal data, and old short parameter names convert."""
import copy, importlib, os, shutil, sys, tempfile
from urllib.parse import parse_qs, urlparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
CFG = importlib.import_module("wpo.config")

# every shipped file: inside the strict YAML subset (the same result with and without PyYAML) and valid
for root, _, files in os.walk(HC.DIR):
    for n in files:
        if n.endswith(".yaml"):
            path = os.path.join(root, n)
            assert CFG.parse(open(path, encoding="utf-8").read()) == CFG.load(path), path
assert HC.validate() == [], HC.validate()
series, models = HC.load_series(), HC.load_models()
assert {"J", "TC", "L", "M", "H", "H5", "TCH", "TCH16", "K", "TCK", "JS", "JS5", "TC16"} <= set(series) and {"MDC05J3E5", "WDG09LE5"} <= set(models)
print("shipped hardware files ok")

# a Model overrides its Series one level deep: the L 09's airflow, the L's displacement and refrigerant
HC.register_all()
q = RF.for_hw(RF.defaults(), "WDG09LE5")
assert q["_fluid"] == "R290" and q["compressor_displacement_m3"] == 4.2e-05
assert abs(q["coil_airflow_520rpm_m3_per_s"] - 68.7 / 60) < 1e-9 and RF.SERIES_OF["WDG09LE5"] == "L"
assert abs(RF.for_hw(RF.defaults(), "WDG05LE5")["coil_airflow_520rpm_m3_per_s"] - 53.6 / 60) < 1e-9
# ... and the fitted sizes: "name@L" for every L, "name@WDG09LE5" only for the 09
p = {**RF.defaults(), "coil_ua_kw_per_k@L": 0.5, "plate_hex_water_ua_kw_per_k@WDG09LE5": 20.0}
assert RF.for_hw(p, "WDG09LE5")["coil_ua_kw_per_k"] == 0.5 and RF.for_hw(p, "WDG09LE5")["plate_hex_water_ua_kw_per_k"] == 20.0
assert RF.for_hw(p, "WDG05LE5")["plate_hex_water_ua_kw_per_k"] == RF.defaults()["plate_hex_water_ua_kw_per_k"]
r = HC.resolve(models["WDG09LE5"], series["L"])
assert HC.value(r["refrigerant"]) == "R290" and HC.value(r["refrigerant_charge_kg"]) == 1.0
assert abs(HC.plate_area_m2(r["plate_hex"]) - 24 * 117 * 524 / 1e6) < 1e-12
print("Model over Series ok")

# the deice condition per Series (service manual, read visually), a Model inherits it; validation catches a bad line
dj = HC.deice_condition(HC.resolve(models["MDC05J3E5"], series["J"]))
assert dj["pipe_line_c"] == [[-20, -26], [5, -6]] and dj["min_heating_min"] == 35 and dj["pipe_below_min"] == 3
assert dj["auto_force_after_h"] == 3 and dj["auto_force_below_outdoor_c"] == 5 and dj["fallback"] == []
for t, want in ((-25, -26.0), (-20, -26.0), (0, -10.0), (5, -6.0), (12, -6.0)):   # the J line: −10 + 0.8·T, clamped
    assert abs(HC.deice_line(dj, t) - want) < 1e-9, (t, HC.deice_line(dj, t))
dt = HC.deice_condition(series["TC"])
assert HC.deice_line(dt, -20) == -28.0 and dt["fallback"] == [] and dt["min_heating_min"] == 35 and dt["pipe_below_min"] == 3
dl = HC.deice_condition(series["L"])
assert dl["auto_force_after_h"] is None and HC.deice_condition({"deice": {}})["fallback"] == ["min_heating_min", "pipe_below_min"] and abs(HC.deice_line(dl, -18) + 27.5) < 1e-9
assert HC.deice_line({}, 0) is None
errs = []
HC.check_deice({"pipe_line_c": {"value": [[5, -6], [-20, -26]], "source": "x"}, "min_heating_min": {"value": 35},
                "bogus": {"value": 1, "source": "x"}}, "t", errs)
assert any("ascending" in e for e in errs) and any("needs a source" in e for e in errs) and any("unknown key" in e for e in errs), errs
errs = []
HC.check_deice({"pipe_line_c": {"value": [[-20, -6], [5, -26]], "source": "x"}}, "t", errs)
assert any("must not fall" in e for e in errs), errs
print("deice condition ok")

# the refrigerant files: NIST Chemistry WebBook saturation pressures (REFPROP; R32 Tillner-Roth and Yokozeki 1997,
# R290 Lemmon et al. 2009), rounded to 4 digits; R410A: bubble-point pressures of Arkema's Forane 410A saturation table
# (REFPROP); and the IIR reference state (liquid 200 kJ/kg at 0 °C)
NIST = {"R32": ((0.0, 0.8131), (20.0, 1.4746), (40.0, 2.4783)), "R290": ((0.0, 0.4745), (20.0, 0.8364), (40.0, 1.3694)),
        "R410A": ((0.0, 0.801), (40.0, 2.426))}
for fl, pts in NIST.items():
    RF.use_fluid(fl)
    for t, mpa in pts:
        assert abs(RF.psat(t) / mpa - 1) < 1e-3, (fl, t, RF.psat(t))
    assert abs(RF.h_l(0.0) - 200.0) < 0.2, (fl, RF.h_l(0.0))
    assert RF.FLUIDS[fl]["header"].get("source"), fl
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
        doc["frequency_limits"][0]["max_hz"] = 40.0            # −20 °C below the 69 Hz further up: not allowed
    rewrite(os.path.join(d, "models", "MDC05J3E5.yaml"), f)


assert any("never decreases" in e for e in broken(colder_lower))
assert any("needs a source" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "MDC07J3E5.yaml"),
                                                                   lambda doc: doc["capacity_kw"].pop("source"))))
assert any("needs a note" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "WDG05LE5.yaml"),
                                                                 lambda doc: doc["backup_heater"]["stages_kw"].pop("note"))))
assert any("Series grid" in e for e in broken(lambda d: rewrite(os.path.join(d, "models", "MDC09J3E5.yaml"),
                                                                lambda doc: doc["frequency_limits"].pop())))
assert any("no file in hardware/refrigerants" in e for e in broken(lambda d: rewrite(
    os.path.join(d, "series", "TC.yaml"), lambda doc: doc["refrigerant"].update(value="R454C"))))
print("validation ok")

# the fitted model: accepted as shipped; refused when it does not match (format, Series, parameters)
fm = HC.FittedModel()
assert fm.ok and fm.problems == [] and fm.params["_newton"] is True and fm.header["format"] == HC.FITTED_MODEL_FORMAT
doc = HC.load_fitted_model()
for change, why in ((lambda x: x["header"].update(format=99), "format"),
                    (lambda x: x["series"].append("X"), "series 'X' unknown"),
                    (lambda x: x["parameters"].pop("compressor_efficiency"), "missing parameters"),
                    (lambda x: x["parameters"].update(eta=0.9), "unknown parameters")):
    bad = copy.deepcopy(doc)
    change(bad)
    probs = HC.check_fitted(bad, series, models)
    assert any(why in p for p in probs), (why, probs)
url = HC.issue_url(["format 99, this code reads format 1"], bad, "MDC05J3E5", "0.28.0")
qs = parse_qs(urlparse(url).query)
assert url.startswith("https://github.com/Heronimonimo/HeishaOpt/issues/new?") and qs["model"] == ["MDC05J3E5"]
assert set(qs) == {"template", "title", "labels", "integration_version", "fitted_model", "model", "mismatch"}, set(qs)
print("fitted model refusal ok")

# old short names (result files, stored parameter sets) convert, also "name@hw" and the build's L9 label
assert RF.from_legacy({"uaw@L9": 1.0, "eta": 0.9, "kplate": 5.0, "compressor_efficiency": 0.8}) == {
    "plate_hex_water_ua_kw_per_k@WDG09LE5": 1.0, "compressor_efficiency": 0.8, "plate_hex_ua_per_area_kw_per_k_m2": 5.0}
assert set(RF.LEGACY_NAMES.values()) >= set(RF.PARAMS)
print("legacy names ok")

# the YAML writer is the parser's inverse (the model build writes the refrigerant and fitted-model files with it)
x = {"a": [1.0, 2.4e-05, -1e-12, 1e22], "s": 'q"uo\\te', "nothing": None, "rows": [{"outdoor_c": -20, "max_hz": 69.0}]}
assert CFG.parse(CFG.dump(x)) == x
print("hardware config tests ok")
