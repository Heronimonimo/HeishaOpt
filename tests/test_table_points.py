"""The table_points sections of the Model files (ADR-0006) and what reads them."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, table_points as TP  # noqa: E402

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


def test_panasonic_table_as_a_grid():
    t = HC.panasonic_tables(HC.load_model('MDC05J3E5'))[0]
    assert t['water'] == [25, 35, 45, 55, 60] and t['cap'][0][4] is None and t['pin'][3][1] == 1400
    # tables without a Model file yet are kept with the others
    assert HC._panasonic_points(os.path.dirname(TP.PANASONIC), 'UDZ12KE5')


def test_points_are_public_data_not_in_model_files():
    raw = HC.load_model_files()
    assert not any(k in m for m in raw.values() for k in ('table_points', 'keymark_exclusions', 'keymark_corrections'))
    m = HC.load_models()
    assert m['MDC09J3E5']['keymark_exclusions'][0]['application'] == 'W55'          # subtypes.yaml exclusions
    assert m['MDC05J3E5']['keymark_corrections']['points'][0]['cop'] == 2.46         # subtypes.yaml corrections
    km = [s for s in m['MDC05J3E5']['table_points']['sources'] if s['kind'] == 'keymark'][0]
    assert km['subtype'] == 4130 and km['fetched'] and km['p_sb_w'] > 0


def test_panasonic_writer_round_trips(tmp_path=None):
    import shutil, tempfile
    d = tempfile.mkdtemp()
    try:
        for n in ('sources.yaml', 'MDC05J3E5.csv'):
            shutil.copy(os.path.join(TP.PANASONIC, n), d)
        tp = TP.read('MDC05J3E5')
        srcs = [s for s in tp['sources'] if s['kind'] == 'panasonic']
        pts = [p for p in tp['points'] if p['src'] in {s['id'] for s in srcs}]
        TP.write_panasonic('MDC05J3E5', srcs, pts, d)
        for n in ('sources.yaml', 'MDC05J3E5.csv'):
            assert open(os.path.join(d, n), encoding='utf-8').read() == open(os.path.join(TP.PANASONIC, n), encoding='utf-8').read(), n
    finally:
        shutil.rmtree(d)


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f()
    print('table points ok')
