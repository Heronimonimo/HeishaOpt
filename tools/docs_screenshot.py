"""Screenshot of the panel demo for the documentation (README, docs/index.md, docs/panel.md): made in the Pages
workflow from the demo it publishes, so the picture always shows the same panel as the demo and the release.

    python tools/docs_screenshot.py site/demo/index.html docs/images/panel-demo.png

Needs Playwright with Chromium (pip install playwright; python -m playwright install --with-deps chromium).
"""
from __future__ import annotations

import pathlib
import sys

from playwright.sync_api import sync_playwright

W, H = 1280, 860                  # the Now & plan tab at desktop width: the panel element's first H px (not the demo's bar)


def main(demo: str, out: str) -> None:
    url = pathlib.Path(demo).resolve().as_uri()
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={'width': W, 'height': H + 200}, device_scale_factor=1, locale='en-GB')
        page.goto(url)
        # built, drawn, and in the demo's dark (the panel follows the fake Home Assistant's dark mode)
        page.wait_for_function("() => { const p = document.querySelector('heishaopt-panel');"
                               " return p && p.shadowRoot && p.shadowRoot.querySelector('canvas') && p.theme && p.theme.dark; }")
        page.wait_for_timeout(1500)           # the graphs draw after their data
        box = page.locator('heishaopt-panel').bounding_box()
        page.screenshot(path=out, clip={'x': box['x'], 'y': box['y'], 'width': min(W, box['width']), 'height': min(H, box['height'])})
        b.close()


if __name__ == '__main__':
    main(*sys.argv[1:3])
