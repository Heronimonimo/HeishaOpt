"""heatpump/elec_check.py: the electricity sensor at 0 W while the compressor runs (HeishaMon's own estimate at low
load; Tweakers 18 Dec 2026, issue #18)."""
import importlib
import test_coordinator_smoke  # noqa: F401  stand-in HA, the package as "wpo"
EC = importlib.import_module("wpo.heatpump.elec_check")

def run(samples):
    c = EC.ElecCheck(); t = 0.0
    for running, kw in samples:
        t += 60; c.sample(t, running, kw)
    return c.summary(t)

# 40 min running at 0 W: flagged
s = run([(True, 0.0)] * 41)
assert s['flagged'] and s['running_min'] == 40 and s['share'] == 1.0, s
# a real meter: 215 W while running
assert not run([(True, 0.215)] * 60)['flagged']
# too little running to judge
assert not run([(True, 0.0)] * 20)['flagged']
# off time and unknown readings do not count
s = run([(False, 0.0)] * 100 + [(True, None)] * 100 + [(True, 0.3)] * 40)
assert not s['flagged'] and s['running_min'] == 40, s
# half of the running at 0 W (the 200 W-step estimate around its lowest step): flagged
assert run([(True, 0.2), (True, 0.0)] * 30)["flagged"]   # the first sample only starts the clock
# the window: zero readings older than 6 hours are forgotten
c = EC.ElecCheck(); t = 0.0
for _ in range(60): t += 60; c.sample(t, True, 0.0)
for _ in range(7 * 60): t += 60; c.sample(t, True, 0.25)
assert not c.summary(t)['flagged'] and c.summary(t)['zero_min'] == 0
# a long gap counts as at most 5 minutes
c = EC.ElecCheck(); c.sample(0, True, 0.0); c.sample(7200, True, 0.0)
assert c.summary(7200)['running_min'] == 5
print('elec check ok')
