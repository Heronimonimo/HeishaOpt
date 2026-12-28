"""Every schematic on a documentation page (docs/images/diagrams, included inline) stands in <figure class="hd">: its
colours come from .hd in docs/stylesheets/extra.css, without it the drawing is black. Run: python tests/test_docs_diagrams.py"""
import glob
import os

DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")
seen = 0
for path in sorted(glob.glob(os.path.join(DOCS, "**", "*.md"), recursive=True)):
    with open(path, encoding="utf-8") as f:
        lines = [x.strip() for x in f]
    for i, line in enumerate(lines):
        if line.startswith("--8<--") and "images/diagrams/" in line:
            seen += 1
            assert lines[i - 1] == '<figure class="hd">' and lines[i + 1] == "</figure>", (os.path.basename(path), i + 1)
assert seen >= 10, seen
print(f"{seen} schematics in their figure ok")
