"""HP KEYMARK data per Model (EN 14825 part-load bins and the EN 14511 rated points) as fit points, fetched at build
time from heatpumpkeymark.com (the CSV export of a certified subtype) into the cache. The raw CSVs are never committed;
the declared points of the Panasonic Models, those at the unit's lowest setting marked min_load, are written into the Model files by
table_points.py (ADR-0006, owner's decision of 10 Dec 2026) and the fits read them from there (tables.keymark_points).

The CSV is long: modelID, varName, value, temperature, climate, ... per row. temperature 4 = low (35 °C), 5 = medium
(55 °C); climate 3 = average, 2 = colder, 1 = warmer, 10 = the EN 14511 rows. EN14825_002 Prated, 004 Tbiv,
005 TOL, 008/009 Pdh/COPd at −7 °C, 010/011 at +2, 012/013 at +7, 014/015 at +12, 016/017 at Tbiv, 018/019 at TOL,
044/045 at −15 (colder); EN14511_2_001/002 heat output / electricity input (kW) at the rated point (A7).

The declared points are part load on the climate's load line: the water-out temperature follows EN 14825's reduced
schedule (variable outlet; SCHEDULE below), the flow is the one found at the EN 14511 rating point A7/W30-35 (low) or
A7/W47-55 (medium), i.e. the A7 rated heat at ΔT 5 K / 8 K, kept fixed at part load (EN 14825 table footnotes, as
reproduced in RISE test report 4P01457-02 (2014) Tables 1-2, footnote a, and its measured flows), and COPd
is the COP measured at the declared (steady) operation; where the unit's minimum capacity is above the load the
point is the unit at its lowest setting and the cycling degradation (Cdh) enters only the SCOP, not COPd (EN
14825:2016; DTI test report 300-KLAB-17-039 p. 5 and 7). model_points (the legacy reader of ratedcheck) leaves out
+12 °C and the warmer climate; the Model files (table_points.py) keep every bin.
"""
from __future__ import annotations

import csv
import io
import os
import time
import urllib.request

BASE = 'https://www.heatpumpkeymark.com/en/?type=109126'
CSV_URL = (BASE + '&tx_pskeymark_frontend%5Bsubtype%5D={sid}&tx_pskeymark_frontend%5BpageType%5D=109126'
           '&tx_pskeymark_frontend%5Baction%5D=exportCsv&tx_pskeymark_frontend%5Bcontroller%5D=Export')
