"""User model reports: how well the shipped model fits a user's own heat pump, as reported by that user (opt-in).
They make a Model "verified by N users" (a badge at every level) and a Gold Model Platinum; a report that shows the
model is off (base.yaml levels: demote_factor_drift, demote_bias_pct) removes the verification and adds a note.

Source: GitHub issues with the label `model-report` (form .github/ISSUE_TEMPLATE/model_report.yml), whose body holds
one YAML block (```yaml ... ```) in the format below (docs/support-levels.md). The integration will prefill it
("Report model accuracy"); the user reviews and submits. Only local accuracy numbers, the Model, the HeishaOpt version
and learned limits: no location, no entity names, no raw data. A maintainer accepts a report by adding the label
`accepted`.

    heishaopt_model_report: 1
    model: "MDC05J3E5"
    heishaopt_version: "0.29.0"
    fitted_model_round: "Y"
    heating_days: 7.6
    electricity_mae_pct: 2.4
    electricity_bias_pct: 0.0
    heat_mae_pct: 5.3
    heat_bias_pct: 0.5
    unit_heat_factor: 1.0          # optional: the learned unit heat factor
    frequency_limits:              # optional: learned per outdoor range
      - outdoor_c: [-2, 2]
        min_hz: 19.5
        min_stable_hz: 19.5
        max_hz: 46.5
    deice_rule_contradicted: false # optional
    note: "..."                    # optional

    python -m tools.modelbuild.user_reports --from-issues issues.json --write   (gh issue list --label model-report
                                                                                  --state all --json number,body,labels,createdAt)
writes config/user_reports.yaml (committed; entries from issues replace those with the same issue number; entries
without an issue, e.g. the developer's own unit, stay).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics as S

from . import core

HERE = os.path.dirname(__file__)
OUT = os.path.join(HERE, 'config', 'user_reports.yaml')
BASE = os.path.join(HERE, 'config', 'base.yaml')
FIELDS_NUM = ('heating_days', 'electricity_mae_pct', 'electricity_bias_pct', 'heat_mae_pct', 'heat_bias_pct',
              'unit_heat_factor')
FIELDS_STR = ('model', 'heishaopt_version', 'fitted_model_round', 'note')


def _parse_text(text: str) -> dict:
    return core.load_module('config').parse(text)


def load() -> list[dict]:
    if not os.path.exists(OUT):
        return []
    with open(OUT, encoding='utf-8') as f:
        return list(_parse_text(f.read()).get('reports') or [])


def thresholds() -> dict:
    with open(BASE, encoding='utf-8') as f:
        lv = _parse_text(f.read()).get('levels') or {}
    return {'demote_factor_drift': float(lv.get('demote_factor_drift', 0.15)),
            'demote_bias_pct': float(lv.get('demote_bias_pct', 15.0))}


def from_issue(issue: dict) -> dict | None:
    """One report from an issue (number, body, labels): the YAML block, validated and reduced to the known fields."""
    m = re.search(r'```ya?ml\s*\n(.*?)```', issue.get('body') or '', re.S)
    if not m:
        return None
    try:
        doc = _parse_text(m.group(1))
    except Exception:
        return None
    if doc.get('heishaopt_model_report') != 1 or not doc.get('model'):
        return None
    labels = {(x.get('name') if isinstance(x, dict) else str(x)) for x in issue.get('labels') or []}
    r = {'issue': int(issue['number']), 'source': f"GitHub issue #{issue['number']}",
         'date': (issue.get('createdAt') or '')[:10] or None, 'accepted': 'accepted' in labels}
    for k in FIELDS_STR:
        if doc.get(k) is not None:
            r[k] = str(doc[k]).replace('WH-', '')[:200] if k == 'model' else str(doc[k])[:200]
    for k in FIELDS_NUM:
        if isinstance(doc.get(k), (int, float)):
            r[k] = float(doc[k])
    if isinstance(doc.get('deice_rule_contradicted'), bool):
        r['deice_rule_contradicted'] = doc['deice_rule_contradicted']
    fl = []
    for x in doc.get('frequency_limits') or []:
        if isinstance(x, dict):
            fl.append({k: x[k] for k in ('outdoor_c', 'min_hz', 'min_stable_hz', 'max_hz', 'max_hz_at_least') if k in x})
    if fl:
        r['frequency_limits'] = fl
    return r


def contradiction(r: dict, th: dict) -> str | None:
    """Why this report shows the model is off (None: it does not)."""
    f = r.get('unit_heat_factor')
    if f is not None and abs(f - 1.0) > th['demote_factor_drift']:
        return f"unit heat factor {f:.3f} (off by more than {th['demote_factor_drift']:.0%})"
    b = r.get('electricity_bias_pct')
    if b is not None and abs(b) > th['demote_bias_pct']:
        return f'electricity bias {b:+.1f} % (beyond ±{th["demote_bias_pct"]:g} %)'
    if r.get('deice_rule_contradicted'):
        return 'the defrost behaviour contradicts the deice rule'
    return None


def per_model(reports: list[dict] | None = None) -> dict[str, dict]:
    """Per Model: verified (≥ 1 accepted report, none contradicting), the badge count N, notes and the reported
    medians (unit heat factor, frequency limits) with their count as the confidence."""
    reports = load() if reports is None else reports
    th = thresholds()
    out: dict[str, dict] = {}
    for r in reports:
        if not r.get('accepted'):
            continue
        d = out.setdefault(r['model'], {'reports': [], 'contradictions': []})
        d['reports'].append(r)
        why = contradiction(r, th)
        if why:
            d['contradictions'].append(f"{r.get('source')}: {why}")
    for m, d in out.items():
        ok = [r for r in d['reports'] if not contradiction(r, th)]
        d['verified'] = bool(ok) and not d['contradictions']
        d['n'] = len(ok) if d['verified'] else 0
        d['note'] = ('verification removed: ' + '; '.join(d['contradictions'])) if d['contradictions'] else None
        fs = [r['unit_heat_factor'] for r in d['reports'] if r.get('unit_heat_factor') is not None]
        d['unit_heat_factor_median'] = round(S.median(fs), 3) if fs else None
        d['unit_heat_factor_n'] = len(fs)
        limits: dict[str, dict] = {}
        for r in d['reports']:
            for x in r.get('frequency_limits') or []:
                key = json.dumps(x.get('outdoor_c'))
                for k in ('min_hz', 'min_stable_hz', 'max_hz', 'max_hz_at_least'):
                    if isinstance(x.get(k), (int, float)):
                        limits.setdefault(key, {}).setdefault(k, []).append(float(x[k]))
        d['frequency_limits_median'] = {key: {k: {'median': round(S.median(v), 1), 'n': len(v)} for k, v in ks.items()}
                                        for key, ks in limits.items()}
        d['sources'] = [r.get('source') for r in d['reports']]
    return out


def _q(s) -> str:
    return '"' + str(s).replace('\\', '/').replace('"', "'") + '"'


def to_yaml(reports: list[dict]) -> str:
    L = ['# User model reports (tools/modelbuild/user_reports.py; docs/support-levels.md). Generated from the GitHub issues',
         '# labelled model-report, plus entries without an issue (e.g. the developer\'s own unit). Anonymised: no names,',
         '# no location, no raw data. accepted: a maintainer accepted the report (issue label "accepted").',
         'reports:']
    for r in reports:
        L.append(f'  - model: {_q(r["model"])}')
        for k in ('issue', 'source', 'date', 'accepted', 'heishaopt_version', 'fitted_model_round', *FIELDS_NUM[0:],
                  'deice_rule_contradicted', 'note'):
            if k in ('model',) or k not in r or r[k] is None:
                continue
            v = r[k]
            L.append(f'    {k}: ' + ('true' if v is True else 'false' if v is False else
                                     str(v) if isinstance(v, (int, float)) else _q(v)))
        if r.get('frequency_limits'):
            L.append('    frequency_limits:')
            for x in r['frequency_limits']:
                first = True
                for k, v in x.items():
                    val = json.dumps(v) if isinstance(v, list) else str(v)
                    L.append(('      - ' if first else '        ') + f'{k}: {val}')
                    first = False
    return '\n'.join(L) + '\n'


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--from-issues', help='JSON from gh issue list --label model-report --json number,body,labels,createdAt')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args(argv)
    reports = load()
    if a.from_issues:
        with open(a.from_issues) as f:
            issues = json.load(f)
        new = {r['issue']: r for r in (from_issue(i) for i in issues) if r}
        reports = [r for r in reports if r.get('issue') not in new] + sorted(new.values(), key=lambda r: r['issue'])
    for m, d in per_model(reports).items():
        print(m, 'verified' if d['verified'] else 'not verified', d['n'], d['note'] or '')
    if a.write:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(to_yaml(reports))
        print('wrote', os.path.relpath(OUT))
        from . import support
        support.main(['--write'])


if __name__ == '__main__':
    main()
