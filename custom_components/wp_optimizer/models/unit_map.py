"""The supported Models and their unit maps (ADR-0009): the manifest, identifying a Model and loading its map.

maps/manifest.json (tools/modelbuild/map_manifest.py) lists every supported Model: a Model that is not in it is not
supported (no plan, no steering). Per Model: the HeishaMon entries that are it, its frequency limits, operating range
and defrost condition (the HeishaMon defrost guard), the labels oem_validated / user_validated, and its map (version,
a raw URL pinned to a commit of the repository's `maps` branch, size and SHA-256). The map is downloaded once per
version, accepted only with the manifest's hash and cached in Home Assistant's config directory (heatpump/unit_live.py).
The map file itself (format, column-end rules, lookup) is models/map_file.py."""
from __future__ import annotations

import hashlib
import json
import os
import re

from .map_file import MapUnit, parse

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


def verify(data: bytes, entry: dict) -> str | None:
    """None when the bytes are the manifest's file (entry: a Model's entry or its map part), else why not."""
    entry = entry.get("map", entry)
    if entry.get("size") is not None and len(data) != entry["size"]:
        return f"size {len(data)} != {entry['size']}"
    h = hashlib.sha256(data).hexdigest()
    return None if h == entry.get("sha256") else f"sha256 {h[:12]}… != {str(entry.get('sha256'))[:12]}…"


def load(data: bytes, entry: dict, **kw) -> MapUnit:
    """A verified map file's MapUnit; ValueError when the bytes are not the manifest's file or not a map."""
    why = verify(data, entry)
    if why:
        raise ValueError(why)
    head, vals = parse(data)
    if not isinstance(head.get("electronics_kw_included"), (int, float)):
        raise ValueError("map header has no electronics_kw_included (a map from before 2026.12.11-3: rebuild it)")
    ver = (entry.get("map") or {}).get("version")
    if head.get("code") != entry.get("code") or head.get("map_version") != ver:
        raise ValueError(f"map is {head.get('code')} {head.get('map_version')}, the manifest says "
                         f"{entry.get('code')} {ver}")
    return MapUnit(head, vals, entry, **kw)
