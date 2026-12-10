"""The manufacturer table points for the model build (tools/modelbuild/tables.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, tables as T  # noqa: E402


def test_points_every_fitted_model():
    pts = T.panasonic_points(['MDC05J3E5', 'MXC12J9E8', 'WDG09LE5', 'WXG09ME5', 'WXG09ME8', 'WXG12ME5', 'WXG16ME8'])
    have = {p['model'] for p in pts}
    assert have == {'MDC05J3E5', 'MXC12J9E8', 'WDG09LE5', 'WXG09ME5', 'WXG09ME8', 'WXG12ME5', 'WXG16ME8'}
    for p in pts:
        assert p['out'] <= T.HEAT_MAX_OUT and p['ret'] == p['water'] - 5.0 and p['cap'] > 0 and p['pin'] > 0
        assert p['hw'] == p['model']


def test_supplement_shapes():
    for name, t in T.SUPPLEMENT.items():
        assert len(t['cap']) == len(t['outdoor']) == len(t['pin']), name
        assert all(len(r) == len(t['water']) for r in t['cap'] + t['pin']), name
        assert t['source']


def test_score_runs():
    RF = core.load()[0]
    core.load_module('hardware_config').register_all()
    pts = T.panasonic_points(['MDC07J3E5'])
    s = T.score(RF, RF.defaults(), pts, lambda hw: RF.SERIES_OF.get(hw, hw))
    assert s['J']['n'] + s['J']['unreached'] == len(pts) and s['J']['abs_pct'] is not None


def test_keymark_parse_and_points():
    from tools.modelbuild import keymark as K
    rows = ['"modelID","varName","value","temperature","climate","indoorUnittype","info","hpType"',
            '"1","title","WH-MDC05J3E5","0","0","0","1","0"',
            '"1","EN14511_2_001","5.00","4","10","0","2","0"', '"1","EN14511_2_002","0.99","4","10","0","2","0"',
            '"1","EN14825_002","5.00","4","3","0","2","0"', '"1","EN14825_008","4.40","4","3","0","2","0"',
            '"1","EN14825_009","2.76","4","3","0","2","0"', '"1","EN14825_014","3.0","4","3","0","2","0"',
            '"1","EN14825_015","8.0","4","3","0","2","0"',
            '"2","title","WH-MDC05J3E5 + PAW-TD20C1E5","0","0","0","1","0"']
    pts = K.model_points(K.parse('\n'.join(rows)), 'MDC05J3E5')
    assert [p['src'] for p in pts] == ['keymark14511', 'keymark14825c3']   # +12 °C left out
    a7, m7 = pts
    assert a7['out'] == 7.0 and a7['water'] == 35.0 and abs(a7['pin'] - 0.99) < 1e-9
    assert m7['out'] == -7.0 and m7['water'] == 34.0 and abs(m7['pin'] - 4.4 / 2.76) < 1e-9
    assert abs(m7['ret'] - (34.0 - 4.4 / 5.0 * 5.0)) < 0.01           # the A7 rating point's flow (ΔT 5 K)
    assert K._water(2, 5, -18.5) == 52.0


def test_rating_humidity_and_integration_defrost():
    """Table points carry the rating humidity (wet bulb 1 K below the dry bulb) and the integration's own defrost kW
    there (defrost_plan); the live fit's table points (cycle_fit.table_points) carry neither."""
    from tools.modelbuild import cycle_fit
    DP = core.load_module('defrost_plan')
    assert 83.0 < T.rating_rh(2.0) < 84.5 and 86.0 < T.rating_rh(7.0) < 87.5 and 70 < T.rating_rh(-7.0) < 78
    assert T.defrost_series('MDC07J3E5') == 'J' and T.defrost_series('MDC07H3E5') == 'J'
    assert T.defrost_series('MXC16H9E8') == 'TC' and T.defrost_series('WDG09LE5') == 'L'
    pts = {(p['out'], p['water']): p for p in T.panasonic_points(['MDC07J3E5'])}
    a2, a7 = pts[(2.0, 35.0)], pts[(7.0, 35.0)]
    assert abs(a2['defrost_kw'] - DP.kwh_per_run_hour('J', 2.0, a2['rh'])[0]) < 1e-3 and a2['defrost_kw'] > 0.05
    assert a7['defrost_kw'] < a2['defrost_kw'] / 5
    RF = core.load()[0]
    p = RF.defaults()
    e = T.residual_pct(RF, p, a2)
    e0 = T.residual_pct(RF, p, {**a2, 'defrost_kw': 0.0})
    assert abs((e - e0) / 100 * a2['pin'] - a2['defrost_kw']) < 1e-6      # added in kW, nothing else
    assert all('defrost_kw' not in x and 'rh' not in x for x in cycle_fit.table_points(('MDC07J3E5',), warm_only=False))
