"""Draws a Model's frequency limits with every reading behind them as an SVG (limits_page.py): one drawing for the page
and for the picture in a GitHub reply. Verified limits are black, proposed ones grey, those from the fit dotted, on
shaded bands between Panasonic's usual steps. A reading's shape says what it is, its colour which unit it comes from,
so a unit that was logged wrongly stands out. Cooling has charts of its own (cooling()): readings only, there are no limits
for it yet."""
from __future__ import annotations

from html import escape

WIDTH, HEIGHT, LEFT, RIGHT, TOP, BOTTOM = 900, 440, 44, 10, 10, 30
COLDEST, WARMEST = -25, 25                             # °C shown
COOLING = (5, 45)                                      # °C shown while cooling
BANDS = "#eef3f8"                                      # every other band between Panasonic's usual steps
LAYERS = {                                             # {layer: (its name, its colour)}, in the order they are drawn
    "panasonic": ("Needed for Panasonic's points", "#555555"), "keymark": ("Needed for KEYMARK points", "#555555"),
    "other": ("Hot water, quiet mode, start, ...", "#666666"),
    "high": ("Highest seen running", "#777777"), "low": ("Lowest seen running", "#777777"),
    "said": ("Stated maximum", "#777777"), "fitted": ("Limit from the fit", "#000000"),
    "proposed": ("Proposed limit", "#8c8c8c"), "firm": ("Verified limit", "#000000")}
UNITS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
MORE = "#3c3c3c"                                       # every further unit: its own line, told apart by its name
SINGLE = "Single reports"                              # readings of no unit with a log of its own, in the layer's grey
KINDS = {"cap": ("said", "stated maximum"), "step": ("said", "stated maximum (step)"),
         "run": ("high", "highest seen running"), "min": ("low", "lowest seen running"), "dhw": ("other", "hot water"),
         "quiet": ("other", "quiet mode"), "powerful": ("other", "powerful mode"), "defrost": ("other", "defrost"),
         "start": ("other", "start")}
# the published points, drawn at the Hz the fit needs for them: {kind: (layer, name)}
POINTS = {"panasonic": ("panasonic", "Panasonic's table"), "keymark": ("keymark", "KEYMARK"), "tested": ("keymark", "test")}
NEEDED = ("panasonic", "keymark")


def _mark(layer: str, x: float, y: float, sure: bool = True, colour: str | None = None) -> str:
    colour = colour or LAYERS[layer][1]
    look = f'stroke="{colour}" fill="{colour if sure else "#ffffff"}"'
    if layer == "said":
        return f'<path d="M{x} {y - 5}l5 9h-10z" {look}/>'
    if layer == "low":
        return f'<rect x="{x - 3.5:g}" y="{y - 3.5:g}" width="7" height="7" {look}/>'
    if layer == "other":
        return f'<path d="M{x - 3.5:g} {y - 3.5:g}l7 7m0 -7l-7 7" stroke="{colour}" fill="none"/>'
    if layer in NEEDED:
        fill = "#ffffff" if layer == "panasonic" else colour
        return f'<path d="M{x} {y - 4.5:g}l4.5 4.5l-4.5 4.5l-4.5 -4.5z" stroke="{colour}" fill="{fill}"/>'
    return f'<circle cx="{x}" cy="{y}" r="4" {look}/>'


def _path(layer: str, d: str) -> str:
    dots = ' stroke-dasharray="0.1 5" stroke-linecap="round"' if layer == "fitted" else ""
    return f'<path d="{d}" stroke="{LAYERS[layer][1]}" stroke-width="{3 if dots else 2.2}" fill="none"{dots}/>'


def sample(layer: str) -> str:
    """The layer's look, 26 x 14, for a legend."""
    return _mark(layer, 13, 7) if layer in (*NEEDED, "other", "high", "low", "said") else _path(layer, "M2 7H24")


def unit_colour(i: int | None) -> str | None:
    """The unit's colour; None for a single report (the layer's own)."""
    return None if i is None else UNITS[i] if i < len(UNITS) else MORE


def unit_sample(i: int | None) -> str:
    """A unit's colour (None: the single reports), 26 x 14, for a legend."""
    return f'<circle cx="13" cy="7" r="5.5" fill="{unit_colour(i) or LAYERS["high"][1]}"/>'


