"""steering.Steering (architecture #1): the steering's own state and its bookkeeping, tested without Home Assistant."""
import importlib, os, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
S = importlib.import_module("wpo.heatpump.steering")
T = importlib.import_module("wpo.heatpump.water_target")
ts = T.TargetSettings(control="frequency")
live = T.Live(outlet=30.0, running=True, freq=30.0, min_freq=18.0, defrost=False, hz_want=35.0)

# the refinement hold: the same holding kind within REFINE_S keeps the target sent; a new kind goes through at once
st = S.Steering()
st.settle(1000.0, T.Decision(31, "hold", "fhold", 0.0), 31, "hold", ts, live, 30.0)
assert st.target_now == 31 and st.kind == "fhold" and st.kind_t == 1000.0
st.settle(1005.0, T.Decision(32, "hold", "fhold", 0.0), 32, "hold", ts, live, 30.0)
assert st.target_now == 31 and f"next change within {S.REFINE_S} s" in st.target_reason
st.settle(1000.0 + S.REFINE_S + 1, T.Decision(32, "hold", "fhold", 0.0), 32, "hold", ts, live, 30.0)
assert st.target_now == 32 and st.target_changed_at == 1000.0 + S.REFINE_S + 1
st.settle(1020.0, T.Decision(36, "rising", "aimup", 1.0), 36, "rising", ts, live, 30.0)
assert st.target_now == 36 and st.kind == "aimup" and st.kind_t == 1020.0 and st.level == 1.0
st.settle(1021.0, T.Decision(None, "leave", "aimup", 1.0), None, "leave", ts, live, 30.0)
assert st.target_now == 36 and st.target_reason == "leave"          # None: the target stays

# the outlet window: the range only once the readings cover OUTLET_KNOWN_S with OUTLET_KNOWN_N readings
st = S.Steering()
for k in range(S.OUTLET_KNOWN_N):
    lo, hi, rate = st.outlet_window(2000.0 + k * 10, 30.0 + k * 0.1)
assert lo == 30.0 and abs(hi - (30.0 + (S.OUTLET_KNOWN_N - 1) * 0.1)) < 1e-9
assert rate is not None and abs(rate - 0.6) < 1e-9                   # 0.1 K per 10 s
lo, hi, _ = S.Steering().outlet_window(0.0, 30.0)
assert lo is None and hi is None                                      # one reading: not known yet
st.outlet_window(2000.0 + S.OUTLET_WINDOW_S + 100, 31.0)
assert st.outlets == [(2000.0 + S.OUTLET_WINDOW_S + 100, 31.0)]       # older readings drop out of the window

# the frequency estimate: running follows the readings; a stop resets it and forgets the clock's aim
st = S.Steering()
hz1, hz30, rate = st.estimate(3000.0, 30.0, True, False, 3000.0, 32.0, 30.0, True, 18.0, 50.0)
assert hz1 == 30.0 and rate is not None
hz1, _, rate = st.estimate(3010.0, 0.0, False, False, 3010.0, None, None, True, 18.0, 50.0)
assert hz1 == 0.0 and rate is None and st.fest.x is None and st.clock.aim is None

# persistence: moves, the frequency model and the check clock survive a restart
st.moves.done.append({"start_ts": 1.0, "dir": "up"})
st2 = S.Steering()
st2.load(st.to_dict(), 4000.0)
assert st2.moves.done == st.moves.done and st2.fmodel.to_dict() == st.fmodel.to_dict()
print("steering ok")

# the water offset: a step as the heat pump reads it (one rule for the live decision and the plan's targets)
assert T.as_sent({"flow": 30.0, "q_set": 2.0}, 0.5)["flow"] == 30.5
assert T.as_sent({"flow": None}, 0.5) == {"flow": None} and T.as_sent(None, 0.5) is None
_st = {"flow": 30.0}
assert T.as_sent(_st, 0.0) is _st and _st["flow"] == 30.0          # no offset: the step itself, never changed
print("as_sent ok")
