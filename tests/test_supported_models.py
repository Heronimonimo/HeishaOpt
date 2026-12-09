"""Support levels per Model (tools/modelbuild/support.py): generated files up to date, readable by the integration,
and a Model's level follows the unit registry."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, support  # noqa: E402


def test_generated_files_up_to_date():
    assert support.main(['--check']) == 0, 'run: python -m tools.modelbuild.support --write'


def test_integration_reads_support():
    HC = core.load_module('hardware_config')
    sup = HC.load_support()
    assert set(sup) == set(HC.load_models())
    assert 159 in sup['MDC07J3E5']['own_units'] and sup['MDC07J3E5']['series'] == 'J'
    for code, r in sup.items():
        assert r['level'] in ('live', 'tables', 'none'), code


def test_level_only_through_the_gate(monkeypatch):
    reg = support.registry.load()
    promoted = [dict(u, status='in') if u['series'] == 'M' else u for u in reg]
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: promoted)
    monkeypatch.setattr(support.gate, 'load', lambda: {})
    rows = {r['model']: r for r in support.build()}
    assert rows['WXG12ME8']['level'] == 'tables' and rows['WXG12ME8']['gate'] == 'live data not gated yet'
    sc = {'units': [1461], 'mape_pct': 5.0, 'bias_pct': 1.0, 'cold_mape_pct': 6.0, 'cold_n': 40}
    for dec in ('tables', 'live'):
        g = {'live_run': 'L', 'tables_run': 'T', 'series': {'M': {'decision': dec, 'reason': 'r', 'live': sc,
                                                                    'tables': dict(sc, mape_pct=7.0)}}}
        monkeypatch.setattr(support.gate, 'load', lambda g=g: g)
        r = {x['model']: x for x in support.build()}['WXG12ME8']
        assert r['level'] == dec and r['expected_mape_pct'] == (5.0 if dec == 'live' else 7.0)
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: reg)      # gate passed, but no qualifying units
    assert {x['model']: x for x in support.build()}['WXG12ME8']['level'] == 'tables'
