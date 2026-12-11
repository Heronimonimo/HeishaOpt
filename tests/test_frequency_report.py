"""Steering needs the Model's frequency limits (frequency_report.py, ADR-0009): the gate per Model, the hourly
aggregation of the recorder's statistics and the prefilled issue link."""
import importlib, os, sys, types
from urllib.parse import parse_qs, urlparse
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
FR = importlib.import_module("wpo.frequency_report")
HC = importlib.import_module("wpo.hardware_config")
RT = importlib.import_module("wpo.reference_tables")

# ---- the gate on the real hardware files
FM = HC.FittedModel()
gate = lambda code: FR.steering_support(code, FM.models.get(code), bool(RT.TABLES.get(code)))["state"]
assert gate("MDC05J3E5") == FR.SUPPORTED                      # frequency_max_steps
assert gate("WDG09LE5") == FR.SUPPORTED                       # max_hz at 10 grid points
assert gate("MXC09J3E5") == FR.NO_LIMITS                      # one max_hz
assert gate("UDZ05KE5") == FR.NO_LIMITS                       # none: shadow and the request
assert FR.steering_support(None, None, False)["state"] == FR.UNSUPPORTED
assert FR.steering_support("X", None, True)["state"] == FR.NO_LIMITS          # a table but no Model file
assert FR.steering_support("X", {"frequency_limits": [{"max_hz": 50}, {"max_hz": None}]}, True, 3)["points"] == 1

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
res = FR.hourly_limits(rows)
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
big = FR.hourly_limits([{"ts": i * H, "f": 30.0 + (i % 40), "fmin": 20.0, "hp_out": -20 + (i % 41)} for i in range(40000)])
assert len(FR.issue_url(FR.report("M", "v", big, None))) < 8000
print("frequency report ok")
