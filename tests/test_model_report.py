"""The Heat pump report's accuracy part and the whole report (ha/model_report.py): the YAML block in the format of docs/model-reports.md (only the documented
keys, no location or entity names), the prefilled issue link; no frequency limits in this part (they are the other one, heatpump/frequency_report.py,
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
form = open(os.path.join(HERE, "..", ".github", "ISSUE_TEMPLATE", "heat_pump_report.yml"), encoding="utf-8").read()
assert "id: report" in form and "model-report" in form
fld = form[form.index("id: report"):]
assert "value:" not in fld[:fld.index("  - type:")], "heat_pump_report.yml: the report field has a default value (GitHub may show it instead of the link's)"
u = urlparse(R.issue_url(rep)); q = parse_qs(u.query)
assert u.path == "/Heronimonimo/HeishaOpt/issues/new" and q["template"] == ["heat_pump_report.yml"]
assert q["report"][0].startswith("```yaml\n") and q["report"][0].endswith("```") and q["title"] == ["Heat pump report: MDC05J3E5"]
# the coordinator's report: no entity ids or location in it
import test_coordinator_smoke as T
hass, c = T.setup(T.fc)
r = R.model_report(c)
assert r["url"].startswith(R.REPO) and "sensor." not in r["yaml"] and "latitude" not in r["yaml"], r["yaml"]
# which parts the report has: none, the accuracy only, the frequency limits only, both
assert not R.usable(R.report("MDC05J3E5", "x", "Y", {})) and not R.usable(R.report(None, "x", "Y", {"bias_pct": 1.0})) and R.usable(rep)
fq = c.frequency_report
bins = {"hours": 400, "bins": [{"outdoor_c": 5, "hours": 400, "min_hz": 19.0, "max_hz": 60.0, "near_min_hours": 9, "near_max_hours": 9}], "period": None}
stats = lambda *a: {"abs_err_pct": 5.0, "bias_pct": -5.0}
for freq, acc in ((None, None), (None, stats), (bins, None), (bins, stats)):
    fq._freq_report, c.unit_live._track_stats, c.local_fit.model_code = freq, acc or (lambda *a: {}), "MDC05J3E5"
    h = R.heat_pump_report(c)
    assert (h["frequency"], h["model"]) == (bool(freq), bool(acc)) and bool(h["url"]) == bool(freq or acc) == bool(h["text"]), h
    t = h["text"] or ""
    assert ("heishaopt_frequency_report" in t, "heishaopt_model_report" in t, t.count("```yaml")) == (bool(freq), bool(acc), bool(freq) + bool(acc)), t
    assert "sensor." not in t
print("model report tests ok")
