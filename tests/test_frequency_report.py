"""Steering needs the Model's verified frequency limits (heatpump/frequency_report.py, ADR-0009, ADR-0011): the gate per
Model, the hourly aggregation of the recorder's statistics and the prefilled issue link."""
import importlib, os, sys, types
import re
from urllib.parse import parse_qs, urlparse
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
FR = importlib.import_module("wpo.heatpump.frequency_report")
CAT = importlib.import_module("wpo.models.catalogue")

# ---- the gate (ADR-0011): a Model in the catalogue is Supported (shadow); Steerable (mode on) only when its entry's
#      state says so (its minimum and maximum frequency verified); any other Model is Unsupported
gate = lambda code: FR.steering_support(code, CAT.entry_for(code))["state"]
assert gate("MDC05J3E5") == FR.STEERABLE and gate("MDC09J3E5") == FR.STEERABLE   # the J monobloc: verified
assert gate("WDG09LE5") == FR.STEERABLE                       # the L: verified too (16 Dec 2026)
_sup = dict(CAT.entry_for("WDG09LE5"), state="supported")      # a Supported entry (limits not verified): shadow
assert FR.steering_support("WDG09LE5", _sup)["state"] == FR.SUPPORTED
assert "not verified" in FR.steering_support("WDG09LE5", _sup)["reason"]
assert gate("UD09HE8") == FR.SUPPORTED                      # shadow since map 2026.12.25-1
assert gate("WXG12ME8") == FR.SUPPORTED                     # shadow: an estimated maximum
assert gate("NOSUCH") == FR.UNSUPPORTED
assert FR.steering_support(None, None)["state"] == FR.UNSUPPORTED
_old = {k: v for k, v in CAT.entry_for("MDC05J3E5").items() if k != "state"}   # a catalogue before ADR-0011: no state
assert FR.steering_support("MDC05J3E5", _old)["state"] == FR.SUPPORTED          # the safe side: shadow, no crash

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
assert q["template"] == ["heat_pump_report.yml"] and "labels" not in q      # the form sets its labels
assert q["title"] == ["Heat pump report: UDZ05KE5"] and q["report"][0].startswith("```yaml\n") and len(url) < 8000
# a long history stays a short link (one line per 1 C)
big = FR.hourly_limits([{"ts": i * H, "f": 30.0 + (i % 40), "fmin": 20.0, "hp_out": -20 + (i % 41)} for i in range(40000)], 15.0)
assert len(FR.issue_url(FR.report("M", "v", big, None))) < 8000
# ---- an unsupported Model (no catalogue entry: model None) is named by what IS known: HeishaMon's model string (TOP92:
# label or the 10 bytes), the unit codes in it and a Model chosen by hand; never "unknown"
assert FR.unit_codes("WH-SXC09H3E5 9 1ph T-CAP") == ["WH-SXC09H3E5"]
assert FR.unit_codes("WH-UD09JE5 / WH-SDC0709J3E5, KIT-WC09J3E5") == ["WH-UD09JE5", "WH-SDC0709J3E5", "KIT-WC09J3E5"]
assert FR.unit_codes("E2 CF 0D 77 09 12 D0 0B 05 11") == [] and FR.unit_codes(None) == []
rep = FR.report(None, "2026.12.1", res, ("2021-01-01", "2026-12-10"), "WH-SXC09H3E5 9 1ph T-CAP", "auto")
y = FR.to_yaml(rep)
assert "unknown" not in y and 'model: null' in y and 'top92: "WH-SXC09H3E5 9 1ph T-CAP"' in y, y
assert 'unit_codes: ["WH-SXC09H3E5"]' in y and "hp_model_setting" not in y, y
q = parse_qs(urlparse(FR.issue_url(rep)).query)
assert q["title"] == ["Heat pump report: WH-SXC09H3E5"] and 'unit_codes: ["WH-SXC09H3E5"]' in q["report"][0], q
# the 10-byte signature alone: the bytes go in as they are (the maintainer looks them up in heishamon_models.yaml)
rep = FR.report(None, "2026.12.1", res, None, "E2 CF 0D 77 09 12 D0 0B 05 11")
y = FR.to_yaml(rep)
assert 'top92: "E2 CF 0D 77 09 12 D0 0B 05 11"' in y and "unit_codes: []" in y and "model: null" in y, y
assert parse_qs(urlparse(FR.issue_url(rep)).query)["title"] == ["Heat pump report: E2 CF 0D 77 09 12 D0 0B 05 11"]
# a hand-chosen Model that is not in the catalogue (any more) goes along; auto / none do not
assert 'hp_model_setting: "MDC05H3E5"' in FR.to_yaml(FR.report(None, "v", res, None, None, "MDC05H3E5"))
assert parse_qs(urlparse(FR.issue_url(FR.report(None, "v", res, None, None, "none"))).query)["title"] == \
    ["Heat pump report: unknown Model"]
