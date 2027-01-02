"""A water target the heat pump never got (an MQTT server restarting, 2 Jan 2027): the HeishaMon integration shows it all
the same, with `command_status` "failed". It is sent again, it does not count as a change for the heartbeat, and the
fallback rules taking over after a long silence is not someone else's change."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as T

Z1 = "number.hp_z1_heat_request_temp"
T.src.update({"water_target_set": Z1})
hass, c = T.setup(T.fc)
import importlib
L = importlib.import_module("wpo.heatpump.heishamon_link"); C = importlib.import_module("wpo.heatpump.controller")
link = c.heishamon


def show(state, status=None, desired=None):
    """What the integration's number shows."""
    attrs = {} if status is None else {"command_status": status}
    hass.states.set(Z1, state, attrs if desired is None else {**attrs, "command_desired_value": str(desired)})


# ---- what the number's status says of the value it shows
taken = lambda shown, status, desired: L.command_taken(shown, {"command_status": status, "command_desired_value": desired})
assert L.command_taken(33.0, {}) is True                       # an older integration, a PanaProxy: as it is shown
assert taken(33.0, "confirmed", "33.0") is True
assert taken(33.0, "confirmed", "32.0") is None                # just written: still the status of the command before
assert taken(33.0, "pending", "33.0") is None
assert taken(33.0, "failed", "33.0") is False
assert taken(32.0, "failed", "33.0") is True                   # the heat pump's own report
assert taken(30.0, "idle", None) is True                       # changed by someone else
assert taken(33.0, "optimistic", "33.0") is True               # no report seen yet: as it is shown

# ---- 2 Jan 2027, as it was recorded
CS = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35)
ctl, MIN = C.Controller(), 60


def tick(minute, want):
    target, got = link.target()
    return ctl.decide(minute * MIN, C.Want(target=want), C.Now(target=target, target_taken=got, running=False), CS, dry=False)


show("31", "confirmed", 31.0)
assert tick(-10, 31.0) == []                                   # the start
show("31", "confirmed", 31.0); assert tick(0, 32.0) == [("target", 32.0)]
show("32", "confirmed", 32.0); assert tick(1, 32.0) == [] and link.target() == (32.0, True)
assert tick(18, 33.0) == [("target", 33.0)]                    # the MQTT server is down
show("33.0", "confirmed", 32.0); assert tick(18.1, 33.0) == []
show("33.0", "pending", 33.0); assert tick(18.3, 33.0) == [] and link.target() == (33.0, None)
show("33.0", "failed", 33.0); assert link.target() == (32.0, False)          # the heat pump is still at 32
assert tick(19, 33.0) == [] and tick(22, 33.0) == []           # not sooner than echo_s after the last one
assert tick(23.1, 33.0) == [("target", 33.0)] and ctl.log[0]["action"] == "set again: the heat pump did not get it"
assert not ctl.paused
# still lost, and the plan now wants what the heat pump has: nothing to send, and the heartbeat counts from minute 1
show("33.0", "failed", 33.0); assert tick(40, 32.0) == [] and tick(120, 32.0) == []
assert tick(121.1, 32.0) == [("target", 31.0)] and "heartbeat" in ctl.log[0]["action"]
# it arrives: steering goes on as always
show("31", "confirmed", 31.0); assert tick(122, 32.0) == [] and tick(125, 34.0) == [("target", 34.0)]
show("34", "confirmed", 34.0); assert tick(131, 34.0) == [] and not ctl.paused
# someone else's change still pauses
show("28", "idle"); assert tick(140, 34.0) == [] and ctl.is_paused(140 * MIN, "target")

# ---- the fallback rules after 180 min without a change the heat pump got: not someone else
ctl = C.Controller()
show("32", "confirmed", 32.0); tick(0, 32.0); tick(1, 33.0)
show("33.0", "failed", 33.0)
for k in range(2, 179, 6):
    tick(k, 33.0)                                              # sent again and again, never arriving
show("30", "idle"); out = tick(184, 33.0)
assert out == [("target", 33.0)] and not ctl.paused and any("by the fallback rules" in e["action"] for e in ctl.log), ctl.log
# one that never arrives (or that the heat pump does not take) is sent ever less often, until it does
ctl = C.Controller()
show("32", "confirmed", 32.0); tick(0, 32.0); assert tick(1, 33.0) == [("target", 33.0)]
show("33.0", "failed", 33.0); sent = [k / 6 for k in range(6, 6 * 110) if tick(k / 6, 33.0)]
gaps = [round(b - a) for a, b in zip([1.0, *sent], sent)]
assert gaps == [5, 5, 10, 20, 30, 30], gaps
assert tick(110, 34.0) == [("target", 34.0)]                   # another value goes out at once
show("34", "confirmed", 34.0); assert tick(111, 34.0) == [] and "target" not in ctl.tries
# HeishaOpt restarted while a target is lost: what the heat pump has is not known, so it is sent
link._target_had = None
show("33.0", "failed", 33.0); assert link.target() == (None, False)
ctl = C.Controller(); assert tick(0, 33.0) == [("target", 33.0)]
print("lost target ok")
