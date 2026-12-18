"""The EN 14511 rated points the fit uses (cycle_model.model.rated_values / load_points): read from the loaded Model's KEYMARK
source (hw/keymark_data.py, from the CSV), not from the Model file's text. Since ADR-0011 moved the table points out
of the Model files, a regex on the file found nothing: no nominal capacity, no rated Panasonic cells, no Panasonic
cell pinned at the maximum and every KEYMARK point's return at outlet - 5 K. Frozen per Model of J, L and K with
R0's options, as load_points gave them before that move (0ea501f^). Needs CoolProp, as the model build."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.modelbuild.cycle_model import model as SM          # noqa: E402
from tools.modelbuild.unit_pages import data as D        # noqa: E402

# Model: (R0 set, nominal kW, {water: (rated heat, rated elec)}, points, rated cells, pinned at the maximum,
#         KEYMARK kmod returns at A-7/W34 and A2/W30)
FROZEN = {
    'MDC07J3E5': ('J', 7.0, {35: (7.0, 1.47), 55: (7.0, 2.48)}, 51, [(7.0, 35.0), (7.0, 55.0)], 0, (30.214286, 27.714286)),
    'WDG07LE5': ('L', 7.0, None, 60, [(7.0, 35.0), (7.0, 55.0)], 0, (29.571429, 27.285714)),
    'UDZ05KE5': ('K', 5.0, None, 46, [(7.0, 35.0), (7.0, 55.0)], 1, (29.59, 27.36)),   # 9 pinned until its maximum was verified (18 Dec 2026)
}

for code, (series, nominal, rated, n, cells, pinned, trets) in FROZEN.items():
    qr, rv = SM.rated_values(code)
    assert qr == nominal, (code, qr)
    assert set(rv) == {35, 55}, (code, rv)
    if rated:
        assert rv == rated, (code, rv)
    path = os.path.join(ROOT, 'tools', 'modelbuild', 'rounds', 'R0', 'params', f'{series}.json')
    sdoc = json.load(open(path, encoding='utf-8'))
    saved = dict(SM.OPT)
    try:
        SM.apply_series(SM.series_of(sdoc['models']))
        SM.OPT.clear()
        SM.OPT.update(D._score_opt(sdoc))
        pts = [x for x in SM.load_points(sdoc['models']) if x['model'] == code]
    finally:
        SM.OPT.clear()
        SM.OPT.update(saved)
    assert len(pts) == n, (code, len(pts))
    assert all(x['nominal'] == nominal for x in pts), code
    assert sorted((x['ta'], x['tw']) for x in pts if x.get('rated')) == cells, code
    assert sum(x['src'] == 'kmax' for x in pts) == pinned, code
    km = {(x['ta'], x['tw']): x['tret'] for x in pts if x['src'] == 'kmod'}
    assert (round(km[(-7.0, 34.0)], 6), round(km[(2.0, 30.0)], 6)) == trets, (code, km[(-7.0, 34.0)], km[(2.0, 30.0)])
    assert any(abs((x['tw'] - x['tret']) - 5.0) > 0.01 for x in pts if x['src'] == 'kmod'), code   # not all outlet - 5 K

print(f'rated values ok ({", ".join(FROZEN)})')
