"""Public monitoring data from heatpumpmonitor.org (data CC BY 4.0: attribute 'HeatpumpMonitor.org /
OpenEnergyMonitor community, CC BY 4.0', state the changes, list the system ids and period). 5-minute averages per
month (polite pacing), hourly weather from Open-Meteo for the system's coarse location. Weather source (WEATHER,
--weather): 'hist-forecast' (default since 2026-12-09) = the Historical Forecast API, the same forecast models the
integration's forecast comes from (the Fitted model then sees the same kind of weather it is fed); 'era5' = the
Historical Weather API (reanalysis, the fits before 2026-12-09). ERA5 stays embedded in the month files (wx_T, wx_rh,
wx_wind); the forecast-model weather is cached apart, one file per system and month (wx_hf_<model>_<id>_<yyyy-mm>.json.gz; model best_match, as the integration's forecast call), and
laid over the rows on load. Raw data is cached locally and NOT committed (it describes people's homes); coordinates are
only sent to Open-Meteo, rounded to 0.1°, and never printed."""
from __future__ import annotations
from . import oem_pump as OP

import datetime as D
import gzip
import json
import os
import time
import urllib.parse
import urllib.request

API = 'https://heatpumpmonitor.org'
FEEDS = ['heatpump_elec', 'heatpump_heat', 'heatpump_flowT', 'heatpump_returnT', 'heatpump_flowrate',
         'heatpump_outsideT', 'heatpump_dhw', 'heatpump_cooling']
UA = {'User-Agent': 'HeishaOpt-modelbuild (research; github.com/Heronimonimo/HeishaOpt)'}
ATTRIBUTION = 'HeatpumpMonitor.org / OpenEnergyMonitor community, data CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)'


WEATHER = 'hist-forecast'   # --weather: 'hist-forecast' (Historical Forecast API) or 'era5' (Historical Weather API)
WEATHER_SOURCES = ('hist-forecast', 'era5')
DATA_FROM = ''              # 'YYYY-MM' (joint_fit --data-from): offline, every consumer in the process sees only these months
HF_URL = 'https://historical-forecast-api.open-meteo.com/v1/forecast'
HF_MODEL = 'best_match'   # as the integration's forecast call (openmeteo.py: no models= -> best_match); in the cache name
HOURLY = 'temperature_2m,relative_humidity_2m,wind_speed_10m'


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return json.loads(r.read().decode())


def _reason(err: Exception) -> str:
    """The underlying reason of a failed request, without the URL (it holds coordinates)."""
    import urllib.error
    if isinstance(err, urllib.error.HTTPError):
        try:
            body = err.read().decode(errors='replace')[:160]
        except Exception:
            body = ''
        return f'HTTP {err.code} {err.reason} {body}'.strip()
    if isinstance(err, urllib.error.URLError):
        return f'URLError {type(err.reason).__name__}: {err.reason}'
    return f'{type(err).__name__}: {err}'


def _get_retry(url: str, tries: int = 7, base_s: float = 2.0, cap_s: float = 90.0):
    """_get with retries: exponential backoff with full jitter (2, 4, 8 ... s, at most cap_s), the reason printed per
    failure (never the URL). Raises the last error."""
    import random
    for k in range(tries):
        try:
            return _get(url)
        except Exception as err:                              # noqa: BLE001 - every failure is retried, then raised
            last = err
            if k == tries - 1:
                break
            wait = random.uniform(0.5, 1.0) * min(cap_s, base_s * 2 ** k)
            print(f'    retry {k + 1}/{tries - 1} in {wait:.0f} s: {_reason(err)}', flush=True)
            time.sleep(wait)
    raise last


def system_list(cache_dir: str) -> list[dict]:
    path = os.path.join(cache_dir, 'systems.json')
    if not os.path.exists(path) or time.time() - os.path.getmtime(path) > 30 * 86400:   # refreshed monthly: new systems
        os.makedirs(cache_dir, exist_ok=True)
        with open(path, 'w') as f:                       # closed before reading (PyPy does not close on refcount)
            json.dump(_get(API + '/system/list/public.json'), f)
    with open(path) as f:
        return json.load(f)


HEATING_MONTHS = (10, 11, 12, 1, 2, 3, 4)   # October to April (the joint fits since 2026-12-09)