def cooling(m: dict) -> dict:
    """The same Model while cooling, to draw: its readings; the limits and the published points are for heating."""
    return m | {"readings": m["cooling"]["readings"], "units": m["cooling"]["units"], "span": COOLING, "bands": [],
                "steps": [], "low": [], "fitted": [], "points": []}


def lines(m: dict) -> list[tuple[str, float, float, float]]:
    """[(layer, from °C, to °C, Hz), ...] of the Model's limits; a grid point's minimum holds for colder
    readings too, down to the point before it, as the plan takes it (models/frequency_limits.py)."""
    out = [("fitted", COLDEST if a is None else a, WARMEST if b is None else b, hz) for a, b, hz in m["fitted"]]
    start = COLDEST
    for up, hz, sure in m["steps"]:
        out.append(("firm" if sure else "proposed", start, WARMEST if up is None else up, hz))
        start = up
    start = COLDEST
    for i, (t, hz, sure) in enumerate(m["low"]):
        end, layer = t if i + 1 < len(m["low"]) else WARMEST, "firm" if sure else "proposed"
        if i and out[-1][0] == layer and out[-1][3] == hz:
            out[-1] = (layer, out[-1][1], end, hz)
        else:
            out.append((layer, start, end, hz))
        start = end
    return out


def marks(m: dict) -> list[tuple[str, float, float, bool, str, str | None, int | None]]:
    """[(layer, °C, Hz, checked at the source, what it is, its research round, its unit in m["units"]), ...]"""
    out = [(POINTS[kind][0], t, hz, False, f"{hz} Hz needed by the fit for {q:g} kW at {t:g} °C outside and {w:g} °C "
            f"water ({POINTS[kind][1]})", None, None) for t, w, hz, q, kind in m["points"]]
    for r in m["readings"]:
        if r["outdoor_c"] is not None:
            layer, what = KINDS[r["kind"]]
            unit = "" if r["unit"] is None else f"Unit {m['units'][r['unit']]}: "
            out.append((layer, r["outdoor_c"], r["hz"], r["sure"], f"{unit}{r['hz']:g} Hz at {r['outdoor_c']:g} °C, {what}"
                        f"{' (the Series, not this Model by name)' if r['shared'] else ''}"
                        f"{'' if r['sure'] else ' (not checked at the source)'}: {r['summary']} "
                        f"Source: {r['source']}", r["round"], r["unit"]))
    return out


def trails(m: dict) -> list[tuple[int, list[tuple[float, float]]]]:
    """[(unit, [(°C, the highest Hz it was seen running), ...]), ...]: the line that joins a unit's readings."""
    out = []
    for i in range(len(m["units"])):
        high = {}
        for r in m["readings"]:
            if r["unit"] == i and r["kind"] == "run" and r["outdoor_c"] is not None:
                high[r["outdoor_c"]] = max(r["hz"], high.get(r["outdoor_c"], 0))
        out.append((i, sorted(high.items())))
    return out


