"""The unit registry of the model build (tools/modelbuild/config/units.yaml, registry.py): every unit has a status and
a reason, a known Series, a Model file and build label when the fits use it, valid dates and windows; units.py's
lists come from it; docs/units.md is the generated table (regenerate: python -m tools.modelbuild.registry --docs);
the run's units report lists reasons, windows, rows per bin, exclusions and the conditions to revisit."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from tools.modelbuild import registry as R, units as U
from tools.modelbuild import joint_fit as JF

assert R.validate() == [], R.validate()
units = R.load()
assert units and all(u.get('status') in R.STATUS and u.get('reason') for u in units)
ids = [int(u['id']) for u in units]
assert len(ids) == len(set(ids))
print(f"registry ok: {len(units)} units")

# the decisions recorded (9 Dec 2026)
reg = R.by_id()
assert reg[375]['status'] == 'out' and not reg[375].get('until')            # 375: out completely
assert all(reg[m]['status'] == 'out' and reg[m].get('revisit') for m in (441, 605, 1461))   # M: out until supported
assert reg[241]['status'] == 'holdout' and R.holdouts() == {241}

# units.py: exactly the registry's units the fits use, per label; nothing that is out
used = {sid for lab in U.UNITS for sid in U.UNITS[lab]['oem']}
assert used == {int(u['id']) for u in units if u['status'] in ('in', 'partial', 'holdout')}
assert 375 not in used and 441 not in used
print("units.py from the registry ok")

# a validation error is found: a broken copy
import copy, tempfile
C = __import__('tools.modelbuild.core', fromlist=['core']).load_module('config')
bad = copy.deepcopy(units)
bad[0].pop('reason'); bad[1]['status'] = 'maybe'; bad[2]['until'] = 'soon'
bad.append({**bad[3], 'id': 99999, 'status': 'partial'})                    # partial without a window
with tempfile.NamedTemporaryFile('w', suffix='.yaml', delete=False) as f:
    f.write(C.dump({'units': bad}))
errs = R.validate(f.name)
assert any('reason missing' in e for e in errs) and any('status' in e for e in errs)
assert any('until' in e for e in errs) and any('partial needs a data window' in e for e in errs), errs
os.unlink(f.name)
print("validation catches errors ok")

# docs/units.md is the generated table, with the revisit list
with open(R.DOCS, encoding='utf-8') as f:
    assert f.read() == R.markdown(), "docs/units.md is stale: python -m tools.modelbuild.registry --docs"
assert '## To revisit' in R.markdown() and '441' in R.markdown()
print("docs/units.md ok")

# the run's units report
rep = {607: {'status': 'in', 'reason': 'MID', 'label': 'J', 'window': {'from': None, 'until': None, 'data_from': '2023-10'},
             'rows_steady': 1000, 'rows_window': 1000, 'rows_fit': 800, 'rows_test': 200, 'coverage': 0.8,
             'fit_rows_by_bin': {'<-7': 3, '2..7': 500}, 'cleaning': {'exclusions': [{'reason': 'other load on the electricity meter', 'events': 2}]}}}
md = JF.units_report_md('X', rep, {'J': {'<-7': (3, 3), '2..7': (5000, 200)}})
assert '| 607 | J | in |' in md and 'other load on the electricity meter, events 2' in md and '<-7 3→3' in md
assert 'To revisit' in md and '441' in md                                     # the registry's revisits always listed
print("units report ok")