# subtype id: (certificate, certification date, outdoor / monobloc Models whose data are taken from it). Holder:
# Panasonic Marketing Europe GmbH (heatpumpkeymark.com holder 519); body DIN CERTCO. One subtype per Model: the unit
# alone where listed, else the first tank combination (space heating is the same). From the coverage inventory of
# 9 Dec 2026 (all 40 Panasonic heating subtypes; tank and AiO duplicates left out).
SUBTYPES = {
    7523: ('011-1W0463', '2021-11-10', ['MXC09J3E5', 'MXC09J3E8', 'MXC12J6E5', 'MXC12J9E8']),   # Aquarea Monobloc 9-12 kW T-CAP (J Series) + TD20 (lists the unit alone)
    3378: ('011-1W0562', '2022-12-22', ['MXC16J9E8']),   # Aquarea Monobloc 16 kW T-CAP (J Series) + TD20
    3802: ('011-1W0604', '2023-04-28', ['UDZ03KE5']),   # Aquarea Split 3 kW STD (K Series)
    3812: ('011-1W0631', '2023-05-22', ['WDG05LE5', 'WDG07LE5']),   # Aquarea Hydro Split 5-7 kW STD (L Series)
    3813: ('011-1W0632', '2023-05-22', ['WDG09LE5']),   # Aquarea Hydro Split 9 kW STD (L Series)
    4129: ('011-1W0509', '2021-12-08', ['MDC12H6E5', 'MDC16H6E5']),   # Aquarea Monobloc 12-16 kW STD (H Series)
    4130: ('011-1W0398', '2020-08-06', ['MDC05J3E5']),   # Aquarea Monobloc 5 kW STD (J Series)
    4133: ('011-1W0206', '2020-01-08', ['MXC09H3E5', 'MXC09H3E8', 'MXC12H6E5', 'MXC12H9E8']),   # Aquarea Monobloc 9-12 kW T-CAP (H Series)
    4134: ('011-1W0515', '2021-12-08', ['UD12HE5', 'UD12HE8', 'UD16HE5', 'UD16HE8']),   # Aquarea Split 12-16 kW STD (H Series)
    4135: ('011-1W0510', '2021-12-08', ['UQ16HE8', 'UX16HE8']),   # Aquarea Split 16 kW T-CAP (H Series)
    4136: ('011-1W0207', '2020-01-08', ['UD03JE5', 'UD05JE5']),   # Aquarea Split 3-5 kW STD (J Series)
    4137: ('011-1W0208', '2020-01-08', ['UD07JE5']),   # Aquarea Split 7 kW STD (J Series)
    4138: ('011-1W0209', '2020-01-08', ['UD09JE5']),   # Aquarea Split 9 kW STD (J Series)
    4139: ('011-1W0511', '2021-11-09', ['UQ09HE8', 'UQ12HE8', 'UX09HE5', 'UX09HE8', 'UX12HE5', 'UX12HE8']),   # Aquarea Split 9-12 kW T-CAP (H Series)
    4685: ('011-1W0605', '2023-04-28', ['UDZ05KE5', 'UDZ07KE5', 'UDZ09KE5']),   # Aquarea Split 5-9 kW STD (K Series)
    5928: ('011-1W0925', '2024-11-14', ['WXG20ME8', 'WXG25ME8']),   # Aquarea T-CAP 20-25 kW (M Series)
    5982: ('011-1W0924', '2024-11-27', ['WXG16ME8']),   # Aquarea T-CAP 16 kW (M Series)
    6889: ('011-1W0400', '2020-08-06', ['MDC09J3E5']),   # Aquarea Monobloc 9 kW STD (J Series)
    7168: ('011-1W1146', '2026-01-01', ['WXG30ME8']),   # Aquarea T-CAP 30 kW (M Series)
    7170: ('011-1W0399', '2020-08-06', ['MDC07J3E5']),   # Aquarea Monobloc 7 kW STD (J Series)
    7184: ('011-1W0850', '2024-07-22', ['WXG09ME5', 'WXG09ME8', 'WXG12ME5', 'WXG12ME8']),   # Aquarea T-CAP 9-12 kW (M Series)
    7236: ('011-1W0606', '2023-04-28', ['UQZ09KE8', 'UQZ12KE8', 'UXZ09KE5', 'UXZ09KE8', 'UXZ12KE5', 'UXZ12KE8']),   # Aquarea Split 9-12 kW T-CAP (K Series)
    7594: ('011-1W1108', '2025-10-13', ['UDZ09KE8', 'UDZ12KE5', 'UDZ12KE8', 'UDZ16KE5']),   # Aquarea Split 9-16 kW STD (K Series)
    7595: ('011-1W1107', '2025-10-13', ['UDZ16KE8']),   # Aquarea Split 16 kW STD 3ph. (K Series)
    8168: ('011-1W0780', '2024-04-15', ['UQZ16KE8', 'UXZ16KE8']),   # Aquarea Split 16 kW T-CAP (K series)
    8187: ('011-1W1374', '2026-10-28', ['WDG09ME8', 'WDG12ME5', 'WDG12ME8', 'WDG16ME5', 'WDG16ME8']),   # Aquarea STD 9-16 kW (M series)
}
# EN 14825 water-out temperature (°C) by outdoor Tj, variable outlet: {climate: {temperature code: [(Tj, out)]}}.
# Sources: average climate: EN 14825:2013 Tables 12 and 18 as reproduced in RISE/SP test report 4P01457-02 (2014,
# heatpumpsireland.ie) p.2-3; every climate: Danish Technological Institute, "Calculation of SCOP for heat pumps
# according to EN 14825" (2011), Annex 1 Table 6 (colder −15 °C → 49 °C also in an EN 14825 copy). The design point
# (Tdesign → 35 / 55 °C) is the definition; TOL and Tbiv are interpolated (the standard: from the closest points).
# Verified 9 Dec 2026: all part-load values agree.
SCHEDULE = {
    3: {4: [(-10, 35), (-7, 34), (2, 30), (7, 27), (12, 24)], 5: [(-10, 55), (-7, 52), (2, 42), (7, 36), (12, 30)]},
    2: {4: [(-22, 35), (-15, 32), (-7, 30), (2, 27), (7, 25), (12, 24)],
        5: [(-22, 55), (-15, 49), (-7, 44), (2, 37), (7, 32), (12, 28)]},
    # warmer climate (Tdesign +2): bins B, C, D; from the same DTI table (Annex 1 Table 6), not re-checked against the
    # standard's own text on 10 Dec 2026 (medium confidence)
    1: {4: [(2, 35), (7, 31), (12, 26)], 5: [(2, 55), (7, 46), (12, 34)]},
}
DT_DESIGN = {4: 5.0, 5: 8.0}
BINS = [('008', '009', -7.0), ('010', '011', 2.0), ('012', '013', 7.0), ('044', '045', -15.0)]
PROVENANCE: dict = {}

