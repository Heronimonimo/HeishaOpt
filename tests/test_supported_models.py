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
        assert r['level'] in ('gold', 'silver', 'bronze', 'unrated'), code


def test_three_levels_shipped():
    """The shipped mapping (10 Dec 2026): tables → Bronze, live data beats the tables → Silver, Silver + verified →
    Gold, no table → unrated; no fourth level."""
    rows = _rows()
    by = {}
    for r in rows.values():
        by.setdefault(r['series'], set()).add(r['level'])
    assert rows['MDC05J3E5']['level'] == 'gold' and rows['MDC05J3E5']['verified_by'] == 1
    assert rows['MDC05J3E5']['level_text'] == 'Gold' and rows['MDC05J3E5']['help'].endswith('support-levels.md#gold')
    for sk in ('J', 'TC', 'L'):
        assert by[sk] <= {'silver', 'gold'}, (sk, by[sk])
    assert rows['MDC07J3E5']['level'] == 'silver' and rows['MDC07J3E5']['gold_pending']
    assert by['M'] == {'bronze'}                                             # gate passed, but no qualifying units
    assert rows['MDC07H3E5']['level'] == 'bronze' and rows['MDC07H3E5']['table_fit_holdout_abs_pct'] is not None
    for code, r in rows.items():
        if r['series'] not in ('J', 'TC', 'L'):
            assert r['level'] == ('bronze' if r['coverage']['reference_table'] else 'unrated'), code
    assert set(support.LEVEL_TEXT) == {'gold', 'silver', 'bronze', 'unrated'}
    with open(os.path.join(support.ROOT, 'docs', support.LEVELS_DOC), encoding='utf-8') as f:
        anchors = {ln[3:].strip().lower().replace(' ', '-') for ln in f if ln.startswith('## ')}
    assert set(support.LEVEL_TEXT) <= anchors, anchors                       # docs/support-levels.md#<level> resolves


def test_no_table_is_unrated(monkeypatch):
    sup = dict(support.tables.SUPPLEMENT)
    sup.pop('WXG12ME8', None)
    monkeypatch.setattr(support.tables, 'SUPPLEMENT', sup)
    T = core.load_module('reference_tables_data').TABLES
    monkeypatch.setattr(support.core, 'load_module', lambda n, _l=support.core.load_module: (
        type('M', (), {'TABLES': {k: v for k, v in T.items() if k != 'WXG12ME8'}}) if n == 'reference_tables_data'
        else _l(n)))
    r = _rows()['WXG12ME8']
    assert r['level'] == 'unrated' and r['level_text'] == 'Unrated' and r['help'].endswith('#unrated')
    assert '**Unrated**' in support.to_markdown([r])


def _gate(monkeypatch, decision, winters=1):
    g = {'live_run': 'L', 'tables_run': 'T', 'series': {'M': {'decision': decision, 'reason': 'r', 'full_winters': winters,
                                                             'live': SC, 'tables': dict(SC, mape_pct=7.0)}}}
    monkeypatch.setattr(support.gate, 'load', lambda: g)
    HC = core.load_module('hardware_config')                 # the synthetic M cases: M shipped in the fitted model
    real = HC.load_fitted_model()
    monkeypatch.setattr(HC, 'load_fitted_model', lambda *a, **k: dict(real, series=sorted(set(real.get('series') or []) | {'M'})))


def _rows():
    return {x['model']: x for x in support.build()}


def test_silver_only_through_gate_units_and_winter(monkeypatch):
    reg = support.registry.load()
    promoted = [dict(u, status='in') if u['series'] == 'M' else u for u in reg]
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: promoted)
    monkeypatch.setattr(support.user_reports, 'per_model', lambda *a, **k: {})
    monkeypatch.setattr(support.gate, 'load', lambda: {})
    r = _rows()['WXG12ME8']
    assert r['level'] == 'bronze' and r['silver_pending'] == 'live data not gated yet'
    _gate(monkeypatch, 'tables')
    assert _rows()['WXG12ME8']['level'] == 'bronze'
    _gate(monkeypatch, 'live', winters=0)
    assert _rows()['WXG12ME8']['level'] == 'bronze' and 'full winter' in _rows()['WXG12ME8']['silver_pending']
    _gate(monkeypatch, 'live')
    r = _rows()['WXG12ME8']
    assert r['level'] == 'silver' and r['expected_mape_pct'] == 5.0 and r['gold_pending'] == 'no accepted user report yet'
    _gate(monkeypatch, 'gold')                                               # a gate.yaml from before 10 Dec: gold = live
    assert _rows()['WXG12ME8']['level'] == 'silver'
    _gate(monkeypatch, 'silver')                                             # ... and silver = tables
    assert _rows()['WXG12ME8']['level'] == 'bronze'
    _gate(monkeypatch, 'live')
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: reg)      # gate passed, but no qualifying units
    assert _rows()['WXG12ME8']['level'] == 'bronze'


