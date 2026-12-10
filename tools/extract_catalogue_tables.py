"""Read the Panasonic Aquarea catalogue's capacity tables into the Model files (hardware/models/<code>.yaml, section\ntable_points, ADR-0006) for the outdoor units without a service-manual table.

Needs poppler's or xpdf's `pdftotext`. Usage:
    python tools/extract_catalogue_tables.py Aquarea_range_2025-2026.pdf [first_page last_page]
The catalogue "Aquarea range 2025/2026" (Panasonic; e.g. panasonicproclub.com, Aquarea_range_2025-2026.pdf) has a
section "Heating and cooling capacity tables" (pages 120-128): per outdoor unit the heating capacity (HC), input power
(IP) and COP over the outdoor air Tamb (rows, -25..25 °C) and the leaving water LWC (columns, 25..75 °C); "—" and
"On request" are outside the table. Only the heating tables are read. A model the service-manual tables
(reference_tables_data.py, tools/extract_capacity_tables.py) already have is left out: where both exist they agree
point for point (checked 9 Dec 2026: L WDG05/07/09LE5, J MDC05/07/09J3E5, T-CAP J MXC09J3E8/MXC12J9E8, K UDZ03/05/07/
09KE5, H UQ09/12/16HE8 identical). Each table's COP column is checked against HC / IP.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
PAGES = {"WXG": 122, "MXC": 124, "UDZ": 125, "UXZ": 127}       # first page of each family (for the source note)
KIND = {"WXG": "T-CAP M, hydraulic split, R290", "MXC": "T-CAP monobloc J", "UDZ": "split K outdoor unit",
        "UXZ": "T-CAP split K outdoor unit"}
SOURCE = "Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.{page}"
EXTRA_SOURCE = {"MXC16J9E8": "; the same table in service manual PAPAMY2112029CE p.201 (19.2 Heating Capacity Table)"}


def _num(v: str):
    return None if v == "—" else float(v.replace(",", "."))


def parse(text: str) -> dict:
    """{model code: {water, outdoor, cap, pin}} (W) from the catalogue's heating tables (pdftotext -layout)."""
    lines, out, i = text.split("\n"), {}, 0
    while i < len(lines):
        m = re.match(r"^\s*WH-([A-Z0-9]+)\s*$", lines[i])
        if not (m and i + 2 < len(lines) and "HC" in lines[i + 1] and lines[i + 2].strip().startswith("LWC")):
            i += 1
            continue
        code, head, lwc = m.group(1), lines[i + 1].split()[1:], [int(x) for x in lines[i + 2].split()[1:]]
        if len(head) != len(lwc):
            raise ValueError(f"{code}: header {head} / LWC {lwc}")
        rows, j = [], i + 3
        while j < len(lines) and re.match(r"^\s*-?\d+\s+[\d—]", lines[j]):
            cells = lines[j].replace("On request", "— — —").split()
            if len(cells) - 1 != len(head):
                raise ValueError(f"{code}: row {lines[j]!r}")
            rows.append((int(cells[0]), {(h, w): _num(v) for h, w, v in zip(head, lwc, cells[1:])}))
            j += 1
        water = sorted(set(lwc))
        t = {"water": water, "outdoor": [r[0] for r in rows], "cap": [], "pin": []}
        for o, d in rows:
            t["cap"].append([None if d[("HC", w)] is None else round(d[("HC", w)] * 1000) for w in water])
            t["pin"].append([None if d[("IP", w)] is None else round(d[("IP", w)] * 1000) for w in water])
            for w in water:
                c, p, k = d[("HC", w)], d[("IP", w)], d[("COP", w)]
                if c and p and k and abs(c / p - k) > 0.03 * k + 0.02:
                    raise ValueError(f"{code} {o}/{w}: COP {k} but HC/IP {c / p:.2f}")
        if code in out and out[code] != t:
            raise ValueError(f"{code}: two different tables")
        out[code] = t
        i = j
    return out


def describe(code: str) -> str:
    kw = str(int(re.search(r"\d\d", code).group(0)))
    kind = KIND[code[:3]] + (", 3-phase" if code.endswith("E8") and code[:3] in ("UXZ", "MXC") else "")
    return f"WH-{code} ({kind}, {kw} kW)"


def main(args):
    pdf = args[0]
    first, last = (args[1], args[2]) if len(args) >= 3 else ("120", "128")
    text = subprocess.run(["pdftotext", "-q", "-layout", "-f", first, "-l", last, pdf, "-"],
                          capture_output=True, text=True, errors="replace").stdout
    sys.path.insert(0, os.path.join(HERE, ".."))
    from tools.modelbuild import core, table_points
    HC = core.load_module("hardware_config")
    models = HC.load_models()
    manual = {c for c, m in models.items() for t in HC.panasonic_tables(m)
              if t["entry"].get("reference_table") and t["entry"].get("document") == "service manual"}
    found = {k: v for k, v in parse(text).items() if k not in manual and k[:3] in PAGES}
    for k in sorted(found, key=lambda k: (k[:3], k)):
        src = SOURCE.format(page=PAGES[k[:3]] + (1 if k[:3] == "WXG" and int(k[3:5]) >= 20 else 0)) + EXTRA_SOURCE.get(k, "")
        if not table_points.set_panasonic(k, dict(found[k], name=describe(k)), src, "catalogue"):
            print(f"{k}: no Model file: add it to reference_tables_catalogue.NO_MODEL_FILE by hand ({src})")
    print(f"{len(found)} tables read")


if __name__ == "__main__":
    main(sys.argv[1:])
