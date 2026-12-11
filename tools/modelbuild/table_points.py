"""The manufacturer table points in the Model files (ADR-0006): writes the `table_points` section of
custom_components/wp_optimizer/hardware/models/<code>.yaml.

Two kinds of source, each point with its source (ADR-0004):
- `panasonic`: the Model's full-load heating capacity table (service manual 'Heating Capacity Table', the Aquarea
  catalogue's capacity tables, or a product sheet's EN 14511 points). The integration's reference table
  (reference_tables_data.TABLES) is built from the source marked `reference_table: true`; the model build fits every
  Panasonic source (tables.panasonic_points).
- `keymark`: the HP KEYMARK certified data of the Model's subtype (keymark.SUBTYPES): the EN 14825 declared part-load
  points Pdh / COPd for all three climates (average, colder, warmer) and both applications (low W35, medium W55), all
  bins incl. Tbiv, TOL and +12 °C. Points where the unit cannot modulate down to the building load are marked
  `min_load: true` with the reason: EN 14825 building load Ph(Tj) = Prated·(Tj − 16)/(Tdesign − 16) (Tdesign −10 average,
  −22 colder, +2 warmer); Pdh > 1.02·Ph means the declared point is the unit running steadily at its lowest setting.
  Its COPd is the COP measured there (COPm): the cycling degradation (Cd / Cdh, with the capacity ratio CR) enters only
  the SCOP calculation (COPpl), not the declared COPd (EN 14825:2016; DTI test report 300-KLAB-17-039, Panasonic
  CS/CU-LZ25TKE, p. 5 and p. 7 "Data for SCOP calculation": bin D part load 0.51 kW, measured capacity 1.36 kW, COPm
  8.14, Cd 0.25, CR 0.37, COPpl 6.86; a measured capacity within ±10 % of the demand is set equal to it, ch. 7.5). The
  fits use them as steady points like the others; the flag stays on the point. The EN 14511 rated points (A7/W35, A7/W55) equal the Panasonic table point for every Model with both
  (checked when generating): they are kept once, in the Panasonic table, and noted in the KEYMARK source
  (`rated_*` values, used for the EN 14825 flow); where they differ or no table exists they are a KEYMARK point.
  The KEYMARK source also carries the declared power with the compressor not running (keymark.AUX_POWER, W): p_sb_w
  standby, p_to_w thermostat-off, p_off_w off mode, p_ck_w crankcase heater; the manifest's `standby` (map_manifest).

The raw KEYMARK CSV exports are never committed; this writes only the declared points of the Panasonic Models.

    python -m tools.modelbuild.table_points --keymark-cache tools/modelbuild/cache [--write]   # KEYMARK part (fetches)
    python -m tools.modelbuild.table_points --check                                          # counts per Series
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, '..', '..', 'custom_components', 'wp_optimizer', 'hardware', 'models')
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
SECTION_NOTE = [
    '# Manufacturer table points (ADR-0006, tools/modelbuild/table_points.py): every point with its source.',
    '# sources: one entry per document (id, kind panasonic / keymark, the reference); points: src = the source id.',
    '# panasonic: full load, EN 14511 conditions (water ΔT 5 K); heat_kw / elec_kw as printed (W / 1000).',
    '# keymark: EN 14825 declared part load (Pdh = heat_kw, COPd = cop, elec_kw = Pdh / COPd), climate average /',
    '#   colder / warmer, application W35 / W55, bin A (-7), B (+2), C (+7), D (+12), E (TOL), F (Tbiv), G (-15);',
    '#   water_c from the EN 14825 variable-outlet schedule (keymark.SCHEDULE); load_kw = the building load',
    '#   Prated·(Tj-16)/(Tdesign-16); min_load: true where Pdh > 1.02·load: the unit steady at its lowest setting',
    '#   (COPd = the COP measured there; the cycling loss Cdh enters only the SCOP, EN 14825:2016, DTI report',
    '#   300-KLAB-17-039); fitted as a steady point like the others.',
]


# ------------------------------------------------------------------------------------------------------ YAML text
def _q(s: str) -> str:
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


def _num(v) -> str:
    if v is None:
        return 'null'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, int):
        return str(v)
    v = round(float(v), 4)
    if v == int(v) and abs(v) < 1e9:
        return f'{int(v)}.0'
    s = repr(v)
    if 'e' in s:
        s = f'{v:.6f}'.rstrip('0')
    return s


def _val(v) -> str:
    if isinstance(v, str):
        return _q(v)
    if isinstance(v, list):
        return '[' + ', '.join(_val(x) for x in v) + ']'
    return _num(v)


def _item(d: dict, ind: str) -> list[str]:
    out = []
    for i, (k, v) in enumerate(d.items()):
        if v is None and k in ('reason', 'note'):
            continue
        out.append((ind + '- ' if i == 0 else ind + '  ') + f'{k}: {_val(v)}')
    return out


def render(sources: list[dict], points: list[dict]) -> str:
    lines = ['table_points:'] + ['  ' + x for x in SECTION_NOTE] + ['  sources:']
    for s in sources:
        lines += _item(s, '    ')
    lines.append('  points:')
    for p in points:
        lines += _item(p, '    ')
    return '\n'.join(lines) + '\n'


def _sections(text: str) -> list[tuple[str, int, int]]:
    """(top-level key, first line, end line) of each top-level block of a Model file."""
    lines = text.split('\n')
    tops = [(m.group(1), i) for i, ln in enumerate(lines) for m in [re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)] if m]
    return [(k, i, tops[j + 1][1] if j + 1 < len(tops) else len(lines)) for j, (k, i) in enumerate(tops)]


def replace_section(text: str, section: str, drop=('reference_points',)) -> str:
    """The Model file text with its table_points section replaced (or appended) and the `drop` sections removed."""
    lines = text.rstrip('\n').split('\n')
    for key, i0, i1 in sorted(_sections('\n'.join(lines)), key=lambda x: -x[1]):
        if key == 'table_points' or key in drop:
            del lines[i0:i1]
    while lines and not lines[-1].strip():
        lines.pop()
    return '\n'.join(lines) + '\n' + section


def model_path(code: str) -> str:
    return os.path.join(MODELS_DIR, f'{code}.yaml')


def read(code: str) -> dict:
    return core.load_module('hardware_config').load_models().get(code, {}).get('table_points') or {}


def write(code: str, sources: list[dict], points: list[dict]) -> None:
    path = model_path(code)
    with open(path, encoding='utf-8') as f:
        text = f.read()
    with open(path, 'w', encoding='utf-8') as f:
        f.write(replace_section(text, render(sources, points)))


# ------------------------------------------------------------------------------------------------- Panasonic part
def panasonic_entries(code: str, t: dict, sid: str, source: str, document: str, reference_table: bool,
                      conditions: str = 'full load (the maximum capacity at the condition), EN 14511, water ΔT 5 K'):
    """(source entry, points) of a capacity table {name, outdoor, water, cap, pin (W; None outside the range)}."""
    src = {'id': sid, 'kind': 'panasonic', 'document': document, 'reference_table': reference_table, 'name': t['name'],
           'outdoor_c': list(t['outdoor']), 'water_c': list(t['water']), 'conditions': conditions, 'source': source}
    pts = []
    for i, o in enumerate(t['outdoor']):
        for j, w in enumerate(t['water']):
            c, p = t['cap'][i][j], t['pin'][i][j]
            if c is None or p is None:
                continue
            pts.append({'src': sid, 'outdoor_c': o, 'water_c': w, 'heat_kw': round(c / 1000.0, 4),
                        'elec_kw': round(p / 1000.0, 4)})
    return src, pts


def panasonic_tables(doc: dict) -> list[dict]:
    """The Panasonic tables of one Model file as grids (hardware_config.panasonic_tables)."""
    return core.load_module('hardware_config').panasonic_tables(doc)


def set_panasonic(code: str, t: dict, source: str, document: str, reference_table: bool = True) -> bool:
    """Write one Panasonic table into the Model file (its other sources kept); False if there is no Model file."""
    if not os.path.exists(model_path(code)):
        return False
    tp = read(code)
    srcs = [s for s in tp.get('sources') or [] if s.get('id') != 'panasonic']
    pts = [p for p in tp.get('points') or [] if p.get('src') != 'panasonic']
    s, p = panasonic_entries(code, t, 'panasonic', source, document, reference_table)
    write(code, [s] + srcs, p + pts)
    return True


# --------------------------------------------------------------------------------------------------- KEYMARK part
def keymark_entries(code: str, groups: dict, sid: int, cert: str, date: str, tables: list[dict], fetched: str):
    """(source entry, points, counts) of the HP KEYMARK subtype for this Model; None if the subtype does not list it."""
    from . import keymark as K
    cand = [g for g in groups.values() if f'WH-{code}' in g['title']]
    if not cand:
        return None
    g = min(cand, key=lambda g: (('+' in g['title']), len(g['title'])))   # the unit alone, not with a tank
    v = g['v']
    src_id = f'keymark{sid}'
    src = {'id': src_id, 'kind': 'keymark', 'subtype': sid, 'certificate': cert, 'certified': date, 'unit': g['title'],
           'holder': HOLDER, 'url': K.CSV_URL.format(sid=sid), 'fetched': fetched}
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
    src.update(K.aux_powers(v))                             # standby / thermostat-off / off / crankcase, W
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
                water = K._water(clim, temp, tj)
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
                     'schedule (tools/modelbuild/keymark.py SCHEDULE)')
    return src, pts, n


def generate_keymark(cache: str, codes=None, fetched: str | None = None) -> dict:
    """{code: (sources, points, counts)}: the Model's Panasonic part kept as it is, the KEYMARK part from the CSVs."""
    from . import keymark as K
    HC = core.load_module('hardware_config')
    models = HC.load_models()
    fetched = fetched or dt.date.today().isoformat()
    out = {}
    for sid, (cert, date, ms) in K.SUBTYPES.items():
        ms = [m for m in ms if m in models and (codes is None or m in codes)]
        if not ms:
            continue
        groups = K.parse(K.fetch(sid, cache))
        for m in ms:
            tp = models[m].get('table_points') or {}
            psrc = [s for s in tp.get('sources') or [] if s.get('kind') == 'panasonic']
            ppts = [p for p in tp.get('points') or [] if p.get('src') in {s['id'] for s in psrc}]
            r = keymark_entries(m, groups, sid, cert, date, panasonic_tables(models[m]), fetched)
            if r is None:
                print(f'{m}: not in KEYMARK subtype {sid}')
                continue
            ksrc, kpts, n = r
            out[m] = (psrc + [ksrc], ppts + kpts, n)
    return out


