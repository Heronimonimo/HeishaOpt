"""Generate the Lovelace dashboard YAML from the integration's own settings list."""
import importlib, sys, types

import os
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "custom_components", "wp_optimizer")
OUT = os.path.join(HERE, "dashboards", "wp_optimizer_dashboard.yaml")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
const = importlib.import_module("wpo.const")

N = lambda k: f"number.wpo_{k}"
L = []
w = L.append


def entities(title, ids, indent="      "):
    w(f"{indent}- type: entities")
    w(f"{indent}  title: {title}")
    w(f"{indent}  entities:")
    for e in ids:
        w(f"{indent}    - {e}")


PLAN = "(entity.attributes.plan || [])"
def gen(field):
    return f"return {PLAN}.map(p => [new Date(p.start).getTime(), p.{field}]);"

w("# Heat pump optimiser dashboard. Needs apexcharts-card (HACS → Frontend).")
w("# Settings → Dashboards → Add dashboard → 'New dashboard from scratch' → ⋮ → Raw configuration editor → paste.")
w("title: Heat pump optimiser")
w("views:")
# ------------------------------------------------------------------ plan
w("  - title: Plan")
w("    path: plan")
w("    icon: mdi:calendar-clock")
w("    cards:")
entities("Now", ["select.wpo_mode", "sensor.wpo_health", "sensor.wpo_plan_status", "sensor.wpo_comfort_target",
                 "sensor.wpo_water_target", "sensor.wpo_plan_heat", "sensor.wpo_plan_flow", "sensor.wpo_plan_cost",
                 "sensor.wpo_plan_saving", "sensor.wpo_saving_k_day", "sensor.wpo_capacity_table",
                 "button.wpo_replan_now"])
w("      - type: custom:apexcharts-card")
w("        header: {show: true, title: Room temperature plan and comfort band, show_states: false}")
w("        graph_span: 36h")
w("        span: {start: hour}")
w("        now: {show: true, label: now}")
w("        yaxis: [{decimals: 1}]")
w("        series:")
for name, field, extra in [("Room (plan)", "t_room", "stroke_width: 3"),
                           ("Min", "tmin", "curve: stepline\n            stroke_width: 1\n            color: '#4f8fd6'"),
                           ("Target", "target", "curve: stepline\n            stroke_width: 1\n            color: '#2e9e5b'"),
                           ("Max", "tmax", "curve: stepline\n            stroke_width: 1\n            color: '#d6604f'")]:
    w("          - entity: sensor.wpo_plan_heat")
    w(f"            name: {name}")
    w(f"            {extra}")
    w("            data_generator: |")
    w(f"              {gen(field)}")
w("      - type: custom:apexcharts-card")
w("        header: {show: true, title: Heat output, flow temperature and price, show_states: false}")
w("        graph_span: 36h")
w("        span: {start: hour}")
w("        now: {show: true, label: now}")
w("        yaxis:")
w("          - {id: kw, min: 0, decimals: 1, apex_config: {title: {text: kW}}}")
w("          - {id: flow, opposite: true, decimals: 0, apex_config: {title: {text: °C}}}")
w("          - {id: price, opposite: true, decimals: 2, apex_config: {title: {text: €/kWh}}}")
w("        series:")
for name, field, axis, extra in [("Heat output", "q", "kw", "type: column"),
                                 ("Electricity", "p_el", "kw", "type: column"),
                                 ("Flow temperature", "flow", "flow", "type: line"),
                                 ("Water target (direct)", "water_target", "flow", "type: line\n            curve: stepline"),
                                 ("Price", "price", "price", "type: line\n            curve: stepline")]:
    w("          - entity: sensor.wpo_plan_heat")
    w(f"            name: {name}")
    w(f"            y_axis_id: {axis}")
    w(f"            {extra}")
    w("            data_generator: |")
    w(f"              {gen(field)}")
w("      - type: history-graph")
w("        title: Plan summary history")
w("        hours_to_show: 168")
w("        entities: [sensor.wpo_plan_cost, sensor.wpo_plan_saving]")

