"""Steering: settle and spacing of the water target, big steps at once, limits, fallback, override
pause (live only), alternative-sensor dwell, defrost gap, and dry run sending nothing harmful."""
import importlib, os, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.control")
CS = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35)

# ---- water target: a small change must settle 60 s, then at most one per 3 min
c = C.Controller()
assert c.decide(0, C.Want(target=34.0), C.Now(target=33.0), CS, dry=False) == []          # not settled yet
assert c.decide(61, C.Want(target=34.0), C.Now(target=33.0), CS, dry=False) == [("target", 34.0)]
assert c.decide(100, C.Want(target=33.0), C.Now(target=34.0), CS, dry=False) == []         # pending
assert c.decide(170, C.Want(target=33.0), C.Now(target=34.0), CS, dry=False) == []         # settled, but < 3 min since the last
assert c.decide(245, C.Want(target=33.0), C.Now(target=34.0), CS, dry=False) == [("target", 33.0)]
# flapping 33/34 every 20 s never gets through
c = C.Controller()
out = [c.decide(t, C.Want(target=34.0 if (t // 20) % 2 else 33.0), C.Now(target=33.0), CS, dry=False) for t in range(0, 600, 20)]
assert not any(out), out
# a big step (start / stop) goes at once; limits are kept
c = C.Controller()
assert c.decide(0, C.Want(target=20.0), C.Now(target=34.0), CS, dry=False) == [("target", 20.0)]
assert c.decide(400, C.Want(target=48.0), C.Now(target=20.0), CS, dry=False) == [("target", 40.0)]   # max flow
assert c.decide(800, C.Want(target=12.0), C.Now(target=40.0), CS, dry=False) == [("target", 20.0)]   # lowest target
# no valid plan: the fallback once, and only after we steered it
c = C.Controller()
assert c.decide(0, C.Want(target=None), C.Now(target=30.0), CS, dry=False) == []          # never steered: leave it alone
c.decide(10, C.Want(target=25.0), C.Now(target=30.0), CS, dry=False)                    # big step, sent
assert c.decide(500, C.Want(target=None), C.Now(target=25.0), CS, dry=False) == [("target", 35.0)]
assert c.decide(600, C.Want(target=None), C.Now(target=35.0), CS, dry=False) == []

# ---- someone else changes the target (live): paused 2 h; our own echo is not an override
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=35.0), CS, dry=False)                    # sent 30
assert c.decide(60, C.Want(target=30.0), C.Now(target=30.0), CS, dry=False) == []        # our echo
assert not c.is_paused(60, "target")
assert c.decide(400, C.Want(target=30.0), C.Now(target=37.0), CS, dry=False) == []       # 37 by someone else
assert c.is_paused(400, "target") and any("someone else" in e["action"] for e in c.log)
assert c.decide(400 + 7300, C.Want(target=30.0), C.Now(target=37.0), CS, dry=False) == [("target", 30.0)]   # after the pause
# in a dry run (Node-RED still steering) other changes are not overrides
d = C.Controller()
d.decide(0, C.Want(target=30.0), C.Now(target=35.0), CS, dry=True)
d.decide(400, C.Want(target=30.0), C.Now(target=37.0), CS, dry=True)
assert not d.is_paused(400, "target") and d.log[0]["dry_run"]

# ---- the old value still showing right after our command is not an override; after the echo window it is
c = C.Controller()
assert c.decide(0, C.Want(alt=False), C.Now(alt=True), CS, dry=False) == [("alt", False)]
assert c.decide(5, C.Want(alt=False), C.Now(alt=True), CS, dry=False) == [] and not c.is_paused(5, "alt")
assert c.decide(200, C.Want(alt=False), C.Now(alt=False), CS, dry=False) == [] and not c.is_paused(200, "alt")
c = C.Controller()
c.decide(0, C.Want(alt=False), C.Now(alt=True), CS, dry=False)
c.decide(5, C.Want(alt=False), C.Now(alt=True), CS, dry=False)
assert c.decide(400, C.Want(alt=False), C.Now(alt=True), CS, dry=False) == [] and c.is_paused(400, "alt")   # still on after 5 min

# ---- alternative outdoor sensor: at most one change per 15 min
c = C.Controller()
assert c.decide(0, C.Want(alt=True), C.Now(alt=False), CS, dry=False) == [("alt", True)]
assert c.decide(300, C.Want(alt=False), C.Now(alt=True), CS, dry=False) == []
assert c.decide(1000, C.Want(alt=False), C.Now(alt=True), CS, dry=False) == [("alt", False)]
assert c.decide(1000, C.Want(alt=None), C.Now(alt=True), CS, dry=False) == []            # no advice: leave it

# ---- defrost: only on "now", not while defrosting, at most one per 45 min
c = C.Controller()
assert c.decide(0, C.Want(defrost_now=True), C.Now(defrosting=True), CS, dry=False) == []
assert c.decide(10, C.Want(defrost_now=True), C.Now(), CS, dry=False) == [("defrost", True)]
assert c.decide(600, C.Want(defrost_now=True), C.Now(), CS, dry=False) == []
assert c.decide(2800, C.Want(defrost_now=True), C.Now(), CS, dry=False) == [("defrost", True)]

# ---- items switched off are left alone
c = C.Controller()
only_target = C.ControlSettings(items=("target",))
assert c.decide(0, C.Want(target=20.0, alt=True, defrost_now=True), C.Now(target=34.0, alt=False), only_target, dry=False) == [("target", 20.0)]
print("control tests ok")