# -------------------------------------------------------------------------------------------------------- report
def counts(models: dict | None = None) -> dict:
    """Per Series: Models, Panasonic points, KEYMARK points modulating / at the minimum load (per climate)."""
    HC = core.load_module('hardware_config')
    models = models or HC.load_models()
    by: dict = {}
    for code, m in sorted(models.items()):
        tp = m.get('table_points') or {}
        kinds = {s['id']: s['kind'] for s in tp.get('sources') or []}
        c = by.setdefault(m.get('series'), {'models': 0, 'panasonic': 0, 'keymark_modulating': 0, 'keymark_min_load': 0,
                                            'by_climate': {}})
        c['models'] += 1
        for p in tp.get('points') or []:
            if kinds.get(p['src']) == 'panasonic':
                c['panasonic'] += 1
            else:
                c['keymark_min_load' if p.get('min_load') else 'keymark_modulating'] += 1
                k = f"{p['climate']} {p['application']}"
                cc = c['by_climate'].setdefault(k, [0, 0])
                cc[1 if p.get('min_load') else 0] += 1
    return by


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--keymark-cache', help='regenerate the KEYMARK part from the CSVs in this cache (fetched if missing)')
    ap.add_argument('--models', default='', help='only these Model codes (comma separated)')
    ap.add_argument('--fetched', default=None, help='the date the CSVs were fetched (default: today)')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    if a.keymark_cache:
        res = generate_keymark(a.keymark_cache, set(a.models.split(',')) - {''} or None, a.fetched)
        for code, (srcs, pts, n) in sorted(res.items()):
            print(f'{code}: {n}')
            if a.write:
                write(code, srcs, pts)
    if a.check or not a.keymark_cache:
        for s, c in sorted(counts().items()):
            print(s, c)


if __name__ == '__main__':
    main()