def winter_months(first_year: int = 2024) -> list[tuple[int, int]]:
    out, today = [], D.date.today()
    for y in range(first_year, today.year + 1):
        for m in HEATING_MONTHS:
            yy = y if m >= 10 else y + 1
            if D.date(yy, m, 1) <= today:
                out.append((yy, m))
    return sorted(set(out))


def _month_bounds(y: int, m: int) -> tuple[float, float]:
    s = D.datetime(y, m, 1, tzinfo=D.timezone.utc).timestamp()
    e = D.datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=D.timezone.utc).timestamp()
    return s, e


def month_path(cache_dir: str, sid: int, interval: int, y: int, m: int) -> str:
    return os.path.join(cache_dir, f'oem_{sid}_{interval}_{y:04d}-{m:02d}.json.gz')


def _weather(lat, lon, a, b) -> dict:
    """Open-Meteo archive, hourly: {hour ts: (T, rh, wind)} for the dates a..b."""
    q = urllib.parse.urlencode(dict(latitude=lat, longitude=lon, start_date=a, end_date=b,
                                    hourly='temperature_2m,relative_humidity_2m,wind_speed_10m', timezone='UTC'))
    w = _get('https://archive-api.open-meteo.com/v1/archive?' + q)['hourly']
    return {int(D.datetime.fromisoformat(t).replace(tzinfo=D.timezone.utc).timestamp()): (T, H, V)
            for t, T, H, V in zip(w['time'], w['temperature_2m'], w['relative_humidity_2m'], w['wind_speed_10m'])}


def hf_path(cache_dir: str, sid: int, y: int, m: int) -> str:
    return os.path.join(cache_dir, f'wx_hf_{HF_MODEL}_{sid}_{y:04d}-{m:02d}.json.gz')


def _hf_weather(lat, lon, a, b) -> dict:
    """Open-Meteo Historical Forecast API (the forecast models, best match), hourly: {hour ts: (T, rh, wind)}."""
    q = dict(latitude=lat, longitude=lon, start_date=a, end_date=b, hourly=HOURLY, timezone='UTC')
    if HF_MODEL != 'best_match':
        q['models'] = HF_MODEL
    q = urllib.parse.urlencode(q)
    w = _get_retry(HF_URL + '?' + q)['hourly']
    return {int(D.datetime.fromisoformat(t).replace(tzinfo=D.timezone.utc).timestamp()): (T, H, V)
            for t, T, H, V in zip(w['time'], w['temperature_2m'], w['relative_humidity_2m'], w['wind_speed_10m'])}


def fetch_hf_weather(sid: int, cache_dir: str, y: int, m: int, lat, lon, pace_s: float = 0.5) -> str | None:
    """The forecast-model weather of one system-month, cached apart from the monitoring data. A month that ended more
    than 2 days ago is complete and never fetched again; the current one is fetched each run (one request)."""
    path = hf_path(cache_dir, sid, y, m)
    s, e = _month_bounds(y, m)
    complete = e < time.time() - 2 * 86400
    if os.path.exists(path) and complete:
        return path
    if lat is None or s >= time.time():
        return path if os.path.exists(path) else None
    a = D.datetime.fromtimestamp(s, D.timezone.utc).date()
    b = min(D.datetime.fromtimestamp(e - 1, D.timezone.utc).date(), D.date.today())
    try:
        W = _hf_weather(lat, lon, a, b)
    except Exception as err:                                  # no coordinates in the message
        print(f'  system {sid} {y:04d}-{m:02d}: forecast-model weather not fetched ({_reason(err)})', flush=True)
        return path if os.path.exists(path) else None
    with gzip.open(path, 'wt') as f:
        json.dump({str(t): list(v) for t, v in W.items() if v[0] is not None}, f)
    time.sleep(pace_s)
    return path


class MissingWeather(RuntimeError):
    """A month of monitoring data without its forecast-model weather: never fitted (the data job fetches it)."""


