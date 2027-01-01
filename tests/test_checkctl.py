"""Check-aware frequency control in closed loop against a simulated Panasonic.

The simulated heat pump behaves as identified with the test mode: it looks at target − outlet once
per 59.9 s (at an unknown phase), steps by the measured table (± spread, optionally scaled), the
step shows in the readings about 6 s later (2-5 s plus the 5-s reading interval), a gap of 4 K or more reacts at once and restarts its
clock, the stop rule (more than 2 K below for 3 minutes) is enforced. The frequency reading comes
every 5 s and alternates between two neighbouring values. The controller is the integration's
own: FreqEstimator + CheckClock + decide(), evaluated every second (the coordinator uses timers
at the check times plus every reading)."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
FC = importlib.import_module("wpo.heatpump.frequency_control")
CK = importlib.import_module("wpo.heatpump.check_control")
T = importlib.import_module("wpo.heatpump.water_target")


class Panasonic:
    def __init__(self, hz, outlet, target, phase=17.0, scale=1.0, min_hz=19.0, cap=47.0, seed=1, period=59.9, jitter=0.0):
        self.hz, self.shown, self.outlet, self.target = hz, hz, outlet, target
        self.jitter = jitter                    # the outlet sensor jumps by up to this (K) around the real value
        self.next_chk, self.period, self.scale = phase, period, scale
        self.min_hz, self.cap = min_hz, cap
        self.rng = random.Random(seed)
        self.pending = []                       # (time it shows, new frequency)
        self.below_since, self.stopped = None, False
        self.fast_routes, self.reset_clock = 0, False
        self.checks = []

    def _clamp(self, v):
        return min(self.cap, max(self.min_hz, v))

    def send(self, now, value):
        if self.reset_clock:                    # the fast route restarts the clock at the next target change
            self.next_chk, self.reset_clock = now + self.period, False
        self.target = value
        if value - self.outlet >= 4.0:
            self.fast_routes += 1
            self.pending.append((now + 4, self._clamp(self.hz + 8)))
            self.reset_clock = True

    def step(self, now, dt):
        if now >= self.next_chk:
            gap = self.target - self.outlet_read()
            st = CK.expected_step(gap)                                   # the heat pump sees its own reading
            if st:
                st = st * self.scale + self.rng.uniform(-1.0, 1.0)
                self.pending.append((now + self.rng.uniform(2, 5), self._clamp(round(self.hz + st))))   # first changed reading ~6 s after
            self.checks.append(now)
            self.next_chk += self.period
        while self.pending and self.pending[0][0] <= now:
            new = self.pending.pop(0)[1]
            self.outlet += 0.028 * (new - self.hz)
            self.hz = new
        if self.outlet - self.target > 2.0:
            self.below_since = self.below_since if self.below_since is not None else now
            if now - self.below_since >= 180:
                self.stopped = True
        else:
            self.below_since = None

    def reading(self):
        return float(self.hz + (1 if self.rng.random() < 0.4 else 0))

    def outlet_read(self):
        """The outlet as read (0.25 K steps). With jitter: the reading jumps between the value jitter
        below and jitter above the real one, as seen live at low load (31.75 / 32.25, never 32.00)."""
        j = self.rng.choice((-self.jitter, self.jitter)) if self.jitter else 0.0
        return math.floor((self.outlet + j) * 4 + 0.5) / 4


def run(hp, steps, secs, s=None, clock=None, t_start=0.0):
    s = s or T.TargetSettings(control="frequency", t_high=45.0)
    est, pulse, clock = FC.FreqEstimator(), FC.Pulse(), clock or CK.CheckClock()
    kind, level, target_now, changed_at, log, changes = "none", 0.0, hp.target, -1e9, [], 0
    t, last_rd, max_gap, outs, o_rd = t_start, None, 0.0, [], hp.outlet_read()
    while t < t_start + secs:
        hp.step(t, 1.0)
        if int(t) % 5 == 0:
            o_rd = hp.outlet_read()
            outs = [(ts, v) for ts, v in outs if t - ts <= 60] + [(t, o_rd)]
            rd = hp.reading()
            if rd != last_rd:
                onset = clock.reading(t, rd, hp.target - o_rd, True)
                last_rd = rd
            else:
                onset = False
            if est.x is None:
                est.reset(rd, t)
            else:
                est.predict(t, lo=hp.min_hz, hi=hp.cap)
                if onset:
                    est.p += 9.0
                est.measure(t, rd)
        step, want = steps(t)
        ov = [v for _, v in outs] or [o_rd]
        known = len(outs) >= 6 and t - outs[0][0] >= 30
        live = T.Live(outlet=o_rd, outlet_lo=min(ov) if known else None, outlet_hi=max(ov) if known else None, running=True, freq=est.x, min_freq=hp.min_hz,
                      defrost=False, current=float(hp.target), deep_ok=pulse.ok(t, s), hz_want=want, hz_cap=hp.cap,
                      prev_kind=kind, sent=float(target_now),
                      clock=clock, now=t)
        d = T.decide(step, 2.7, live, s)
        v = d.value
        if v is not None and v != target_now and d.kind == kind and d.kind in T.HOLD_KINDS and t - changed_at < 15:
            v = target_now
        if v is not None and v != target_now:
            hp.send(t, v); target_now, changed_at = v, t; changes += 1
            max_gap = max(max_gap, v - hp.outlet)
        kind, level = d.kind, d.level
        pulse.update(t, d.kind in T.DEEP_KINDS, s)
        log.append((t, hp.hz, est.x, target_now, kind))
        t += 1.0
    return log, changes, clock, max_gap


def first_within(log, want, tol=1.0):
    for t, hz, *_ in log:
        if abs(hz - want) <= tol:
            return t
    return None


BAND = T.UP_BAND_MAX     # Hz: the bands (2.5 since step 7's write reduction): a frequency within them is not moved
normal = lambda q: {"q_set": q, "flow": 34.0, "mode": "normal"}
low = {"q_set": 2.7, "flow": 31.0, "mode": "low"}

# the step table and the choice of target
assert CK.expected_step(0.5) == 0 and CK.expected_step(-1.25) == 0 and CK.expected_step(2.0) == 3.0
assert CK.expected_step(-2.5) == -7.0 and CK.expected_step(9) == 7.5 and CK.expected_step(-9) == -8.0
assert CK.choose_target(31.0, 7.0, 20, 55) == (33, 3.0) or CK.choose_target(31.0, 7.0, 20, 55)[1] >= 6, CK.choose_target(31.0, 7.0, 20, 55)
assert CK.choose_target(31.75, 6.0, 20, 55) == (34, 6.0)
t, e = CK.choose_target(31.0, -7.0, 20, 55); assert -3.0 <= t - 31.0 <= -2.0 and e <= -5, (t, e)
assert CK.choose_target(31.0, 7.0, 20, 32) is None                                  # nothing fits under the maximum
# the clock: a step 6 s after a check dates it; drift is followed, a big jump replaces it
c = CK.CheckClock()
for v, ts in ((30, 0), (31, 5), (30, 10), (31, 15)):
    assert not c.reading(ts, v, 0.0, True)
assert c.reading(26.0, 36, 2.0, True) and abs(c.t0 - 20.0) < 1e-9 and c.known(30)
assert abs(c.next_check(30) - (20 + CK.PERIOD_S)) < 1e-9
assert not c.reading(31.0, 38, 2.0, True)                                         # the rest of the same step
c.reading(100.0, 37, 0, True); c.reading(105.0, 38, 0, True); c.reading(110, 37, 0, True)
assert c.reading(20 + 2 * CK.PERIOD_S + 6 + 2, 31, -2.5, True) and abs(c.t0 - (20 + 2 * CK.PERIOD_S + 1)) < 1e-6  # half way
c.reading(200, 4, 5.0, True); assert not c.known(200)                              # a fast-route gap forgets it
# the 10 % band: a correction starts when further off than the share and goes on until within the band given (2.5 Hz)
c = CK.CheckClock()
B = lambda need, want=80.0, cap=94.0: c.bands(need, want, cap, 0.1, 2.5, 2.5)
assert B(7.9) == (8.0, 8.0) and B(8.1) == (2.5, 8.0) and B(3.0) == (2.5, 8.0)        # starts, and goes on ...
assert B(2.4) == (8.0, 8.0) and B(3.0) == (8.0, 8.0)                                # ... until within 2.5; then 10 % again
assert B(-8.1) == (8.0, 2.5) and B(4.0) == (8.0, 8.0)                               # overshot: the other way from 10 %
assert B(3.0, want=94.0) == (2.5, 2.5)                                              # at the limit: 2.5 Hz at once
assert B(-3.0, want=94.0) == (2.5, 2.5) and B(0.0, want=90.0)[1] == 4.0             # the room above ends at the limit
assert c.bands(1.0, 20.0, None, 0.1, 2.5, 2.5) == (2.0, 2.0)
# clock unknown, outlet at x.25, far above the minimum: a search target below the outlet (not a hold)
st = CK.control(CK.CheckClock(), 1000.0, 35.5, 19.5, 37.25, 37, 20, 55, floor=19.0, label="minimum")
assert st.kind == "aim" and st.value == 35, st
# a small rise (≤ 2 Hz) only with the reliable push (≤ +1.5 K); a larger one may use more
assert CK.choose_target(32.5, 1.5, 20, 55, lo=32.5, hi=32.5) == (34, 1.0)
assert CK.choose_target(32.25, 1.5, 20, 55, lo=32.25, hi=32.25) is None                                 # +1.75 K: not for a small rise ...
assert CK.choose_target(32.25, 1.5, 20, 55, lo=32.25, hi=32.25, small=False)[0] == 34                    # ... unless allowed
assert CK.choose_target(32.25, 4.0, 20, 55, lo=32.25, hi=32.25)[0] - 32.25 > CK.SMALL_UP_K               # a larger rise: as before
c = CK.CheckClock(); c.t0, c.confirmed = 0.0, 0.0
assert CK._pick(c, 10.0, 32.25, 1.5, 20, 55, CK.MAX_DOWN, 32.25, 32.25) is None and c.small_since == 10.0
assert CK._pick(c, 10.0 + CK.SMALL_WAIT_S, 32.25, 1.5, 20, 55, CK.MAX_DOWN, 32.25, 32.25)[0] == 34
assert CK._pick(c, 11.0 + CK.SMALL_WAIT_S, 32.5, 1.5, 20, 55, CK.MAX_DOWN, 32.5, 32.5) == (34, 1.0) and c.small_since is None
# clock unknown: the search target is kept while the estimate wobbles around the band edge (1 Hz reading
# jitter at 19/20 Hz, want 20.7: live on 2026-12-03 it toggled 32 ↔ 34 six times in 100 s)
c = CK.CheckClock()
sent = []
for k, x in enumerate([19.2, 19.9, 19.3, 19.9, 19.5, 19.9, 19.2, 19.9, 19.4, 19.9, 19.3, 19.9, 19.5, 19.9]):
    st = CK.control(c, 1000.0 + 5 * k, x, 20.7, 32.5, 32, 20, 55, floor=19.0, up_band=1.2, lo=32.5, hi=32.5)
    sent.append(st.value)
assert sent[0] == 34 and set(sent) == {34}, sent                                   # one target, held until a step shows
st = CK.control(c, 1000.0 + CK.FIND_S + 1, 19.9, 20.7, 32.5, 32, 20, 55, floor=19.0, up_band=1.2, lo=32.5, hi=32.5)
assert st.value == 34, st                                                          # a small push (< 1.75 K): held on ...
st = CK.control(c, 1000.0 + CK.FIND_S + 6, 20.4, 20.7, 32.5, 32, 20, 55, floor=19.0, up_band=1.2, lo=32.5, hi=32.5)
assert st.value == 32, st                                                          # ... until the rise is no longer wanted
# the clock is learned when a move is needed: one search target, kept until its step shows while it is safe
c = CK.CheckClock()                                                                # a clear push up: kept on
st = CK.control(c, 1000.0, 25.0, 30.0, 32.0, 32, 20, 55, lo=32.0, hi=32.0)
assert st.kind == "aim" and st.value - 32.0 >= CK.CLEAR_PUSH_K, st
for dt in (CK.FIND_S + 1, 300.0, 900.0):
    assert CK.control(c, 1000.0 + dt, 25.0, 30.0, 32.0, 32, 20, 55, lo=32.0, hi=32.0).value == st.value
c = CK.CheckClock()                                                                # one jumpy reading before the window is known
st = CK.control(c, 1000.0, 25.0, 19.0, 32.75, 32, 20, 55, floor=19.0)
assert st.kind == "aim" and CK.control(c, 1010.0, 24.6, 19.0, 32.25, 32, 20, 55, floor=19.0).value == st.value
c = CK.CheckClock()                                                                # down, deeper than may stay: no step at its check
st = CK.control(c, 1000.0, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.25)
assert st.kind == "aim" and 33.0 - st.value > CK._edge_room(33.0, 33.25), st
assert CK.control(c, 1000.0 + CK.FIND_S - 1, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.25).value == st.value
st = CK.control(c, 1000.0 + CK.FIND_S + 1, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.25)
assert st.value == 33 and "no lower than 30" in st.reason and c.floor_seen == (30.0, 1000.0 + CK.FIND_S + 1), st
for dt in (120.0, 600.0, CK.FLOOR_SEEN_S - 10):                                    # held there, not searched again
    assert CK.control(c, 1000.0 + dt, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.25).value == 33
c = CK.CheckClock()                                                                # down inside the stop rule: kept two checks
st = CK.control(c, 1000.0, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.0)
assert st.kind == "aim" and st.value == 31, st
assert CK.control(c, 1000.0 + CK.FLOOR_SEARCH_S - 1, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.0).value == 31
assert CK.control(c, 1000.0 + CK.FLOOR_SEARCH_S + 1, 30.0, 24.0, 33.0, 33, 20, 55, floor=19.0, lo=33.0, hi=33.0).value == 33
# the clock survives a restart of Home Assistant (stored), not when too old or invalid
c = CK.CheckClock(); c.t0, c.confirmed, c.n_obs = 1000.0, 5000.0, 7
d = c.to_dict(); c2 = CK.CheckClock()
assert c2.load(d, 6000.0) and c2.known(6000.0) and c2.next_check(6000.0) == c.next_check(6000.0) and c2.n_obs == 7
assert not CK.CheckClock().load(d, 5000.0 + CK.FORGET_S + 1) and not CK.CheckClock().load(None, 0) and not CK.CheckClock().load({"t0": "x"}, 0)
assert CK.CheckClock().to_dict() is None
print("check clock and step table ok")

for name, scale, phase in (("as identified", 1.0, 17.0), ("steps 0.7x", 0.7, 41.0), ("steps 1.3x", 1.3, 3.0)):
    # 1) up 19.5 → 30 Hz from an unknown clock, hold 10 min
    hp = Panasonic(20, 31.0, 31, phase=phase, scale=scale, seed=2)
    log, ch, clk, mg = run(hp, lambda t: (normal(4.2), 30.0), 900)
    tr = first_within(log, 30.0, BAND)
    tail = [hz for t, hz, *_ in log if t >= 600]
    print(f"[{name}] up 20→30: within 1.5 Hz after {tr} s, {ch} target changes, last 5 min {min(tail)}-{max(tail)} Hz, "
          f"clock {'known' if clk.known(900) else 'unknown'} (error {((clk.next_check(800) - phase) % CK.PERIOD_S + 30) % CK.PERIOD_S - 30:+.1f} s), max gap {mg:+.2f}")
    # the last ≤ 2 Hz of a rise waits up to SMALL_WAIT_S for a +1.5 K target (the simulated outlet stands still)
    assert tr is not None and tr <= 300 + CK.SMALL_WAIT_S and abs(sum(tail) / len(tail) - 30) <= BAND and hp.fast_routes == 0, (tr, tail)
    assert clk.known(900) and mg < CK.FAST_GAP
    # 2) up 20 → 44 Hz, known clock
    hp = Panasonic(20, 31.0, 31, phase=phase, scale=scale, seed=3)
    log, ch, clk, mg = run(hp, lambda t: (normal(6.0), 44.0), 900)
    tr = first_within(log, 44.0, 3.0)       # a correction ends within 2.5 Hz by the estimate (the reading: 3)
    over = max(hz for t, hz, *_ in log) - 44.0
    print(f"[{name}] up 20→44: within 2 Hz after {tr} s, {ch} changes, overshoot {over:+.0f} Hz")
    assert tr is not None and tr <= 480 and over <= 4 and hp.fast_routes == 0, (tr, over)
    # 3) down 44 → 30 Hz: short aimed targets, never the stop rule
    hp = Panasonic(44, 36.0, 36, phase=phase, scale=scale, seed=4)
    log, ch, clk, mg = run(hp, lambda t: (normal(4.2), 30.0), 900)
    tr = first_within(log, 30.0, 1.5)
    end = [hz for t, hz, *_ in log if t >= 600]
    print(f"[{name}] down 44→30: within 1.5 Hz after {tr} s, {ch} changes, last 5 min {min(end)}-{max(end)}, stopped {hp.stopped}")
    assert tr is not None and tr <= 420 and not hp.stopped and abs(sum(end) / len(end) - 30) <= 2.0, (tr, end)
    # 4) to minimum load from 40 Hz
    hp = Panasonic(40, 35.0, 35, phase=phase, scale=scale, seed=5)
    log, ch, clk, mg = run(hp, lambda t: (low, None), 900)
    end = [hz for t, hz, *_ in log if t >= 600]
    print(f"[{name}] 40→minimum: last 5 min {min(end)}-{max(end)} Hz, {ch} changes, final kind {log[-1][4]}, stopped {hp.stopped}")
    assert max(end) <= 21 and log[-1][4] == "minhold" and not hp.stopped, end
    # 5) plan steps 30 → 40 → 25 Hz every 15 minutes, the clock drifting (period 59.8 s)
    hp = Panasonic(30, 33.0, 33, phase=phase, scale=scale, seed=6, period=59.8)
    log, ch, clk, mg = run(hp, lambda t: (normal(4.2), 30.0) if t < 900 else (normal(5.6), 40.0) if t < 1800 else (normal(3.5), 25.0), 2700)
    seg = lambda a, b: [hz for t, hz, *_ in log if a <= t < b]
    e30, e40, e25 = (sum(x) / len(x) for x in (seg(600, 900), seg(1500, 1800), seg(2400, 2700)))
    print(f"[{name}] steps 30/40/25: {ch} changes in 45 min, last 5 min of each {e30:.1f} / {e40:.1f} / {e25:.1f}, stopped {hp.stopped}")
    # within the 10 % band (and the 1 Hz of the reading)
    assert abs(e30 - 30) <= 3.5 and abs(e40 - 40) <= 4.5 and abs(e25 - 25) <= 3 and not hp.stopped and hp.fast_routes == 0

# 6) the clock moves (as after a fast route): misses → search again → known again
hp = Panasonic(25, 32.0, 32, phase=10.0, seed=7)
clk = CK.CheckClock(); clk.t0, clk.confirmed = 40.0, 0.0           # wrong by 30 s
log, ch, clk, mg = run(hp, lambda t: (normal(5.6), 40.0), 900, clock=clk)
tr = first_within(log, 40.0, 1.5)
print(f"wrong clock at the start: within 1.5 Hz of 40 after {tr} s, clock error now "
      f"{((clk.next_check(800) - 10.0) % 59.9 + 30) % 59.9 - 30:+.1f} s")
assert tr is not None and tr <= 600 and abs(((clk.next_check(800) - 10.0) % 59.9 + 30) % 59.9 - 30) <= 4

# 7) a small move just above minimum with a jumpy outlet (live 2026-12-02 11:12: 22 Hz wanted, the outlet
#    reading jumping 31.75/32.25, +1.75 K became +2.25 K at the check: +6..8 Hz, then back down, every minute)
def zigzag(log, t0):
    hz = [h for t, h, *_ in log if t >= t0]
    jumps = sum(1 for a, b in zip(hz, hz[1:]) if abs(b - a) >= 4)
    return jumps, min(hz), max(hz), sum(hz) / len(hz)
for seed in (11, 12, 13):
    hp = Panasonic(20, 32.0, 32, phase=23.0, seed=seed, jitter=0.25)
    log, ch, clk, mg = run(hp, lambda t: (normal(3.16), 22.3), 1800)
    j, lo_, hi_, mean = zigzag(log, 300)
    print(f"jumpy outlet, 20 → 22.3 Hz (seed {seed}): after 5 min {j} jumps of 4+ Hz, {lo_}-{hi_} Hz, mean {mean:.1f}, {ch} target changes")
    assert j <= 2 and hi_ <= 27 and abs(mean - 22.3) <= 2.5 and ch <= 15, (j, lo_, hi_, mean, ch)
# ... and the bigger moves still work with it
hp = Panasonic(20, 31.0, 31, phase=17.0, seed=2, jitter=0.25)
log, ch, clk, mg = run(hp, lambda t: (normal(4.2), 30.0), 900)
tail = [hz for t, hz, *_ in log if t >= 600]
print(f"jumpy outlet, up 20→30: within 1.5 Hz after {first_within(log, 30.0, 1.5)} s, last 5 min {min(tail)}-{max(tail)}, fast routes {hp.fast_routes}")
assert abs(sum(tail) / len(tail) - 30) <= 3.5 and hp.fast_routes == 0             # the 10 % band
hp = Panasonic(44, 36.0, 36, phase=41.0, seed=4, jitter=0.25)
log, ch, clk, mg = run(hp, lambda t: (normal(4.2), 30.0), 900)
end = [hz for t, hz, *_ in log if t >= 600]
print(f"jumpy outlet, down 44→30: last 5 min {min(end)}-{max(end)}, stopped {hp.stopped}")
assert abs(sum(end) / len(end) - 30) <= 3.5 and not hp.stopped
# the choice itself: +2 Hz wanted, outlet 31.75..32.25: not 34 (+1.75..+2.25 K: +2 or +6 Hz)
assert CK.choose_target(32.25, 2.2, 20, 55, lo=31.75, hi=32.25) is None           # 33 is in the dead band, 34 may give +6: wait
assert CK.choose_target(31.75, 2.2, 20, 55, lo=31.75, hi=32.25)[0] == 33           # at the low reading: 33 (0..+2 Hz)
assert CK.choose_target(33.0, 2.0, 20, 55, lo=33.0, hi=33.0) is None               # a small rise: not +2.0 K (measured 0..+4 Hz) ...
assert CK.choose_target(33.0, 2.0, 20, 55, lo=33.0, hi=33.0, small=False)[0] == 35  # ... only after SMALL_WAIT_S
assert CK.choose_target(33.0, 2.0, 20, 55) is None                                  # range not known yet: +2.0 K may be +2.5
assert CK.choose_target(31.75, 7.0, 20, 55, lo=31.75, hi=32.25)[0] in (34, 35)                 # a big move still goes
print("check-aware frequency control tests ok")

# 3 Dec 05:46: a slow step down (30 → 28 → 27 → 26 over 31 s) must not re-date a known clock with its tail
c = CK.CheckClock(); c.t0 = c.confirmed = 1000.0
for ts, v in ((1050.0, 31), (1055.0, 30), (1060.0, 31)):
    c.reading(ts, v, 0.0, True)
chk = 1000.0 + CK.PERIOD_S
assert c.reading(chk + 6, 28, -1.75, True)
t_ok = c.t0
for ts, v in ((chk + 16, 27), (chk + 37, 26), (chk + 47, 27)):
    assert not c.reading(ts, v, 0.0, True)
assert c.t0 == t_ok and abs(c.next_check(chk + 30) - (chk + CK.PERIOD_S)) < 1
# an unaimed step far off a known clock: the first is not trusted, a second one in phase with it moves the clock
c = CK.CheckClock(); c.t0 = c.confirmed = 1000.0
c.reading(1010.0, 30, 0.0, True); c.reading(1015.0, 31, 0.0, True)
assert c.reading(1000 + 2 * CK.PERIOD_S + 36, 27, 0.0, True) and c.t0 == 1000.0
c.reading(1000 + 2 * CK.PERIOD_S + 45, 26, 0.0, True)
assert c.reading(1000 + 4 * CK.PERIOD_S + 36, 30, 0.0, True) and abs(c.t0 - (1000 + 4 * CK.PERIOD_S + 30)) < 1e-6
# an aim dropped after its check (the wanted frequency changed) whose step shows then: it counts as a move
c = CK.CheckClock(); c.t0 = c.confirmed = 0.0
c.reading(100.0, 26, 0.0, True); c.reading(105.0, 27, 0.0, True)
chk = c.next_check(110.0)
c.aim = CK.Aim(37, 2.0, chk - 14, chk, "up")
s_ = CK.control(c, chk + 4, 26.8, 26.8, 35.25, 35, 20, 55, lo=35.25, hi=35.25)
assert s_.kind == "hold" and c.aim is None and c.dropped is not None
assert c.reading(chk + 6, 31, 1.75, True) and c.last_move is not None and c.last_move[0] == "up"
s_ = CK.control(c, chk + 45, 30.5, 26.8, 35.25, 35, 20, 55, lo=35.25, hi=35.25)
assert s_.kind == "hold", s_                      # 3.7 Hz over: not straight back down within REVERSE_S
print("check clock robustness tests ok")

# 8) steps far larger than the table (8 Dec 03:30-04:00 at 33-44 Hz under a 1200 W limit: -1.5 K gave -8 Hz, +2.0 K +11):
# with the table alone it bounced between the two levels every check; the learned step size settles it
hp = Panasonic(42, 36.0, 36, phase=11.0, scale=3.0, seed=21)
log, ch, clk, mg = run(hp, lambda t: (normal(4.9), 38.0), 2400)
tail = [hz for t, hz, *_ in log if t >= 1200]
jumps = sum(1 for a, b in zip(tail, tail[1:]) if abs(b - a) >= 5)
print(f"steps 3x, want 38 Hz: last 20 min {min(tail)}-{max(tail)} Hz, {jumps} jumps of 5+ Hz, step gain {clk.step_ratio}")
assert jumps <= 2 and abs(sum(tail) / len(tail) - 38) <= 4 and clk.step_ratio["up"] > 1.3 and clk.step_ratio["down"] > 1.3, (tail, clk.step_ratio)
# a step the expected way but small, or the other way, is learned within the range / not at all
c = CK.CheckClock(); c._step = ["down", -5.0, 44.0, 0.0, 44.0]
c._measure(10.0, 43.0); c._measure(40.0, 43.0); assert c.step_ratio["down"] == 1.0 + CK.STEP_RATIO_RATE * (CK.STEP_RATIO_MIN - 1.0)
c._step = ["up", 6.0, 30.0, 0.0, 30.0]; c._measure(5.0, 28.0); c._measure(40.0, 28.0); assert c.step_ratio["up"] == 1.0
# the learned ratio is the real one, not its square root (#188: expect already holds the ratio)
c = CK.CheckClock(); c.t0 = c.confirmed = 0.0
for k in range(1, 13):
    chk = k * CK.PERIOD_S
    c._vals, c._step = [40.0], None
    c.aim = CK.Aim(35, 7.0 * c.step_ratio["up"], chk - 14, chk, "up", gap=3.0)
    c.reading(chk + 6, 54.0, 3.0, True)
    c._measure(chk + 50, 54.0)
assert abs(c.step_ratio["up"] - 2.0) < 0.01, c.step_ratio


class Scaled(Panasonic):
    """Steps of the table × up / down (at most 14 Hz, the largest seen), at an outlet that warms by itself (K/min)."""
    def __init__(self, *a, up=1.0, down=1.0, warm=0.0, **k):
        super().__init__(*a, **k)
        self.up, self.down, self.warm = up, down, warm

    def step(self, now, dt):
        self.outlet += self.warm / 60 * dt
        gap = self.target - self.outlet_read()
        self.scale = min(self.up if gap > 0 else self.down, 14 / max(0.1, abs(CK.expected_step(gap))))
        super().step(now, dt)


# #188 (1 Jan 2027, a 5H): 79.4 Hz wanted, +3.0 K gives +14 Hz and −2.0 K −14: it swung 70-84 Hz with 66 writes an hour
for outlet in (33.25, 33.5):
    for seed in (1, 3, 6):
        hp = Scaled(70.4, outlet, 33, phase=3 + 4.7 * seed, seed=seed, cap=94, up=1.97, down=4.6)
        clk = CK.CheckClock(); clk.t0 = clk.confirmed = 0.0; clk.step_ratio = {"up": 1.51, "down": 1.85}
        log, ch, clk, mg = run(hp, lambda t: (normal(5.0), 79.4), 2400, clock=clk)
        tail = [hz for t, hz, *_ in log if t >= 900]
        jumps = sum(1 for a, b in zip(tail, tail[1:]) if abs(b - a) >= 5)
        print(f"large steps at 79 Hz, outlet {outlet}: {min(tail)}-{max(tail)} Hz, {jumps} jumps, {ch} target changes in 40 min")
        # at most half a real step off (7 Hz): from there another step ends further away
        assert jumps <= 1 and ch <= 24 and abs(sum(tail) / len(tail) - 79.4) <= 7, (jumps, ch)
# #187 (1 Jan 2027, a K 9 kW): 76 Hz wanted from 29 Hz while the outlet warms 1 K a minute; it stayed at 37-67 Hz
s55 = T.TargetSettings(control="frequency", t_high=55.0)
for warm in (0.25, 1.0):
    hp = Scaled(29, 28.25, 28, phase=17.0, seed=3, cap=90, warm=warm)
    log, ch, clk, mg = run(hp, lambda t: (normal(8.0), 75.7), 900, s=s55)
    tr = first_within(log, 75.7, 6.0)            # the last few Hz go in small steps, as before
    print(f"29→76 Hz, outlet +{warm} K/min: within 6 Hz after {tr} s, {ch} target changes, fast routes {hp.fast_routes}")
    assert tr is not None and tr <= 480 and hp.fast_routes == 0 and ch <= 25, (tr, ch)
# ... also with a stored clock that is off: the aim is out all the time, so it can't miss the check
hp = Scaled(51, 35.75, 36, phase=30.0, seed=5, cap=90, warm=0.3)
clk = CK.CheckClock(); clk.t0 = clk.confirmed = 0.0
log, ch, clk, mg = run(hp, lambda t: (normal(8.0), 72.6), 600, s=s55, clock=clk)
assert first_within(log, 72.6, 6.0) <= 170 and hp.fast_routes == 0        # 214 s before
# no target fits between two checks of a move: the kept aim does not come back a second later (#188)
c = CK.CheckClock(); c.t0 = c.confirmed = 0.0; c.step_ratio["down"] = 5.0
c.moving = CK.Aim(31, -9.0, -14.0, 0.0, "down")
got = [CK.control(c, 20.0 + k, x, 79.4, 33.0, 33, 20, 55, lo=33.0, hi=33.0).value
       for k, x in enumerate((84.0, 92.0, 84.0, 92.0))]
assert got == [33] * 4, got
print("learned step size ok")

# step 7 write reduction: a move keeps its aimed target between checks (no return to the hold and out again), safely
# (never the stop rule, never the fast route); fewer writes for the same moves
def moves(t):
    return (normal(4.2), 30.0) if t < 900 else (normal(6.0), 44.0) if t < 1800 else (normal(3.5), 22.0)


res = {}
orig = CK._kept
for keep in (False, True):
    CK._kept = orig if keep else (lambda *a, **k: None)
    tot = 0
    for seed, phase in ((2, 17.0), (5, 41.0), (7, 3.0)):
        hp = Panasonic(20, 31.0, 31, phase=phase, seed=seed)
        log, ch, clk, mg = run(hp, moves, 2700)
        assert not hp.stopped and hp.fast_routes == 0 and mg < CK.FAST_GAP, (keep, seed, hp.stopped, hp.fast_routes, mg)
        e44 = [hz for t, hz, *_ in log if 1500 <= t < 1800]
        assert abs(sum(e44) / len(e44) - 44) <= BAND + 1, (keep, seed, e44[-5:])
        tot += ch
    res[keep] = tot
CK._kept = orig
print(f"write reduction: {res[False]} target changes without keeping the aim, {res[True]} with it (3 × 45 min)")
assert res[True] < res[False], res
# kept down-aims respect the stop rule: never more than STOP_GAP below the highest outlet of the last minute
c = CK.CheckClock(); c.t0, c.confirmed = 0.0, 0.0
c.moving = CK.Aim(30, -6.0, 50.0, CK.PERIOD_S, "down")
assert CK._kept(c, CK.PERIOD_S + 20, "down", 31.75, 31.5, 32.0, 20, 55) == 30
assert CK._kept(c, CK.PERIOD_S + 20, "down", 31.75, 31.5, 32.25, 20, 55) is None           # 2.25 K: the stop rule
assert CK._kept(c, CK.PERIOD_S + 20, "up", 31.75, 31.5, 32.0, 20, 55) is None              # the other direction
assert CK._kept(c, 2 * CK.PERIOD_S + 1, "down", 31.75, 31.5, 32.0, 20, 55) is None         # more than a period on
c.moving = CK.Aim(35, 6.0, 50.0, CK.PERIOD_S, "up")
assert CK._kept(c, CK.PERIOD_S + 20, "up", 32.0, 31.75, 32.0, 20, 55) == 35
assert CK._kept(c, CK.PERIOD_S + 20, "up", 32.0, 31.5, 32.0, 20, 55) is None               # 3.5 K: near the fast route
print("kept aims ok")

# the edge hold on the way to the minimum (write reduction): the deepest target that may stay between checks
p = CK._pick_down(CK.CheckClock(), 0.0, 31.0, -15.0, 20, 55, CK.MAX_DOWN, 31.0, 31.0, True)
assert p is not None and p[0] == 29, p                    # −2.0 K: stays, −2..−4 Hz at every check
p = CK._pick_down(CK.CheckClock(), 0.0, 31.0, -15.0, 20, 55, CK.MAX_DOWN, 31.0, 31.0, False)
assert p is not None and p[0] == 28, p                    # not to the minimum: the strongest step, as before
p = CK._pick_down(CK.CheckClock(), 0.0, 30.25, -15.0, 20, 55, CK.MAX_DOWN, 30.25, 30.25, True)
assert p is not None and p[0] <= 28, p                    # x.25: no whole degree between −1.25 and −2.0 K, the deeper aim
# ... which may stay through two checks (DEEP_KEEP_S, inside the stop rule's 3 minutes), only on the way to the minimum
c = CK.CheckClock(); c.t0, c.confirmed = 0.0, 0.0
c.moving = CK.Aim(28, -6.0, CK.PERIOD_S - CK.LEAD_S, CK.PERIOD_S, "down")
assert CK._kept(c, CK.PERIOD_S + 20, "down", 30.25, 30.25, 30.25, 20, 55, to_floor=True) == 28
assert CK._kept(c, CK.PERIOD_S + 20, "down", 30.25, 30.25, 30.25, 20, 55) is None
assert CK._kept(c, CK.PERIOD_S - CK.LEAD_S + CK.DEEP_KEEP_S + 1, "down", 30.25, 30.25, 30.25, 20, 55, to_floor=True) is None
assert CK._kept(c, CK.PERIOD_S + 20, "down", 30.25, 30.25, 30.5, 20, 55, to_floor=True) is None   # 2.5 K: never
assert CK.DEEP_KEEP_S + CK.LEAD_S < 180 - 30                                                        # the stop rule's 3 minutes
# the hold at minimum load: kept from −HOLD_KEEP to +MIN_HOLD_UP_K; a new one HOLD_KEEP below the highest outlet
ts = T.TargetSettings(control="frequency", t_high=45.0)
assert T._min_hold(30.0, ts, 29.0, 30.0, 30.0) == 29 and T._min_hold(30.0, ts, 30.0, 29.5, 30.0) == 30
assert T._min_hold(30.0, ts, 31.0, 30.0, 30.0) == 29      # 1 K above the outlet: too close to the step up
assert T._min_hold(30.0, ts, 28.0, 30.0, 30.0) == 29      # 2 K below: too close to the stop rule for hours
assert T._min_hold(30.25, ts, 29.0, 30.0, 30.75) == 29    # within 1.75 K of the highest outlet: kept
assert T._min_hold(30.25, ts, 29.0, 30.0, 31.0) == 30     # 2 K below the highest: one up
print("edge hold ok")


class Falling(Panasonic):
    """The outlet follows the frequency (0.25 K per Hz, 5-minute time constant): a heating loop at low output."""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.base = self.outlet - 0.25 * (self.hz - self.min_hz)

    def step(self, now, dt):
        super().step(now, dt)
        self.outlet += (self.base + 0.25 * (self.hz - self.min_hz) - self.outlet) * dt / 300.0


# closed loop to the minimum: fewer writes with the edge hold, never a stop, the minimum reached
orig_pick, orig_min, orig_kept = CK._pick_down, T._min_hold, CK._kept
res = {}
for edge in (False, True):
    if not edge:       # as before: the strongest aim in and out around each check, the hold 1.5 K below the outlet
        CK._pick_down = lambda clock, now, o, need, lo_t, hi_t, md, lo, hi, to_floor: CK._pick(clock, now, o, need, lo_t, hi_t, md, lo, hi)
        CK._kept = lambda *a, to_floor=False, **k: orig_kept(*a, **k)
        T._min_hold = lambda o, s, cur, lo, hi: T._hold(o, s, cur)
    else:
        CK._pick_down, CK._kept, T._min_hold = orig_pick, orig_kept, orig_min
    tot = 0
    for k, (start, scale, jit) in enumerate(((40, 1.0, 0.0), (35, 0.7, 0.25), (30, 1.3, 0.0), (40, 1.3, 0.25), (35, 1.0, 0.0))):
        for cls in (Panasonic, Falling):
            o0 = 25.0 + 0.25 * (start - 19)
            hp = cls(start, o0, int(o0), phase=17.0 + 7 * k, scale=scale, seed=40 + k, jitter=jit)
            log, ch, clk, mg = run(hp, lambda t: (low, None), 1800)
            end = [hz for t, hz, *_ in log if t >= 1200]
            assert not hp.stopped and max(end) <= 21, (edge, start, scale, cls.__name__, hp.stopped, end[-5:])
            tot += ch
    res[edge] = tot
CK._pick_down, CK._kept, T._min_hold = orig_pick, orig_kept, orig_min
print(f"to minimum load: {res[False]} target changes without the edge hold, {res[True]} with it (10 × 30 min)")
assert res[True] < res[False], res


class HighMin(Falling):
    """Its own minimum is 23 Hz where the model says 19 (the minimum varies with the conditions)."""
    def _clamp(self, v):
        return min(self.cap, max(23.0, v))


# a minimum above the model's: aimed lower at every check, it wrote ~50 times an hour (19 Dec, a 5H: 63); now the
# frequency it holds is taken as its minimum for half an hour
for seed in range(4):
    for known in (True, False):
        hp = HighMin(24, 26.0, 24, phase=7.0 * seed, seed=seed, jitter=0.25 * (seed % 2))
        clk = CK.CheckClock()
        if known:
            clk.t0, clk.confirmed = hp.next_chk, 0.0
        log, ch, clk, mg = run(hp, lambda t: (low, None), 7200, clock=clk)
        prev, w = None, 0
        for t, hz, x, tgt, kind in log:
            w += t >= 3600 and prev is not None and tgt != prev
            prev = tgt
        assert not hp.stopped and w <= 8, (seed, known, w, hp.stopped)
print("minimum above the model's ok")


class SlowStart(Panasonic):
    """In the first minutes after a start it does not go below 33 Hz, whatever the target (#101, a J 5 kW)."""
    deaf_s = 420.0
    t = 0.0

    def step(self, now, dt):
        self.t = now
        return super().step(now, dt)

    def _clamp(self, v):
        return min(self.cap, max(33.0 if self.t < self.deaf_s else self.min_hz, v))


# asked for 22 Hz from the start: with the start known the heat pump is asked again every 5 minutes, not after half an hour
for deaf, limit in ((420.0, 720), (900.0, 1200)):
    for seed in range(4):
        got = {}
        for start in (0.0, None):
            hp = SlowStart(33, 30.0, 30, phase=7.0 * seed, seed=seed)
            hp.deaf_s = deaf
            clk = CK.CheckClock()
            clk.run(start)
            log, ch, clk, mg = run(hp, lambda t: (normal(3.4), 22.0), 3600, clock=clk)
            assert not hp.stopped and hp.fast_routes == 0
            got[start] = (first_within(log, 22.0, 2.5), ch)
        assert got[0.0][0] is not None and got[0.0][0] <= limit and got[0.0][0] < (got[None][0] or 9e9) - 300, (deaf, seed, got)
        assert got[0.0][1] <= got[None][1] + 8, (deaf, seed, got)
    print(f"no lower for {deaf / 60:.0f} min after a start: 22 Hz after {got[0.0][0] / 60:.0f} min (was {(got[None][0] or 0) / 60:.0f}), "
          f"{got[0.0][1]} target changes in an hour (was {got[None][1]})")
# a heat pump that really goes no lower: a few more tries in the first half hour, then every half hour as before
c = CK.CheckClock(); c.run(0.0)
c.floor_seen = (33.0, 90.0)
assert c.floor_now(19.0, 33.0, 380.0) == 33.0 and c.floor_now(19.0, 33.0, 400.0) == 19.0 and c.floor_seen is None
c.floor_seen = (33.0, 1900.0)
assert c.floor_now(19.0, 33.0, 3600.0) == 33.0 and c.floor_now(19.0, 33.0, 3701.0) == 19.0
c.floor_seen = (33.0, 4000.0); c.run(None)
assert c.floor_seen is None and c.started is None                 # a stop: nothing of it in the next run
# a heat pump that goes no lower than 33 Hz at all: the extra tries stay in the first half hour, and few
hp = SlowStart(33, 30.0, 30, phase=7.0, seed=1)
hp.deaf_s = 1e9
clk = CK.CheckClock(); clk.run(0.0)
log, ch, clk, mg = run(hp, lambda t: (normal(3.4), 22.0), 7200, clock=clk)
late = sum(1 for a, b in zip(log, log[1:]) if a[0] >= 2400 and a[3] != b[3])
print(f"never below 33 Hz: {ch} target changes in 2 hours, {late} of them after 40 minutes")
assert not hp.stopped and ch <= 24 and late <= 8, (ch, late)
print("the start phase ok")

# the clock unknown and the heat pump not stepping (its own limit or logic, not known to us): the search target is not
# written in and out every 90 s (19 Dec 2026, a 5H after two reloads: 30/32 °C five times in a minute). Dev before this:
# 40 target changes in 30 minutes either way


class Stuck(Panasonic):
    real_cap, real_min = 47.0, 19.0

    def _clamp(self, v):
        return min(self.real_cap, max(self.real_min, v))


for name, hz, out, steps, rc, rm in (("up, unit stays at 20", 20, 32.0, lambda t: (normal(3.5), 26.0), 20.0, 19.0),
                                     ("down, unit stays at 30", 30, 33.0, lambda t: (normal(3.4), 24.0), 47.0, 30.0),
                                     ("to the minimum, unit stays at 24", 24, 32.5, lambda t: (low, None), 47.0, 24.0)):
    counts = []
    for seed in range(1, 5):
        hp = Stuck(hz, out, int(out), phase=7.0 * seed, seed=seed, jitter=0.25)
        hp.real_cap, hp.real_min = rc, rm
        log, ch, clk, mg = run(hp, steps, 1800)
        assert not hp.stopped and hp.fast_routes == 0
        counts.append(ch)
    print(f"no step, {name}: {counts} target changes in 30 min")
    assert max(counts) <= 3, counts
print("search without a step ok")

# #47 (20 Dec, an L 9 kW): an aim chosen at one outlet is pulled back when the outlet runs away before its check:
# +3.0 K at 35.0 was +3.75 K at 34.25 (the fast route: 65 Hz and a lost clock); −4 K stopped the compressor
c = CK.CheckClock(); c.t0 = c.confirmed = 0.0
chk = c.next_check(110.0)
c.aim = c.moving = CK.Aim(38, 7.0, chk - 14, chk, "up")
s_ = CK.control(c, chk - 5, 20.5, 31.4, 34.25, 35, 20, 55, lo=34.25, hi=35.0)
assert s_.value == 37 and c.aim.target == 37 and "pulled back" in s_.reason and c.known(chk), s_
s_ = CK.control(c, chk - 4, 20.5, 31.4, 35.0, 35, 20, 55, lo=35.0, hi=35.0)
assert s_.value == 37                                              # not back out to 38: the aim keeps its new target
c = CK.CheckClock(); c.t0 = c.confirmed = 0.0
c.aim = CK.Aim(32, -7.0, chk - 14, chk, "down")
s_ = CK.control(c, chk - 5, 38.8, 31.4, 36.0, 35, 20, 55, lo=35.5, hi=36.5)
assert s_.value == 33 and "rose fast" in s_.reason, s_
# a falling outlet in closed loop: no fast route, the clock kept
class FallingFast(Panasonic):
    def step(self, now, dt):
        if now >= self.next_chk and self.target - self.outlet_read() >= CK.FAST_GAP:
            self.fast_routes += 1                   # seen at the check: the fast route
        super().step(now, dt)
        if 200 <= now < 260:
            self.outlet -= 0.04 * dt                # 2.4 K/min for a minute (the L at 15:46)
for seed in (31, 32, 33, 34, 35, 36):
    hp = FallingFast(20, 35.0, 35, phase=13.0 + seed, seed=seed)
    log, ch, clk, mg = run(hp, lambda t: (normal(5.0), 32.0), 900)
    print(f"outlet falling 2.4 K/min while rising 20→32 Hz (seed {seed}): fast routes {hp.fast_routes}, max gap {mg:+.2f}, "
          f"{ch} target changes, stopped {hp.stopped}")
    assert hp.fast_routes == 0 and not hp.stopped and mg < 4.0
print("runaway outlet ok")
