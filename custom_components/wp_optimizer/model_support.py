"""The Model behind a HeishaMon model string and its support level (hardware/support.yaml, docs/support-levels.md): for
the setup flow ("confirm the Model"), the Fitted model sensor and the panel's badge. Pure Python, no Home Assistant.
The files are read at import (Home Assistant imports integrations in an executor: no file I/O in the event loop)."""
from __future__ import annotations

from . import hardware_config
from .reference_tables import lookup

REPO = "https://github.com/Heronimonimo/HeishaOpt"
DOCS = f"{REPO}/blob/main/docs/support-levels.md"
LEVELS = ("gold", "silver", "bronze", "unrated")   # tools/modelbuild/support.py


def _load() -> tuple[dict, dict]:
    try:
        support = hardware_config.load_support()
    except Exception:  # noqa: BLE001 - the support file is optional: the level is then unknown
        support = {}
    try:
        models = hardware_config.load_models()
    except Exception:  # noqa: BLE001
        models = {}
    return support, models


_SUPPORT, _MODELS = _load()


def model_for(raw: str | None) -> str | None:
    """The Model code for HeishaMon's model string: its reference table, else a Model file's heishamon_codes."""
    if not raw:
        return None
    return lookup(raw) or hardware_config.model_for_report(raw, _MODELS)


def support_of(model: str | None, support: dict | None = None) -> dict:
    """{model, series, level, level_text, level_means, verified_by, help_url, verification_note, silver_pending,
    gold_pending} of a Model. Levels: gold, silver, bronze, unrated (no table; docs/support-levels.md); 'unknown' when
    the support file does not list the Model (shown as Unrated too), 'none' without a Model."""
    sup = _SUPPORT if support is None else support
    e = (sup or {}).get(model or "") or {}
    level = e.get("level") or ("unknown" if model else "none")
    anchor = "unrated" if level == "unknown" else level if level in LEVELS else ""
    return {"model": model, "series": e.get("series"), "level": level,
            "level_text": e.get("level_text") or {"unknown": "Unrated", "none": "no Model"}.get(level, level.title()),
            "level_means": e.get("level_means"), "verified_by": int(e.get("verified_by") or 0),
            "verification_note": e.get("verification_note"), "silver_pending": e.get("silver_pending"),
            "gold_pending": e.get("gold_pending"), "help_url": DOCS + (f"#{anchor}" if anchor else "")}


def describe(raw: str | None, choice: str = "auto") -> dict:
    """What the setup flow shows: the Model HeishaMon reports (or the one chosen by hand) and its support level."""
    model = model_for(raw) if choice in (None, "", "auto") else (None if choice == "none" else choice)
    info = support_of(model)
    info["raw"] = raw
    info["choice"] = choice
    return info


def summary(info: dict) -> str:
    """One paragraph for the setup flow (markdown)."""
    raw, model = info.get("raw"), info.get("model")
    if info.get("choice") not in (None, "", "auto"):
        head = f"Model chosen by hand: **{model or 'none'}**" + (f" (HeishaMon reports '{raw}')" if raw else "")
    elif model:
        head = f"HeishaMon reports '{raw}': Model **{model}**"
    elif raw:
        head = f"HeishaMon reports '{raw}', a Model HeishaOpt has no data for (it learns your heat pump locally)"
    else:
        return ("No model reported by HeishaMon yet (is the HeishaMon integration set up and the heat pump connected?). "
                "Pick your Model below, or leave it on auto.")
    if not model:
        return head + "."
    lvl = f"support level **{info['level_text']}**" + (f" ({info['level_means']})" if info.get("level_means") else "")
    ver = f", verified by {info['verified_by']} user{'s' if info['verified_by'] != 1 else ''}" if info.get("verified_by") else ""
    return f"{head}, {lvl}{ver}. [What this means]({info['help_url']})"
