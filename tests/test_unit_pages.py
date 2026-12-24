"""The unit pages' generator (python -m tools.modelbuild.unit_pages, ADR-0011 decision 16 as amended): pages for a
Steerable J Model fitted in R0 and an M Model the round does not fit, in a temporary folder and cache; every relative
link and anchor resolves (the pages' own, docs/unit-model.md's parameter ids); the placeholders cover a page per Model
file; and the docs hook expands the nav and turns arithmatex's LaTeX into MathML. Needs CoolProp, as the model build."""
import os
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix='unit-pages-')
os.environ['HEISHAOPT_UNIT_PAGES_CACHE'] = os.path.join(TMP, 'cache')

from tools.modelbuild.unit_pages import data as D     # noqa: E402
from tools.modelbuild.unit_pages import pages as P    # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import docs_hooks as H                                # noqa: E402

DOCS = os.path.join(ROOT, 'docs')
OUT = os.path.join(TMP, 'docs', 'models')
J, M = 'MDC07J3E5', 'WXG09ME5'


def anchors(md: str) -> set:
    """The ids a page defines: explicit {#id} and <a id="..."> anchors, and headings' toc slugs."""
    ids = set(re.findall(r'\{#([\w-]+)\}', md)) | set(re.findall(r'<a id="([\w-]+)"', md))
    for h in re.findall(r'^#+ (.+?)\s*(?:\{#[\w-]+\})?$', md, re.M):
        ids.add(re.sub(r'[\s]+', '-', re.sub(r'[^\w\s-]', '', h.lower())).strip('-'))
    return ids


def check_links(path: str) -> int:
    md = open(path, encoding='utf-8').read()
    n = 0
    for target in re.findall(r'\]\(([^)\s]+)\)', md):
        if re.match(r'https?:', target):
            continue
        f, _, frag = target.partition('#')
        dest = os.path.normpath(os.path.join(os.path.dirname(path), f)) if f else path
        if not os.path.exists(dest):                  # ../unit-model.md and other docs pages: the real docs folder
            dest = os.path.normpath(os.path.join(DOCS, os.path.relpath(dest, os.path.join(TMP, 'docs'))))
        assert os.path.exists(dest), (path, target)
        if frag:
            assert frag in anchors(open(dest, encoding='utf-8').read()), (path, target)
        n += 1
    return n


t0 = time.time()
res = P.generate('round:R0', None, OUT, models=[J, M], jobs=1)   # one process: a worker pool would re-run this script on Windows
dt = time.time() - t0
files = sorted(os.listdir(OUT))
assert files == sorted(['index.md', f'{J}.md', f'{M}.md', 'assets']), files
assert os.path.getsize(os.path.join(OUT, 'assets', 'plotly.min.js')) > 1_000_000
links = sum(check_links(os.path.join(OUT, f)) for f in files if f.endswith('.md'))

idx = open(os.path.join(OUT, 'index.md'), encoding='utf-8').read()
assert f'[{J}]({J}.md)' in idx and f'[{M}]({M}.md)' in idx and '1 of the 2 Models are fitted' in idx, idx[:600]
jp = open(os.path.join(OUT, f'{J}.md'), encoding='utf-8').read()
assert '!!! success "Steerable"' in jp and 'frequency_report.yml' not in jp
assert jp.count('class="unit-chart"') == 5                     # limits, COP and heat slices, two points charts
assert '??? note "Fitted parameter values' in jp and '(../unit-model.md#p-fs)' in jp and '(../unit-model.md#p-r0)' in jp
assert 'fs_MDC09J3E5' not in jp                                 # another Model's own parameter stays out
mp = open(os.path.join(OUT, f'{M}.md'), encoding='utf-8').read()
assert '!!! warning "Unsupported"' in mp and 'heat_pump_report.yml' in mp and '**not fitted**' in mp
assert 'Fitted parameter values' not in mp and 'Not fitted in this source' in mp

# placeholders: a page per Model file; the hook's nav section lists them all
P.stub(os.path.join(TMP, 'stub'))
codes = D.all_models()
assert len(codes) >= 51 and all(os.path.exists(os.path.join(TMP, 'stub', f'{c}.md')) for c in codes)
nav = H._expand([{'Supported': [{'Unit maps per Model': 'models/index.md'}]}], os.path.join(TMP, 'docs'))
sec = nav[0]['Supported'][0]['Unit maps per Model']
assert sec[0] == 'models/index.md' and [list(x.values())[0] for x in sec[1:]] == [f'models/{c}.md' for c in codes]

# math: arithmatex's generic output becomes MathML
html = H.on_page_content('<p><span class="arithmatex">\\(a_1 &lt; \\frac{b}{c}\\)</span></p>'
                         '<div class="arithmatex">\\[\\eta = e_0\\]</div>', None, None, None)
assert '<math' in html and 'display="block"' in html and 'arithmatex' not in html, html

# tables: a | in a header or a cell (|ΔCOP|) is escaped, so every row keeps the header's column count
t = P.table([{'a': 1.5, 'b': 'x|y'}], [('a', 'max |ΔCOP|', 1), ('b', 'Note', None)]).splitlines()
assert all(len(re.split(r'(?<!\\)\|', ln)) == 4 for ln in t), t
for f in files:
    if f.endswith('.md'):
        for ln in open(os.path.join(OUT, f), encoding='utf-8').read().splitlines():
            if ln.startswith('|'):
                assert '|ΔCOP|' not in ln and '|Δheat|' not in ln, (f, ln[:80])

print(f'unit pages ok ({len(files) - 1} pages, {links} links checked, generated in {dt:.1f} s)')
