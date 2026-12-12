"""The alternative sensor's reading learned (models/alt_offset.py): hours with the sensor on → offset + slope × T, only with
enough hours over enough temperature span, adopted with a hysteresis (the rules carry the values), stored."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
A = importlib.import_module("wpo.models.alt_offset")

a = A.AltOffset()
assert a.params(-6.0, -0.16) == (-6.0, -0.16, "settings")
true_a, true_b = -4.5, -0.1


def hours(start_h, n, temps, on=True, a_=true_a, b_=true_b):
    for h in range(n):
        t = temps[h % len(temps)]
        for k in range(60):                                   # one sample a minute
            a.sample((start_h + h) * 3600 + k * 60, "on" if on else "off", t + a_ + b_ * t, t)


hours(1000, 30, [2.0, 2.5, 3.0])                              # 30 h but only 1 K of span: not used yet
assert a.in_use is None and "span" in a.fitted["why"], a.fitted
hours(1030, 20, [-4.0, 0.0, 4.0])                             # now the span: learned
assert a.in_use and abs(a.in_use[0] - true_a) < 0.05 and abs(a.in_use[1] - true_b) < 0.01, a.in_use
used = a.in_use
hours(1050, 20, [-4.0, 4.0], a_=true_a + 0.2)                 # a small drift: kept (the rules stay valid)
assert a.in_use == used, a.in_use
hours(1070, 200, [-4.0, 0.0, 4.0], a_=true_a - 1.5)           # a real change: adopted
assert a.in_use[0] < used[0] - 0.5, a.in_use
assert a.params(-6.0, -0.16)[2] == "learned"
hours(1270, 10, [0.0], on=False)                              # hours with the sensor off add nothing
n = len(a.hours)
b = A.AltOffset(); b.load(a.to_dict())
assert b.in_use == a.in_use and len(b.hours) == n
b.load({"hours": "x", "in_use": [1]})                         # an odd store: ignored
print("alt offset learning ok")
