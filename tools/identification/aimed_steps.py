"""python3 aimed_steps.py out.csv

Step per gap, one aimed push per check of the heat pump (the method of the 2026-12-02 session 11).

1. Find the check moment: from about 24 Hz hold +2.25 K until the frequency changes; the check
   was about 6 s before that first changed reading.
2. For each (gap, start frequency) in PLAN: settle near the start frequency, send outlet + gap
   10 s before the next check, keep it until 12 s after it, then back inside the dead band;
   log the step and when it showed.
3. A clear push without a response means the clock moved (e.g. after a fast route): find it again.
Gaps of +3.75 K or more are lowered by 1 K (the fast route restarts the clock).
Uses run.py (logging, test mode on/off, STOP file)."""
import math, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as R   # noqa: E402

PLAN = [(+1.5, 25), (+2.0, 25), (+2.5, 22), (+3.0, 22), (+1.75, 28), (+2.25, 30),
        (-1.5, 32), (-1.75, 32), (-2.0, 32), (-2.5, 32), (-3.0, 33), (-2.0, 26), (-1.5, 26), (-2.5, 28)]
PERIOD = 59.9
t0 = [None]                                   # time of a check (epoch)


def setp(name):
    R.phase = name
    print(f"{time.strftime('%H:%M:%S')} {name}", flush=True)


def next_check(after):
    n = math.ceil((after - t0[0]) / PERIOD)
    return t0[0] + n * PERIOD


def wait_until(t):
    s = None
    while time.time() < t:
        s = R.sample(); time.sleep(min(1, max(0.2, t - time.time())))
    return s or R.sample()


def hold(secs=60):
    s = R.sample(); R.set_target(math.floor(s['outlet'] + 0.5)); return wait_until(time.time() + secs)


def settle(want):
    s = R.sample()
    if abs(s['hz'] - want) <= 2:
        return s
    setp(f'settle {want}')
    R.set_target(math.floor(s['outlet'] + (2.5 if s['hz'] < want else -2.5) + 0.5))
    end = time.time() + 150
    while time.time() < end:
        s = R.sample()
        if abs(s['hz'] - want) <= 2:
            break
        time.sleep(2)
    setp(f'hold {want}')
    return hold(60)


def find_check(base=24):
    settle(base)
    s = R.sample(); hz0 = s['hz']
    setp(f'find the check: +2.25 K from {hz0:.0f} Hz'); R.set_target(math.floor(s['outlet'] + 2.25 + 0.5))
    end = time.time() + 75
    while time.time() < end:
        s = R.sample()
        if abs(s['hz'] - hz0) >= 2:
            t0[0] = s['t'] - 6
            print(f"   check at :{t0[0] % 60:.0f}", flush=True)
            break
        time.sleep(1)
    R.set_target(math.floor(R.sample()['outlet'] + 0.5))
    return wait_until(time.time() + 40)


results = []
R.open_log(sys.argv[1] if len(sys.argv) > 1 else 'aimed_steps.csv')
try:
    s = R.state()
    print('start', {k: s[k] for k in ('hz', 'outlet', 'reported')}, flush=True)
    assert s['hz'] and s['hz'] > 1, 'compressor not running'
    R.set_target(math.floor(s['outlet'] + 0.5))
    R.call('switch', 'turn_on', {'entity_id': 'switch.wpo_test_mode'}); time.sleep(3)
    find_check()
    for gap, base in PLAN:
        if t0[0] is None:
            find_check(25)
            continue
        s = settle(base)
        chk = next_check(time.time() + 14)
        wait_until(chk - 10)
        s = R.sample(); hz0, o0 = s['hz'], s['outlet']
        tgt = math.floor(o0 + gap + 0.5)
        if tgt - o0 >= 3.75:
            tgt -= 1
        setp(f'push {gap:+g} K from {hz0:.0f} Hz at the check {time.strftime("%H:%M:%S", time.localtime(chk))} '
             f'(target {tgt}, outlet {o0}, real gap {tgt - o0:+.2f})')
        R.set_target(tgt)
        first = None
        while time.time() < chk + 12:
            s = R.sample()
            if first is None and s['hz'] is not None and abs(s['hz'] - hz0) >= 2:
                first = s['t']
            time.sleep(1)
        R.set_target(math.floor(R.sample()['outlet'] + 0.5))
        end = time.time() + 30
        while time.time() < end:
            s = R.sample()
            if first is None and abs(s['hz'] - hz0) >= 2:
                first = s['t']
            time.sleep(2)
        if first is not None and 0 <= first - chk <= 15:
            t0[0] = first - 6                 # follow the drift
        print(f"   {hz0:.0f} -> {s['hz']} Hz (step {s['hz'] - hz0:+.0f}); first change "
              f"{'none' if first is None else round(first - chk)} s after the check", flush=True)
        results.append((round(tgt - o0, 2), hz0, s['hz'], None if first is None else round(first - chk)))
        if first is None and abs(tgt - o0) >= 1.5:
            t0[0] = None                      # the clock moved: find it again
    print('results (gap, from Hz, to Hz, s after the check)', results, flush=True)
finally:
    try:
        R.call('switch', 'turn_off', {'entity_id': 'switch.wpo_test_mode'}); print('test mode off', flush=True)
    except Exception as e:  # noqa: BLE001
        print('could not switch test mode off:', e, flush=True)
    R.log.close()
