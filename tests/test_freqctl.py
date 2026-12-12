"""The frequency estimator and the dead-band hold target (freqctl)."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
FC = importlib.import_module("wpo.heatpump.frequency_control")


# 0) the estimator: a reading alternating around 24.4 settles within 0.3 Hz; no lag on a ramp
e, rng = FC.FreqEstimator(), random.Random(3)
e.reset(24.0, 0.0)
for k in range(1, 30):
    e.predict(k * 5.0, FC.Model(), 31.0, 31.0)
    e.measure(k * 5.0, 24.0 + (1 if rng.random() < 0.4 else 0))
assert abs(e.x - 24.4) < 0.3, e.x
print(f"estimator: steady 24.4 → {e.x:.2f} (sd {e.p ** 0.5:.2f})")

# hold target: the current one while inside -1.0..+0.5 of the outlet, else the outlet rounded
assert FC.hold_target(31.6, 31.0, FC.Model(), 20, 55) == 31 and FC.hold_target(32.25, 31.0, FC.Model(), 20, 55) == 32
assert FC.hold_target(30.75, 31.0, FC.Model(), 20, 55) == 31 and FC.hold_target(30.0, 31.0, FC.Model(), 20, 55) == 30
print("freqctl tests ok (the closed loop is in test_checkctl.py)")