# ------------------------------------------------------------------ fit
w("  - title: Fit")
w("    path: fit")
w("    icon: mdi:chart-bell-curve-cumulative")
w("    cards:")
entities("Defrost", ["sensor.wpo_defrost_model", "sensor.wpo_next_defrost", "sensor.wpo_net_heat_power", "switch.wpo_defrost_model",
                    "select.wpo_heat_source"])
w("      - type: markdown")
w("        title: Defrost model")
w("        content: |")
w("          {% set m = state_attr('sensor.wpo_defrost_model', 'model') %}")
w("          {% if m %}Source: {{ m.source }}. {{ m.events }} recorded defrosts{% if m.assumed %} "
  "(per-defrost heat and electricity are assumed until defrosts are recorded){% endif %}: {{ m.heat_kwh }} kWh heat taken from the circuit and "
  "{{ m.el_kwh }} kWh electricity per defrost, {{ m.dur_min }} min, plus {{ m.recovery_kwh }} kWh heat short "
  "while restarting afterwards. Load exponent γ = {{ m.gamma }} "
  "(defrost rate × (Q / {{ m.q_ref }} kW)^γ).")
w("")
w("          | Outdoor °C | Defrosts per running hour at {{ m.q_ref }} kW |")
w("          |---|---|")
w("          {% for b, r in m.rates.items() %}| {{ (b | int) * 2 }} … {{ (b | int) * 2 + 2 }} | {{ r }} |")
w("          {% endfor %}{% else %}Not enough defrosts recorded yet "
  "({{ state_attr('sensor.wpo_defrost_model', 'events_recorded') }} so far, need 6).{% endif %}")
entities("Model mismatch (online correction)", ["sensor.wpo_model_bias", N("bias_gain"), N("bias_max"),
                                                  N("bias_window_min")])
entities("Fit", ["sensor.wpo_fit_status", "sensor.wpo_fit_rmse", "button.wpo_fit_now", "button.wpo_apply_fit",
                 "switch.wpo_fit_auto_apply"])
w("      - type: markdown")
w("        title: Fitted parameters")
w("        content: |")
w("          {% set f = states.sensor.wpo_fit_status %}")
w("          {{ state_attr('sensor.wpo_fit_status', 'message') }}  ")
w("          House R² {{ state_attr('sensor.wpo_fit_status', 'house_r2') }}, 24 h error "
  "{{ state_attr('sensor.wpo_fit_status', 'house_rmse_24h') }} K, COP R² {{ state_attr('sensor.wpo_fit_status', 'cop_r2') }}, "
  "hours {{ state_attr('sensor.wpo_fit_status', 'hours_house') }} / {{ state_attr('sensor.wpo_fit_status', 'hours_cop') }}")
w("")
w("          | Parameter | Fitted | ± | In use | Unit |")
w("          |---|---|---|---|---|")
for k in const.FITTED_KEYS:
    n = const.NUM_BY_KEY[f"p_{k}"]
    sid = f"sensor.wpo_fit_{k}"
    w(f"          | {n.name.removeprefix('Model ')} | {{{{ states('{sid}') }}}} | {{{{ state_attr('{sid}', 'stderr') }}}} "
      f"| {{{{ states('number.wpo_p_{k}') }}}} | {n.unit or ''} |")
w("      - type: custom:apexcharts-card")
w("        header: {show: true, title: 'Model check: measured vs simulated room temperature (reset every 24 h)', show_states: false}")
w("        graph_span: 7d")
w("        span: {end: hour}")
w("        series:")
for name, field in [("Measured", "measured"), ("Model", "model")]:
    w("          - entity: sensor.wpo_fit_status")
    w(f"            name: {name}")
    w("            data_generator: |")
    w(f"              return (entity.attributes.validation || []).map(p => [new Date(p.start).getTime(), p.{field}]);")