def missing_hf(paths) -> list[str]:
    """Month files with data whose forecast-model weather file is missing."""
    out = []
    for path in paths:
        b = os.path.basename(path)
        if not b.startswith('oem_') or not os.path.exists(path) or os.path.getsize(path) < 64:
            continue
        try:
            _, sid, _, ym = b.split('.')[0].split('_')
            y, m = (int(x) for x in ym.split('-'))
        except ValueError:
            continue
        if not os.path.exists(hf_path(os.path.dirname(path), int(sid), y, m)):
            out.append(f'{sid} {y:04d}-{m:02d}')
    return out


def _overlay_hf(paths, out: dict[int, dict]) -> None:
    """WEATHER == 'hist-forecast': the rows' wx_T / wx_rh / wx_wind from the forecast-model files next to the month
    files (an hour without one gets None: no ERA5 value leaks in). A month with data but without its weather file
    raises MissingWeather: such a month is never fitted with half its weather."""
    miss = missing_hf(paths)
    if miss:
        raise MissingWeather('forecast-model weather missing for: ' + ', '.join(miss))
    W: dict[int, list] = {}
    for path in paths:
        b = os.path.basename(path)
        if not b.startswith('oem_'):
            continue
        try:
            _, sid, _, ym = b.split('.')[0].split('_')
            y, m = (int(x) for x in ym.split('-'))
        except ValueError:
            continue
        hp = hf_path(os.path.dirname(path), int(sid), y, m)
        if os.path.exists(hp):
            with gzip.open(hp, 'rt') as f:
                W.update({int(k): v for k, v in json.load(f).items()})
    for t, r in out.items():
        x = W.get(t - t % 3600)
        r['wx_T'], r['wx_rh'], r['wx_wind'] = (x[0], x[1], x[2]) if x else (None, None, None)


def _backfill_weather(path: str, lat, lon) -> None:
    with gzip.open(path, 'rt') as f:
        data = json.load(f)
    if not data or any('wx_rh' in r for r in data.values()):
        return
    ts = [int(k) for k in data]
    a = D.datetime.fromtimestamp(min(ts), D.timezone.utc).date(); b = D.datetime.fromtimestamp(max(ts), D.timezone.utc).date()
    try:
        W = _weather(lat, lon, a, b)
    except Exception:
        return
    for k, r in data.items():
        x = W.get(int(k) - int(k) % 3600)
        if x and x[0] is not None:
            r['wx_T'], r['wx_rh'], r['wx_wind'] = x
    with gzip.open(path, 'wt') as f:
        json.dump(data, f)
    time.sleep(0.5)


