"""The supported Models: the manifest, and identifying a Model.

maps/manifest.json (tools/modelbuild/map_manifest.py) lists every supported Model: a Model that is not in it is not
supported (no plan, no steering). Per Model: the HeishaMon entries that are it, its frequency limits, operating range,
current limit, Auxiliary loads and defrost condition (the HeishaMon defrost guard), and the labels oem_validated /
user_validated. What the heat pump gives and uses comes from the fitted model (fitted_unit.py, ADR-0013); each entry's
`map` belongs to the model build's fitted models (ADR-0009), which the integration no longer reads."""
from __future__ import annotations

import json
import os
import re

MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "maps", "manifest.json")
_SIG = re.compile(r"^\s*(?:[0-9A-Fa-f]{2}[\s:,-]*){9}[0-9A-Fa-f]{2}\s*$")
_KW = re.compile(r"^\d+(?:[.,]\d+)?$")


def _read_manifest(path: str = MANIFEST) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"maps": []}


_MANIFEST = _read_manifest()   # read at import (Home Assistant imports in an executor: no file I/O in the event loop)


def manifest(path: str | None = None) -> dict:
    return _MANIFEST if path is None else _read_manifest(path)


def models(man: dict | None = None) -> list[dict]:
    """Every supported Model's entry."""
    return list((man or _MANIFEST).get("maps") or [])


def codes(man: dict | None = None) -> list[str]:
    """The supported Models' codes (the hp_model choices)."""
    return sorted(e["code"] for e in models(man))


def entry_for(code: str | None, man: dict | None = None) -> dict | None:
    """The manifest entry of a Model code (e.g. MDC05J3E5), else None (not supported)."""
    if not code:
        return None
    return next((e for e in models(man) if e.get("code") == code), None)


def _key(s) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def _kwk(v) -> str:
    try:
        return f"{float(str(v).replace(',', '.')):g}"
    except ValueError:
        return ""


def identify(raw, man: dict | None = None) -> dict | None:
    """The supported Model a HeishaMon model string (TOP92) is, in this order: the 10-byte signature, the exact label,
    a unit code followed by its kW, an alias code, the Model code anywhere in the string; None: not supported."""
    if raw is None or not str(raw).strip():
        return None
    s, es = str(raw).strip(), models(man)
    if _SIG.match(s):
        return next((e for e in es for h in e.get("heishamon") or [] if _key(h.get("bytes")) == _key(s)), None)
    k = _key(s)
    hit = next((e for e in es for h in e.get("heishamon") or [] if _key(h.get("label")) == k), None)
    if hit:
        return hit
    words = s.split()
    for i, w in enumerate(words[:-1]):               # a unit code followed by its kW
        if _KW.match(words[i + 1].rstrip(",;")):
            kw = _kwk(words[i + 1].rstrip(",;"))
            for e in es:
                for h in e.get("heishamon") or []:
                    lab = str(h.get("label") or "").split()
                    if lab and _key(lab[0]) == _key(w) and _kwk(h.get("kw")) == kw:
                        return e
    hits = [(len(_key(a)), e) for e in es for a in (e.get("aliases") or []) if _key(a) and _key(a) in k]
    hits += [(len(_key(e["code"])), e) for e in es if _key(e["code"]) in k]
    return max(hits, key=lambda h: h[0])[1] if hits else None