# the form's field: the link fills the form's `report` textarea (.github/ISSUE_TEMPLATE/heat_pump_report.yml)
FORM = open(os.path.join(PKG, "..", "..", ".github", "ISSUE_TEMPLATE", "heat_pump_report.yml"), encoding="utf-8").read()
assert "id: report" in FORM and 'labels: ["model-report", "frequency-report"]' in FORM and "top92" in FORM and "unit_codes" in FORM
# no default text in that field: GitHub may show it instead of the link's report (18 Dec 2026: the form opened
# without the data)
FIELD = FORM[FORM.index("id: report"):]
assert "value:" not in FIELD[:FIELD.index("  - type:")], "heat_pump_report.yml: the report field has a default value"
# the worst case stays a link GitHub opens: -30..20 C, big counts, the longest model string; a defence drops the bins
# with the fewest hours when a link would still be too long
wide = [{"outdoor_c": t, "hours": 99999, "min_hz": 18.5, "max_hz": 120.5, "near_min_hours": 99999, "near_max_hours": 99999}
        for t in range(-30, 21)]
assert len(FR.issue_url(FR.report(None, "2026.12.10b9", {"hours": 9999999, "bins": wide}, ("2021-01-01", "2026-12-10"),
                                  "x" * 80, "MDC05H3E5"))) <= FR.MAX_URL
huge = [dict(b, outdoor_c=t, hours=t + 1000) for t, b in enumerate(wide * 3)]
url = FR.issue_url(FR.report(None, "v", {"hours": 1, "bins": huge}, None))
body = parse_qs(urlparse(url).query)["report"][0]
assert len(url) <= FR.MAX_URL and body.endswith("```") and f"  - [{len(huge) - 1}, " in body and "  - [0, " not in body

# ---- the part: the panel's box for an unsupported Model carries HeishaMon's model string and the link
class _St:
    def __init__(self, state): self.state = state
class _Hass:
    def __init__(self, states): self.states = types.SimpleNamespace(get=states.get)
coord = types.SimpleNamespace(hass=_Hass({"sensor.hp_model": _St("WH-SXC09H3E5 9 1ph T-CAP")}), entry=None,
                              settings={"hp_model": "auto", "mode": "shadow"}, sources={"model": "sensor.hp_model"},
                              local_fit=types.SimpleNamespace(model_code=None), _entities={}, connection=lambda: "HeishaMon")
part = FR.FrequencyReport(coord)
part._freq_report = dict(res, period_dates=("2021-01-01", "2026-12-10"))
sp = part.support_panel()
assert sp["state"] == FR.UNSUPPORTED and sp["url"] and sp["units"] == ["WH-SXC09H3E5"] and sp["top92"].startswith("WH-SX")
assert 'top92: "WH-SXC09H3E5 9 1ph T-CAP"' in sp["text"] and "unknown" not in sp["text"].split("heishaopt_version")[0]
assert "sensor.hp_model" not in sp["url"] and "sensor.hp_model" not in sp["text"]
part._freq_report = {"hours": FR.MIN_HOURS - 1, "bins": [], "period": None}
assert part.support_panel()["url"] is None                    # below min_hours: no link yet (the panel says why)
# no Model: the box and the report say why (#16 came with model, top92 and unit_codes all empty), never the sensor's name
assert sp["model_status"] == "not_recognised" and 'model_status: "not_recognised"' in sp["text"]
part._freq_report = dict(res, period_dates=("2021-01-01", "2026-12-10"))
coord.sources = {}
sp2 = part.support_panel()
assert sp2["model_status"] == "no_sensor" and 'model_status: "no_sensor"' in sp2["text"] and sp2["top92"] is None, sp2["text"]
coord.sources = {"model": "sensor.hp_model"}; part.hass = coord.hass = _Hass({"sensor.hp_model": _St("unavailable")})
assert part.support_panel()["model_status"] == "no_state"
coord.settings.update(hp_model="MDC05H3E5"); coord.local_fit.model_code = "MDC05H3E5"
sp3 = part.support_panel()
assert sp3["model_status"] == "by_hand" and "model_status" not in sp3["text"]      # a Model: no reason needed
coord.settings.update(hp_model="auto"); coord.local_fit.model_code = None
# one report with two parts: the Model's accuracy numbers go into the same issue, each part in its own block
acc = 'heishaopt_model_report: 1\nmodel: "UDZ05KE5"\nelectricity_bias_pct: -7.81\n'
two = part.support_panel(acc)
blocks = re.findall(r"```yaml\n(.*?)```", two["text"], re.S)
assert len(blocks) == 2 and blocks[0] == acc and blocks[1].startswith("heishaopt_frequency_report: 1"), two["text"]
assert parse_qs(urlparse(two["url"]).query)["report"] == [two["text"]] and FR.report_text(None, acc) == "```yaml\n" + acc + "```"
url = FR.issue_url(FR.report(None, "v", {"hours": 1, "bins": huge}, None), acc)      # too long: only frequency lines are dropped
assert len(url) <= FR.MAX_URL and acc in parse_qs(urlparse(url).query)["report"][0]
print("frequency report ok")