def fetch(sid: int, cache_dir: str, months=None, pace_s: float = 0.5, interval: int = 300, offline: bool = False,
          refresh: bool = True) -> list[str]:
    """Download what is missing of system sid at `interval` seconds (averages) into one gzip file per month:
    {ts: {feed: value, wx_T, wx_rh, wx_wind}}. A month that ended more than 2 days ago is complete and never fetched
    again; the current month (and the one just ended) is refreshed, unless refresh=False (then a cached month is used as
    it is and only a month not cached at all is fetched). Below 5 minutes a month is requested a week at a
    time. Weather from the Open-Meteo archive only when the system has no outdoor sensor. Returns the month files."""
    os.makedirs(cache_dir, exist_ok=True)
    if offline:                                              # only what is cached (CI fit jobs: the data job fetched it)
        return [p for y, m in (months or winter_months()) for p in [month_path(cache_dir, sid, interval, y, m)]
                if os.path.exists(p) and (not DATA_FROM or f'{y:04d}-{m:02d}' >= DATA_FROM)]
    systems = {s['id']: s for s in system_list(cache_dir)}
    lat, lon = (round(float(systems[sid][k]), 1) if systems.get(sid, {}).get(k) else None for k in ('latitude', 'longitude'))
    now, paths = time.time(), []
    for y, m in months or winter_months():
        s, e = _month_bounds(y, m)
        if s >= now:
            continue
        path = month_path(cache_dir, sid, interval, y, m)
        fetch_hf_weather(sid, cache_dir, y, m, lat, lon)     # the forecast models' weather (cached apart, any interval)
        if os.path.exists(path) and (e < now - 2 * 86400 or not refresh):
            if lat is not None:
                _backfill_weather(path, lat, lon)            # months cached before weather was always fetched
            paths.append(path)                               # complete and cached
            continue
        e = min(now, e)
        data: dict[int, dict] = {}
        failed = False
        step = 7 * 86400 if interval < 300 else int(e - s)
        for cs in range(int(s), int(e), step):
            ce = min(int(e), cs + step)
            for f in FEEDS:
                q = urllib.parse.urlencode(dict(id=sid, feeds=f, start=cs, end=ce, interval=interval, average=1, delta=0,
                                                timeformat='notime'))
                try:
                    d = _get(API + '/timeseries/data.json?' + q)
                except Exception:
                    failed = True
                    continue
                v = d.get(f) if isinstance(d, dict) else None
                if isinstance(v, list):
                    t0 = cs - cs % interval
                    for i, x in enumerate(v):
                        if x is not None:
                            data.setdefault(t0 + interval * i, {})[f] = x
                time.sleep(pace_s)
        if data and lat is not None:                         # weather always: humidity and wind (also with an outdoor sensor)
            a = D.datetime.fromtimestamp(min(data), D.timezone.utc).date()
            b = min(D.datetime.fromtimestamp(max(data), D.timezone.utc).date(), D.date.today() - D.timedelta(days=2))
            if a <= b:
                q = urllib.parse.urlencode(dict(latitude=lat, longitude=lon, start_date=a, end_date=b,
                                                hourly='temperature_2m,relative_humidity_2m,wind_speed_10m', timezone='UTC'))
                try:
                    w = _get('https://archive-api.open-meteo.com/v1/archive?' + q)['hourly']
                    W = {int(D.datetime.fromisoformat(t).replace(tzinfo=D.timezone.utc).timestamp()): (T, H, V)
                         for t, T, H, V in zip(w['time'], w['temperature_2m'], w['relative_humidity_2m'], w['wind_speed_10m'])}
                    for t, r in data.items():
                        x = W.get(t - t % 3600)
                        if x and x[0] is not None:
                            r['wx_T'], r['wx_rh'], r['wx_wind'] = x
                except Exception:
                    pass
        if data or (e < now - 2 * 86400 and not failed):    # a complete month without data is cached empty: not asked again
            with gzip.open(path, 'wt') as f:
                json.dump(data, f)
            paths.append(path)
    return paths


def load(paths, weather: str | None = None) -> dict[int, dict]:
    """The month files (or one legacy .json file) merged: {ts: row}, with the weather of `weather` (default WEATHER)
    in wx_T / wx_rh / wx_wind."""
    out: dict[int, dict] = {}
    paths = [paths] if isinstance(paths, str) else list(paths)
    for path in paths:
        opener = gzip.open if path.endswith('.gz') else open
        with opener(path, 'rt') as f:
            out.update({int(k): v for k, v in json.load(f).items()})
    if (weather or WEATHER) == 'hist-forecast':
        _overlay_hf(paths, out)
    return out


SIZE_KW = {607: 7, 159: 7, 548: 7, 731: 7, 1554: 5, 15: 5, 354: 9, 229: 12, 682: 12, 241: 12, 440: 12,
           375: 5, 644: 5, 648: 5, 405: 7, 429: 9, 672: 9, 936: 9, 407: 9, 622: 25, 441: 9, 605: 9, 1461: 12}     # hp_output from the public system list
STABLE_K = None        # K: --stable: the flow temperature may move at most this much over 5 minutes (None: no check)
HEAT_CAP = 1.3         # with --stable: heat above HEAT_CAP × the rated size is a transient (defrost / hot-water recovery)
IDLE_HEAT = False      # --idle-heat: drop rows within 3 h of heat metered while the heat pump is idle (another heat source in the loop)
NO_HEATER = False      # --no-heater: drop rows with the backup heater on (1-minute data: COP-1 steps, defrostdiag) and 10 min after
BACKUP_HEATER = False  # --no-backup-heater: drop rows around backup-heater and other-load steps (heaters.py, any interval)
INCLUDE_DHW = False    # --include-dhw: also steady rows within hot-water runs (row 'dhw': True), where the meter sees DHW heat
DHW_SKIP_S = 600       # s: skipped after each switch of the 3-way valve (into and out of a hot-water run)
DHW_MIN_COP = 1.5      # the meter sees DHW heat when the median heat ÷ electricity during hot-water runs is at least this
CLEAN_LOG: dict = {}   # sid → what steady_rows dropped and why (the units report of joint_fit)
MIN_AIR = None         # °C: --min-air: steady rows only at or above this weather-archive air temperature (None: all)


