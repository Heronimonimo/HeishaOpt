"""HP KEYMARK data (ADR-0011): the raw CSV export of each Panasonic subtype in tools/modelbuild/hw/data/keymark/, and
the declared points computed from them (the EN 14825 part-load bins, the EN 14511 rated points and the declared
powers with the compressor not running). subtypes.yaml there maps each subtype to its Models, with its certificate,
date, fetch date, exclusions and corrections (each with its source). Nothing derived is stored: hardware_config
attaches a Model's points to it when it loads the Model files.

The CSV is long: modelID, varName, value, temperature, climate, ... per row. temperature 4 = low (35 °C), 5 = medium
(55 °C); climate 3 = average, 2 = colder, 1 = warmer, 10 = the EN 14511 rows. EN14825_002 Prated, 004 Tbiv,
005 TOL, 008/009 Pdh/COPd at −7 °C, 010/011 at +2, 012/013 at +7, 014/015 at +12, 016/017 at Tbiv, 018/019 at TOL,
044/045 at −15 (colder); EN14511_2_001/002 heat output / electricity input (kW) at the rated point (A7).

The declared points are part load on the climate's load line: the water-out temperature follows EN 14825's reduced
schedule (variable outlet; SCHEDULE below), and COPd is the COP measured at the declared (steady) operation; where
the unit's minimum capacity is above the load the point is the unit at its lowest setting (min_load) and the cycling
degradation (Cdh) enters only the SCOP, not COPd (EN 14825:2016; DTI test report 300-KLAB-17-039 p. 5 and 7).
"""
from __future__ import annotations

import csv
import io
import os

from .config import load as _load

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "keymark")
BASE = 'https://www.heatpumpkeymark.com/en/?type=109126'
CSV_URL = (BASE + '&tx_pskeymark_frontend%5Bsubtype%5D={sid}&tx_pskeymark_frontend%5BpageType%5D=109126'
           '&tx_pskeymark_frontend%5Baction%5D=exportCsv&tx_pskeymark_frontend%5Bcontroller%5D=Export')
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


CLIMATES = {3: 'average', 2: 'colder', 1: 'warmer'}
CLIMATE_CODE = {v: k for k, v in CLIMATES.items()}
T_DESIGN = {3: -10.0, 2: -22.0, 1: 2.0}             # EN 14825 design temperature per climate
MIN_LOAD_MARGIN = 1.02                             # Pdh above 1.02 x the building load: the unit at its lowest setting
APPLICATION = {4: 'W35', 5: 'W55'}                # KEYMARK temperature code: low / medium temperature application
# EN 14825 bins: (letter, Pdh code, COPd code, Tj or the code of the declared Tj)
BINS = (('A', '008', '009', -7.0), ('B', '010', '011', 2.0), ('C', '012', '013', 7.0), ('D', '014', '015', 12.0),
        ('E', '018', '019', 'TOL'), ('F', '016', '017', 'Tbiv'), ('G', '044', '045', -15.0))
TJ_CODE = {'TOL': '005', 'Tbiv': '004'}
HOLDER = 'Panasonic Marketing Europe GmbH (heatpumpkeymark.com holder 519), certification body DIN CERTCO'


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


def subtypes(data: str = DATA) -> dict:
    """subtypes.yaml: {subtypes: [...], exclusions: [...], corrections: [...]}."""
    return _load(os.path.join(data, "subtypes.yaml")) or {}


_PARSED: dict = {}


def groups(sid: int, data: str = DATA) -> dict:
    """The parsed CSV of a subtype (cached per file and modification time)."""
    path = os.path.join(data, f"{sid}.csv")
    key = (path, os.path.getmtime(path))
    if key not in _PARSED:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            _PARSED[key] = parse(f.read())
    return _PARSED[key]


