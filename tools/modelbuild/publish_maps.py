"""Publish built Unit maps into a checkout of the orphan branch `maps`: the step between a model-build run and the
integration's maps/manifest.json (map_manifest.py), done by the model-build workflow's publish mode or by hand.

    python -m tools.modelbuild.publish_maps --artifacts <dir> --maps <maps checkout> [--note "..."] [--run <id>]

  --artifacts   a directory with the run's artifacts (searched recursively for <code>-<version>.map.gz)
  --maps        a checkout of the `maps` branch; changed in place, not committed
  --force       replace an already published map version whose bytes differ (normally: a new version)

Per map: the file goes to <Series>/<code>-<version>.map.gz (the Model's older files there are removed: installs keep
working, their URLs are pinned to an older commit of the branch), its entry in the branch's index.json (the maps
index: the branch's own list of its maps, not the integration's manifest) is replaced (from the map's own header: name, Model, Series, version, size, SHA-256, points, build time, source, interpolation error), and
README.md gets a row for a new map version. All maps of one publish share one map version. A map whose header
frequency limits differ from its Model file's (the one source, ADR-0010) is refused: nothing is published. Prints a JSON summary
(version, codes, commit message) for the workflow."""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys

from . import core

INDEX = 'index.json'            # the maps index on the maps branch
OLD_INDEX = 'manifest.json'     # its name before 14 Dec 2026: renamed by the next publish


def _parse(path: str) -> tuple[dict, bytes]:
    with open(path, 'rb') as f:
        data = f.read()
    head, _ = core.load_module('models.map_file').parse(data)
    return head, data


def collect(artifacts: str) -> list[tuple[dict, bytes, str]]:
    """Every map file below the artifacts directory: (header, bytes, file name); one map per Model."""
    out, seen = [], {}
    for fn in sorted(glob.glob(os.path.join(artifacts, '**', '*.map.gz'), recursive=True)):
        head, data = _parse(fn)
        code = head['code']
        if code in seen:
            raise SystemExit(f'{code}: two maps in the artifacts ({seen[code]}, {fn})')
        seen[code] = fn
        out.append((head, data, os.path.basename(fn)))
    if not out:
        raise SystemExit(f'no *.map.gz below {artifacts}')
    versions = {h['map_version'] for h, _, _ in out}
    if len(versions) != 1:
        raise SystemExit(f'more than one map version in one publish: {sorted(versions)}')
    return out


def entry(head: dict, data: bytes, path: str) -> dict:
    return {'name': head.get('name'), 'model': head.get('model'), 'code': head['code'], 'series': head.get('series'),
            'map_version': head['map_version'], 'path': path, 'size': len(data),
            'sha256': hashlib.sha256(data).hexdigest(), 'points': head.get('points'),
            'built_at': head.get('built_at'), 'source': head.get('source'),
            'interpolation_error_pct': head.get('interpolation_error_pct')}


def readme_row(version: str, maps: list[dict], note: str, run: str | None) -> str:
    codes = ', '.join(e['code'] for e in maps)
    src = (maps[0].get('source') or {}).get('params')
    where = f"{codes}{', ' + os.path.basename(src) if src else ''}{f', run {run}' if run else ''}"
    return f'| {version} | {where} | {note or ""} |'


def frequency_mismatch(found: list, hardware: str = core.HARDWARE) -> list[str]:
    """The maps whose header frequency limits differ from their sources (or that have no Model file): every limit with
    its origin as limits.header gives it now, so a verified value is checked against the Model file, a proposed one
    against the Frequency log and a fitted one against the round its origin names (ADR-0011 decision 12)."""
    from . import limits as LIM
    LIM.clear_cache()
    off = []
    for head, _data, name in found:
        path = os.path.join(hardware, 'models', f"{head.get('code')}.yaml")
        if not os.path.exists(path):
            off.append(f'{name}: no Model file')
            continue
        want = LIM.header(head.get('code'), LIM.round_of_header(head), hardware)
        bad = [k for k, v in want.items() if head.get(k) != v]
        if bad:
            off.append(f"{name}: {', '.join(bad)}")
    return off


def publish(artifacts: str, maps_dir: str, note: str = '', run: str | None = None, force: bool = False,
            hardware: str = core.HARDWARE) -> dict:
    found = collect(artifacts)
    off = frequency_mismatch(found, hardware)
    if off:
        raise SystemExit('the frequency limits differ from their sources (Model file, Frequency log, round; '
                         'ADR-0011): '
                         + '; '.join(off) + ': rebuild these maps')
    version = found[0][0]['map_version']
    man_path, old_path = os.path.join(maps_dir, INDEX), os.path.join(maps_dir, OLD_INDEX)
    if not os.path.exists(man_path) and os.path.exists(old_path):
        os.replace(old_path, man_path)                         # the index under its old name: renamed once
    man = {'format': 1, 'maps': []}                            # the index's own format (not the maps')
    if os.path.exists(man_path):
        with open(man_path, encoding='utf-8') as f:
            man = json.load(f)
    had = {(e.get('code'), e.get('map_version')): e.get('sha256') for e in man.get('maps') or []}
    clash = [h['code'] for h, data, _ in found if had.get((h['code'], version)) not in (None, hashlib.sha256(data).hexdigest())]
    if clash and not force:
        raise SystemExit(f"map version {version} is already published for {', '.join(clash)} with other bytes: "
                         "give the round a new maps.version (or --force)")
    new = []
    for head, data, name in found:
        series, code = head.get('series') or 'unknown', head['code']
        d = os.path.join(maps_dir, series)
        os.makedirs(d, exist_ok=True)
        for old in glob.glob(os.path.join(d, f'{code}-*.map.gz')):
            if os.path.basename(old) != name:
                os.remove(old)                                  # an older version of this Model
        with open(os.path.join(d, name), 'wb') as f:
            f.write(data)
        new.append(entry(head, data, f'{series}/{name}'))
    codes = {e['code'] for e in new}
    man['maps'] = sorted([e for e in man.get('maps') or [] if e.get('code') not in codes] + new,
                         key=lambda e: (str(e.get('series') or ''), e['code']))
    with open(man_path, 'w', encoding='utf-8') as f:
        json.dump(man, f, indent=1, ensure_ascii=False)
        f.write('\n')
    rd = os.path.join(maps_dir, 'README.md')
    if os.path.exists(rd):
        with open(rd, encoding='utf-8') as f:
            text = f.read()
        text = text.replace(f'- `{OLD_INDEX}`: per map', f'- `{INDEX}`: per map').replace(
            'tools/modelbuild/studies/build_maps.py', 'tools/modelbuild/build_maps.py')
        if not re.search(rf'^\| {re.escape(version)} \|', text, re.M):
            text = text.rstrip('\n') + '\n' + readme_row(version, new, note, run) + '\n'
        with open(rd, 'w', encoding='utf-8') as f:
            f.write(text)
    msg = f"Unit maps {version}: {', '.join(sorted(codes))}" + (f' ({note})' if note else '') + (f', run {run}' if run else '')
    return {'version': version, 'codes': sorted(codes), 'message': msg}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--artifacts', required=True)
    ap.add_argument('--maps', required=True)
    ap.add_argument('--note', default='')
    ap.add_argument('--run')
    ap.add_argument('--force', action='store_true', help='replace a published map version with other bytes')
    a = ap.parse_args(argv)
    print(json.dumps(publish(a.artifacts, a.maps, a.note, a.run, a.force)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
