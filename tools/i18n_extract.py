"""The panel's English texts, for its translations (frontend/i18n/<lang>.json: {English: translation}).

    python tools/i18n_extract.py            # the count, and per language how many texts have no translation yet
    python tools/i18n_extract.py --missing nl > missing.json   # the texts still to translate, as {English: ""}

The texts are the string literals in frontend/heishaopt-panel.js that read as text (a word of three letters or more
and a space, or starting with a capital), with JavaScript's escapes undone and the surrounding white space trimmed:
exactly what the panel's T() looks up. Ids, CSS classes, entity ids and code are left out. A translation keeps every
{src}, Markdown mark (**, *, [text](url)) and line break of its English text (tests/test_i18n.py)."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = os.path.join(ROOT, "custom_components", "wp_optimizer", "frontend", "heishaopt-panel.js")
I18N = os.path.join(ROOT, "custom_components", "wp_optimizer", "frontend", "i18n")
LANGS = ("nl", "de", "fr", "pl", "da")

_LIT = re.compile(r"'((?:[^'\\\n]|\\.)*)'")
_CODE = re.compile(r"[<>{}]|=>|===|;\s*$|^\s*;(?! [a-z]{2})|https?:|mdi:|var\(|\.js\b|\.json\b|^[a-z_]+\.[a-z_]|^[A-Z]:\w|^#|^\.(?! [A-Z])|^--")


def _unescape(t: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), t)


def is_text(t: str) -> bool:
    """A literal that reads as text, not code."""
    if not re.search(r"[A-Za-z]{3,}", t) or re.match(r"^[a-z0-9_\-]+$", t.strip()):
        return False
    if re.match(r"^[a-z0-9\-]+( [a-z0-9\-]+)*$", t.strip()) and "-" in t:      # CSS classes ("ef-b ef-k-liq")
        return False
    if re.match(r"^[A-Z][a-z]+[A-Z][A-Za-z]*$", t.strip()):                   # key names (ArrowRight), CamelCase
        return False
    if _CODE.search(re.sub(r"\]\(https?://[^)\s]+\)", "]", t.replace("{src}", ""))):   # a link in a text is no code
        return False
    return " " in t.strip() or re.match(r"\s*[A-Z][a-z]", t) is not None


_CLASS_AT = re.compile(r"(class:\s*|className\s*=\s*|classList\.\w+\()$")   # a class name, not text


def _strip_comments(src: str) -> str:
    """Drop // and /* */ comments (their apostrophes would read as string literals); strings are kept as they are."""
    out, i, n, q = [], 0, len(src), None
    while i < n:
        c = src[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1]); i += 2; continue
            if c == q or (c == "\n" and q != "`"):
                q = None
        elif c in "'\"`":
            q = c; out.append(c)
        elif src.startswith("//", i) and (i == 0 or src[i - 1] in " \t\n;,{}()"):
            j = src.find("\n", i); i = n if j < 0 else j; continue
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def texts(src: str | None = None) -> list[str]:
    """The panel's texts (sorted, unique), as T() looks them up."""
    if src is None:
        src = open(PANEL, encoding="utf-8").read()
    body = src[src.index("// ------------------------------------------------------------------ helpers"):]
    body = re.sub(r"const STYLE = `[\s\S]*?`;", "", body)          # the style sheet
    body = _strip_comments(body)
    out = set()
    for m in _LIT.finditer(body):
        t = _unescape(m.group(1)).strip()
        if t and is_text(t) and not _CLASS_AT.search(body[max(0, m.start() - 14):m.start()]):
            out.add(t)
    for m in re.finditer(r"(?:\b(?:[TL]|waterLabel|fillText)\(|\b(?:text|name):\s*)" + _LIT.pattern + r"\s*[),}]", body):    # T('open'), L('steps'), sv(... text: 'DHW'): marked as text
        t = _unescape(m.group(1)).strip()
        if t and re.search(r"[A-Za-z]{2,}", t) and not (re.match(r"^[a-z0-9\-]+( [a-z0-9\-]+)*$", t) and "-" in t):
            out.add(t)
    return sorted(out)


def load(lang: str) -> dict:
    p = os.path.join(I18N, f"{lang}.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def main(argv: list[str]) -> None:
    keys = texts()
    if len(argv) >= 2 and argv[0] == "--missing":
        d = load(argv[1])
        json.dump({k: "" for k in keys if not d.get(k)}, sys.stdout, ensure_ascii=False, indent=1)
        return
    print(f"{len(keys)} texts in the panel")
    for lang in LANGS:
        d = load(lang)
        miss = [k for k in keys if not d.get(k)]
        stale = [k for k in d if k not in set(keys)]
        print(f"{lang}: {len(keys) - len(miss)} translated, {len(miss)} missing, {len(stale)} no longer in the panel")


if __name__ == "__main__":
    main(sys.argv[1:])
