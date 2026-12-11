"""The deice condition (step 7): one source of truth in the hardware files (hardware/series/*.yaml, deice), read by
hardware_config; the integration no longer evaluates or steers it (the HeishaMon fallback rules force defrosts at the
real outdoor temperature). The J line equals the former hard-coded clamp(−10 + 0.8·T, −26, −6)."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "modelbuild", "hw")]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.coordinator").WpoCoordinator
HC = importlib.import_module("wpo.hardware_config")

series = HC.load_series()
for sid in ("J", "TC", "L"):
    cond = HC.deice_condition(series[sid])
    assert cond["pipe_line_c"] and cond["min_heating_min"] == 35 and cond["pipe_below_min"] == 3, (sid, cond)
j = HC.deice_condition(series["J"])
for t10 in range(-300, 150):
    t = t10 / 10
    assert abs(HC.deice_line(j, t) - max(-26.0, min(-6.0, -10.0 + 0.8 * t))) < 1e-9, t
# a Model inherits its Series' condition; a Model may override it
m = HC.resolve(HC.load_models()["MDC05J3E5"], series["J"])
assert HC.deice_condition(m)["pipe_line_c"] == j["pipe_line_c"]
over = HC.resolve({"series": "J", "deice": {"min_heating_min": {"value": 40, "source": "x"}}}, series["J"])
assert HC.deice_condition(over)["min_heating_min"] == 40 and HC.deice_condition(over)["pipe_line_c"] == j["pipe_line_c"]
# no deice rule or defrost steering in the coordinator any more
for name in ("defrost_now", "_check_deice_rule"):
    assert not hasattr(C, name), name
print("deice condition tests ok")
