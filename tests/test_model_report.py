"""Report model accuracy (ha/model_report.py): the YAML block in the format of docs/model-reports.md (only the documented
keys, no location or entity names), the prefilled issue link for the Model report form; no frequency limits (they go through the frequency report,
nothing is learned on site), no unit level factor."""
import importlib, os, re, sys, types
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
R = importlib.import_module("wpo.ha.model_report")

rep = R.report("MDC05J3E5", "0.29.0", "Y", {"abs_err_pct": 2.345, "bias_pct": -0.5})
assert rep["electricity_mae_pct"] == 2.35 and "unit_heat_factor" not in rep and rep["heat_mae_pct"] is None
rep2 = R.report("WDG07LE5", "x", "Y", {"abs_err_pct": 5.0, "bias_pct": -5.0, "heat_abs_err_pct": 16.94, "heat_bias_pct": 16.94})
assert rep2["heat_mae_pct"] == 16.94 and rep2["heat_bias_pct"] == 16.94, rep2              # #67: the map's heat at the measured Hz
assert "frequency_limits" not in rep
y = R.to_yaml(rep)
doc = open(os.path.join(HERE, "..", "docs", "model-reports.md"), encoding="utf-8").read()
documented = set(re.findall(r"^([a-z_]+):", doc.split("## Model reports")[1], re.M))
keys = set(re.findall(r"^\s*(?:- )?([a-z_]+):", y, re.M))
assert keys <= documented, keys - documented
assert y.startswith("heishaopt_model_report: 1\nmodel: \"MDC05J3E5\""), y
form = open(os.path.join(HERE, "..", ".github", "ISSUE_TEMPLATE", "model_report.yml"), encoding="utf-8").read()
assert "id: report" in form and "model-report" in form
fld = form[form.index("id: report"):]
assert "value:" not in fld[:fld.index("  - type:")], "model_report.yml: the report field has a default value (GitHub may show it instead of the link's)"
u = urlparse(R.issue_url(rep)); q = parse_qs(u.query)
assert u.path == "/Heronimonimo/HeishaOpt/issues/new" and q["template"] == ["model_report.yml"] and q["labels"] == ["model-report"]
assert q["report"][0].startswith("```yaml\n") and q["report"][0].endswith("```") and q["title"] == ["Model report: MDC05J3E5"]
# the coordinator's report: no entity ids or location in it
import test_coordinator_smoke as T
hass, c = T.setup(T.fc)
r = R.model_report(c)
assert r["url"].startswith(R.REPO) and "sensor." not in r["yaml"] and "latitude" not in r["yaml"], r["yaml"]
print("model report tests ok")
