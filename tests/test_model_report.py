"""Report model accuracy (model_report.py): the YAML block in the format of docs/support-levels.md (only the documented
keys, no location or entity names), the prefilled issue link for the Model report form, the heat numbers from the
daily Unit heat factors, only learned frequency limits."""
import importlib, os, re, sys, types
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
R = importlib.import_module("wpo.model_report")

mae, bias = R.heat_numbers([1.0, 1.25, 0.8])
assert mae == round((0 + 20 + 25) / 3, 2) and bias == round((0 - 20 + 25) / 3, 2), (mae, bias)
assert R.heat_numbers([]) == (None, None)
rep = R.report("MDC05J3E5", "0.29.0", "Y", [1.0, 1.02, None, 0.99], {"abs_err_pct": 2.345, "bias_pct": -0.5}, 1.0123,
               [{"outdoor_c": 2, "min_hz": 19.5, "max_hz": 46.5, "origin": "learned"},
                {"outdoor_c": 7, "min_hz": 18, "max_hz": 35, "origin": "model"}])
assert rep["heating_days"] == 3 and rep["electricity_mae_pct"] == 2.35 and rep["unit_heat_factor"] == 1.0123
assert rep["frequency_limits"] == [{"outdoor_c": 2, "min_hz": 19.5, "max_hz": 46.5}]
y = R.to_yaml(rep)
doc = open(os.path.join(HERE, "..", "docs", "support-levels.md"), encoding="utf-8").read()
documented = set(re.findall(r"^([a-z_]+):", doc.split("## Model reports")[1], re.M)) | {"outdoor_c", "min_hz", "min_stable_hz", "max_hz"}
keys = set(re.findall(r"^\s*(?:- )?([a-z_]+):", y, re.M))
assert keys <= documented, keys - documented
assert y.startswith("heishaopt_model_report: 1\nmodel: \"MDC05J3E5\"") and "  - outdoor_c: 2\n    min_hz: 19.5" in y, y
form = open(os.path.join(HERE, "..", ".github", "ISSUE_TEMPLATE", "model_report.yml"), encoding="utf-8").read()
assert "id: report" in form and "model-report" in form
u = urlparse(R.issue_url(rep)); q = parse_qs(u.query)
assert u.path == "/Heronimonimo/HeishaOpt/issues/new" and q["template"] == ["model_report.yml"] and q["labels"] == ["model-report"]
assert q["report"][0].startswith("```yaml\n") and q["report"][0].endswith("```") and q["title"] == ["Model report: MDC05J3E5"]
# the coordinator's report: no entity ids or location in it
import test_coordinator_smoke as T
hass, c = T.setup(T.fc)
r = c.model_report()
assert r["url"].startswith(R.REPO) and "sensor." not in r["yaml"] and "latitude" not in r["yaml"], r["yaml"]
print("model report tests ok")
