"""Generic identification runner through the integration's test mode.

    python3 run.py example_session.json out.csv

Needs SUPERVISOR_TOKEN (a long-lived token) and, outside an add-on, HA_API (e.g. http://homeassistant.local:8123/api).

session.json: list of segments, each {"name", "secs", and one of}
    "offset": K   fixed target = round(outlet at segment start + offset)
    "track": K    target = round(outlet + K), re-evaluated every 2 s (holds a gap while the outlet moves)
    "hold": true  target = round(outlet) at segment start (inside the dead band)
    "settle": Hz  steer to about Hz (push ±3 K, then 60 s hold), at most secs
Logs every 2 s; stops on a STOP file, on test mode switched off by the integration, or at the end;
always switches test mode off."""
import csv, json, math, os, sys, time, urllib.request

# Home Assistant REST API: in an add-on the Supervisor proxy, else e.g. HA_API=http://homeassistant.local:8123/api
API = os.environ.get('HA_API', 'http://supervisor/core/api')
H = {'Authorization': 'Bearer ' + os.environ['SUPERVISOR_TOKEN'], 'Content-Type': 'application/json'}
P = os.environ.get('HEISHAMON_PREFIX', 'sensor.panasonic_heat_pump_main_')   # HeishaMon sensors
HERE = os.path.dirname(os.path.abspath(__file__))


def get(e):
    return json.loads(urllib.request.urlopen(urllib.request.Request(f'{API}/states/{e}', headers=H), timeout=5).read())


def num(e):
    try:
        return float(get(e)['state'])
    except (ValueError, KeyError, TypeError):
        return None


def call(domain, service, data):
    urllib.request.urlopen(urllib.request.Request(f'{API}/services/{domain}/{service}', data=json.dumps(data).encode(),
                                                  headers=H, method='POST'), timeout=10).read()


def state():
    wt = get('sensor.wpo_water_target'); a = wt['attributes']
    return dict(t=time.time(), hz=num(P + 'compressor_freq'), outlet=num(P + 'main_outlet_temp'), inlet=num(P + 'main_inlet_temp'),
                reported=num(P + 'main_target_temp'), sent=wt['state'], reason=a.get('reason'), test=(a.get('test') or {}).get('on'))


log = W = None
phase, cmd, last_set = 'init', None, None


def open_log(path):
    global log, W
    log = open(path, 'w', newline=''); W = csv.writer(log)
    W.writerow(['t', 'phase', 'cmd', 'hz', 'outlet', 'inlet', 'reported', 'sent', 'test', 'reason'])


TEST_MINUTES = 240   # the test's safety time limit (wp_optimizer.test_run; the first call starts the test)


def set_target(t):
    """The test water target through wp_optimizer.test_run (since 0.29; before it number.wpo_test_target and
    switch.wpo_test_mode): the first call starts the test, later ones change the target."""
    global cmd, last_set
    t = int(t)
    if t != last_set:
        call('wp_optimizer', 'test_run', {'target': t, 'minutes': TEST_MINUTES})
        last_set = t
    cmd = t


def sample():
    s = state()
    W.writerow([round(s['t'], 1), phase, cmd, s['hz'], s['outlet'], s['inlet'], s['reported'], s['sent'], s['test'], s['reason']])
    log.flush()
    if os.path.exists(os.path.join(HERE, 'STOP')):
        raise SystemExit('stopped by STOP file')
    if phase != 'init' and s['test'] is False:
        raise SystemExit(f'test mode switched off by the integration: {s["reason"]}')
    return s


if __name__ == '__main__':
    SEG = json.load(open(sys.argv[1]))
    open_log(sys.argv[2])
    try:
        s = state()
        print('start', {k: s[k] for k in ('hz', 'outlet', 'reported')}, flush=True)
        assert s['hz'] and s['hz'] > 1, 'compressor not running'
        set_target(math.floor(s['outlet'] + 0.5))          # starts the test
        time.sleep(3)
        for seg in SEG:
            phase = seg['name']
            s = sample()
            o0 = s['outlet']
            print(f"{time.strftime('%H:%M:%S')} {phase} (hz {s['hz']}, outlet {o0})", flush=True)
            end = time.time() + seg['secs']
            if 'settle' in seg:
                want = seg['settle']; up = s['hz'] < want
                set_target(math.floor(o0 + (3 if up else -3) + 0.5))
                while time.time() < end:
                    s = sample()
                    if (up and s['hz'] >= want - 1) or (not up and s['hz'] <= want + 1):
                        break
                    time.sleep(2)
                set_target(math.floor(s['outlet'] + 0.5)); hold_end = time.time() + 60
                while time.time() < hold_end:
                    sample(); time.sleep(2)
                continue
            if 'offset' in seg:
                set_target(math.floor(o0 + seg['offset'] + 0.5))
            elif seg.get('hold'):
                set_target(math.floor(o0 + 0.5))
            while time.time() < end:
                s = sample()
                if 'track' in seg:
                    set_target(math.floor(s['outlet'] + seg['track'] + 0.5))
                time.sleep(2)
        print('done', flush=True)
    finally:
        try:
            call('wp_optimizer', 'test_run', {'minutes': 0}); print('test mode off', flush=True)
        except Exception as e:  # noqa: BLE001
            print('could not switch test mode off:', e, flush=True)
        log.close()
