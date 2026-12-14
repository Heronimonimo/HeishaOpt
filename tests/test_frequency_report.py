"""Steering needs the Model's frequency limits (heatpump/frequency_report.py, ADR-0009): the gate per Model, the hourly
aggregation of the recorder's statistics and the prefilled issue link."""
import importlib, os, sys, types
from urllib.parse import parse_qs, urlparse
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
FR = importlib.import_module("wpo.heatpump.frequency_report")
MF = importlib.import_module("wpo.models.unit_map")

# ---- the gate: a Model in the manifest is supported (its map and frequency limits come with it), any other is not
gate = lambda code: FR.steering_support(code, MF.entry_for(code))["state"]
assert gate("MDC05J3E5") == FR.SUPPORTED and gate("MDC09J3E5") == FR.SUPPORTED
assert gate("WDG09LE5") == FR.SUPPORTED                       # the L maps (2026.12.13-3)
assert gate("MDC05H3E5") == FR.UNSUPPORTED                    # no unit map (yet)
assert FR.steering_support(None, None)["state"] == FR.UNSUPPORTED

# ---- the hourly aggregation
H = 3600
rows = []
for i in range(60):                                          # cold, at a held top step of 58 Hz
    rows.append({"ts": i * H, "f": 58.2 if i % 3 else 57.9, "fmin": 40.0, "hp_out": -5.2, "dhw": 0.0})
for i in range(30):                                          # mild, at the minimum
    rows.append({"ts": (100 + i) * H, "f": 20.0 + (i % 2) * 0.4, "fmin": 19.0, "hp_out": 8.1, "dhw": None})
rows += [{"ts": 200 * H, "f": 70.0, "fmin": 0.0, "hp_out": -5.0},            # a stop in the hour: out
         {"ts": 201 * H, "f": 75.0, "fmin": 50.0, "hp_out": -5.0, "dhw": 2.0},   # hot water: out
         {"ts": 202 * H, "f": 75.0, "fmin": 50.0, "hp_out": -5.0, "heater": True},  # backup heater: out
         {"ts": 203 * H, "f": 75.0, "fmin": 50.0, "hp_out": -5.0, "hp_jump": 5.0},  # sensor switch: out
         {"ts": 204 * H, "f": 30.0, "fmin": 25.0, "hp_out": 25.0},             # too warm: out
         {"ts": 205 * H, "f": None, "fmin": None, "hp_out": 2.0}]
res = FR.hourly_limits(rows, 15.0)
assert res["hours"] == 90 and res["period"] == (0, 129 * H), res
b = {x["outdoor_c"]: x for x in res["bins"]}
assert set(b) == {-5, 8}
assert b[-5]["max_hz"] == 58.2 and b[-5]["min_hz"] == 57.9 and b[-5]["hours"] == 60 and b[-5]["near_max_hours"] == 60
assert b[8]["min_hz"] == 20.0 and b[8]["max_hz"] == 20.4 and b[8]["near_min_hours"] == 30

# ---- the report and the link: aggregates only, a GitHub issue form the user submits
rep = FR.report("UDZ05KE5", "0.29.0", res, ("2021-01-01", "2026-12-10"), "WH-SDC05K3E5 5 1ph HP")
y = FR.to_yaml(rep)
assert "model: \"UDZ05KE5\"" in y and "  - [-5, 60, 57.9, 58.2, 60, 60]" in y and "running_hours: 90" in y, y
assert "ts" not in y and "entity" not in y
url = FR.issue_url(rep)
q = parse_qs(urlparse(url).query)
assert url.startswith("https://github.com/Heronimonimo/HeishaOpt/issues/new?")
assert q["template"] == ["frequency_report.yml"] and q["labels"] == ["frequency-report"]
assert q["title"] == ["Frequency report: UDZ05KE5"] and q["report"][0].startswith("```yaml\n") and len(url) < 8000
# a long history stays a short link (one line per 1 C)
big = FR.hourly_limits([{"ts": i * H, "f": 30.0 + (i % 40), "fmin": 20.0, "hp_out": -20 + (i % 41)} for i in range(40000)], 15.0)
assert len(FR.issue_url(FR.report("M", "v", big, None))) < 8000
print("frequency report ok")
