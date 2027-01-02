"""Every Model's frequency limits with what is known about them: the verified and proposed limits, the Frequency log's
readings, and the frequency the fitted model needs for the published points. A Series' points are predicted by a fit
that did not get that Series' own limits, so the comparison is a fair one. Needs SciPy.

    python -m tools.modelbuild.limits_page OUT.html                     the page with every Model (under a minute)
    python -m tools.modelbuild.limits_page OUT.png UD07HE5 --new        one Model as a picture, the newest round of its
                                                                        log standing out (--new FR3: that round);
                                                                        --cooling: the Model while cooling

The page is one file without dependencies (limits_page.html holds its looks); the Pages workflow publishes it. The
picture is for the reply to a frequency report (README.md); .svg works too, .png needs resvg-py."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re

import numpy as np

from . import catalogue as CAT, core, frequency_log, limits as LIM, limits_plot
from .fitted import data, fit

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "limits_page.html")
KINDS = ("keymark", "tested", "panasonic")
LOG_FROM = 5                                           # so many readings of one owner are a unit's own log
COOL = "cool_"                                          # the kinds of a reading while cooling
REPORT = re.compile(r"HeishaOpt/issues/(\d+)")


def needed(series: str) -> dict[str, list]:
    """{Model: [[outdoor °C, water °C, Hz the fit needs, heat kW, kind of point], ...]} of the Series."""
    mine = [code for code, m in data.models().items() if m["series"] == series]
    points, everything = data.points(), data.points(KINDS)
    here = np.isin(points["code"], mine)
    points["low_hz"] = np.where(here, 0.0, points["low_hz"])
    points["high_hz"] = np.where(here, np.inf, points["high_hz"])
    wanted = np.isin(everything["code"], mine) & (everything["water_c"] <= data.config()["page"]["hottest_water_c"])
    out: dict[str, list] = {code: [] for code in mine}
    if not wanted.any():
        return out
    p = fit.subset(everything, wanted)
    hz = fit.predict(fit.fit(points), p)[1]
    for code, *row, kind in zip(p["code"], p["outdoor_c"], p["water_c"], hz.round(1), p["heat_kw"], p["kind"]):
        out[str(code)].append([*map(float, row), str(kind)])
    return out


def fitted_steps(code: str, steps: list, points: list) -> list:
    """[[from °C, to °C, Hz], ...]: per step the highest frequency the fit needs for a point near full load."""
    enough = data.config()["page"]["least_heat"] * data.rated_heat(code)
    ends = [s["up_to_c"] for s in steps or [] if s["up_to_c"] is not None] or data.config()["page"]["steps_c"]
    out = []
    for low, high in zip([None, *ends], [*ends, None]):
        hz = [p[2] for p in points if p[3] >= enough and (low is None or p[0] > low) and (high is None or p[0] <= high)]
        if hz:
            out.append([low, high, max(hz)])
    return out


def _units(rows: list[dict]) -> dict[tuple, str]:
    """{(owner, Model): its name on the chart}, one unit per owner and Model however often it was reported, by its
    reports' numbers (never the owner's name)."""
    mine: dict[tuple, list] = {}
    for r in rows:
        if r["who"] and r["model"] and r["kind"] in ("run", "min") and r["outdoor_c"] is not None:
            mine.setdefault((r["who"].lower(), r["model"]), []).append(r["source"] or "")
    out: dict[tuple, str] = {}
    for key, sources in mine.items():
        if len(sources) >= LOG_FROM:
            issues = sorted({int(n) for s in sources for n in REPORT.findall(s)})
            site = re.sub(r"^https?://", "", sources[0]).split("/")[0].split(" ")[0]
            name = ", ".join(f"#{n}" for n in issues) or site
            same = sum(v.startswith(name) for v in out.values()) if not issues else 0
            out[key] = f"{name} ({same + 1})" if same else name
    return out


def _readings(code: str, kw: float, log: dict, cooling: bool = False) -> tuple[list[dict], list[str]]:
    """(the log's readings of this Model, and those of its Series that name no Model or only this size; its units),
    those while heating or those while cooling."""
    rows = [r | {"kind": r["kind"].removeprefix(COOL)} for r in log["readings"] if r["kind"].startswith(COOL) == cooling
            and (r["model"] == code or r["model"] is None and r["size_kw"] in (None, kw))]
    units = _units(rows)
    place = {key: i for i, key in enumerate(units)}
    return [{"kind": r["kind"], "outdoor_c": r["outdoor_c"], "hz": r["hz"], "source": r["source"] or "",
             "sure": r["status"] in ("verified", "manual"), "summary": r["summary"] or "", "round": r["round"],
             "shared": r["model"] is None, "unit": place.get(((r["who"] or "").lower(), r["model"]))}
            for r in rows], list(units.values())


def collect(codes=None) -> list[dict]:
    """What there is to draw (limits_plot.draw), one entry per Model."""
    models = {c: m for c, m in data.models().items() if not codes or c in codes}
    value = core.load_module("hardware_config").value
    names = sorted({m["series"] for m in models.values()})
    if len(names) == 1:
        points = needed(names[0])
    else:
        with concurrent.futures.ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
            points = {code: rows for found in pool.map(needed, names) for code, rows in found.items()}
    catalogue = {e["code"] for e in CAT._read()["models"]}
    out = []
    for code, m in models.items():
        lim, kw = LIM.resolve(code), float(value(m["capacity_kw"]))
        log = frequency_log.load(m["series"])
        readings, units = _readings(code, kw, log)
        cooled = dict(zip(("readings", "units"), _readings(code, kw, log, cooling=True)))
        out.append({
            "code": code, "series": m["series"], "kw": kw, "refrigerant": value(m["refrigerant"]),
            "state": LIM.state(lim) if code in catalogue else "not in the catalogue",
            "bands": data.config()["page"]["steps_c"],
            "steps": [[s["up_to_c"], s["max_hz"], s["origin"]["origin"] == LIM.VERIFIED] for s in lim["max_steps"] or []],
            "low": [[r["outdoor_c"], r["min_hz"], r["origin"]["min_hz"]["origin"] == LIM.VERIFIED]
                    for r in lim["rows"] if r["min_hz"] is not None],
            "fitted": fitted_steps(code, lim["max_steps"], points[code]), "points": points[code],
            "hottest_water_c": data.config()["page"]["hottest_water_c"], "readings": readings, "units": units, "cooling": cooled})
    return sorted(out, key=lambda e: (e["series"], e["kw"], e["code"]))


def page() -> str:
    names = ("code", "series", "kw", "refrigerant", "state", "units")
    models = collect()
    both = [(m, "heating") for m in models] + [(limits_plot.cooling(m), "cooling") for m in models if m["cooling"]["readings"]]
    shown = [{k: m[k] for k in names} | {"mode": mode, "readings": len(m["readings"]), "svg": limits_plot.draw(m)}
             for m, mode in both]
    layers = [[k, name, limits_plot.sample(k)] for k, (name, _) in reversed(limits_plot.LAYERS.items())]
    looks = [limits_plot.unit_sample(i) for i in [*range(len(limits_plot.UNITS) + 1), None]]
    with open(TEMPLATE, encoding="utf-8") as f:
        text = f.read()
    for mark, value in (("/*MODELS*/[]", shown), ("/*LAYERS*/[]", layers), ("/*LOOKS*/[]", looks)):
        text = text.replace(mark, json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    return text


def picture(code: str, new: str | None = None, cooling: bool = False) -> str:
    """One Model's chart by itself. new: the round of the log that stands out; "newest": the last with this Model."""
    m, = collect([code])
    if cooling:
        m = limits_plot.cooling(m)
    if new == "newest":
        new = next((r["round"] for r in reversed(m["readings"]) if not r["shared"]), None)
    return limits_plot.draw(m, new, picture=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("code", nargs="?")
    ap.add_argument("--new", nargs="?", const="newest", metavar="ROUND")
    ap.add_argument("--cooling", action="store_true")
    a = ap.parse_args()
    text = picture(a.code, a.new, a.cooling) if a.code else page()
    if a.out.endswith(".png"):
        import resvg_py
        with open(a.out, "wb") as f:
            f.write(bytes(resvg_py.svg_to_bytes(svg_string=text, zoom=2)))
        return
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


if __name__ == "__main__":
    main()
