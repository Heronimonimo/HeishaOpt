"""Steering: settle and spacing of the water target, big steps at once, limits, fallback, override
pause (live only), alternative-sensor dwell, no defrost commands, the heartbeat for the HeishaMon
fallback rules, their takeover not counted as someone else's change, and dry run sending nothing harmful."""
import importlib, os, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.heatpump.controller")
CS = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35)

# ---- water target: every change goes at once; not again while its echo is pending
c = C.Controller()
assert c.decide(0, C.Want(target=34.0), C.Now(target=33.0), CS, dry=False) == [("target", 34.0)]
assert c.decide(5, C.Want(target=34.0), C.Now(target=33.0), CS, dry=False) == []          # echo pending
assert c.decide(10, C.Want(target=34.0), C.Now(target=34.0), CS, dry=False) == []         # confirmed
assert c.decide(15, C.Want(target=33.0), C.Now(target=34.0), CS, dry=False) == [("target", 33.0)]   # at once
assert c.decide(20, C.Want(target=34.0), C.Now(target=33.0), CS, dry=False) == [("target", 34.0)]   # correction at once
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
# the pause length is the setting Pause after a change by someone else (1 h by default, #60), and Resume steering ends it
assert C.ControlSettings().override_pause_s == 3600.0
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=35.0), CS, dry=False)
c.decide(400, C.Want(target=30.0), C.Now(target=37.0), C.ControlSettings(t_low=20, flow_max=40, override_pause_s=900), dry=False)
assert c.is_paused(1200, "target") and not c.is_paused(1301, "target")                  # 15 min, as set
assert any("paused for 15 min" in e["action"] for e in c.log)
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=35.0), CS, dry=False)
c.decide(400, C.Want(target=30.0), C.Now(target=37.0), CS, dry=False)                    # paused
assert c.decide(500, C.Want(target=30.0), C.Now(target=37.0), CS, dry=False) == []
assert c.resume(510) == ["target"] and not c.paused and any("Resume steering" in e["action"] for e in c.log)
assert c.decide(520, C.Want(target=30.0), C.Now(target=37.0), CS, dry=False) == [("target", 30.0)]   # steered again
assert not c.is_paused(900, "target")                                                    # ours, not a new override
assert c.resume(900) == []
# an earlier value of ours showing (it landed late, or our last write was lost) is not someone else: ours sent again
# (19 Dec 2026, a 5H: our own 30 °C of a minute before paused the steering for 2 h)
c = C.Controller()
c.decide(0, C.Want(target=32.0), C.Now(target=30.0), CS, dry=False)                    # sent 32
c.decide(30, C.Want(target=30.0), C.Now(target=32.0), CS, dry=False)                   # sent 30
c.decide(60, C.Want(target=32.0), C.Now(target=30.0), CS, dry=False)                   # sent 32: lost
out = c.decide(400, C.Want(target=32.0), C.Now(target=30.0), CS, dry=False)
assert out == [("target", 32.0)] and not c.is_paused(400, "target"), (out, c.paused)
assert any("an earlier value of ours" in e["action"] for e in c.log)
# ... noted once while it keeps showing, not at every check (20 Dec 2026: 8 of the same lines in a minute, no write):
# the heat pump shows an earlier value of ours that the plan wants again, so nothing is sent and every check compared
c = C.Controller()
c.decide(0, C.Want(target=33.0), C.Now(target=30.0), CS, dry=False)                    # sent 33
c.decide(100, C.Want(target=31.0), C.Now(target=33.0), CS, dry=False)                  # sent 31: lost
for k in range(8):
    assert c.decide(500 + 8 * k, C.Want(target=33.0), C.Now(target=33.0), CS, dry=False) == []   # 33 wanted and shown
assert sum("an earlier value of ours" in e["action"] for e in c.log) == 1, [e["action"] for e in c.log]
assert not c.is_paused(560, "target")
# ... and it stays ours after own_recent_s: once recognised, it is the reference (#54, 20 Dec 2026, an L 9 kW: 26 sent,
# 25 five seconds later, the heat pump showing 26 again; noted as ours at 22:54, then "changed by someone else to 26.0:
# paused for 2 h" at 23:04, exactly own_recent_s after our 26)
c = C.Controller()
assert c.decide(0, C.Want(target=26.0), C.Now(target=27.0), CS, dry=False) == [("target", 26.0)]
assert c.decide(5, C.Want(target=25.0), C.Now(target=27.0), CS, dry=False) == [("target", 25.0)]
for t in (310, 600, 905, 1200, 2000, 4000):
    assert c.decide(t, C.Want(target=26.0), C.Now(target=26.0), CS, dry=False) == [], t   # 26 wanted and shown
    assert not c.is_paused(t, "target"), (t, [e["action"] for e in c.log])
