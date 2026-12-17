"""The panel's translations (frontend/i18n/<lang>.json, tools/i18n_extract.py): every text the panel shows has a Dutch
and a German translation, none is left over from a text the panel no longer has, and each keeps its English text's
{src}, Markdown marks, links and line breaks (the panel fills those in and renders them)."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import i18n_extract as X  # noqa: E402

fails = []


def check(ok, msg):
    if not ok:
        fails.append(msg)


def marks(t: str) -> tuple:
    return (t.count("{src}"), t.count("**"), t.count("\n"), t.count("`"),
            tuple(re.findall(r"\]\((https?:[^)]+)\)", t)))


keys = X.texts()
check(len(keys) > 500, f"the extraction finds the panel's texts ({len(keys)})")
check("Now & plan" in keys and "Energy flows" in keys, "the tab and card names are among them")
check(not any(re.match(r"^ef-|^mdi:|^sensor\.", k) for k in keys), "no CSS classes or entity ids among them")
check(not X.is_text("ef-b ef-k-liq") and not X.is_text("ArrowRight") and X.is_text("Heat pump"), "is_text")

for lang in X.LANGS:
    path = os.path.join(X.I18N, f"{lang}.json")
    check(os.path.exists(path), f"{lang}.json exists")
    if not os.path.exists(path):
        continue
    d = json.load(open(path, encoding="utf-8"))
    miss = [k for k in keys if not d.get(k)]
    stale = [k for k in d if k not in set(keys)]
    check(not miss, f"{lang}: {len(miss)} texts without a translation, e.g. {miss[:3]} (python tools/i18n_extract.py --missing {lang})")
    check(not stale, f"{lang}: {len(stale)} translations of texts the panel no longer has, e.g. {stale[:3]}")
    bad = [k for k in keys if d.get(k) and marks(d[k]) != marks(k)]
    check(not bad, f"{lang}: {len(bad)} translations change a placeholder, Markdown mark, link or line break, e.g. "
                   + "; ".join(f"{k!r} -> {d[k]!r}" for k in bad[:3]))
    same = sum(1 for k in keys if d.get(k) == k)
    check(same < len(keys) * 0.15, f"{lang}: {same} of {len(keys)} left in English")

# the panel: T() in the text paths, the language setting, HA's language as the default
src = open(X.PANEL, encoding="utf-8").read()
check("const T = (s) =>" in src and "createTextNode(typeof c === 'string' ? T(c)" in src, "h() translates its texts")
check("esc(T(s))" in src, "md() translates")
check("function langRow(p)" in src and "langRow(p)" in src.split("function langRow")[0], "Settings → Panel has the language")
check("LOC.language" in src.split("const haLang")[1][:200], "the default follows Home Assistant's language")

if fails:
    print("FAIL"); [print(" -", f) for f in fails]; sys.exit(1)
print(f"OK: {len(keys)} texts, translated in {', '.join(X.LANGS)}")
