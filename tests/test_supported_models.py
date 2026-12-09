"""Support levels per Model (tools/modelbuild/support.py): generated files up to date, readable by the integration,
and the levels follow the registry, the gate, the table fits and the user reports."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, support, table_fits, user_reports  # noqa: E402

SC = {'units': [1461], 'mape_pct': 5.0, 'bias_pct': 1.0, 'cold_mape_pct': 6.0, 'cold_n': 40}


def test_generated_files_up_to_date():
    assert support.main(['--check']) == 0, 'run: python -m tools.modelbuild.support --write'


def test_integration_reads_support():
    HC = core.load_module('hardware_config')
    sup = HC.load_support()
    assert set(sup) == set(HC.load_models())
    assert 159 in sup['MDC07J3E5']['own_units'] and sup['MDC07J3E5']['series'] == 'J'
    for code, r in sup.items():
        assert r['level'] in ('bronze', 'silver', 'gold', 'platinum'), code


def _gate(monkeypatch, decision, winters=1):
    g = {'live_run': 'L', 'tables_run': 'T', 'series': {'M': {'decision': decision, 'reason': 'r', 'full_winters': winters,
                                                             'live': SC, 'tables': dict(SC, mape_pct=7.0)}}}
    monkeypatch.setattr(support.gate, 'load', lambda: g)


def _rows():
    return {x['model']: x for x in support.build()}


def test_gold_only_through_gate_units_and_winter(monkeypatch):
    reg = support.registry.load()
    promoted = [dict(u, status='in') if u['series'] == 'M' else u for u in reg]
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: promoted)
    monkeypatch.setattr(support.user_reports, 'per_model', lambda *a, **k: {})
    monkeypatch.setattr(support.gate, 'load', lambda: {})
    r = _rows()['WXG12ME8']
    assert r['level'] == 'silver' and r['gold_pending'] == 'live data not gated yet'
    _gate(monkeypatch, 'silver')
    assert _rows()['WXG12ME8']['level'] == 'silver'
    _gate(monkeypatch, 'gold', winters=0)
    assert _rows()['WXG12ME8']['level'] == 'silver' and 'full winter' in _rows()['WXG12ME8']['gold_pending']
    _gate(monkeypatch, 'gold')
    r = _rows()['WXG12ME8']
    assert r['level'] == 'gold' and r['expected_mape_pct'] == 5.0
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: reg)      # gate passed, but no qualifying units
    assert _rows()['WXG12ME8']['level'] == 'silver'


def test_platinum_and_badge(monkeypatch):
    reg = support.registry.load()
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: [dict(u, status='in') if u['series'] == 'M' else u
                                                                    for u in reg])
    _gate(monkeypatch, 'gold')
    rep = {'model': 'WXG12ME8', 'accepted': True, 'source': 's', 'electricity_bias_pct': 1.0}
    monkeypatch.setattr(support.user_reports, 'load', lambda: [rep])
    r = _rows()['WXG12ME8']
    assert r['level'] == 'platinum' and r['verified_by'] == 1
    assert _rows()['WXG09ME8']['level'] == 'gold'                            # another Model: not verified by it
    monkeypatch.setattr(support.user_reports, 'load', lambda: [rep, dict(rep, unit_heat_factor=1.2, source='t')])
    r = _rows()['WXG12ME8']
    assert r['level'] == 'gold' and r['verified_by'] == 0 and 'unit heat factor' in r['verification_note']


def test_silver_table_fit_and_bronze(monkeypatch):
    monkeypatch.setattr(support.table_fits, 'load', lambda: {'run': 'R', 'labels': {'H': {'job': 'HT-H-P', 'models': {
        'MDC07H3E5': {'holdout_abs_pct': 3.9, 'passed': True}, 'MDC09H3E5': {'holdout_abs_pct': 10.8, 'passed': False}}}}})
    rows = _rows()
    assert rows['MDC07H3E5']['level'] == 'silver' and rows['MDC07H3E5']['gate'].startswith('table fit: 3.9')
    assert rows['MDC09H3E5']['level'] == 'silver' and rows['MDC09H3E5']['gate'].startswith('table, not fitted')


def test_user_report_from_issue():
    body = ('Hi\n```yaml\nheishaopt_model_report: 1\nmodel: "WH-MDC07J3E5"\nheishaopt_version: "0.29.0"\n'
            'heating_days: 40\nelectricity_mae_pct: 3.1\nelectricity_bias_pct: -0.5\nunit_heat_factor: 1.02\n'
            'frequency_limits:\n  - outdoor_c: 7\n    max_hz: 35\n```\n')
    r = user_reports.from_issue({'number': 12, 'body': body, 'labels': [{'name': 'model-report'}, {'name': 'accepted'}],
                                 'createdAt': '2026-12-20T10:00:00Z'})
    assert r['model'] == 'MDC07J3E5' and r['accepted'] and r['issue'] == 12 and r['unit_heat_factor'] == 1.02
    assert r['frequency_limits'] == [{'outdoor_c': 7, 'max_hz': 35}]
    assert user_reports.from_issue({'number': 1, 'body': 'no block', 'labels': []}) is None
    back = core.load_module('config').parse(user_reports.to_yaml([r]))['reports'][0]
    assert back['unit_heat_factor'] == 1.02 and back['frequency_limits'][0]['max_hz'] == 35


def test_table_fits_evaluate():
    doc = {'label': 'H', 'stage': 'tables', 'tables_fitted': ['panasonic'], 'params': {},
           'table_scores_holdout': {'MDC07H3E5': {'abs_pct': 3.9, 'n': 7, 'unsolved': 0},
                                    'MDC09H3E5': {'abs_pct': 10.8, 'n': 7, 'unsolved': 0}},
           'table_scores_fitted': {}}
    res = table_fits.evaluate(table_fits.choose({'HT-H-P': doc}, {}), 'R', 5.0)
    m = res['labels']['H']['models']
    assert m['MDC07H3E5']['passed'] and not m['MDC09H3E5']['passed']
    back = core.load_module('config').parse(table_fits.to_yaml(res))
    assert back['labels']['H']['models']['MDC07H3E5']['passed'] is True
