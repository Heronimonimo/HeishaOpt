"""The charts of the frequency limits (tools/modelbuild/limits_page.py, limits_plot.py): the lines, the readings, the
newest round standing out, no reading of another Model."""
import os, sys
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tools.modelbuild import limits_page as LP, limits_plot as PLOT  # noqa: E402

m, = LP.collect(["MDC05J3E5"])
assert m["state"] == "steerable" and [s[1] for s in m["steps"]] == [68.5, 58.5, 46.5, 33.5]
line = PLOT.lines(m)
assert ("firm", -25, -11, 68.5) in line and ("firm", 4, 25, 33.5) in line and ("firm", -25, 25, 19.5) in line
assert not any(x[0] == "proposed" for x in line)
fitted = {x[1]: x[3] for x in line if x[0] == "fitted"}
assert all(0.7 < fitted[a] / hz < 1.4 for _, a, _, hz in line[-5:-1] if a in fitted), fitted
marks = PLOT.marks(m)
assert {"need", "high", "low", "said"} <= {x[0] for x in marks} and len(marks) > 100
page, new = PLOT.draw(m), "FR5"
assert len(ET.fromstring(page).findall(".//g[@class='mark high']")) == sum(x[0] == "high" for x in marks)
root = ET.fromstring(PLOT.draw(m, new, picture=True).replace(' xmlns="http://www.w3.org/2000/svg"', ""))
drawn = [g for g in root.iter("g") if (g.get("class") or "").startswith("mark")]
bright = [g for g in drawn if g.get("opacity") is None]
assert len(bright) == sum(x[5] == new for x in marks) > 0 and len(drawn) > len(bright)
assert not any("need" in g.get("class") for g in drawn)
assert LP.fitted_steps("MDC05J3E5", [], []) == []
print("limits page ok")