# EN 14825 / Regulation (EU) 813/2013 Table 2: the power in the modes other than active, in W, declared once per
# Model (the same in every heating row; a single odd row is out-voted): off mode P_OFF, thermostat-off P_TO (on, the
# compressor stopped; the circulation pump as tested), standby P_SB (electronics only), crankcase heater P_CK.
AUX_POWER = {'p_off_w': 'EN14825_023', 'p_to_w': 'EN14825_024', 'p_sb_w': 'EN14825_025', 'p_ck_w': 'EN14825_026'}


def aux_powers(v: dict) -> dict:
    """{p_off_w, p_to_w, p_sb_w, p_ck_w}: the most common declared value over the heating rows (35 / 55 °C, the three
    climates); a mode without one is left out."""
    out = {}
    for key, var in AUX_POWER.items():
        vals = [x for (n, t, c), x in v.items() if n == var and t in (4, 5) and c in (1, 2, 3)]
        if vals:
            out[key] = max(sorted(set(vals)), key=vals.count)
    return out



def _water(climate: int, temp: int, tj: float) -> float:
    s = SCHEDULE[climate][temp]
    if tj <= s[0][0]:
        return float(s[0][1])
    for (t0, w0), (t1, w1) in zip(s, s[1:]):
        if tj <= t1:
            return w0 + (w1 - w0) * (tj - t0) / (t1 - t0)
    return float(s[-1][1])


def fetch(sid: int, cache: str) -> str:
    path = os.path.join(cache, 'keymark', f'{sid}.csv')
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        req = urllib.request.Request(CSV_URL.format(sid=sid), headers={'User-Agent': 'HeishaOpt-modelbuild'})
        for attempt in range(4):                             # parallel jobs: retry politely (5, 20, 60 s)
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = r.read()
                if b'varName' not in data[:2000]:
                    raise ValueError('not a KEYMARK CSV export')
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep((5, 20, 60)[attempt])
        with open(path, 'wb') as f:
            f.write(data)
        time.sleep(2.0)                                     # politely: one request at a time
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        return f.read()


def parse(text: str) -> dict:
    """{modelID: {'title': str, 'v': {(varName, temperature, climate): float}}}"""
    out: dict = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 5 or row[0] == 'modelID':
            continue
        g = out.setdefault(row[0], {'title': '', 'v': {}})
        if row[1] == 'title':
            g['title'] = row[2]
            continue
        try:
            g['v'][(row[1], int(row[3]), int(row[4]))] = float(row[2])
        except ValueError:
            pass
    return out


