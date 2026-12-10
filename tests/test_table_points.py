"""The table_points sections of the Model files (ADR-0006) and what reads them."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, table_points as TP, tables as T  # noqa: E402

HC = core.load_module('hardware_config')


def test_every_model_has_sourced_points():
    models = HC.load_models()
    assert HC.validate() == []
    for code, m in models.items():
        tp = m['table_points']
        kinds = [s['kind'] for s in tp['sources']]
        assert kinds.count('panasonic') == 1, code
        assert all(s['source'] for s in tp['sources']), code
        for p in tp['points']:
            if p.get('min_load'):
                assert 'lowest setting' in p['reason'] and p['heat_kw'] > 1.02 * p['load_kw'], (code, p)
            elif p.get('load_kw'):
                assert p['heat_kw'] <= 1.02 * p['load_kw'] + 1e-9, (code, p)


def test_keymark_points_keep_min_load():
    pts = T.keymark_points(['MDC05J3E5', 'WDG09LE5'])
    assert pts and all(p['src'].startswith('keymark') for p in pts)
    doc = HC.load_models()['MDC05J3E5']['table_points']
    km = [p for p in doc['points'] if p['src'].startswith('keymark')]
    mine = [p for p in pts if p['model'] == 'MDC05J3E5']
    assert len(mine) == len(km) and sum(p['min_load'] for p in mine) == sum(1 for p in km if p.get('min_load')) > 0
    assert {p['src'] for p in pts} >= {'keymark14825c3', 'keymark14825c2', 'keymark14825c1'}


def test_reference_tables_round_trip():
    R = core.load_module('reference_tables_data')
    t = R.TABLES['MDC05J3E5']
    assert t['water'] == [25, 35, 45, 55, 60] and t['cap'][0][4] is None and t['pin'][3][1] == 1400
    assert 'UDZ12KE5' in R.TABLES and set(R.SUPPLEMENT) == {'WXG09ME5', 'WXG12ME5'}


def test_render_parses_and_replaces():
    src, pts = TP.panasonic_entries('X', {'name': 'X', 'outdoor': [-7, 7], 'water': [35], 'cap': [[5000], [None]],
                                         'pin': [[2000], [None]]}, 'panasonic', 'a "manual"', 'service manual', True)
    text = 'model: "X"\nreference_points:\n  - a: 1\nown_fit: []\n'
    out = TP.replace_section(text, TP.render([src], pts))
    doc = core.load_module('config').parse(out)
    assert 'reference_points' not in doc and doc['own_fit'] == []
    assert doc['table_points']['points'] == [{'src': 'panasonic', 'outdoor_c': -7, 'water_c': 35, 'heat_kw': 5.0,
                                              'elec_kw': 2.0}]
    assert TP.replace_section(out, TP.render([src], pts)) == out
