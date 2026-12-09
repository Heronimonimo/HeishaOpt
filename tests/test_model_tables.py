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