def keymark_entries(code: str, groups: dict, sid: int, cert: str, date: str, tables: list[dict], fetched: str):
    """(source entry, points, counts) of the HP KEYMARK subtype for this Model; None if the subtype does not list it."""
    cand = [g for g in groups.values() if f'WH-{code}' in g['title']]
    if not cand:
        return None
    g = min(cand, key=lambda g: (('+' in g['title']), len(g['title'])))   # the unit alone, not with a tank
    v = g['v']
    src_id = f'keymark{sid}'
    src = {'id': src_id, 'kind': 'keymark', 'subtype': sid, 'certificate': cert, 'certified': date, 'unit': g['title'],
           'holder': HOLDER, 'url': CSV_URL.format(sid=sid), 'fetched': fetched}
    pts, n = [], {'modulating': 0, 'min_load': 0, 'rated_as_table': 0, 'rated_points': 0}
    tab = [t for t in tables if t['entry'].get('reference_table')] or tables
    rated_note = []
    for temp, water in ((4, 35), (5, 55)):                 # EN 14511 rated point A7
        cap, pin = v.get(('EN14511_2_001', temp, 10)), v.get(('EN14511_2_002', temp, 10))
        if not (cap and pin):
            continue
        src[f'rated_{APPLICATION[temp].lower()}_heat_kw'] = cap
        src[f'rated_{APPLICATION[temp].lower()}_elec_kw'] = pin
        same = None
        for t in tab:
            if 7 in t['outdoor'] and water in t['water']:
                c, p = t['cap'][t['outdoor'].index(7)][t['water'].index(water)], t['pin'][t['outdoor'].index(7)][t['water'].index(water)]
                if c and p and abs(c / 1000 - cap) <= 0.01 * cap + 1e-9 and abs(p / 1000 - pin) <= 0.01 * pin + 1e-9:
                    same = t['entry']['id']
        if same:
            n['rated_as_table'] += 1
            rated_note.append(f'A7/{APPLICATION[temp]} equal to the {same} point (kept there once)')
        else:
            n['rated_points'] += 1
            pts.append({'src': src_id, 'standard': 'EN 14511', 'climate': 'rated', 'application': APPLICATION[temp],
                        'bin': 'rated', 'outdoor_c': 7.0, 'water_c': float(water), 'heat_kw': cap,
                        'cop': round(cap / pin, 3), 'elec_kw': pin, 'prated_kw': None, 'load_kw': None,
                        'min_load': False})
    src.update(aux_powers(v))                             # standby / thermostat-off / off / crankcase, W
    if rated_note:
        src['rated_note'] = 'EN 14511 rated points: ' + '; '.join(rated_note)
    for clim in (3, 2, 1):
        for temp in (4, 5):
            prated = v.get(('EN14825_002', temp, clim))
            if not prated:
                continue
            seen: dict = {}
            for letter, a, b, tj in BINS:
                if isinstance(tj, str):
                    tj = v.get((f'EN14825_{TJ_CODE[tj]}', temp, clim))
                    if tj is None:
                        continue
                pdh, cop = v.get((f'EN14825_{a}', temp, clim)), v.get((f'EN14825_{b}', temp, clim))
                if not pdh or not cop:
                    continue
                if tj in seen:                             # Tbiv or TOL on a fixed bin: one point, both letters
                    seen[tj]['bin'] += '=' + letter
                    continue
                load = prated * (tj - 16.0) / (T_DESIGN[clim] - 16.0)
                cyc = pdh > MIN_LOAD_MARGIN * load
                water = _water(clim, temp, tj)
                p = {'src': src_id, 'standard': 'EN 14825', 'climate': CLIMATES[clim], 'application': APPLICATION[temp],
                     'bin': letter, 'outdoor_c': float(tj), 'water_c': round(water, 2), 'heat_kw': pdh, 'cop': cop,
                     'elec_kw': round(pdh / cop, 4), 'prated_kw': prated, 'load_kw': round(load, 3), 'min_load': cyc,
                     'reason': (f"Pdh {pdh:g} kW > 1.02 x load {load:.2f} kW: steady at the unit's lowest setting; COPd "
                                'excludes cycling (Cdh only in the SCOP), DTI 300-KLAB-17-039 / EN 14825:2016' if cyc else None)}
                seen[tj] = p
                pts.append(p)
                n['min_load' if cyc else 'modulating'] += 1
    src['source'] = ('HP KEYMARK certified data, CSV export of the subtype (heatpumpkeymark.com): EN 14825 declared '
                     'Pdh / COPd, EN 14511 rated points; water-out temperatures from the EN 14825 variable-outlet '
                     'schedule (tools/modelbuild/hw/keymark_data.py SCHEDULE)')
    return src, pts, n




def points_for(code: str, tables: list[dict], data: str = DATA):
    """(KEYMARK source entry, points) of a Model, or None when no subtype lists it or its CSV is missing."""
    for st in subtypes(data).get("subtypes") or []:
        if code in (st.get("models") or []):
            if not os.path.exists(os.path.join(data, f"{st['subtype']}.csv")):
                return None
            r = keymark_entries(code, groups(st["subtype"], data), st["subtype"], st["certificate"], st["certified"],
                                tables, st.get("fetched"))
            if r is None:
                return None
            return r[0], [{k: v for k, v in pt.items() if not (k == "reason" and v is None)} for pt in r[1]]
    return None


def model_rules(code: str, data: str = DATA) -> tuple[list, dict]:
    """(exclusions, corrections) of a Model from subtypes.yaml, in the shape the fit reads (cycle_model/model.py
    km_excluded / km_fix): [{climate, application, source}], {points: [{outdoor_c, water_c, cop, ...}], source}."""
    d = subtypes(data)
    exc = [{k: v for k, v in e.items() if k != "model"} for e in d.get("exclusions") or [] if e.get("model") == code]
    cor = [e for e in d.get("corrections") or [] if e.get("model") == code]
    corr = {"points": [p for e in cor for p in e.get("points") or []], "source": "; ".join(e.get("source", "") for e in cor)} if cor else {}
    return exc, corr