def draw(m: dict, new: str | None = None, picture: bool = False) -> str:
    """The Model's chart. new: the round whose readings stand out. picture: on its own, with a title and a legend and
    only the layers that show by themselves on the page."""
    found, limits = marks(m), lines(m)
    coldest, warmest = m.get("span", (COLDEST, WARMEST))
    if picture:
        found = [x for x in found if x[0] != "other" or new and x[5] == new]
    top = 20 * (1 + int(max([80.0, *(x[2] for x in found), *(x[3] for x in limits)]) // 20))

    def across(t):
        return round(LEFT + (min(max(t, coldest), warmest) - coldest) / (warmest - coldest) * (WIDTH - LEFT - RIGHT), 1)

    def up(hz):
        return round(HEIGHT - BOTTOM - hz / top * (HEIGHT - BOTTOM - TOP), 1)
    s, edges = [], [coldest, *m["bands"], warmest]
    for a, b in zip(edges[::2], edges[1::2]) if m["bands"] else ():
        s.append(f'<rect class="band" x="{across(a)}" y="{TOP}" width="{across(b) - across(a):g}" '
                 f'height="{HEIGHT - BOTTOM - TOP}" fill="{BANDS}"/>')
    for t in m["bands"]:
        s.append(f'<text class="hz" x="{across(t)}" y="{TOP - 3}" text-anchor="middle" font-size="11">{t:+g}</text>')
    for hz in range(0, top + 1, 20):
        s.append(f'<path d="M{LEFT} {up(hz)}H{WIDTH - RIGHT}" stroke="#e6e6e3"/>'
                 f'<text x="{LEFT - 7}" y="{up(hz) + 4:g}" text-anchor="end">{hz}</text>')
    for t in range(coldest + 5, warmest, 5):
        s.append(f'<path d="M{across(t)} {TOP}V{HEIGHT - BOTTOM}" stroke="#e6e6e3"/>')
        if t % 10 == 0:
            s.append(f'<text x="{across(t)}" y="{HEIGHT - 9}" text-anchor="middle">{t}{" °C" if t == warmest - 5 else ""}</text>')
    s.append(f'<text x="{LEFT + 5}" y="{HEIGHT - BOTTOM - 7}">Hz</text>')
    words = []
    for i, trail in trails(m):
        if len(trail) > 1:
            s.append(f'<path class="high u{i}" d="M{"L".join(f"{across(t)} {up(hz)}" for t, hz in trail)}" fill="none" '
                     f'stroke="{unit_colour(i)}" stroke-width="1.3" opacity="{0.25 if new else 0.55}"/>')
    for layer in LAYERS:
        for kind, t, hz, sure, text, given, unit in found:
            if kind == layer:
                x, y = across(t), up(hz)
                faded = ' opacity="0.25"' if new and given != new and layer not in NEEDED else ""
                s.append(f'<g class="mark {layer}{"" if layer in NEEDED else " u" + ("x" if unit is None else str(unit))}" '
                         f'data-x="{x}" data-y="{y}"{faded}>'
                         f'{_mark(layer, x, y, sure, unit_colour(unit))}'
                         f'{"" if picture else f"<title>{escape(text)}</title>"}</g>')
        d, last = "", None
        for kind, a, b, hz in limits:
            if kind != layer:
                last = None
                continue
            d += (f"V{up(hz)}" if last == a else f"M{across(a)} {up(hz)}") + f"H{across(b)}"
            last = b
            if layer != "fitted":
                words.append(f'<text class="hz {layer}" x="{(across(a) + across(b)) / 2:g}" y="{up(hz) - 7:g}" '
                             f'text-anchor="middle" fill="#191919" stroke="#ffffff" stroke-width="4" paint-order="stroke">{hz:g}</text>')
        if d:
            s.append(f'<g class="{layer}">{_path(layer, d)}</g>')
    s += words
    style = ('font-family="system-ui, Segoe UI, Helvetica, Arial, sans-serif" font-size="13" fill="#555555"')
    if not picture:
        return f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" {style}>{"".join(s)}</svg>'
    head = (f'<text x="{LEFT}" y="26" font-size="18" font-weight="600" fill="#191919">WH-{m["code"]} '
            f'({m["refrigerant"]}): compressor frequency {"in cooling " if "span" in m else ""}by the outdoor temperature</text>')
    x, y, key = LEFT, 38, []

    def entry(look, name):
        nonlocal x, y
        if x + 30 + 7 * len(name) > WIDTH - RIGHT:
            x, y = LEFT, y + 22
        key.append(f'<g class="key" transform="translate({x} {y})">{look}<text x="30" y="12">{name}</text></g>')
        x += 48 + 7 * len(name)
    for layer in reversed(LAYERS):
        if any(layer == k[0] for k in [*found, *limits]):
            entry(sample(layer), LAYERS[layer][0])
    if m["bands"]:
        entry(f'<rect x="2" width="22" height="14" fill="{BANDS}" stroke="#d5dee7"/>', "Usual steps")
    x, y, seen = LEFT, y + 24, {k[6] for k in found if k[0] not in NEEDED}
    for i in [*range(len(m["units"])), None]:
        if i in seen:
            entry(unit_sample(i), SINGLE if i is None else f"Unit {m['units'][i]}")
    if any(k[0] in NEEDED for k in found):
        y += 22
        head += (f'<text x="{LEFT}" y="{y + 12}">Needed: the frequency our heat pump model calculates for a published '
                 f'point (water up to {m["hottest_water_c"]:g} °C), up to about 20 % off</text>')
    if new:
        y += 22
        head += f'<text x="{LEFT}" y="{y + 12}">New report in full colour, earlier ones faded</text>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT + y + 24}" width="{WIDTH}" '
            f'height="{HEIGHT + y + 24}" {style}><rect width="100%" height="100%" fill="#ffffff"/>{head}{"".join(key)}'
            f'<g transform="translate(0 {y + 22})">{"".join(s)}</g></svg>')