w("      - type: markdown")
w("        title: COP by outdoor temperature (measured vs model)")
w("        content: |")
w("          {% set pts = state_attr('sensor.wpo_fit_status', 'cop_points') or [] %}")
w("          | Outdoor °C | Hours | COP measured | COP model |")
w("          |---|---|---|---|")
w("          {% for b in range(-14, 20, 2) %}{% set sel = pts | selectattr('t_out', '>=', b) | selectattr('t_out', '<', b + 2) | list %}"
  "{% if sel %}| {{ b }} … {{ b + 2 }} | {{ sel | length }} | {{ (sel | map(attribute='measured') | sum / sel | length) | round(2) }} "
  "| {{ (sel | map(attribute='model') | sum / sel | length) | round(2) }} |")
w("          {% endif %}{% endfor %}")
w("      - type: markdown")
w("        title: Minimum output and start-up")
w("        content: |")
w("          {% set a = states.sensor.wpo_fit_status.attributes %}")
w("          Lowest steady compressor frequency: **{{ a.min_compressor_freq }} Hz** "
  "({{ a.qmin_hours }} hours). Min heat output in use: {{ states('number.wpo_p_qmin') }} kW at 0 °C / 35 °C.  ")
w("          Start-up profile from {{ a.starts_used }} starts (fraction of steady state):")
w("")
w("          | Minutes after start | Heat | Electricity |")
w("          |---|---|---|")
w("          {% for p in a.start_profile or [] %}| {{ p.minute }}–{{ p.minute + 5 }} | {{ p.heat }} | {{ p.elec }} |")
w("          {% endfor %}")
w("")
w("          Ramp used in the plan per step: {{ a.start_ramp_in_use }}")
w("      - type: history-graph")
w("        title: Fitted parameters over time")
w("        hours_to_show: 2160")
w("        entities: [sensor.wpo_fit_heat_loss, sensor.wpo_fit_thermal_mass, sensor.wpo_fit_rmse, sensor.wpo_model_bias]")

# ------------------------------------------------------------------ settings
w("  - title: Settings")
w("    path: settings")
w("    icon: mdi:tune")
w("    cards:")
entities("General", ["sensor.wpo_sources", N("plan_stale_min"), "select.wpo_mode", "select.wpo_step_min",
                     N("horizon_h"), N("replan_min")])
per = []
for p in const.PERIODS:
    per += [f"time.wpo_{p}_start", N(f"{p}_min"), N(f"{p}_target"), N(f"{p}_max")]
entities("Comfort periods", per)
entities("Comfort cost", ["select.wpo_shape", N("comfort_cost"), N("w_below"), N("w_above"),
                          N("below_min_penalty"), N("margin"), N("terminal_below")])
entities("Heat pump", ["select.wpo_hp_model", "sensor.wpo_capacity_table", "select.wpo_cop_source",
                       "select.wpo_start_profile", "switch.wpo_lowload"]
         + [N(k) for k in ["start_ramp_min", "flow_min", "flow_max", "min_on", "min_off", "start_penalty", "levels",
                           "p_qmax0", "p_qmax1"]])
entities("Water target output (direct mode, soft start)",
         ["sensor.wpo_water_target", "switch.wpo_soft_after_defrost"] + [N(k) for k in ["start_boost", "soft_below", "soft_freq", "soft_max_min",
                                                        "soft_ramp", "minload_margin", "target_low"]])
entities("Electricity price", ["switch.wpo_price_incl", N("markup"), N("energy_tax"), N("vat")])
entities("Fit", ["select.wpo_fit_day", "time.wpo_fit_time", N("fit_days"), N("fit_max_rmse"),
                 "switch.wpo_fit_auto_apply"])
entities("Model parameters (in use)", [N(f"p_{k}") for k in const.FITTED_KEYS])

# check every setting entity appears in the settings view
txt = "\n".join(L)
ids = ([N(n.key) for n in const.NUMBERS] + [f"time.wpo_{k}" for k in const.TIMES]
       + [f"select.wpo_{k}" for k in const.SELECTS] + [f"switch.wpo_{k}" for k in const.SWITCHES])
missing = [i for i in ids if i not in txt]
assert not missing, missing
open(OUT, "w", encoding="utf-8", newline="\n").write(txt + "\n")
print("dashboard ok,", len(ids), "setting entities, all present")