# hot water (#20): any signal with a value leaves the hour out; an hour none of them covers stays in and is counted
H = 3600
hw_rows = [{"ts": 0 * H, "f": 80.0, "fmin": 70.0, "hp_out": 2.0, "dhw": 1.2},              # heat power: hot water
           {"ts": 1 * H, "f": 80.0, "fmin": 70.0, "hp_out": 2.0, "valve_max": 1.0},       # the valve on the tank
           {"ts": 2 * H, "f": 80.0, "fmin": 70.0, "hp_out": 2.0, "tank_rng": 6.0},        # the tank warmed 6 K
           {"ts": 3 * H, "f": 45.0, "fmin": 40.0, "hp_out": 2.0, "dhw": 0.0, "tank_rng": 1.0},   # heating, checked
           {"ts": 4 * H, "f": 50.0, "fmin": 40.0, "hp_out": 2.0}]                         # heating?, no signal
hw = FR.hourly_limits(hw_rows, 15.0)
assert hw["hours"] == 2 and hw["bins"][0]["max_hz"] == 50.0, hw
assert hw["hot_water"] == {"by": ["heat_power", "valve", "tank_temp"], "left_out_hours": 3, "unfiltered_hours": 1}, hw
assert FR.hot_water({"tank_rng": 1.0}) is False and FR.hot_water({}) is None and FR.hot_water({"valve_max": 0.0}) is False
y = FR.to_yaml(FR.report("UDZ07KE5", "v", hw, None, None, None, None, True))
assert "tank: true" in y and 'hot_water: {by: ["heat_power", "valve", "tank_temp"], left_out_hours: 3, unfiltered_hours: 1}' in y, y
assert "tank:" not in FR.to_yaml(FR.report("UDZ07KE5", "v", hw, None))
print("hot water ok")

# cooling (#62): the water leaves colder than it returns; a heating hour with a defrost keeps its mean above the return
run = {"fmin": 13.0, "dhw": 0.0, "tank_rng": 0.0}
c_rows = [dict(run, ts=0 * H, f=13.5, hp_out=18.0, flow=17.0, inlet=20.5),     # cooling
          dict(run, ts=1 * H, f=15.5, hp_out=18.0, flow=27.0, inlet=24.5),     # heating
          dict(run, ts=2 * H, f=17.5, hp_out=18.0, flow=27.0, inlet=None),     # not known: stays in, counted
          dict(run, ts=3 * H, f=70.0, hp_out=18.0, flow=17.0, inlet=20.0, dhw=1.5)]   # hot water counts as hot water
co = FR.hourly_limits(c_rows, 12.0)
assert co["hours"] == 2 and co["bins"][0]["min_hz"] == 15.5 and co["bins"][0]["max_hz"] == 17.5, co
assert co["cooling"]["hours"] == 1 and co["cooling"]["unfiltered_hours"] == 1 and co["hot_water"]["left_out_hours"] == 1, co
assert [(b["outdoor_c"], b["min_hz"], b["max_hz"]) for b in co["cooling"]["bins"]] == [(18, 13.5, 13.5)], co
y = FR.to_yaml(FR.report("UD05JE5", "v", co, None))
assert "cooling: {hours: 1, unfiltered_hours: 1}" in y and y.endswith("cooling_bins:\n  - [18, 1, 13.5, 13.5, 1, 1]\n"), y
# as warm as it gets (heating stops at t_max); a unit that never cools reports no cooling lines
warm = FR.hourly_limits([dict(run, ts=i * H, f=40.0, hp_out=33.0, flow=12.0, inlet=17.0) for i in range(5)], 12.0)
assert warm["hours"] == 0 and warm["cooling"]["bins"][0]["outdoor_c"] == 33 and warm["cooling"]["hours"] == 5, warm
# slower than any heating: 11 Hz counts as running while cooling only
slow = [dict(run, ts=0, f=11.0, hp_out=18.0, flow=17.0, inlet=20.5, fmin=10.5), dict(run, ts=H, f=11.0, hp_out=18.0, flow=27.0, inlet=24.0, fmin=10.5)]
slow = FR.hourly_limits(slow, 12.0)
assert slow["cooling"]["bins"][0]["min_hz"] == 11.0 and slow["cooling"]["hours"] == 1 and slow["hours"] == 0, slow
assert "cooling_bins" not in FR.to_yaml(FR.report("UD05JE5", "v", FR.hourly_limits(c_rows[1:2], 12.0), None))
# a link that gets too long drops the lines with the fewest hours of both parts
long = FR.report(None, "v", {"hours": 1, "bins": huge, "cooling": {"hours": 1, "unfiltered_hours": 0, "bins": huge}}, None)
body = parse_qs(urlparse(FR.issue_url(long)).query)["report"][0]
assert len(FR.issue_url(long)) <= FR.MAX_URL and body.count(f"  - [{len(huge) - 1}, ") == 2 and "  - [0, " not in body
# the part reads the water's temperatures from the recorder
assert "SRC_OUTLET, SRC_INLET}" in open(os.path.join(PKG, "heatpump", "frequency_report.py"), encoding="utf-8").read()
print("cooling ok")
