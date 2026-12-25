"""The alternative sensor's reading learned (models/alt_offset.py): hours with the sensor on → offset + slope × T, only with
enough hours over enough temperature span, adopted with a hysteresis (the rules carry the values), stored."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
A = importlib.import_module("wpo.models.alt_offset")

a = A.AltOffset()
assert a.params(-6.0, -0.16) == (-6.0, -0.16, "settings")            # filled in: a boost
assert a.params(0.0, 0.0) == (0.0, 0.0, "normal")                    # nothing known: a normal outdoor sensor
true_a, true_b = -4.5, -0.1


def hours(start_h, n, temps, on=True, a_=true_a, b_=true_b):
    for h in range(n):
        t = temps[h % len(temps)]
        for k in range(60):                                   # one sample a minute
            a.sample((start_h + h) * 3600 + k * 60, "on" if on else "off", t + a_ + b_ * t, t)


hours(1000, 30, [2.0, 2.5, 3.0])                              # 30 h but only 1 K of span: not used yet
assert "span" in a.fitted["why"] and a.in_use[1] == A.NTC_SLOPE, a.fitted   # an offset is seen: its median until the line
assert abs(a.in_use[0] + a.in_use[1] * 2.5 - (true_a + true_b * 2.5)) < 0.1 and a.params(0.0, 0.0)[2] == "learned"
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
# a normal sensor on the alternative input (#118): never a boost, also with a poor forecast for two hours or sun on it
def feed(o, start_h, diffs, t=8.0):
    for h, d in enumerate(diffs):
        for k in range(60):
            o.sample((start_h + h) * 3600 + k * 60, "on", t + (h % 5) + d, t + (h % 5))


c = A.AltOffset()
feed(c, 2000, [0.2, -0.3] * 20 + [-4.0, -4.0] + [3.0] * 4 + [0.1] * 6 + [0.0])
assert not c.seen and c.in_use is None and c.params(0.0, 0.0)[2] == "normal", c.fitted
assert c.params(-6.0, -0.16)[2] == "normal"                   # a day of hours says otherwise than the setting
# ... replaced by a boost NTC: seen within hours, without the normal hours in its line
feed(c, 2100, [-7.0] * 5)
assert c.seen and c.params(0.0, 0.0)[2] == "learned" and all(x[2] < -5 for x in c.hours), (c.seen, c.in_use)
d = A.AltOffset(); d.load(c.to_dict())
assert d.seen and d.in_use == c.in_use
feed(c, 2200, [-1.0] * 5)                                     # some sunny hours: still a boost
assert c.seen
feed(c, 2300, [0.0] * 26)                                     # a day without an offset: normal again
assert not c.seen and c.params(0.0, 0.0)[2] == "normal"
# switched on: the NTC's drop is seen with the second reading, not hours later
def switch(on_reading, off_reading=6.0, real=5.0, wait_min=1):
    o = A.AltOffset()
    for k in range(5):
        o.sample(9e6 + 60 * k, "off", off_reading, real)
    for k in range(3):                                        # the switch first, the reading a few minutes later
        o.sample(9e6 + 60 * (4 + wait_min + k), "on", off_reading, real)
    assert not o.seen
    o.sample(9e6 + 60 * (8 + wait_min), "on", on_reading, real)
    assert not o.seen                                         # one odd reading is none
    o.sample(9e6 + 60 * (9 + wait_min), "on", on_reading, real)
    return o


q = switch(-2.0)
assert q.seen and q.params(0.0, 0.0)[2] == "learned" and abs(q.in_use[0] + q.in_use[1] * 5.0 + 7.0) < 0.1, q.in_use
feed(q, 2600, [-7.0] * 2)
assert q.seen and len(q.hours) == 1 and abs(q.in_use[0] + 6.2) < 0.1, (q.hours, q.in_use)   # kept while the hours come in
r = A.AltOffset()                                             # the lower reading just before the switch's state
for k, (st, x) in enumerate([("off", 6.0), ("off", 6.0), ("off", -2.0), ("on", -2.0), ("on", -2.0)]):
    r.sample(9e6 + 60 * k, st, x, 5.0)
assert r.seen
assert not switch(5.0).seen and not switch(6.0).seen           # a normal sensor
assert not switch(5.0, off_reading=10.0).seen                  # ... in the shade, the heat pump's own in the sun
assert not switch(-2.0, wait_min=30).seen                      # too long after the last reading without it: the hours tell
old = {k: v for k, v in a.to_dict().items() if k != "seen"}   # a store from before: its learned line tells it
d = A.AltOffset(); d.load(old)
assert d.seen and d.in_use == a.in_use
d.load({"hours": [], "in_use": [-0.2, 0.01]})
assert not d.seen and d.params(0.0, 0.0)[2] == "normal"
print("alt offset learning ok")