assert not any("changed by someone else" in e["action"] for e in c.log), [e["action"] for e in c.log]
assert c.decide(4100, C.Want(target=25.0), C.Now(target=26.0), CS, dry=False) == [("target", 25.0)]   # steering goes on
# ... but a value of ours older than own_recent_s is someone else's again
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=32.0), CS, dry=False)                    # sent 30
c.decide(2000, C.Want(target=32.0), C.Now(target=30.0), CS, dry=False)                 # sent 32
assert c.decide(2400, C.Want(target=32.0), C.Now(target=30.0), CS, dry=False) == [] and c.is_paused(2400, "target")
# the pause does not re-arm itself: their value is the new reference (7-8 Dec: pump 83 sent, 80 set by a calibration
# script → "changed by someone else" again at the end of every pause, pump steering never came back)
c, PS = C.Controller(), C.ControlSettings(items=("pump",))
c.decide(0, C.Want(pump=83), C.Now(pump=80), PS, dry=False)                              # sent 83
c.decide(400, C.Want(pump=80), C.Now(pump=80), PS, dry=False)                            # 80 by someone else
assert c.is_paused(400, "pump")
assert c.decide(400 + 7300, C.Want(pump=80), C.Now(pump=80), PS, dry=False) == []          # pause over, want = theirs
assert c.decide(400 + 7400, C.Want(pump=80), C.Now(pump=80), PS, dry=False) == [] and not c.is_paused(400 + 7400, "pump")
assert c.decide(400 + 9000, C.Want(pump=98), C.Now(pump=80), PS, dry=False) == [("pump", 98)]   # steering resumes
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

# ---- no defrost commands any more (the HeishaMon rules force defrosts)
assert not hasattr(C.Want(), "defrost_now") and "defrost" not in C.ControlSettings().items

# ---- heartbeat (live): the target changes at least every 2 h, ±1 K, kept until the plan's target moves
H = 7200
c = C.Controller()
assert c.decide(0, C.Want(target=20.0), C.Now(target=30.0, running=False), CS, dry=False) == [("target", 20.0)]
assert c.decide(60, C.Want(target=20.0), C.Now(target=20.0, running=False), CS, dry=False) == []
assert c.decide(60 + H - 10, C.Want(target=20.0), C.Now(target=20.0, running=False), CS, dry=False) == []
hb = c.decide(60 + H, C.Want(target=20.0), C.Now(target=20.0, running=False), CS, dry=False)
assert hb == [("target", 21.0)], hb                     # stopped at the lowest target: down is not allowed, so up
assert "heartbeat" in c.log[0]["action"]
# the plan still wants 20: the heartbeat value stands (no return write) until the next heartbeat
assert c.decide(60 + H + 400, C.Want(target=20.0), C.Now(target=21.0, running=False), CS, dry=False) == []
assert c.decide(60 + H + 400 + H - 10, C.Want(target=20.0), C.Now(target=21.0, running=False), CS, dry=False) == []
assert c.decide(60 + H + 400 + H, C.Want(target=20.0), C.Now(target=21.0, running=False), CS, dry=False) == [("target", 20.0)]
# stopped above the lowest target: down (no start)
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=25.0, running=False), CS, dry=False)
c.decide(60, C.Want(target=30.0), C.Now(target=30.0, running=False), CS, dry=False)
assert c.decide(60 + H, C.Want(target=30.0), C.Now(target=30.0, running=False), CS, dry=False) == [("target", 29.0)]
# a new plan value replaces the heartbeat at once
assert c.decide(60 + H + 400, C.Want(target=32.0), C.Now(target=29.0, running=False), CS, dry=False) == [("target", 32.0)]
# running: the side that stays in the heat pump's dead band (target − outlet −1.25..+1.0 K: no frequency step)
c = C.Controller()
c.decide(0, C.Want(target=33.0), C.Now(target=32.0, running=True, outlet=33.5), CS, dry=False)
c.decide(60, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=33.5), CS, dry=False)
assert c.decide(60 + H, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=33.5), CS, dry=False) == [("target", 34.0)]
c = C.Controller()
c.decide(0, C.Want(target=33.0), C.Now(target=32.0, running=True, outlet=33.0), CS, dry=False)
c.decide(60, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=33.0), CS, dry=False)
# +1 (gap +1.0) and −1 (−1.0) both fit: the one nearer the outlet first (equal: down)
assert c.decide(60 + H, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=33.0), CS, dry=False) == [("target", 32.0)]
c = C.Controller()
c.decide(0, C.Want(target=33.0), C.Now(target=32.0, running=True, outlet=35.5), CS, dry=False)
c.decide(60, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=35.5), CS, dry=False)
assert c.decide(60 + H, C.Want(target=33.0), C.Now(target=33.0, running=True, outlet=35.5), CS, dry=False) == []  # no safe side
# a hot-water run (#126, 28 Dec 2026): the outlet far above the target, the compressor on for the tank. The heartbeat goes
# out all the same: it was skipped, and the fallback rules took over 180 min after the last change
c = C.Controller()
c.decide(0, C.Want(target=21.0), C.Now(target=20.0, running=False), CS, dry=False)
c.decide(60, C.Want(target=21.0), C.Now(target=21.0, running=False), CS, dry=False)
tank = dict(running=True, outlet=39.0, hot_water=True)
assert c.decide(60 + H, C.Want(target=21.0), C.Now(target=21.0, **tank), CS, dry=False) == [("target", 20.0)]
assert c.decide(120 + H, C.Want(target=21.0), C.Now(target=20.0, **tank), CS, dry=False) == []      # it stands
assert c.decide(120 + 2 * H, C.Want(target=21.0), C.Now(target=20.0, **tank), CS, dry=False) == [("target", 21.0)]
# no heartbeat in a dry run (mode shadow: the rules taking over is intended), nor without a valid plan
d = C.Controller()
d.decide(0, C.Want(target=30.0), C.Now(target=30.0), CS, dry=True)
assert d.decide(3 * H, C.Want(target=30.0), C.Now(target=30.0), CS, dry=True) == []
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=30.0), CS, dry=False)
assert c.decide(3 * H, C.Want(target=None), C.Now(target=30.0), CS, dry=False) == []
# the target changing by itself (another write) restarts the 2 h
c = C.Controller()
c.decide(0, C.Want(target=30.0), C.Now(target=30.0, running=False), CS, dry=False)
c.decide(H - 100, C.Want(target=31.0), C.Now(target=30.0, running=False), CS, dry=False)
assert c.decide(H + 10, C.Want(target=31.0), C.Now(target=31.0, running=False), CS, dry=False) == []

