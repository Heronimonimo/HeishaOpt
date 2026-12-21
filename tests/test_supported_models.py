"""docs/supported-models.md (tools/modelbuild/support_table.py): up to date, every HeishaMon Model once, the Models in
HeishaOpt's catalogue first (the Steerable ones first among them), a checkmark column each (11 Dec 2026: the support
levels are gone; ADR-0011: Supported and Steerable)."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from tools.modelbuild import core, support_table as ST  # noqa: E402

assert ST.main(['--check']) == 0, 'run: python -m tools.modelbuild.support_table --write'
rows = ST.rows()
cfg = core.load_module('config'); HC = core.load_module('hardware_config')
hm = cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml'))['models']
assert sorted(r['code'] for r in rows) == sorted({h['outdoor_code'] for h in hm}), 'one row per HeishaMon Model'
man = json.load(open(ST.MANIFEST, encoding='utf-8'))
# the shipped Models with a row (one row per HeishaMon Model; a Model HeishaMon does not list yet, recognised by its
# code through an alias, has none: MXC09H3E8, UD16HE5, UDZ03KE5, UXZ09KE5 in maps 2026.12.16-1)
supported = {e['code'] for e in man['maps']} & {r['code'] for r in rows}
first = [r['code'] for r in rows[:len(supported)]]
assert set(first) == supported and all(r['marks'][0] for r in rows[:len(supported)]), first
assert not any(r['marks'][0] for r in rows[len(supported):])
assert all(len(r['marks']) == len(ST.COLS) for r in rows)
for r in rows:                                           # a Model HeishaOpt supports has its frequency limits
    assert not r['marks'][0] or r['marks'][4], r['code']
# Steerable (ADR-0011): the manifest's state; today the J monobloc, the L (verified 16 Dec 2026) and the 5H (18 Dec 2026); listed first
steer = {e['code'] for e in man['maps'] if e.get('state') == 'steerable'}
assert steer == {'MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5', 'WDG05LE5', 'WDG07LE5', 'WDG09LE5', 'MDC05H3E5', 'UDZ05KE5'}, steer
assert [r['code'] for r in rows if r['marks'][1]] == [r['code'] for r in rows[:len(steer)]]
# the manifest is fresh: every entry but its map equals a fresh build from the hardware files (a Model file edit
# reaches the runtime only through the manifest; 20 Dec 2026: the J 9 kW step hand-patched into it)
import shutil, tempfile                                  # noqa: E402
from tools.modelbuild import map_manifest as MM          # noqa: E402
st = MM.stale()
assert not st, ('manifest.json is stale (' + '; '.join(f'{c}: {", ".join(d)}' for c, d in st.items())
                + '): python -m tools.modelbuild.map_manifest --refresh')
# --refresh keeps the maps and the source line, rewrites only what changed, refuses a Model not listed
tmp = tempfile.mkdtemp()
try:
    p = os.path.join(tmp, 'manifest.json'); shutil.copy(ST.MANIFEST, p)
    doc = json.load(open(p, encoding='utf-8'))
    doc['source'] = 'branch maps @ test'
    doc['maps'][0]['map']['size'] = 7; doc['maps'][0]['state'] = 'old'; doc['maps'][0]['pump'] = {'duty_floor': -1}
    MM._write(doc, p)
    assert MM.refresh(None, p) == {doc['maps'][0]['code']: ['state', 'pump']}
    new = json.load(open(p, encoding='utf-8'))
    assert new['source'] == 'branch maps @ test' and new['maps'][0]['map']['size'] == 7
    assert new['maps'][0]['state'] == man['maps'][0]['state'] and new['maps'][1:] == man['maps'][1:]
    assert open(p, encoding='utf-8').read() == open(ST.MANIFEST, encoding='utf-8').read().replace(
        man['source'], 'branch maps @ test').replace(f'"size": {man["maps"][0]["map"]["size"]},', '"size": 7,', 1)
    assert MM.refresh(None, p) == {}                     # up to date: nothing written
    try:
        MM.refresh(['NOPE1'], p); raise AssertionError('an unlisted code refreshed')
    except SystemExit as e:
        assert 'not in the manifest' in str(e)
finally:
    shutil.rmtree(tmp)
print("supported models table ok")
