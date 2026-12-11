"""Read the Panasonic service manuals' capacity tables into the Model files (hardware/models/<code>.yaml, section\ntable_points, ADR-0006; the Model's other table sources are kept).

Needs poppler's or xpdf's `pdftotext`. Usage:
    python tools/extract_capacity_tables.py manual1.pdf [manual2.pdf ...]
Every "Heating Capacity Table" section of every manual is read (pdftotext -layout): per outdoor-unit model the
heating capacity and input power (W) over the outdoor air (rows) and the water out temperature (columns); "-" is
outside the operating range. A model found in several manuals must give the same table (else the first is kept and
a warning printed). Known misprints are corrected in FIXES. The manuals used (Panasonic order numbers):
  J monobloc MDC05/07/09J3E5 ...................... PAPAMY1904027CE (MDC J)  + PAPAMY1905037CE (split J, UD..JE5)
  H split UD03/05/07/09HE5-1 ...................... PAPAMY1703036CE
  H monobloc MDC05/07/09H3E5 ...................... PAPAMY1709003CE
  H split 3-phase UD09/12/16HE8, UX/UQ09/12/16HE8 . PAPAMY1611081CE, PAPAMY1711064CE
  H split 1-phase UD12/16HE5, UX09/12HE5 .......... PAPAMY2104016CE
  H T-CAP monobloc MXC09H3E8, MXC12/16H9E8 ........ PAPAMY1803051CE
  J T-CAP monobloc MXC09J3E8, MXC12J9E8 ........... PAPAMY2110029CE
  K split UDZ03/05/07/09KE5 ....................... PAPAMY2306062CE, PAPAMY2302047CE
  L split (R290) WDG05/07/09LE5 ................... PAPAMY2307068CE
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# misprints: (model, field, outdoor, water) -> value
FIXES = {("UD16HE8", "pin", 25, 35): 2690}   # PAPAMY1711064CE prints 2960; PAPAMY1611081CE 2690, the row rises 380 W per column
# the tables of the outdoor units without a service-manual table: tools/extract_catalogue_tables.py
# the manual(s) of each outdoor unit (for the source of its table; the order numbers above)
_MAN = ((r"^MDC0[579]J3E5$", "PAPAMY1904027CE"), (r"^UD0[3579]JE5$", "PAPAMY1905037CE"), (r"^UD0[3579]HE5$", "PAPAMY1703036CE"),
        (r"^MDC0[579]H3E5$", "PAPAMY1709003CE"), (r"^(UD|UX|UQ)(09|12|16)HE8$", "PAPAMY1611081CE, PAPAMY1711064CE"),
        (r"^(UD1[26]|UX(09|12))HE5$", "PAPAMY2104016CE"), (r"^MXC(09H3E8|1[26]H9E8)$", "PAPAMY1803051CE"),
        (r"^MXC(09J3E8|12J9E8)$", "PAPAMY2110029CE"), (r"^UDZ0[3579]KE5$", "PAPAMY2306062CE, PAPAMY2302047CE"),
        (r"^WDG0[579]LE5$", "PAPAMY2307068CE"))
MANUALS = type("Manuals", (dict,), {"get": lambda self, k, d=None: [m for r, m in _MAN if re.match(r, k)] or d})()
KW = {"03": "3.2", "05": "5", "07": "7", "09": "9", "12": "12", "16": "16"}


def describe(k: str) -> str:
    kw = KW.get(k[-7:-5] if k.startswith(("MDC", "MXC")) else re.search(r"\d\d", k).group(0), "?")
    kw = KW.get(re.search(r"\d\d", k).group(0), "?")
    if k.startswith("MDC"):
        kind = f"Monobloc {'J' if 'J' in k[5:] else 'H'}"
    elif k.startswith("MXC"):
        kind = f"T-CAP monobloc {'J' if 'J' in k[5:] else 'H'}"
    elif k.startswith("UDZ"):
        kind = "split K outdoor unit"
    elif k.startswith("WDG"):
        kind = "split L outdoor unit, R290"
    elif k.startswith("UX"):
        kind = f"T-CAP split H outdoor unit, {'3' if k.endswith('E8') else '1'}-phase"
    elif k.startswith("UQ"):
        kind = "T-CAP Super Quiet split H outdoor unit, 3-phase"
    else:
        gen = "J" if k.endswith("JE5") else "H"
        kind = f"split {gen} outdoor unit" + (", 3-phase" if k.endswith("E8") else "")
    return f"WH-{k} ({kind}, {kw} kW)"


MODEL = re.compile(r"WH-((?:UDZ|UXZ|UD|UX|UQ|MDC|MXC|WDG|WXG)\d\d[A-Z0-9]*?)(?:-\d)?(?=\s|$|/|,)")
HEAD = re.compile(r"^\s*\d+\.\d+\.\d+\s+.*WH-")
def blocks(path):
    lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    # the heating capacity section(s): from a "Heating Capacity Table" title that is not in the contents
    out = {}
    starts = [i for i, l in enumerate(lines) if re.search(r"Heating Capacity Table\s*$", l) and not re.search(r"\.{4}", l)]
    for s in starts:
        end = next((i for i in range(s + 1, len(lines)) if re.search(r"Cooling Capacity Table|^\s*\d+\.\d+\s+[A-Z][a-z]", lines[i]) and not HEAD.match(lines[i])), len(lines))
        heads = [i for i in range(s, end) if HEAD.match(lines[i])]
        for h, nxt in zip(heads, heads[1:] + [end]):
            keys = [k for k in MODEL.findall(lines[h]) if not k.startswith(("SDC", "ADC"))]
            keys = [k for k in keys if re.match(r"(UDZ|UXZ|UD|UX|UQ|MDC|MXC|WDG|WXG)", k)]
            tab = table(lines[h + 1:nxt])
            if tab and keys:
                for k in keys:
                    out.setdefault(k, (tab, os.path.basename(path)))
    return out
def table(L):
    rows = {}            # outdoor -> {water: (cap, pin)}
    water, per = None, 2
    k = 0
    while k < len(L):
        l = L[k]
        if "Water" in l or re.search(r"Out\s*\(", l):
            # the water columns: numbers 20-80 on this line or the next two
            for j in range(k, min(k + 3, len(L))):
                ws = [int(v) for v in re.findall(r"(?<![\d.\-])([2-8]\d)(?:\s*º?°?C)?(?![\d.])", L[j])]
                if len(ws) >= 1 and "Capacity" not in L[j] and "(W)" not in L[j]:
                    water = ws; break
            hdr = " ".join(L[k:k + 7])
            per = 3 if "Current" in hdr else 2
            k += 1; continue
        m = re.match(r"\s*(-?\d+)\s{2,}(.*)$", l)
        if water and m and -30 <= int(m.group(1)) <= 45:
            vals = re.findall(r"-?\d+(?:\.\d+)?|(?<=\s)-(?=\s|$)", " " + m.group(2) + " ")
            nums = [None if v == "-" else float(v) for v in vals]
            need = per * len(water)
            if len(nums) >= need - per and len(nums) <= need:
                nums += [None] * (need - len(nums))
                for c, w in enumerate(water):
                    cap, pin = nums[c * per], nums[c * per + 1]
                    if cap is not None and not (300 <= cap <= 30000): break
                    rows.setdefault(int(m.group(1)), {})[w] = (None if cap is None else int(cap), None if pin is None else int(pin))
        k += 1
    if not rows: return None
    outs = sorted(rows); ws = sorted({w for r in rows.values() for w in r})
    return {"water": ws, "outdoor": outs, "cap": [[rows[o].get(w, (None, None))[0] for w in ws] for o in outs],
            "pin": [[rows[o].get(w, (None, None))[1] for w in ws] for o in outs]}


def tables_from(pdf: str) -> dict:
    txt = subprocess.run(["pdftotext", "-q", "-layout", pdf, "-"], capture_output=True, text=True, errors="replace").stdout
    tmp = pdf + ".layout.txt"
    with open(tmp, "w") as f:
        f.write(txt)
    try:
        return {k: v[0] for k, v in blocks(tmp).items()}
    finally:
        os.remove(tmp)


def main(args):
    found = {}
    for pdf in args:
        for k, v in tables_from(pdf).items():
            if k in found and found[k] != v:
                print(f"WARNING: {k} differs between sources; keeping the first")
                continue
            found.setdefault(k, v)
    for (k, field, to, tw), val in FIXES.items():
        if k in found:
            t = found[k]
            t[field][t["outdoor"].index(to)][t["water"].index(tw)] = val
    sys.path.insert(0, os.path.join(HERE, ".."))
    from tools.modelbuild import table_points
    for k in sorted(found):
        src = (f"Panasonic service manual {', '.join(MANUALS.get(k, ['?']))}, section 'Heating Capacity Table' (pdftotext, "
               "tools/extract_capacity_tables.py)")
        if not table_points.set_panasonic(k, dict(found[k], name=describe(k)), src, "service manual"):
            print(f"{k}: no Model file (hardware/models/{k}.yaml): not written")
    print(f"{len(found)} tables read")


if __name__ == "__main__":
    main(sys.argv[1:])
