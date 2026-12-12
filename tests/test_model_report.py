"""Report model accuracy (ha/model_report.py): the YAML block in the format of docs/model-reports.md (only the documented
keys, no location or entity names), the prefilled issue link for the Model report form, only learned frequency
limits, no unit level factor."""
import importlib, os, re, sys, types
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
R = importlib.import_module("wpo.ha.model_report")

rep = R.report("MDC05J3E5", "0.29.0", "Y", {"abs_err_pct": 2.345, "bias_pct": -0.5},
               [{"outdoor_c": 2, "min_hz": 19.5, "max_hz": 46.5, "origin": "learned"},
                {"outdoor_c": 7, "min_hz": 18, "max_hz": 35, "origin": "model"}])
assert rep["electricity_mae_pct"] == 2.35 and "unit_heat_factor" not in rep and "heat_mae_pct" not in rep
assert rep["frequency_limits"] == [{"outdoor_c": 2, "min_hz": 19.5, "max_hz": 46.5}]
y = R.to_yaml(rep)
doc = open(os.path.join(HERE, "..", "docs", "model-reports.md"), encoding="utf-8").read()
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
r = R.model_report(c)
assert r["url"].startswith(R.REPO) and "sensor." not in r["yaml"] and "latitude" not in r["yaml"], r["yaml"]
print("model report tests ok")
