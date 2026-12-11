"""docs/supported-models.md (tools/modelbuild/support_table.py): up to date, every HeishaMon Model once, the Models in
HeishaOpt's catalogue first, a checkmark column each (11 Dec 2026: the support levels are gone)."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from tools.modelbuild import core, support_table as ST  # noqa: E402

assert ST.main(['--check']) == 0, 'run: python -m tools.modelbuild.support_table --write'
rows = ST.rows()
cfg = core.load_module('config'); HC = core.load_module('hardware_config')
hm = cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml'))['models']
assert sorted(r['code'] for r in rows) == sorted({h['outdoor_code'] for h in hm}), 'one row per HeishaMon Model'
man = json.load(open(ST.MANIFEST, encoding='utf-8'))
steered = {e['code'] for e in man['maps']}
first = [r['code'] for r in rows[:len(steered)]]
assert set(first) == steered and all(r['marks'][0] for r in rows[:len(steered)]), first
assert not any(r['marks'][0] for r in rows[len(steered):])
assert all(len(r['marks']) == len(ST.COLS) for r in rows)
for r in rows:                                           # a Model HeishaOpt steers has its frequency limits
    assert not r['marks'][0] or r['marks'][3], r['code']
print("supported models table ok")
