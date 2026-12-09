"""Model build weather source: the forecast models' weather (Historical Forecast API) is cached apart and laid over
the month files' ERA5 values on load; ERA5 stays available with weather='era5'; no ERA5 value leaks into an hour
without forecast-model weather."""
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import oem_data as oem
from tools.modelbuild.studies import weather_compare as wc


def _write(path, doc):
    with gzip.open(path, 'wt') as f:
        json.dump(doc, f)


def _setup(tmp):
    sid, y, m = 999, 2025, 11
    t0 = 1761955200                       # 2025-11-01 00:00 UTC
    rows = {str(t0 + 60 * i): {'heatpump_elec': 500, 'wx_T': 5.0, 'wx_rh': 80, 'wx_wind': 10.0} for i in range(180)}
    _write(oem.month_path(str(tmp), sid, 60, y, m), rows)
    _write(oem.hf_path(str(tmp), sid, y, m), {str(t0): [4.0, 90, 12.0], str(t0 + 3600): [-1.0, 97, 8.0]})
    return sid, y, m, t0


def test_overlay_and_era5(tmp_path):
    sid, y, m, t0 = _setup(tmp_path)
    p = [oem.month_path(str(tmp_path), sid, 60, y, m)]
    hf = oem.load(p, weather='hist-forecast')
    assert hf[t0 + 60]['wx_T'] == 4.0 and hf[t0 + 3600 + 60]['wx_rh'] == 97
    assert hf[t0 + 7200 + 60]['wx_T'] is None            # no forecast-model hour: no ERA5 value leaks in
    era = oem.load(p, weather='era5')
    assert era[t0 + 60]['wx_T'] == 5.0 and era[t0 + 7200 + 60]['wx_T'] == 5.0


def test_cache_name_has_model():
    assert os.path.basename(oem.hf_path('/x', 1, 2025, 1)) == f'wx_hf_{oem.HF_MODEL}_1_2025-01.json.gz'
    assert oem.HF_MODEL == 'best_match'                   # as the integration's forecast call (openmeteo.py)


def test_compare(tmp_path):
    sid, y, m, t0 = _setup(tmp_path)
    r = wc.compare(sid, str(tmp_path), 60, [(y, m)])
    assert r['hours'] == 2
    assert r['all']['T_K'] == {'n': 2, 'mean': -3.5, 'rms': round((((-1) ** 2 + (-6) ** 2) / 2) ** 0.5, 2)}
    assert r['cold_below_0C']['T_K']['n'] == 1 and r['fog_rh_95']['rh_pct']['mean'] == 17.0


def test_month_without_weather_is_never_fitted(tmp_path):
    sid, y, m, t0 = _setup(tmp_path)
    os.remove(oem.hf_path(str(tmp_path), sid, y, m))
    p = [oem.month_path(str(tmp_path), sid, 60, y, m)]
    assert oem.missing_hf(p) == [f'{sid} {y:04d}-{m:02d}']
    try:
        oem.load(p, weather='hist-forecast')
        raise AssertionError('a month without its weather was loaded')
    except oem.MissingWeather:
        pass
    assert len(oem.load(p, weather='era5')) == 180     # ERA5 needs no extra file


def test_reason_has_no_url():
    import urllib.error
    r = oem._reason(urllib.error.URLError(TimeoutError('timed out')))
    assert r == 'URLError TimeoutError: timed out' and 'http' not in r


def test_offline_months_follow_data_from(tmp_path):
    for ym in [(2024, 11), (2025, 11)]:
        with gzip.open(oem.month_path(str(tmp_path), 1, 60, *ym), 'wt') as f:
            json.dump({}, f)
    old = oem.DATA_FROM
    try:
        assert len(oem.fetch(1, str(tmp_path), interval=60, offline=True)) == 2
        oem.DATA_FROM = '2025-10'
        assert [os.path.basename(p) for p in oem.fetch(1, str(tmp_path), interval=60, offline=True)] == \
            ['oem_1_60_2025-11.json.gz']
    finally:
        oem.DATA_FROM = old


if __name__ == '__main__':                                     # run as a script, like the rest of the suite
    import pathlib, tempfile
    for _n, _f in sorted(globals().items()):
        if _n.startswith('test_') and callable(_f):
            _f(pathlib.Path(tempfile.mkdtemp())) if _f.__code__.co_argcount else _f()
    print('weather source tests ok')
