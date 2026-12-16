"""HP KEYMARK data per Model (ADR-0011): the raw CSV export of each Panasonic subtype is committed in
tools/modelbuild/hw/data/keymark/<subtype>.csv, mapped to its Models by subtypes.yaml there (certificate, date, fetch
date, exclusions, corrections). The declared points are computed from the CSVs when the hardware files load
(hw/keymark_data.py, hardware_config.load_models): nothing derived is stored. This module refreshes the CSVs.

    python -m tools.modelbuild.keymark --refresh [--subtypes 4130,7170]   fetch the CSVs again (one at a time) and
                                                                          set their fetch date in subtypes.yaml

After a refresh, `git diff tools/modelbuild/hw/data/keymark` shows what the scheme changed; the fits read the new
points from the next round on.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import time
import urllib.request

from . import core

KD = core.load_module('keymark_data')
DATA = KD.DATA
CSV_URL, SCHEDULE, DT_DESIGN, AUX_POWER = KD.CSV_URL, KD.SCHEDULE, KD.DT_DESIGN, KD.AUX_POWER
parse, aux_powers, _water = KD.parse, KD.aux_powers, KD._water
# subtype id: (certificate, certification date, the Models whose data are taken from it)
SUBTYPES = {s['subtype']: (s['certificate'], s['certified'], list(s['models'])) for s in KD.subtypes()['subtypes']}


def download(sid: int) -> bytes:
    req = urllib.request.Request(CSV_URL.format(sid=sid), headers={'User-Agent': 'HeishaOpt-modelbuild'})
    for attempt in range(4):                                 # retry politely (5, 20, 60 s)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if b'varName' not in data[:2000]:
                raise ValueError('not a KEYMARK CSV export')
            return data
        except Exception:
            if attempt == 3:
                raise
            time.sleep((5, 20, 60)[attempt])
    raise RuntimeError('unreachable')


def fetch(sid: int, cache: str) -> str:
    """A subtype's CSV text from a cache directory (<cache>/keymark/<sid>.csv), downloaded when missing."""
    path = os.path.join(cache, 'keymark', f'{sid}.csv')
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(download(sid))
        time.sleep(2.0)
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        return f.read()


def refresh(sids=None, today: str | None = None) -> list[int]:
    """Download the subtypes' CSVs into hw/data/keymark (one at a time) and set their fetch date; returns the failed."""
    today = today or dt.date.today().isoformat()
    path = os.path.join(DATA, 'subtypes.yaml')
    text = open(path, encoding='utf-8').read()
    failed = []
    for sid in sids or SUBTYPES:
        try:
            data = download(sid)
        except Exception as err:  # noqa: BLE001 - report and keep going
            print(f'KEYMARK {sid}: {type(err).__name__}: {err}', flush=True)
            failed.append(sid)
            continue
        with open(os.path.join(DATA, f'{sid}.csv'), 'wb') as f:
            f.write(data)
        text = re.sub(rf'(- subtype: {sid}\n(?:    .*\n)*?    fetched: )"[^"]*"', rf'\g<1>"{today}"', text)
        time.sleep(2.0)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    return failed


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Refresh the committed HP KEYMARK CSVs (hw/data/keymark)')
    ap.add_argument('--refresh', action='store_true', required=True)
    ap.add_argument('--subtypes', default='', help='only these subtype ids (comma separated)')
    a = ap.parse_args()
    bad = refresh([int(x) for x in a.subtypes.split(',') if x] or None)
    print(f'KEYMARK: {len(SUBTYPES) - len(bad)} refreshed, failed: {bad}')
    raise SystemExit(1 if bad else 0)
