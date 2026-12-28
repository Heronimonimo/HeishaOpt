"""The Model behind a HeishaMon model string and whether it is supported: for the setup flow ("confirm the Model"), the
Model sensor and the panel's badge. A Model is supported when the catalogue (models/catalogue.json, models/catalogue.py)
lists it (HeishaOpt plans for it, shadow mode) and steerable when its entry's state is "steerable" (its minimum and
maximum frequency verified: mode on, ADR-0011); user_validated: it ran on a user's own unit.
Pure Python, no Home Assistant."""
from __future__ import annotations

from . import catalogue as CAT
from .fitted_unit import VERSION

REPO = "https://github.com/Heronimonimo/HeishaOpt"
# the documentation site (MkDocs, published from each release): links from the setup, the repairs and the panel go
# here, not to blob/main/docs (the docs are not on the default branch)
DOCS_SITE = "https://heronimonimo.github.io/HeishaOpt/"
DOCS = f"{DOCS_SITE}supported-models/"
FIRST_DAYS = f"{DOCS_SITE}first-days/"
FREQUENCY_HELP = f"{DOCS_SITE}model-reports/"


def docs_url(page: str, anchor: str = "") -> str:
    """The docs site's URL of docs/<page>.md (and an anchor)."""
    return f"{DOCS_SITE}{page}/" + (f"#{anchor}" if anchor else "")


def model_for(raw: str | None) -> str | None:
    """The supported Model code for HeishaMon's model string, else None."""
    e = CAT.identify(raw)
    return e["code"] if e else None


def support_of(model: str | None) -> dict:
    """{model, series, supported, steerable, user_validated, model_version, help_url} of a Model.
    user_validated (the catalogue's flag: an accepted Model report from a user's own unit) is also what "tried on a real
    install" means for the warning when mode on is chosen for a Steerable Model without it
    (heatpump/frequency_report.py)."""
    e = CAT.entry_for(model) or {}
    return {"model": model, "series": e.get("series"), "supported": bool(e), "steerable": e.get("state") == "steerable",
            "user_validated": bool(e.get("user_validated")),
            "model_version": VERSION if e else None, "help_url": DOCS}


def describe(raw: str | None, choice: str = "auto") -> dict:
    """What the setup flow shows: the Model HeishaMon reports (or the one chosen by hand) and whether it is
    supported."""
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
        return (f"HeishaMon reports '{raw}': this heat pump is **not supported** yet (HeishaOpt has no fitted model for "
                f"it), so HeishaOpt makes no plan and does not steer. [Supported Models]({info['help_url']})")
    else:
        return ("No model reported by HeishaMon yet (is the HeishaMon integration set up and the heat pump "
                "connected?). "
                "Pick your Model below, or leave it on auto.")
    if not model or not info.get("supported"):
        return head + f": **not supported**. [Supported Models]({info['help_url']})"
    tag = " (validated on users' units)" if info.get("user_validated") else ""
    steer = (("HeishaOpt may steer it (mode on)" + ("" if info.get("user_validated") else
                                                    "; not yet confirmed on a user's own unit"))
             if info.get("steerable") else
             "shadow mode only until its frequency limits are verified (a frequency report from the panel helps)")
    return f"{head}, **supported**{tag}: {steer}. [Supported Models]({info['help_url']})"


def level(info: dict) -> str:
    """What the setup warns about: "steerable", "supported" (shadow only), "unsupported" (a Model HeishaOpt has no
    fitted model for, or none chosen) or "unknown" (HeishaMon reports no Model yet and none is chosen)."""
    if info.get("model") and info.get("supported"):
        return "steerable" if info.get("steerable") else "supported"
    if info.get("raw") or info.get("choice") not in (None, "", "auto"):
        return "unsupported"
    return "unknown"
