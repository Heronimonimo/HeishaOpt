"""docs/supported-models.md (tools/modelbuild/support_table.py): up to date, every Model of HeishaMon or the catalogue once, the Models in
HeishaOpt's catalogue first (the Steerable ones first among them), a checkmark column each (11 Dec 2026: the support
levels are gone; ADR-0011: Supported and Steerable)."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from tools.modelbuild import core, support_table as ST  # noqa: E402

assert ST.main(['--check']) == 0, 'run: python -m tools.modelbuild.support_table --write'
rows = ST.rows()
cfg = core.load_module('config'); HC = core.load_module('hardware_config')
hm = cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml'))['models']
man = json.load(open(ST.CATALOGUE, encoding='utf-8'))
assert sorted(r['code'] for r in rows) == sorted({h['outdoor_code'] for h in hm} | {e['code'] for e in man['models']}), (
    'one row per Model of HeishaMon or the catalogue')
# the catalogue's Models, and one that runs as its twin (an alias: the MXC09H3E5 as the MXC09H3E8)
supported = {e['code'] for e in man['models']} | ({r['code'] for r in rows} & set(HC.alias_owner()))
assert "MXC09H3E5" in supported
first = [r['code'] for r in rows[:len(supported)]]
assert set(first) == supported and all(r['marks'][0] for r in rows[:len(supported)]), first
assert not any(r['marks'][0] for r in rows[len(supported):])
assert all(len(r['marks']) == len(ST.COLS) for r in rows)
for r in rows:                                           # a Model HeishaOpt supports has its frequency limits
    assert not r['marks'][0] or r['marks'][4], r['code']
# Steerable (ADR-0011): the catalogue's state; today the J monobloc, the L (verified 16 Dec 2026) and the 5H (18 Dec 2026); listed first
steer = {e['code'] for e in man['models'] if e.get('state') == 'steerable'}
assert steer == {'MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5', 'WDG05LE5', 'WDG07LE5', 'WDG09LE5', 'MDC05H3E5', 'MDC07H3E5', 'UDZ05KE5',
                 'UD05JE5', 'UD07HE5', 'UD09JE5', 'UDZ07KE5', 'UDZ09KE5', 'UDZ09KE8'}, steer
assert [r['code'] for r in rows if r['marks'][1]] == [r['code'] for r in rows[:len(steer)]]
# the catalogue is fresh: every entry equals a fresh build from the hardware files (a Model file edit
# reaches the runtime only through the catalogue; 20 Dec 2026: the J 9 kW step hand-patched into it)
import shutil, tempfile                                  # noqa: E402
from tools.modelbuild import catalogue as CAT          # noqa: E402
st = CAT.stale()
assert not st, ('catalogue.json is stale (' + '; '.join(f'{c}: {", ".join(d)}' for c, d in st.items())
                + '): python -m tools.modelbuild.catalogue --refresh')
# --refresh rewrites only what changed and refuses a Model not listed; --add supports one more
tmp = tempfile.mkdtemp()
try:
    p = os.path.join(tmp, 'catalogue.json'); shutil.copy(ST.CATALOGUE, p)
    doc = json.load(open(p, encoding='utf-8'))
    first, last = doc['models'][0]['code'], doc['models'][-1]['code']
    doc['models'][0].update(state='old', pump={'duty_floor': -1}); doc['models'].pop()
    CAT._write(doc, p)
    assert CAT.refresh(None, path=p) == {first: ['state', 'pump']}
    assert list(CAT.refresh([first], add=[last], path=p)) == [last]
    assert open(p, encoding='utf-8').read() == open(ST.CATALOGUE, encoding='utf-8').read()
    assert CAT.refresh(None, path=p) == {}                # up to date: nothing written
    try:
        CAT.refresh(['NOPE1'], path=p); raise AssertionError('an unlisted code refreshed')
    except SystemExit as e:
        assert 'not in the catalogue' in str(e)
finally:
    shutil.rmtree(tmp)
print("supported models table ok")