# ---- the fallback rules taking over are not "someone else": alternative sensor off, heat pump on, pump duty back
c, AS = C.Controller(), C.ControlSettings(items=("alt", "hp", "pump"), user_pump=94)
c.decide(0, C.Want(alt=True, hp_on=False, pump=60), C.Now(alt=False, hp_on=True, pump=94), AS, dry=False)
c.decide(400, C.Want(alt=True, hp_on=False, pump=60), C.Now(alt=True, hp_on=False, pump=60), AS, dry=False)
out = c.decide(2000, C.Want(alt=True, hp_on=False, pump=60), C.Now(alt=False, hp_on=True, pump=94), AS, dry=False)
assert not any(c.is_paused(2000, k) for k in ("alt", "hp", "pump")), c.paused
assert sorted(out) == [("alt", True), ("hp", False), ("pump", 60)], out     # we simply take control again
assert any("fallback rules" in e["action"] for e in c.log)
# ... while the opposite direction by hand still pauses
c = C.Controller()
c.decide(0, C.Want(alt=False), C.Now(alt=True), AS, dry=False)
c.decide(400, C.Want(alt=False), C.Now(alt=False), AS, dry=False)
c.decide(2000, C.Want(alt=False), C.Now(alt=True), AS, dry=False)
assert c.is_paused(2000, "alt")
# the rules' curve target after our 3 h of silence (e.g. the plan was stale): taken back, not paused
c = C.Controller()
c.decide(0, C.Want(target=25.0), C.Now(target=30.0), CS, dry=False)
c.decide(100, C.Want(target=None), C.Now(target=25.0), CS, dry=False)    # fallback target 35 sent at 100
c.decide(200, C.Want(target=None), C.Now(target=35.0), CS, dry=False)
out = c.decide(200 + 10800, C.Want(target=28.0), C.Now(target=33.0), CS, dry=False)
assert out == [("target", 28.0)] and not c.is_paused(200 + 10800, "target"), (out, c.paused)
# a restart or going live is a fresh Controller (heatpump/live.py): nothing paused, it takes control at once
c = C.Controller()
assert c.decide(0, C.Want(target=28.0, alt=False), C.Now(target=33.0, alt=False), CS, dry=False) == [("target", 28.0)]

# ---- items switched off are left alone
c = C.Controller()
only_target = C.ControlSettings(items=("target",))
assert c.decide(0, C.Want(target=20.0, alt=True), C.Now(target=34.0, alt=False), only_target, dry=False) == [("target", 20.0)]
# HeishaMon's heating mode (TOP76): only direct mode takes an absolute water target
zone1_mode = C.zone1_mode
assert zone1_mode("Direct") == "direct" and zone1_mode("direct") == "direct" and zone1_mode("1") == "direct"
assert zone1_mode("Compensation curve") == "curve" and zone1_mode("compensation") == "curve" and zone1_mode("0") == "curve"
assert zone1_mode(None) is None and zone1_mode("unavailable") is None and zone1_mode("unknown") is None and zone1_mode("x") is None
# HeishaMon's zone 1 sensor setting (TOP111): a water target, or the wanted room temperature
zs = C.zone1_sensor
assert [zs(x) for x in ("Water Temperature", "External Thermostat", "0", "1")] == ["water"] * 4
assert [zs(x) for x in ("Internal Thermostat", "Thermistor", "2", "3")] == ["room"] * 4
assert zs(None) is None and zs("unavailable") is None and zs("unknown") is None

print("control tests ok")
