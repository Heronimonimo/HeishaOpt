"""Public monitoring data from heatpumpmonitor.org (data CC BY 4.0: attribute 'HeatpumpMonitor.org /
OpenEnergyMonitor community, CC BY 4.0', state the changes, list the system ids and period). 5-minute averages per
month (polite pacing), hourly weather from the Open-Meteo archive for the system's coarse location (only when the
system has no outdoor sensor). Raw data is cached locally and NOT committed (it describes people's homes)."""
from __future__ import annotations

import datetime as D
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


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return json.loads(r.read().decode())


def system_list(cache_dir: str) -> list[dict]:
    path = os.path.join(cache_dir, 'systems.json')
    if not os.path.exists(path):
        os.makedirs(cache_dir, exist_ok=True)
        json.dump(_get(API + '/system/list/public.json'), open(path, 'w'))
    return json.load(open(path))


def winter_months(first_year: int = 2024) -> list[tuple[int, int]]:
    out, today = [], D.date.today()
    for y in range(first_year, today.year + 1):
        for m in (11, 12, 1, 2, 3):
            yy = y if m >= 11 else y + 1
            if D.date(yy, m, 1) <= today:
                out.append((yy, m))
    return sorted(set(out))


def fetch(sid: int, cache_dir: str, months=None, pace_s: float = 0.5) -> str:
    """Download (or reuse) system sid: {ts: {feed: value, wx_T, wx_rh, wx_wind}} in cache_dir/oem_<sid>.json."""
    path = os.path.join(cache_dir, f'oem_{sid}.json')
    if os.path.exists(path):
        return path
    systems = {s['id']: s for s in system_list(cache_dir)}
    lat, lon = (round(float(systems[sid][k]), 1) if systems.get(sid, {}).get(k) else None for k in ('latitude', 'longitude'))
    data: dict[int, dict] = {}
    now = time.time()
    for y, m in months or winter_months():
        s = D.datetime(y, m, 1, tzinfo=D.timezone.utc).timestamp()
        e = min(now, D.datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=D.timezone.utc).timestamp())
        if s >= now:
            continue
        for f in FEEDS:
            q = urllib.parse.urlencode(dict(id=sid, feeds=f, start=int(s), end=int(e), interval=300, average=1, delta=0,
                                            timeformat='notime'))
            try:
                d = _get(API + '/timeseries/data.json?' + q)
            except Exception:
                continue
            v = d.get(f) if isinstance(d, dict) else None
            if isinstance(v, list):
                for i, x in enumerate(v):
                    if x is not None:
                        data.setdefault(int(s) + 300 * i, {})[f] = x
            time.sleep(pace_s)
    if data and lat is not None and not any('heatpump_outsideT' in r for r in data.values()):
        a = D.datetime.fromtimestamp(min(data), D.timezone.utc).date()
        b = min(D.datetime.fromtimestamp(max(data), D.timezone.utc).date(), D.date.today() - D.timedelta(days=2))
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
    os.makedirs(cache_dir, exist_ok=True)
    json.dump(data, open(path, 'w'))
    return path


def steady_rows(path: str, cw: float, min_run_min: int = 30) -> list[dict]:
    """Steady space-heating rows: running ≥ min_run_min, > 250 W, heat > 300 W, ΔT > 0.5 K, no hot water / cooling, not
    within 15 min before or 10 after a defrost (negative heat). Water temperatures from the heat meter's sensor pair."""
    D_ = {int(k): v for k, v in json.load(open(path)).items()}
    out, run, last = [], 0, None
    for t in sorted(D_):
        r = D_[t]
        on = (r.get('heatpump_elec') or 0) > 200
        run = run + 5 if (on and last is not None and t - last == 300) else (5 if on else 0)
        last = t
        P, q, fT, rT = (r.get(k) for k in ('heatpump_elec', 'heatpump_heat', 'heatpump_flowT', 'heatpump_returnT'))
        if None in (P, q, fT, rT) or run < min_run_min or P < 250 or q < 300 or fT - rT < 0.5:
            continue
        if (r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01:
            continue
        if any((D_.get(t + k * 300, {}).get('heatpump_heat') or 0) < 0 for k in (-3, -2, -1, 1, 2)):
            continue
        out_t = r.get('heatpump_outsideT') if r.get('heatpump_outsideT') is not None else r.get('wx_T')
        if out_t is None:
            continue
        fr = r.get('heatpump_flowrate')
        lpm = fr if (fr is not None and 3 < fr < 60) else q / 1000 / (cw * (fT - rT))
        out.append({'ts': t, 'pel': P / 1000, 'q': q / 1000, 'flowT': fT, 'retT': rT, 'out': out_t,
                    'rh': r.get('wx_rh') or 85.0, 'lpm': lpm, 'run': run})
    return out


def infer_hz(RF, HY, p: dict, row: dict, lo: float = 14.0, hi: float = 100.0) -> float | None:
    """The compressor frequency whose modelled electricity (+ pump + standby) equals the measured one."""
    def pw(hz):
        return RF.heating(p, hz, row['retT'], row['lpm'], row['out'], row['rh'], None).power_kw + HY.pump_kw(row['lpm']) + RF.STANDBY_KW
    try:
        if pw(lo) > row['pel'] or pw(hi) < row['pel']:
            return None
    except Exception:
        return None
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        if pw(mid) < row['pel']:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)
