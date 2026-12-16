"""Screenshot of the panel demo for the documentation (README, docs/index.md, docs/panel.md): made in the Pages
workflow from the demo it publishes, so the picture always shows the same panel as the demo and the release.

    python tools/docs_screenshot.py site/demo/index.html docs/images/panel-demo.png

Needs Playwright with Chromium (pip install playwright; python -m playwright install --with-deps chromium).
"""
from __future__ import annotations

import pathlib
import sys

from playwright.sync_api import sync_playwright

W, H, TOP = 1280, 905, 40          # the Now & plan tab at desktop width, below the demo's own bar (TOP px)


def main(demo: str, out: str) -> None:
    url = pathlib.Path(demo).resolve().as_uri()
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1, locale='en-GB')
        page.goto(url)
        page.wait_for_function("() => { const p = document.querySelector('heishaopt-panel');"
                               " return p && p.shadowRoot && p.shadowRoot.querySelector('canvas'); }")
        page.wait_for_timeout(1500)           # the graphs draw after their data
        page.screenshot(path=out, clip={'x': 0, 'y': TOP, 'width': W, 'height': H - TOP})
        b.close()


if __name__ == '__main__':
    main(*sys.argv[1:3])