def test_live_levels_need_the_shipped_fit(monkeypatch):
    # Silver / Gold (live data) without the Series in the fitted model is impossible: such a Model would run on its table
    HC = core.load_module('hardware_config')
    fm = HC.FittedModel()
    assert fm.ok, fm.problems
    for code, r in HC.load_support().items():
        if r['level'] in ('silver', 'gold'):
            assert r['in_fitted_model'], code
            assert fm.for_model(code) is not None, f'{code}: {r["level"]} but not in the fitted model'
    reg = support.registry.load()
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: [dict(u, status='in') if u['series'] == 'M' else u
                                                                    for u in reg])
    monkeypatch.setattr(support.user_reports, 'per_model', lambda *a, **k: {})
    _gate(monkeypatch, 'live')
    assert _rows()['WXG12ME8']['level'] == 'silver'
    real = HC.load_fitted_model()
    monkeypatch.setattr(HC, 'load_fitted_model', lambda *a, **k: dict(real, series=[s for s in real['series'] if s != 'M']))
    r = _rows()['WXG12ME8']
    assert r['level'] == 'bronze' and 'not shipped' in r['silver_pending']


def test_gold_and_badge(monkeypatch):
    reg = support.registry.load()
    monkeypatch.setattr(support.registry, 'load', lambda *a, **k: [dict(u, status='in') if u['series'] == 'M' else u
                                                                    for u in reg])
    _gate(monkeypatch, 'live')
    rep = {'model': 'WXG12ME8', 'accepted': True, 'source': 's', 'electricity_bias_pct': 1.0}
    monkeypatch.setattr(support.user_reports, 'load', lambda: [rep])
    r = _rows()['WXG12ME8']
    assert r['level'] == 'gold' and r['verified_by'] == 1 and r['gold_pending'] is None
    assert _rows()['WXG09ME8']['level'] == 'silver'                          # another Model: not verified by it
    monkeypatch.setattr(support.user_reports, 'load', lambda: [rep, dict(rep, electricity_bias_pct=25.0, source='t')])
    r = _rows()['WXG12ME8']                                                  # automatic demotion
    assert r['level'] == 'silver' and r['verified_by'] == 0 and 'electricity bias' in r['verification_note']


def test_bronze_with_reports_stays_bronze(monkeypatch):
    rep = {'model': 'WXG12ME8', 'accepted': True, 'source': 's', 'electricity_bias_pct': 1.0}
    monkeypatch.setattr(support.user_reports, 'load', lambda: [rep])
    r = _rows()['WXG12ME8']
    assert r['level'] == 'bronze' and r['verified_by'] == 1 and r['gold_pending'] is None
    assert 'verified by 1 user' in support.to_markdown([r])


def test_bronze_table_fit(monkeypatch):
    monkeypatch.setattr(support.table_fits, 'load', lambda: {'run': 'R', 'labels': {'H': {'job': 'HT-H-P', 'models': {
        'MDC07H3E5': {'holdout_abs_pct': 3.9, 'passed': True}, 'MDC09H3E5': {'holdout_abs_pct': 10.8, 'passed': False}}}}})
    rows = _rows()
    assert rows['MDC07H3E5']['level'] == 'bronze' and rows['MDC07H3E5']['gate'].startswith('table fit: 3.9')
    assert rows['MDC09H3E5']['level'] == 'bronze' and rows['MDC09H3E5']['gate'].startswith('table, not fitted')
    assert rows['MDC09H3E5']['table_fit_holdout_abs_pct'] == 10.8                   # kept as information


def test_user_report_from_issue():
    body = ('Hi\n```yaml\nheishaopt_model_report: 1\nmodel: "WH-MDC07J3E5"\nheishaopt_version: "0.29.0"\n'
            'heating_days: 40\nelectricity_mae_pct: 3.1\nelectricity_bias_pct: -0.5\nunit_heat_factor: 1.02\n'
            'frequency_limits:\n  - outdoor_c: 7\n    max_hz: 35\n```\n')
    r = user_reports.from_issue({'number': 12, 'body': body, 'labels': [{'name': 'model-report'}, {'name': 'accepted'}],
                                 'createdAt': '2026-12-20T10:00:00Z'})
    assert r['model'] == 'MDC07J3E5' and r['accepted'] and r['issue'] == 12 and 'unit_heat_factor' not in r   # no longer read
    assert r['frequency_limits'] == [{'outdoor_c': 7, 'max_hz': 35}]
    assert user_reports.from_issue({'number': 1, 'body': 'no block', 'labels': []}) is None
    back = core.load_module('config').parse(user_reports.to_yaml([r]))['reports'][0]
    assert back['electricity_bias_pct'] == -0.5 and back['frequency_limits'][0]['max_hz'] == 35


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


class _MonkeyPatch:
    """pytest's monkeypatch.setattr for the plain runner (the CI runs each test file with python3)."""

    def __init__(self):
        self._undo = []

    def setattr(self, obj, name, value):
        self._undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def undo(self):
        while self._undo:
            obj, name, old = self._undo.pop()
            setattr(obj, name, old)


if __name__ == '__main__':
    import inspect
    for _name, _fn in list(globals().items()):
        if _name.startswith('test_') and callable(_fn):
            _mp = _MonkeyPatch()
            try:
                _fn(_mp) if inspect.signature(_fn).parameters else _fn()
            finally:
                _mp.undo()
    print('supported models tests ok')
