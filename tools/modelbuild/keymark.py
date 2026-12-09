"""HP KEYMARK data per Model (EN 14825 part-load bins and the EN 14511 rated points) as fit points, fetched at build
time from heatpumpkeymark.com (the CSV export of a certified subtype) into the cache. The raw data is never committed:
no licence for redistribution was found, so the repository holds only the subtype ids below and this parser; a run's
result keeps the derived points' count and the provenance (certificate, date, URL).

The CSV is long: modelID, varName, value, temperature, climate, ... per row. temperature 4 = low (35 °C), 5 = medium
(55 °C); climate 3 = average, 2 = colder, 1 = warmer, 10 = the EN 14511 rows. EN14825_002 Prated, 004 Tbiv,
005 TOL, 008/009 Pdh/COPd at −7 °C, 010/011 at +2, 012/013 at +7, 014/015 at +12, 016/017 at Tbiv, 018/019 at TOL,
044/045 at −15 (colder); EN14511_2_001/002 heat output / electricity input (kW) at the rated point (A7).

The declared points are part load on the climate's load line: the water-out temperature follows EN 14825's reduced
schedule (variable outlet; SCHEDULE below), the flow is the one found at the EN 14511 rating point A7/W30-35 (low) or
A7/W47-55 (medium), i.e. the A7 rated heat at ΔT 5 K / 8 K, kept fixed at part load (EN 14825 table footnotes, as
reproduced in RISE test report 4P01457-02 (2014) Tables 1-2, footnote a, and its measured flows), and COPd
includes cycling losses (Cdh) where the unit's minimum capacity is above the load. Points at +12 °C (cycling almost
always) are left out; the warmer climate too (mild, cycling, and not certified for every unit).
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
# subtype id: (certificate, certification date, Models). Holder: Panasonic Marketing Europe GmbH; body DIN CERTCO.
SUBTYPES = {
    4130: ('011-1W0398', '2020-08-06', ['MDC05J3E5']),
    7170: ('011-1W0399', '2020-08-06', ['MDC07J3E5']),
    6889: ('011-1W0400', '2020-08-06', ['MDC09J3E5']),
    7523: ('011-1W0463', '2021-11-10', ['MXC09J3E8', 'MXC12J9E8']),
    3812: ('011-1W0631', '2023-05-22', ['WDG05LE5', 'WDG07LE5']),
    3813: ('011-1W0632', '2023-05-22', ['WDG09LE5']),
    7184: ('011-1W0850', '2024-07-22', ['WXG09ME5', 'WXG12ME5', 'WXG09ME8', 'WXG12ME8']),
    5982: ('011-1W0924', '2024-11-27', ['WXG16ME8']),
    4133: ('011-1W0206', '2020-01-08', ['MXC09H3E8', 'MXC12H9E8']),   # T-CAP H monobloc (Series TCH, branch hseries)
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
}
DT_DESIGN = {4: 5.0, 5: 8.0}
BINS = [('008', '009', -7.0), ('010', '011', 2.0), ('012', '013', 7.0), ('044', '045', -15.0)]
PROVENANCE: dict = {}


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
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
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
