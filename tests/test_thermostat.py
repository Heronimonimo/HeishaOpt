"""The plan comparison's thermostat (plan/thermostat.py, #176): the plan's own physics and minimum times, holding the
target whatever the price.
1. Against a plan held firmly at the target it costs about the same, also in a house that starts and stops: until b61 its
   water was at once at its full temperature, so every plan seemed to save.
2. It holds the target and keeps the minimum on and off times.
3. Both sides end with as much heat in the house: what the plan leaves more or less counts at that heat's worth."""
import dataclasses as dc
import importlib
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402

ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402
M = importlib.import_module("wpo.models.house_model")
O = importlib.import_module("wpo.plan.optimizer")
TH = importlib.import_module("wpo.plan.thermostat")

s = O.Settings(comfort_weight=1000, min_on_steps=4, min_off_steps=3)
p = M.Params(heat_loss=0.25, heat_loss_wind=0.0, thermal_mass=10.0, sun_heat_gain=0.0, sun_heat_gain_slow=0.0,
             internal_heat_gain=0.4, emitter_u=0.12, emitter_n=1.3,
             unit=DefaultUnit(cop_part=0.112, hz_kw0=0.1097, hz_kw1=0.0048, qmin=2.0, qmin_out=0.04))


def steps(t_out, price=lambda k: 0.30):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=price(k), t_out=t_out, wind=0.0, irr=0.0, tmin=20.0, target=21.0,
                   tmax=22.0, qmax=5.9) for k in range(192)]


def followed(call):
    """The heat and the room of every step the thermostat takes in this call, and what it returns."""
    seen, stage = {}, TH.Here.stage

    def watch(self, *args):
        done = stage(self, *args)
        if done is not None:
            seen[self.physics.st.ts] = (done.heat, done.room + done.drop)
        return done
    TH.Here.stage = watch
    try:
        plan = call()
    finally:
        TH.Here.stage = stage
    return plan, list(seen.values())


def run_lengths(on):
    lengths = [[on[0], 0]]
    for now in on:
        if now != lengths[-1][0]:
            lengths.append([now, 0])
        lengths[-1][1] += 1
    return lengths[1:-1]                                 # the first and the last are cut off


# ------------------------------------------------------------------- 1, 2. as dear as a plan held at the target
for t_out, name in ((-3.0, "on all the time"), (14.0, "starts and stops")):
    # the plan steps through the same class first: the last stage of every step is the thermostat's
    plan, path = followed(lambda: O.optimise(p, s, steps(t_out), 21.0, True))
    assert plan.ok and len(path) == 192, (plan.message, len(path))
    on, rooms = [heat > 0 for heat, _ in path], [room for _, room in path]
    print(f"{name}: plan €{plan.cost:.2f}, thermostat €{plan.baseline_cost:.2f} (credit {plan.stored_heat_credit:+.2f}), "
          f"room {min(rooms):.2f}-{max(rooms):.2f}, on {sum(on) / 1.92:.0f} %")
    assert abs(plan.baseline_cost / plan.cost - 1) < 0.05, (plan.cost, plan.baseline_cost)
    assert abs(sum(rooms) / 192 - 21.0) < 0.1 and max(abs(room - 21.0) for room in rooms) < 0.4, (min(rooms), max(rooms))
    for running, length in run_lengths(on):
        assert length >= (s.min_on_steps if running else s.min_off_steps), (running, length)
assert not all(on) and any(on)                           # the mild day does start and stop

# ------------------------------------------------------------------------------- 3. the heat left at the end
flexible = dc.replace(s, comfort_weight=0.3)
for price, name, sign in ((lambda k: 0.10 if k >= 168 else 0.40, "cheap at the end", 1),
                          (lambda k: 0.60 if k >= 168 else 0.20, "dear at the end", -1)):
    plan = O.optimise(p, flexible, steps(6.0, price), 21.0, True)
    room = plan.steps[-1]["t_room"]
    print(f"{name}: ends at {room:.2f}, credit €{plan.stored_heat_credit:+.2f}, plan €{plan.cost:.2f}, "
          f"thermostat €{plan.baseline_cost:.2f}")
    assert sign * (room - 21.0) > 0.1 and sign * plan.stored_heat_credit > 0.01, (room, plan.stored_heat_credit)
    assert plan.cost < plan.baseline_cost, (plan.cost, plan.baseline_cost)
# a house that starts warm: the heat it had counts for both sides
warm = O.optimise(p, s, steps(0.0), 21.5, True)
assert abs(warm.baseline_cost / warm.cost - 1) < 0.05, (warm.cost, warm.baseline_cost)
print("thermostat ok")