def model_points(groups: dict, model: str, fan_of=lambda m: None) -> list[dict]:
    cand = [g for g in groups.values() if f'WH-{model}' in g['title']]
    if not cand:
        return []
    g = min(cand, key=lambda g: (('+' in g['title']), len(g['title'])))   # the unit alone, not with a tank
    v, pts, fan = g['v'], [], fan_of(model)

    def add(src, out, water, cap, pin, lpm, ret):
        if cap and pin and cap > 0 and pin > 0:
            pts.append({'src': src, 'model': model, 'hw': model, 'out': float(out), 'water': round(water, 2),
                        'cap': cap, 'pin': pin, 'ret': round(ret, 2), 'lpm': lpm, 'fan': fan, 'title': g['title']})
    for temp, water in ((4, 35.0), (5, 55.0)):              # EN 14511 rated point (A7)
        cap, pin = v.get(('EN14511_2_001', temp, 10)), v.get(('EN14511_2_002', temp, 10))
        if cap and pin:
            add('keymark14511', 7.0, water, cap, pin, cap / (4.18 * 5.0) * 60, water - 5.0)
    for climate in SCHEDULE:
        for temp in (4, 5):
            prated = v.get(('EN14825_002', temp, climate))
            if not prated:
                continue
            rated = v.get(('EN14511_2_001', temp, 10)) or prated  # the flow of the A7 rating point (else Prated)
            lpm = rated / (4.18 * DT_DESIGN[temp]) * 60
            bins = list(BINS)
            for a, b, code in (('016', '017', '004'), ('018', '019', '005')):   # Tbiv, TOL
                tj = v.get((f'EN14825_{code}', temp, climate))
                if tj is not None:
                    bins.append((a, b, tj))
            seen = set()
            for a, b, tj in bins:
                pdh, cop = v.get((f'EN14825_{a}', temp, climate)), v.get((f'EN14825_{b}', temp, climate))
                if not pdh or not cop or tj in seen:
                    continue
                seen.add(tj)
                w = _water(climate, temp, tj)
                add(f'keymark14825c{climate}', tj, w, pdh, pdh / cop, lpm, w - pdh / (4.18 * lpm / 60))
    return pts


def points(models, cache: str, fan_of=None) -> list[dict]:
    if fan_of is None:
        from .tables import fan_rated as fan_of
    want = set(models)
    pts = []
    for sid, (cert, date, ms) in SUBTYPES.items():
        if not want & set(ms):
            continue
        groups = parse(fetch(sid, cache))
        for m in ms:
            if m in want:
                mp = model_points(groups, m, fan_of)
                pts += mp
                PROVENANCE[m] = {'subtype': sid, 'certificate': cert, 'certified': date, 'url': CSV_URL.format(sid=sid),
                                 'unit': mp[0]['title'] if mp else None, 'points': len(mp)}
    return pts


def prefetch(cache: str, max_age_days: float = 30.0) -> tuple[int, list[int]]:
    """Fetch every subtype in SUBTYPES into the cache (one at a time; a file older than max_age_days is fetched again,
    a failed refresh keeps the old file). For the model build's data job: the fit jobs then restore the Actions cache
    and never fetch on their own (parallel fetches failed in ~1/4 of the jobs, 9-10 Dec 2026). Returns (fetched, failed)."""
    got, failed = 0, []
    for sid in SUBTYPES:
        path = os.path.join(cache, 'keymark', f'{sid}.csv')
        old = path + '.old'
        if os.path.exists(path) and time.time() - os.path.getmtime(path) > max_age_days * 86400:
            os.replace(path, old)
        try:
            if not os.path.exists(path):
                fetch(sid, cache)
                got += 1
            if os.path.exists(old):
                os.remove(old)
        except Exception as err:  # noqa: BLE001 - report and keep going
            print(f'KEYMARK {sid}: {type(err).__name__}: {err}', flush=True)
            failed.append(sid)
            if os.path.exists(old) and not os.path.exists(path):
                os.replace(old, path)
    return got, failed


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='HP KEYMARK CSV exports into the build cache (never committed)')
    ap.add_argument('--prefetch', action='store_true', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--max-age-days', type=float, default=30.0)
    a = ap.parse_args()
    n, bad = prefetch(a.cache, a.max_age_days)
    have = sum(os.path.exists(os.path.join(a.cache, 'keymark', f'{s}.csv')) for s in SUBTYPES)
    print(f'KEYMARK: {have}/{len(SUBTYPES)} subtypes in the cache ({n} fetched now, {len(bad)} failed: {bad})')
    raise SystemExit(1 if bad and have < len(SUBTYPES) else 0)
