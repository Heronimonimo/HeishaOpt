"""Home Assistant's own texts of HeishaOpt (translations/<lang>.json: the setup screens, the options and the repair messages):
every language of the panel has every text of en.json, nothing else, with the same placeholders, Markdown marks, links and
line breaks. One language alone: python tests/test_translations.py nl"""
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import i18n_extract as X  # noqa: E402

DIR = os.path.join(ROOT, "custom_components", "wp_optimizer", "translations")


def leaves(d: dict, path: tuple = ()) -> dict:
    out: dict = {}
    for k, v in d.items():
        out.update(leaves(v, (*path, k)) if isinstance(v, dict) else {".".join((*path, k)): v})
    return out


def marks(t: str) -> tuple:
    return (sorted(re.findall(r"\{\w+\}", t)), t.count("**"), len(re.findall(r"(?<!\*)\*(?!\*)", t)), t.count("\n"), t.count("`"),
            re.findall(r"\]\(([^)]+)\)", t), sorted(re.findall(r"\b(?:TOP|SET)\d+\b|\bsensor\.\w+|\bwp_optimizer\.\w+", t)))


def load(lang: str) -> dict:
    with open(os.path.join(DIR, f"{lang}.json"), encoding="utf-8") as f:
        return leaves(json.load(f))


en, fails = load("en"), []
langs = sys.argv[1:] or X.LANGS
for lang in langs:
    if not os.path.exists(os.path.join(DIR, f"{lang}.json")):
        fails.append(f"{lang}.json is missing")
        continue
    d = load(lang)
    fails += [f"{lang}: no translation of {k}" for k in en if not d.get(k)]
    fails += [f"{lang}: {k} is not in en.json" for k in d if k not in en]
    fails += [f"{lang}: {k} changes a placeholder, Markdown mark, link, line break or id: {marks(en[k])} -> {marks(d[k])}"
              for k in en if d.get(k) and marks(d[k]) != marks(en[k])]
    same = [k for k in en if d.get(k) == en[k] and len(en[k]) > 25]
    fails += [f"{lang}: {k} is still English" for k in same]
if fails:
    print("FAIL"); [print(" -", f) for f in fails]; sys.exit(1)
print(f"OK: {len(en)} setup and repair texts in {', '.join(langs)}")
