"""HeishaMon's heat pump models (hardware/heishamon_models.yaml): which outdoor / monobloc unit (the Model) a TOP92 model
string is. Pure Python, no Home Assistant.

HeishaMon publishes 10 bytes on TOP92; the Home Assistant aquarea integration shows them as a label from HeishaMon's
HeatPumpType.md: the first of indoor unit / outdoor unit / kit that is not "Monoblock", kW, phase and type. A monobloc's
label carries its outdoor code, but a split, all-in-one or hydraulic split shows its indoor unit (e.g.
"WH-SDC0509L3E5 9 1 ph HP - split L-series ..."), and one indoor unit goes with several outdoor units. So the Model is
found, in this order, from
  1. the 10-byte signature (HeishaMon 3.9 and later, raw MQTT),
  2. the exact label,
  3. the indoor-unit (or monobloc) code followed by the kW (unique for every HeishaMon entry),
and reference_tables.lookup falls back to an outdoor code anywhere in the string (older labels, 'IDU:…, ODU:…')."""
from __future__ import annotations

import os
import re

from .config import load as _load

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hardware", "heishamon_models.yaml")
_SIG = re.compile(r"^\s*(?:[0-9A-Fa-f]{2}[\s:,-]*){9}[0-9A-Fa-f]{2}\s*$")
_KW = re.compile(r"^\d+(?:[.,]\d+)?$")


def _key(s) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def _kw(v) -> str:
    return f"{float(str(v).replace(',', '.')):g}"


def _read(path: str = PATH) -> tuple[dict, ...]:
    if not os.path.exists(path):
        return ()
    return tuple(m for m in (_load(path).get("models") or []) if isinstance(m, dict))


_ENTRIES = _read()        # read at import (Home Assistant imports in an executor: no file I/O in the event loop)


def entries() -> tuple[dict, ...]:
    """Every HeishaMon entry (index order); empty when the file is missing."""
    return _ENTRIES


def _build_maps() -> tuple[dict, dict, dict]:
    sig, label, code_kw = {}, {}, {}
    for m in _ENTRIES:
        sig.setdefault(_key(m.get("top92_bytes")), m)
        lab = str(m.get("top92_label") or "")
        label.setdefault(_key(lab), m)
        first = lab.split()[0] if lab.split() else ""
        code_kw.setdefault((_key(first), _kw(m.get("kw"))), m)
    return sig, label, code_kw


_MAPS = _build_maps()


def identify(raw) -> dict | None:
    """The HeishaMon entry a TOP92 model string is (signature, label, or code + kW), or None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    sig, label, code_kw = _MAPS
    if _SIG.match(s):
        return sig.get(_key(s))
    hit = label.get(_key(s))
    if hit:
        return hit
    words = s.split()
    for i, w in enumerate(words[:-1]):               # a unit code followed by its kW
        if _KW.match(words[i + 1].rstrip(",;")):
            hit = code_kw.get((_key(w), _kw(words[i + 1].rstrip(",;"))))
            if hit:
                return hit
    return None


def model_code(raw) -> str | None:
    """The Model (outdoor / monobloc code, e.g. WDG09LE5) for a TOP92 model string: its same_as where the unit has no
    table of its own; None when HeishaMon's table does not know the string."""
    m = identify(raw)
    if not m:
        return None
    return m.get("same_as") or m.get("outdoor_code")


def outdoor_code(raw) -> str | None:
    """The outdoor / monobloc unit itself (no same_as), e.g. for a message that it has no table."""
    m = identify(raw)
    return m.get("outdoor_code") if m else None
