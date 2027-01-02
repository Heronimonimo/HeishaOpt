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
assert m["units"] == ["#25", "#30, #203"] and [len(t) for _, t in PLOT.trails(m)] == [20, 20]
assert LP.collect(["UDZ07KE5"])[0]["units"] == ["#20, #106, #137, #181", "#22", "#155, #196"]   # one unit, however often reported
assert {"panasonic", "keymark", "high", "low", "said"} <= {x[0] for x in marks} and len(marks) > 100
page, new = PLOT.draw(m), "FR5"
assert len(ET.fromstring(page).findall(".//title")) == len(marks)
assert sum("mark high" in (g.get("class") or "") for g in ET.fromstring(page).iter("g")) \
    == sum(x[0] == "high" for x in marks)
root = ET.fromstring(PLOT.draw(m, new, picture=True).replace(' xmlns="http://www.w3.org/2000/svg"', ""))
bands = [r for r in root.iter("rect") if r.get("class") == "band"]                # from -25, -4 and +9 °C, every other one
assert m["bands"] == [-11, -4, 4, 9] and len(bands) == 3
assert all(f">{t}</text>" in page for t in ("-11", "-4", "+4", "+9"))
for g in root.iter("g"):                                                    # the legend stays inside the picture
    if g.get("class") == "key":
        assert float(g.get("transform")[10:].split()[0]) + 30 + 7 * len(g.find("text").text) <= PLOT.WIDTH
drawn = [g for g in root.iter("g") if (g.get("class") or "").startswith("mark")]
bright = [g for g in drawn if g.get("opacity") is None]
needed = [x for x in marks if x[0] in PLOT.NEEDED]                          # the published points: always drawn, never faded
assert len(needed) == len(m["points"]) == sum(g.get("class")[5:] in PLOT.NEEDED for g in bright) > 0
assert len(bright) - len(needed) == sum(x[5] == new for x in marks) > 0 and len(drawn) > len(bright)
# more units than colours: every one keeps its name and its line, none becomes a single report
one = {"kind": "run", "source": "https://github.com/Heronimonimo/HeishaOpt/issues/%d", "status": "verified", "size_kw": None,
       "summary": "", "round": "FR1", "model": "X"}
log = {"readings": [one | {"source": one["source"] % (900 + n), "who": f"owner{n}", "hz": 50 + n, "outdoor_c": t}
                    for n in range(20) for t in range(6)]}
rows, units = LP._readings("X", 5.0, log)
assert len(units) == 20 and {r["unit"] for r in rows} == set(range(20))
many = PLOT.draw(m | {"readings": rows, "units": units}, picture=True)
assert all(f"Unit #{900 + n}<" in many for n in range(20)) and PLOT.SINGLE not in many
assert many.count('class="high u') == 20 and PLOT.unit_colour(19) == PLOT.MORE
assert LP.fitted_steps("MDC05J3E5", [], []) == []
# cooling: a chart of its own, with no heating limit, point or reading in it, and nothing of it in the heating chart
cool = [one | {"source": one["source"] % 950, "who": "owner", "kind": k, "hz": hz, "outdoor_c": t}
        for t in range(16, 34) for k, hz in (("cool_min", 13.5), ("cool_run", 20 + t))]
heat, _ = LP._readings("X", 5.0, {"readings": [*log["readings"], *cool]})
cold, cold_units = LP._readings("X", 5.0, {"readings": [*log["readings"], *cool]}, cooling=True)
assert len(heat) == len(rows) and len(cold) == len(cool) and cold_units == ["#950"] and {r["kind"] for r in cold} == {"run", "min"}
c = PLOT.cooling(m | {"cooling": {"readings": cold, "units": cold_units}})
assert PLOT.lines(c) == [] and len(PLOT.marks(c)) == len(cool)
text = PLOT.draw(c, picture=True)
assert "in cooling by the outdoor temperature" in text and ">40 °C<" in text and "Usual steps" not in text and "Needed" not in text
assert "in cooling" not in PLOT.draw(m, picture=True) and ">20 °C<" in PLOT.draw(m, picture=True)
xs = [float(g.get("data-x")) for g in ET.fromstring(PLOT.draw(c)).iter("g") if g.get("data-x")]
assert PLOT.LEFT < min(xs) < max(xs) < PLOT.WIDTH - PLOT.RIGHT
print("limits page ok")
