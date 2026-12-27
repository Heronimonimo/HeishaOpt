"""Draws a Model's frequency limits with every reading behind them as an SVG (limits_page.py): one drawing for the page
and for the picture in a GitHub reply. Verified limits are black, proposed ones grey, those from the fit dotted."""
from __future__ import annotations

from html import escape

WIDTH, HEIGHT, LEFT, RIGHT, TOP, BOTTOM = 900, 440, 44, 10, 10, 30
COLDEST, WARMEST = -25, 25                             # °C shown
LAYERS = {                                             # {layer: (its name, its colour)}, in the order they are drawn
    "need": ("Points the fit is based on", "#9a9a9a"), "other": ("Hot water, quiet mode, start, ...", "#666666"),
    "high": ("Highest seen running", "#257de0"), "low": ("Lowest seen running", "#00b894"),
    "said": ("Stated maximum", "#f47230"), "fitted": ("Limit from the fit", "#000000"),
    "proposed": ("Proposed limit", "#8c8c8c"), "firm": ("Verified limit", "#000000")}
KINDS = {"cap": ("said", "stated maximum"), "step": ("said", "stated maximum (step)"),
         "run": ("high", "highest seen running"), "min": ("low", "lowest seen running"), "dhw": ("other", "hot water"),
         "quiet": ("other", "quiet mode"), "powerful": ("other", "powerful mode"), "defrost": ("other", "defrost"),
         "start": ("other", "start")}
POINTS = {"panasonic": "Panasonic's table", "keymark": "KEYMARK", "tested": "test"}


def _mark(layer: str, x: float, y: float, sure: bool = True) -> str:
    colour = LAYERS[layer][1]
    look = f'stroke="{colour}" fill="{colour if sure else "#ffffff"}"'
    if layer == "said":
        return f'<path d="M{x} {y - 5}l5 9h-10z" {look}/>'
    if layer == "low":
        return f'<rect x="{x - 3.5:g}" y="{y - 3.5:g}" width="7" height="7" {look}/>'
    if layer == "other":
        return f'<path d="M{x - 3.5:g} {y - 3.5:g}l7 7m0 -7l-7 7" stroke="{colour}" fill="none"/>'
    if layer == "need":
        return f'<circle cx="{x}" cy="{y}" r="3" stroke="{colour}" fill="none"/>'
    return f'<circle cx="{x}" cy="{y}" r="4" {look}/>'


def _path(layer: str, d: str) -> str:
    dots = ' stroke-dasharray="0.1 5" stroke-linecap="round"' if layer == "fitted" else ""
    return f'<path d="{d}" stroke="{LAYERS[layer][1]}" stroke-width="{3 if dots else 2.2}" fill="none"{dots}/>'


def sample(layer: str) -> str:
    """The layer's look, 26 x 14, for a legend."""
    return _mark(layer, 13, 7) if layer in ("need", "other", "high", "low", "said") else _path(layer, "M2 7H24")


def lines(m: dict) -> list[tuple[str, float, float, float]]:
    """[(layer, from °C, to °C, Hz), ...] of the Model's limits; a minimum holds from its grid point to the next."""
    out = [("fitted", COLDEST if a is None else a, WARMEST if b is None else b, hz) for a, b, hz in m["fitted"]]
    start = COLDEST
    for up, hz, sure in m["steps"]:
        out.append(("firm" if sure else "proposed", start, WARMEST if up is None else up, hz))
        start = up
    low = m["low"]
    for i, (t, hz, sure) in enumerate(low):
        end, layer = low[i + 1][0] if i + 1 < len(low) else WARMEST, "firm" if sure else "proposed"
        if i and out[-1][0] == layer and out[-1][3] == hz:
            out[-1] = (layer, out[-1][1], end, hz)
        else:
            out.append((layer, t if i else COLDEST, end, hz))
    return out


def marks(m: dict) -> list[tuple[str, float, float, bool, str, str | None]]:
    """[(layer, °C, Hz, checked at the source, what it is, its research round), ...]"""
    out = [("need", t, hz, False, f"{hz} Hz needed by the fit for {q:g} kW at {t:g} °C outside and {w:g} °C water "
            f"({POINTS[kind]})", None) for t, w, hz, q, kind in m["points"]]
    for r in m["readings"]:
        if r["outdoor_c"] is not None:
            layer, what = KINDS[r["kind"]]
            out.append((layer, r["outdoor_c"], r["hz"], r["sure"], f"{r['hz']:g} Hz at {r['outdoor_c']:g} °C, {what}"
                        f"{' (the Series, not this Model by name)' if r['shared'] else ''}"
                        f"{'' if r['sure'] else ' (not checked at the source)'}: {r['summary']} "
                        f"Source: {r['source']}", r["round"]))
    return out


def draw(m: dict, new: str | None = None, picture: bool = False) -> str:
    """The Model's chart. new: the round whose readings stand out. picture: on its own, with a title and a legend and
    only the layers that show by themselves on the page."""
    found, limits = marks(m), lines(m)
    if picture:
        found = [x for x in found if x[0] not in ("need", "other") or new and x[5] == new]
    top = 20 * (1 + int(max([80.0, *(x[2] for x in found), *(x[3] for x in limits)]) // 20))

    def across(t):
        return round(LEFT + (min(max(t, COLDEST), WARMEST) - COLDEST) / (WARMEST - COLDEST) * (WIDTH - LEFT - RIGHT), 1)

    def up(hz):
        return round(HEIGHT - BOTTOM - hz / top * (HEIGHT - BOTTOM - TOP), 1)
    s = []
    for hz in range(0, top + 1, 20):
        s.append(f'<path d="M{LEFT} {up(hz)}H{WIDTH - RIGHT}" stroke="#e6e6e3"/>'
                 f'<text x="{LEFT - 7}" y="{up(hz) + 4:g}" text-anchor="end">{hz}</text>')
    for t in range(-20, WARMEST, 5):
        s.append(f'<path d="M{across(t)} {TOP}V{HEIGHT - BOTTOM}" stroke="#e6e6e3"/>')
        if t % 10 == 0:
            s.append(f'<text x="{across(t)}" y="{HEIGHT - 9}" text-anchor="middle">{t}{" °C" if t == 20 else ""}</text>')
    s.append(f'<text x="{LEFT + 5}" y="{HEIGHT - BOTTOM - 7}">Hz</text>')
    words = []
    for layer in LAYERS:
        for kind, t, hz, sure, text, given in found:
            if kind == layer:
                x, y = across(t), up(hz)
                faded = ' opacity="0.25"' if new and given != new else ""
                s.append(f'<g class="mark {layer}" data-x="{x}" data-y="{y}"{faded}>{_mark(layer, x, y, sure)}'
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
    head = (f'<text x="{LEFT}" y="26" font-size="18" font-weight="600" fill="#191919">WH-{m["code"]}: compressor '
            f'frequency by the outdoor temperature</text>')
    x, key = LEFT, []
    for layer in reversed(LAYERS):
        if any(layer == k[0] for k in [*found, *limits]):
            name = LAYERS[layer][0]
            key.append(f'<g transform="translate({x} 38)">{sample(layer)}<text x="30" y="12">{name}</text></g>')
            x += 48 + 7 * len(name)
    if new:
        head += f'<text x="{WIDTH - RIGHT}" y="26" text-anchor="end">new report in full colour, earlier ones faded</text>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT + 62}" width="{WIDTH}" '
            f'height="{HEIGHT + 62}" {style}><rect width="100%" height="100%" fill="#ffffff"/>{head}{"".join(key)}'
            f'<g transform="translate(0 60)">{"".join(s)}</g></svg>')