def steady_rows(paths, cw: float, min_run_min: int = 30, interval: int = 300) -> list[dict]:
    """Steady space-heating rows (with INCLUDE_DHW also hot-water rows, 'dhw': True, past the valve switch, where the
    meter sees hot-water heat): running ≥ min_run_min, > 250 W, heat > 300 W, ΔT > 0.5 K, no cooling, not
    within 15 min before or 10 after a defrost (negative heat). Water temperatures from the heat meter's sensor pair."""
    D_ = load(paths)
    first = paths if isinstance(paths, str) else (paths[0] if paths else '')
    try:
        q_cap = HEAT_CAP * SIZE_KW[int(os.path.basename(first).split('_')[1])] * 1000 if STABLE_K is not None else None
    except (ValueError, IndexError, KeyError):
        q_cap = None
    try:
        sid_ = int(os.path.basename(first).split('_')[1])
    except (ValueError, IndexError):
        sid_ = None
    log = {'samples': len(D_), 'exclusions': []}
    heater = set()
    if NO_HEATER and interval == 60:
        from .heaters import heater_minutes
        ts_ = sorted(D_)
        for t in heater_minutes(D_, ts_):
            heater.update(range(int(t), int(t) + 660, 60))
        if heater:
            log['exclusions'].append({'reason': 'backup heater on (COP-1 steps) and 10 min after', 'samples': len(heater)})
    if IDLE_HEAT:
        idle, last_on = [], None
        for t in sorted(D_):
            r = D_[t]
            if (r.get('heatpump_elec') or 0) > 200:
                last_on = t
            elif (last_on is not None and t - last_on >= 900 and (r.get('heatpump_elec') or 0) < 150
                  and (r.get('heatpump_heat') or 0) > 250 and (r.get('heatpump_dhw') or 0) <= 0.01):
                idle.append(t)
        if idle:
            import bisect
            n0 = len(heater)
            ts_ = sorted(D_)
            for t in idle:
                for u in ts_[bisect.bisect_left(ts_, t - 10800):bisect.bisect_right(ts_, t + 10800)]:
                    heater.add(u)
            print(f'  idle-heat filter: {len(idle)} idle samples with heat > 250 W, {len(heater) - n0} samples dropped', flush=True)
            log['exclusions'].append({'reason': 'heat metered while the heat pump is idle (another heat source in the '
                                      'loop): 3 h around it', 'events': len(idle), 'samples': len(heater) - n0})
    if BACKUP_HEATER:
        from . import heaters as HT
        try:
            sid = int(os.path.basename(first).split('_')[1])
        except (ValueError, IndexError):
            sid = None
        eps = HT.episodes(D_, interval, HT.stages_for(sid) if sid else None, HT.glitch_kw(sid))
        n0 = len(heater)
        heater |= HT.flagged(D_, interval, eps)
        print(f'  backup-heater filter: {sum(x["kind"] == "a" for x in eps)} heater + {sum(x["kind"] == "b" for x in eps)} '
              f'other-load + {sum(x["kind"] == "elec_glitch" for x in eps)} electricity-glitch episodes, '
              f'{len(heater) - n0} samples dropped', flush=True)
        for kind, why in (('a', 'backup-heater episodes'), ('b', 'other load on the electricity meter'),
                          ('elec_glitch', 'electricity-meter glitches')):
            k = sum(x['kind'] == kind for x in eps)
            if k:
                log['exclusions'].append({'reason': why, 'events': k})
        if len(heater) > n0:
            log['exclusions'].append({'reason': 'samples around those episodes', 'samples': len(heater) - n0})
    import bisect
    ts_all = sorted(D_)
    neg = [t for t in ts_all if (D_[t].get('heatpump_heat') or 0) < 0]   # defrost (negative heat) samples
    pre, post = max(900, interval), max(600, interval)   # s: 15 min before / 10 min after a defrost, at least one bin each side
    gap_ok = max(2 * interval, 120)                      # s: a gap up to this keeps a run going (missing samples)
    stab_win = max(300, interval)                        # s: --stable compares with the flow temperature this long before
    stab_k = None if STABLE_K is None else STABLE_K * max(1.0, interval / 300.0)
    dhw_ok = False
    if INCLUDE_DHW:                                      # does the heat meter see the hot-water heat? (not ~0 during runs)
        rat = sorted((D_[t].get('heatpump_heat') or 0) / D_[t]['heatpump_elec'] for t in ts_all
                     if (D_[t].get('heatpump_dhw') or 0) > 0.01 and (D_[t].get('heatpump_elec') or 0) > 500)
        med = rat[len(rat) // 2] if rat else None
        dhw_ok = med is not None and med >= DHW_MIN_COP
        print(f'  dhw: {len(rat)} hot-water samples, median heat/electricity {med if med is None else round(med, 2)}: '
              + ('included' if dhw_ok else 'EXCLUDED (the meter misses hot-water heat or no hot-water runs)'), flush=True)
        if not dhw_ok:
            log['exclusions'].append({'reason': 'hot-water rows: the meter misses hot-water heat (or no hot-water runs)'})
    sw_last, prev_dhw = None, None                       # the last 3-way valve switch (into or out of hot water)
    out, run, last_on = [], 0.0, None
    for t in ts_all:
        r = D_[t]
        is_dhw = (r.get('heatpump_dhw') or 0) > 0.01
        if prev_dhw is not None and is_dhw != prev_dhw:
            sw_last = t
        prev_dhw = is_dhw
        if t in heater:
            continue
        P0 = r.get('heatpump_elec')
        if P0 is None:                                   # a missing sample: neither running nor stopped
            continue
        on = P0 > 200
        if on:
            run = run + (t - last_on) / 60.0 if (last_on is not None and t - last_on <= gap_ok) else interval / 60.0
            last_on = t
        else:
            run, last_on = 0.0, None
        P, q, fT, rT = (r.get(k) for k in ('heatpump_elec', 'heatpump_heat', 'heatpump_flowT', 'heatpump_returnT'))
        if None in (P, q, fT, rT) or run < min_run_min or P < 250 or q < 300 or fT - rT < 0.5:
            continue
        if (r.get('heatpump_cooling') or 0) > 0.01 or (is_dhw and not dhw_ok):
            continue
        if dhw_ok and sw_last is not None and t - sw_last < DHW_SKIP_S:   # the valve switch and the minutes after it
            continue
        i = bisect.bisect_left(neg, t - pre)
        if i < len(neg) and neg[i] <= t + post:          # a defrost within the window (any resolution)
            continue
        if stab_k is not None:                           # --stable: no transients (flow temperature moving, heat beyond the size)
            j = bisect.bisect_left(ts_all, t - stab_win)
            f5 = D_[ts_all[j]].get('heatpump_flowT') if j < len(ts_all) and ts_all[j] < t and ts_all[j] <= t - stab_win + gap_ok else None
            if f5 is None or abs(fT - f5) > stab_k * (2.0 if is_dhw else 1.0) or (q_cap is not None and q > q_cap):   # a hot-water run warms steadily
                continue
        out_t = r.get('heatpump_outsideT') if r.get('heatpump_outsideT') is not None else r.get('wx_T')
        if out_t is None:
            continue
        if MIN_AIR is not None and (r.get('wx_T') is None or r['wx_T'] < MIN_AIR):
            continue
        fr = r.get('heatpump_flowrate')
        lpm = fr if (fr is not None and 3 < fr < 60) else q / 1000 / (cw * (fT - rT))
        j = bisect.bisect_right(neg, t)                  # minutes since the last and to the next defrost (None: > 24 h)
        since = (t - neg[j - 1]) / 60.0 if j > 0 and t - neg[j - 1] <= 86400 else None
        nxt = (neg[j] - t) / 60.0 if j < len(neg) and neg[j] - t <= 86400 else None
        out.append({'ts': t, 'pel': P / 1000, 'q': q / 1000, 'flowT': fT, 'retT': rT, 'out': out_t,
                    'rh': r.get('wx_rh') or 85.0, 'wind': r.get('wx_wind') if r.get('wx_wind') is not None else 3.0,
                    'wxT': r.get('wx_T') if r.get('wx_T') is not None else out_t, 'lpm': lpm, 'run': run, 'dhw': is_dhw,
                    'out_unit': r.get('heatpump_outsideT'), 'dfr_since': since, 'dfr_next': nxt})
    log['steady_rows'] = len(out)
    if sid_ is not None:
        CLEAN_LOG[sid_] = log
    return out


def infer_hz(RF, HY, p: dict, row: dict, lo: float = 14.0, hi: float = 100.0, hint: float | None = None) -> float | None:
    """The compressor frequency whose modelled electricity (+ pump + standby) equals the measured one. With a hint (the
    previous row's frequency): secant steps from there (usually 3-4 model evaluations), else / on failure bisection."""
    p = RF.for_hw(p, row.get('hw'))
    def pw(hz):
        pt = RF.heating(p, hz, row['retT'], row['lpm'], row['out'], row['rh'], None)
        if pt.power_kw <= 0 or pt.heat_kw <= 0:              # the cycle collapsed (outside its range): no answer here
            raise ValueError('cycle collapsed')
        return pt.power_kw + OP.pump_kw(row['lpm'])          # heating() includes standby
    if hint is not None and lo < hint < hi:
        try:
            x0, x1 = hint, min(hi - 0.1, hint + 2.0)
            f0, f1 = pw(x0) - row['pel'], pw(x1) - row['pel']
            for _ in range(6):
                if abs(f1) < 0.002 or f1 == f0:
                    break
                x0, x1, f0 = x1, max(lo, min(hi, x1 - f1 * (x1 - x0) / (f1 - f0))), f1
                f1 = pw(x1) - row['pel']
            if abs(f1) < 0.002:
                return x1
        except Exception:
            pass
    try:
        if pw(lo) > row['pel']:
            return None
    except Exception:
        return None
    while True:                                              # the top: shrink it where the cycle leaves its range
        try:                                                 # (a large compressor at 100 Hz in mild weather)
            if pw(hi) < row['pel']:
                return None
            break
        except Exception:
            hi -= 10.0
            if hi <= lo + 5:
                return None
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        if pw(mid) < row['pel']:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def main(argv=None) -> None:
    """python -m tools.modelbuild.oem --cache DIR --units 607,159 --interval 60: fetch what is missing (one process,
    polite pacing), e.g. once per CI run before the fit jobs."""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', required=True)
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--no-refresh', action='store_true', help='use cached current months as they are (no re-download)')
    ap.add_argument('--from', dest='frm', default='', help='YYYY-MM: only winter months from this one (e.g. 1-minute data)')
    a = ap.parse_args(argv)                                  # (both weather sources are fetched: ERA5 in the month
                                                             # files, the forecast models' weather apart)
    months = None
    if a.frm:
        y0, m0 = (int(x) for x in a.frm.split('-'))
        months = [(y, m) for y, m in winter_months() if (y, m) >= (y0, m0)]
    allp: dict[int, list] = {}
    for sid in (int(u) for u in a.units.split(',') if u):
        t = time.time()
        paths = fetch(sid, a.cache, months=months, interval=a.interval, refresh=not a.no_refresh)
        allp[sid] = paths
        print(f'system {sid} @ {a.interval} s: {len(paths)} month files ready ({time.time() - t:.0f} s)', flush=True)
    # the forecast models' weather: a second, slower pass for what failed, then fail loudly (no month is fitted
    # without its weather)
    systems = {s['id']: s for s in system_list(a.cache)}
    miss = [(sid, x) for sid, ps in allp.items() for x in missing_hf(ps)]
    for sid, x in miss:
        y, m = (int(v) for v in x.split()[1].split('-'))
        lat, lon = (round(float(systems[sid][k]), 1) if systems.get(sid, {}).get(k) else None for k in ('latitude', 'longitude'))
        time.sleep(5)
        fetch_hf_weather(sid, a.cache, y, m, lat, lon, pace_s=2.0)
    left = [x for ps in allp.values() for x in missing_hf(ps)]
    if left:
        raise SystemExit(f'forecast-model weather still missing after retries for {len(left)} unit-months: ' + ', '.join(left))


if __name__ == '__main__':
    main()
