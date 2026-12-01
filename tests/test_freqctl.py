"""Model-based frequency control in closed loop against a simulated heat pump.

The simulated heat pump follows the identified model (dead band, rates), optionally with wrong
gains; its frequency reading comes every 5 s and alternates between the two neighbouring whole
values (as HeishaMon reports it); a new target takes effect after a command delay; the outlet
follows the frequency. The controller is the integration's own: FreqEstimator + decide() + Pulse,
with the coordinator's one-refinement-per-15-s rule for refinements while holding."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
FC = importlib.import_module("wpo.freqctl")
T = importlib.import_module("wpo.target")


class HeatPump:
    def __init__(self, hz, outlet, target, gain_up=1.0, gain_down=1.0, delay_s=8.0, min_hz=19.0, cap=47.0, seed=1):
        self.m = FC.Model(scale_up=gain_up, scale_down=gain_down)
        self.hz, self.outlet, self.target = hz, outlet, target
        self.pending, self.delay_s, self.min_hz, self.cap = [], delay_s, min_hz, cap
        self.rng = random.Random(seed)
        self.below_since = None                  # Panasonic stop rule: outlet − target > 2 K for 3 min
        self.stopped = False

    def send(self, now, value):
        self.pending.append((now + self.delay_s, value))

    def step(self, now, dt):
        while self.pending and self.pending[0][0] <= now:
            self.target = self.pending.pop(0)[1]
        r = self.m.rate(self.hz, self.target - self.outlet)
        dx = r * dt / 60.0
        new = min(self.cap, max(self.min_hz, self.hz + dx))
        self.outlet += 0.028 * (new - self.hz)
        self.hz = new
        if self.outlet - self.target > 2.0:
            self.below_since = self.below_since if self.below_since is not None else now
            if now - self.below_since >= 180:
                self.stopped = True
        else:
            self.below_since = None

    def reading(self):
        f = self.hz - math.floor(self.hz)                  # alternates: the upper value a fraction f of the time
        return float(math.floor(self.hz) + (1 if self.rng.random() < f else 0))


def run(hp, steps, secs, s=None, model=None, learn=False):
    """steps: function now → (step dict, hz_want). Returns the log of (t, hz, est, target, kind)."""
    s = s or T.TargetSettings(control="frequency", t_high=45.0)
    model = model or FC.Model()
    est, pulse, moves = FC.FreqEstimator(), T.Pulse(), T.MoveLog()
    kind, level, target_now, changed_at, log, changes, kind_t = "none", 0.0, hp.target, -1e9, [], 0, 0.0
    t = 0.0
    while t < secs:
        hp.step(t, 1.0)
        if int(t) % 5 == 0:
            rd = hp.reading()
            if est.x is None:
                est.reset(rd, t)
            else:
                est.predict(t, model, hp.target, hp.outlet, lo=hp.min_hz, hi=hp.cap)
                est.measure(t, rd)
            step, want = steps(t)
            live = T.Live(outlet=hp.outlet, running=True, freq=est.x, min_freq=hp.min_hz, defrost=False,
                          current=float(hp.target), deep_ok=pulse.ok(t, s), hz_want=want, hz_cap=hp.cap,
                          freq_rate=est.rate, prev_kind=kind, move_level=level, model=model, est=est,
                          sent=float(target_now), kind_age=t - kind_t)
            d = T.decide(step, 2.7, live, s)
            v = d.value
            if v is not None and v != target_now and d.kind == kind and d.kind in T.HOLD_KINDS and t - changed_at < 15:
                v = target_now
            if v is not None and v != target_now:
                hp.send(t, v); target_now, changed_at = v, t; changes += 1
            if d.kind != kind:
                kind_t = t
            kind, level = d.kind, d.level
            pulse.update(t, d.kind in T.DEEP_KINDS, s)
            if learn:                                       # as the coordinator does after each move
                moves.update(t, d.kind, d.level, est.x, want)
                f, moves.finished = moves.finished, None
                if f and not f.get("paused") and f["secs"] >= 15 and f.get("levels"):
                    g0 = f["levels"][0] if f["dir"] == "up" else -f["levels"][0]
                    model.learn(f["dir"], (f["hz_end"] - f["hz_start"]) / f["secs"] * 60, model.rate(f["hz_start"], g0))
            log.append((t, hp.hz, est.x, target_now, kind))
        t += 1.0
    return log, changes


def first_within(log, want, tol=1.0):
    """First time within tol of want, or crossing it between two samples."""
    prev = None
    for t, hz, *_ in log:
        if abs(hz - want) <= tol or (prev is not None and (prev - want) * (hz - want) < 0):
            return t
        prev = hz
    return None


normal = lambda q: {"q_set": q, "flow": 34.0, "mode": "normal"}
low = {"q_set": 2.7, "flow": 31.0, "mode": "low"}

# 0) the estimator: a reading alternating around 24.4 settles within 0.3 Hz; no lag on a ramp
e, rng = FC.FreqEstimator(), random.Random(3)
e.reset(24.0, 0.0)
for k in range(1, 30):
    e.predict(k * 5.0, FC.Model(), 31.0, 31.0)
    e.measure(k * 5.0, 24.0 + (1 if rng.random() < 0.4 else 0))
assert abs(e.x - 24.4) < 0.3, e.x
print(f"estimator: steady 24.4 → {e.x:.2f} (sd {e.p ** 0.5:.2f})")

results = []
for name, gain in (("exact model", 1.0), ("heat pump 0.6x as fast", 0.6), ("heat pump 1.5x as fast", 1.5)):
    # 1) up 19.5 → 30 Hz, hold for 10 min
    hp = HeatPump(19.5, 31.0, 30, gain_up=gain, gain_down=gain)
    log, ch = run(hp, lambda t: (normal(4.2), 30.0), 900)
    tr = first_within(log, 30.0)
    over = max(hz for t, hz, *_ in log if tr is not None and t >= tr) - 30.0
    tail = [hz for t, hz, *_ in log if t >= 600]
    print(f"[{name}] up 19.5→30: within 1 Hz after {tr} s, {ch} target changes, overshoot {over:+.1f} Hz, "
          f"last 5 min {min(tail):.1f}-{max(tail):.1f} Hz")
    assert tr is not None and tr <= (100 if gain >= 1 else 180), tr
    assert over <= (2.5 if gain > 1 else 1.5) and ch <= 5 and max(tail) - min(tail) <= 2.0 and abs(sum(tail) / len(tail) - 30) <= 1.2
    # 2) up 20 → 44 Hz (cap 47)
    hp = HeatPump(20.0, 31.0, 30, gain_up=gain, gain_down=gain)
    log, ch = run(hp, lambda t: (normal(6.0), 44.0), 600)
    tr = first_within(log, 44.0)
    over = max(hz for t, hz, *_ in log if tr is not None and t >= tr) - 44.0
    print(f"[{name}] up 20→44: within 1 Hz after {tr} s, {ch} changes, overshoot {over:+.1f} Hz")
    assert tr is not None and tr <= (120 if gain >= 1 else 300) and over <= (2.5 if gain > 1 else 1.5) and ch <= 7, (tr, over, ch)
    # 3) down 44 → 30 Hz: pulses, never the stop rule
    hp = HeatPump(44.0, 36.0, 36, gain_up=gain, gain_down=gain)
    log, ch = run(hp, lambda t: (normal(4.2), 30.0), 900)
    tr = first_within(log, 30.0)
    under = 30.0 - min(hz for t, hz, *_ in log if tr is not None and t >= tr)
    print(f"[{name}] down 44→30: within 1 Hz after {tr} s, {ch} changes, undershoot {under:+.1f} Hz, stopped {hp.stopped}")
    assert tr is not None and tr <= 300 and under <= (2.5 if gain > 1 else 1.5) and not hp.stopped and ch <= 8, (tr, under, ch)
    # 4) to minimum load from 40 Hz
    hp = HeatPump(40.0, 35.0, 35, gain_up=gain, gain_down=gain)
    log, ch = run(hp, lambda t: (low, None), 900)
    end = [hz for t, hz, *_ in log if t >= 600]
    print(f"[{name}] 40→minimum: last 5 min {min(end):.1f}-{max(end):.1f} Hz, {ch} changes, final kind {log[-1][4]}, stopped {hp.stopped}")
    assert max(end) <= 21.0 and log[-1][4] == "minhold" and not hp.stopped and ch <= 8, (end, ch)
    # 5) the plan steps: 30 → 40 → 25 Hz every 15 minutes
    hp = HeatPump(30.0, 33.0, 33, gain_up=gain, gain_down=gain)
    log, ch = run(hp, lambda t: (normal(4.2), 30.0) if t < 900 else (normal(5.6), 40.0) if t < 1800 else (normal(3.5), 25.0), 2700)
    ends = [hz for t, hz, *_ in log if 800 <= t < 900] + [hz for t, hz, *_ in log if 1700 <= t < 1800] + [hz for t, hz, *_ in log if 2600 <= t]
    print(f"[{name}] steps 30/40/25: {ch} changes in 45 min, ends at 30: {sum(ends[:20]) / 20:.1f}, 40: {sum(ends[20:40]) / 20:.1f}, 25: {sum(ends[40:]) / len(ends[40:]):.1f}")
    assert ch <= 14 and not hp.stopped
# 6) learning: a heat pump 0.6x as fast; four rises 30 → 44 with learning between them
hp, m = HeatPump(30.0, 33.0, 33, gain_up=0.6, gain_down=0.6), FC.Model()
times = []
for k in range(4):
    t0 = k * 1800
    log, _ = run(hp, lambda t: (normal(6.0), 44.0) if t < 900 else (normal(4.2), 30.0), 1800, model=m, learn=True)
    times.append(first_within(log, 44.0))
print(f"learning on a 0.6x heat pump: time to 44 Hz per rise {times}, learned scale up {m.scale_up:.2f}, down {m.scale_down:.2f}")
assert times[-1] < times[0] and 0.5 <= m.scale_up <= 0.85, (times, m.scale_up)
print("model-based frequency control tests ok")
