"""The selection gate between the live-data and the table-data model (tools/modelbuild/gate.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from tools.modelbuild import core, gate as G  # noqa: E402

TH = {'mape_gain_min': 0.3, 'cold_margin': 1.0, 'cold_below_c': -2.0, 'cold_min_rows': 30}


def _doc(mape, cold, n_cold=50, units=(607, 159, 354)):
    return {'validation_pooled': {str(u): {'mape_pct': mape, 'mean_pct': 0.5, 'n': 900,
                                           'by_out_mean': {'-7..-2': [1.0, cold, n_cold], '2..7': [0.0, mape, 500]}}
                                  for u in units}}


def test_live_ships_only_when_better():
    d, why = G.decide({'mape_pct': 3.0, 'cold_mape_pct': 4.0, 'cold_n': 100},
                      {'mape_pct': 3.2, 'cold_mape_pct': 4.0, 'cold_n': 100}, TH)
    assert d == 'silver' and 'not better' in why                     # gain 0.2 < 0.3
    d, why = G.decide({'mape_pct': 3.0, 'cold_mape_pct': 6.5, 'cold_n': 100},
                      {'mape_pct': 5.0, 'cold_mape_pct': 5.0, 'cold_n': 100}, TH)
    assert d == 'silver' and 'worse below' in why                    # cold 1.5 points worse
    d, why = G.decide({'mape_pct': 3.0, 'cold_mape_pct': 5.5, 'cold_n': 100},
                      {'mape_pct': 5.0, 'cold_mape_pct': 5.0, 'cold_n': 100}, TH)
    assert d == 'gold' and 'beats' in why
    d, why = G.decide({'mape_pct': 3.0, 'cold_mape_pct': 9.0, 'cold_n': 5},
                      {'mape_pct': 5.0, 'cold_mape_pct': 5.0, 'cold_n': 5}, TH)
    assert d == 'gold' and 'not testable' in why


def test_run_and_yaml_roundtrip():
    res = G.run(_doc(3.0, 4.0), _doc(5.0, 4.5), 'L', 'T', TH)
    assert res['series']['J']['decision'] == 'gold' and res['series']['TC']['decision'] == 'gold'
    assert res['series']['J']['live']['units'] == [159, 607]
    doc = core.load_module('config').parse(G.to_yaml(res))
    assert doc['series']['J']['decision'] == 'gold' and doc['units']['u354']['tables']['mape_pct'] == 5.0


def test_only_common_test_units():
    res = G.run(_doc(3.0, 4.0, units=(607, 159)), _doc(5.0, 4.5, units=(607,)), 'L', 'T', TH)
    assert res['series']['J']['live']['units'] == [607]


def test_full_winters():
    assert G.full_winters('2024-10-01', '2026-12-08') == 2
    assert G.full_winters('2025-11-01', '2026-12-08') == 0
    assert G.full_winters(None, '2026-01-01') is None
