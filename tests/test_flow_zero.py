"""The flow sensor's zero tracker (hydraulics.FlowZero): zero samples only with the pump and compressor off and
settled; one event per stop; linear interpolation between stops, held after; the corrected flow; stale and alert."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T
HY = importlib.import_module("wpo.hydraulics")

z = HY.FlowZero()
assert z.offset(0) == 0.0 and z.corrected(0, 17.0) == 17.0 and z.stale(0)
t = 0
for k in range(10):                                   # pump running: no zero samples
    z.sample(t, 17.0, 2000, 30); t += 10
for k in range(20):                                   # pump stop of 200 s: settles after 60 s, then samples 0.85
    z.sample(t, 0.85 if k % 3 else 1.20, 0, 0); t += 10
z.sample(t, 17.5, 2000, 0)                            # pump restarts: the stop closes as one event
assert len(z.events) == 1 and abs(z.events[0][1] - 0.85) < 1e-9, z.events
assert abs(z.offset(t) - 0.72) < 1e-9                 # 0.85 − 0.13
assert abs(z.corrected(t, 17.5) - 16.78) < 1e-9
z.sample(t + 10, 0.9, 0, 30)                          # compressor still running: not a zero sample
assert len(z.events) == 1
z.add_event(t + 30 * 86400, 1.45)                     # a month later the zero crept to 1.45
mid = (z.events[0][0] + z.events[1][0]) / 2                 # halfway between the two stops
assert abs(z.offset(mid) - ((0.85 + 1.45) / 2 - 0.13)) < 1e-6      # interpolated in time
assert abs(z.offset(t + 60 * 86400) - (1.45 - 0.13)) < 1e-9        # held after the last stop
assert z.stale(t + 40 * 86400) and not z.stale(t + 31 * 86400)
assert z.info(mid)["check_sensor"] and not HY.FlowZero().info(0)["check_sensor"]
z2 = HY.FlowZero(); z2.add_event(0, 0.13)
assert z2.offset(100) == 0.0 and z2.corrected(100, 17.0) == 17.0   # a healthy zero: no correction
ev = HY.zeros_from_hours([{"ts": 1, "lpm": 0.85, "rpm_max": 0, "hz_max": 0}, {"ts": 2, "lpm": 0.9, "rpm_max": 1500, "hz_max": 0},
                          {"ts": 3, "lpm": 0.8, "rpm_max": 0, "hz_max": 22}])
assert ev == [(1, 0.85)]
print("flow zero tracker ok")
