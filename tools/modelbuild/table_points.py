"""The manufacturer table points (ADR-0011; formerly the Model files' `table_points`, ADR-0006): kept as public data
in tools/modelbuild/hw/data/, never in the Model files. hardware_config.load_models attaches them to each Model as
`table_points` ({sources, points}, every point with its source):

- `panasonic`: hw/data/panasonic/sources.yaml (per Model, one entry per document: id, document, reference_table,
  name, the table's axes, conditions, source) and hw/data/panasonic/<code>.csv (src, mode, outdoor_c, water_c,
  heat_kw, elec_kw; full load as printed, W / 1000; cooling rows mode = cooling, not fitted). The integration's
  reference table (reference_tables_data.TABLES) is the source marked `reference_table: true`.
- `keymark`: computed from the raw CSV export of the Model's subtype (hw/data/keymark, hw/keymark_data.py): the
  EN 14825 declared part-load points for all three climates and both applications, the EN 14511 rated points (kept
  once: where they equal the Panasonic table point they are noted in the source, ADR-0006 decision 5), and the declared
  powers with the compressor not running. Points where the unit cannot modulate down to the building load are marked
  `min_load: true` with the reason (Pdh > 1.02 x Prated·(Tj − 16)/(Tdesign − 16): steady at its lowest setting; COPd
  excludes cycling, EN 14825:2016, DTI test report 300-KLAB-17-039).

    python -m tools.modelbuild.table_points            # counts per Series
    tools/extract_capacity_tables.py, tools/extract_catalogue_tables.py write the Panasonic part (set_panasonic)
    python -m tools.modelbuild.keymark --refresh        refreshes the KEYMARK CSVs
"""
from __future__ import annotations

import argparse
import csv
import os
import re

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, 'hw', 'hardware', 'models')
PANASONIC = os.path.join(HERE, 'hw', 'data', 'panasonic')


def read(code: str) -> dict:
    return (core.load_module('hardware_config').load_model(code) or {}).get('table_points') or {}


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
    """The Panasonic tables of one Model as grids (hardware_config.panasonic_tables)."""
    return core.load_module('hardware_config').panasonic_tables(doc)


def _q(s) -> str:
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


def _list(xs) -> str:
    return '[' + ', '.join(str(x) for x in xs) + ']'


def render_source(code: str, s: dict) -> str:
    """One sources.yaml entry."""
    return (f'  - model: {_q(code)}\n    id: {_q(s["id"])}\n    document: {_q(s["document"])}\n'
            f'    reference_table: {"true" if s["reference_table"] else "false"}\n    name: {_q(s["name"])}\n'
            f'    outdoor_c: {_list(s["outdoor_c"])}\n    water_c: {_list(s["water_c"])}\n'
            f'    conditions: {_q(s["conditions"])}\n    source: {_q(s["source"])}\n')


def write_panasonic(code: str, sources: list[dict], points: list[dict], directory: str = PANASONIC) -> None:
    """Replace a Model's Panasonic sources (sources.yaml) and points (<code>.csv)."""
    path = os.path.join(directory, 'sources.yaml')
    text = open(path, encoding='utf-8').read()
    head, _, body = text.partition('sources:\n')
    entries = re.split(r'(?m)^(?=  - model: )', body)
    keep = [e for e in entries if e and not e.startswith(f'  - model: {_q(code)}\n')]
    new = keep + [render_source(code, s) for s in sources]
    new.sort(key=lambda e: re.match(r'  - model: "([^"]*)"', e).group(1))     # by Model; a Model's sources in order
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(head + 'sources:\n' + ''.join(new))
    with open(os.path.join(directory, f'{code}.csv'), 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['src', 'mode', 'outdoor_c', 'water_c', 'heat_kw', 'elec_kw'])
        for p in points:
            w.writerow([p['src'], p.get('mode', 'heating'), p['outdoor_c'], p['water_c'], p['heat_kw'], p['elec_kw']])


def set_panasonic(code: str, t: dict, source: str, document: str, reference_table: bool = True) -> bool:
    """Write one Panasonic table (source id 'panasonic') for a Model, its other Panasonic sources kept; False if there
    is no Model file."""
    if not os.path.exists(os.path.join(MODELS_DIR, f'{code}.yaml')):
        return False
    tp = read(code)
    srcs = [s for s in tp.get('sources') or [] if s.get('kind') == 'panasonic' and s.get('id') != 'panasonic']
    ids = {s['id'] for s in srcs}
    pts = [p for p in tp.get('points') or [] if p.get('src') in ids]
    s, p = panasonic_entries(code, t, 'panasonic', source, document, reference_table)
    write_panasonic(code, [s] + srcs, p + pts)
    return True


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
    argparse.ArgumentParser(description=__doc__.split('\n')[0]).parse_args(argv)
    for s, c in sorted(counts().items()):
        print(s, c)


if __name__ == '__main__':
    main()
