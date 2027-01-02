"""The shipped fitted model still follows from its data (ADR-0013): fitted_model.json holds the hardware files' values and
config/fitted.yaml's assumptions, the fit repeated on the points gives the same electricity, and refrigerants.npz the
equation of state. If it fails: tools/modelbuild/README.md, "Fitting again"."""
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tools.modelbuild.fitted import data, fit, refrigerants  # noqa: E402

shipped = json.load(open(fit.OUT, encoding="utf-8"))
assert shipped["units"] == json.loads(json.dumps(data.units())), "a heat pump's values changed: fit again"
assert shipped["fixed"] == json.loads(json.dumps(data.config()["fixed"])), "an assumption changed: fit again"
assert list(shipped["theta"]) == list(fit.NAMES), "the parameters changed: fit again"

with np.load(refrigerants.OUT) as have:
    names = {k.split("_")[0] for k in have}
    assert names == {u["ref"] for u in data.units().values()}
    for name in names:
        for key, want in refrigerants.table(name).items():
            assert np.allclose(have[f"{name}_{key}"], want, rtol=1e-5), f"{name} {key}: write refrigerants.npz again"

# the tests' air: the wet bulb 1 K below it, at every temperature
assert [round(data.humidity(t)) for t in (-15, -10, -7, 2, 7, 12)] == [51, 66, 72, 84, 87, 89]

points, theta = data.points(), np.array(list(shipped["theta"].values()))
assert len(points["code"]) > 1000 and set(points["kind"]) == {"keymark", "tested"}
off = fit.score(theta, points)
assert abs(off).mean() < 0.065 and abs(off.mean()) < 0.01, (abs(off).mean(), off.mean())
tables = fit.score(theta, data.points(("panasonic",)))                       # never fitted
assert abs(tables).mean() < 0.06, abs(tables).mean()
again = fit.fit(points)
moved = abs(fit.predict(again, points)[0] / fit.predict(theta, points)[0] - 1)
assert moved.mean() < 0.005, f"the points changed: fit again ({100 * moved.mean():.2f} % other electricity)"
assert fit.cop_slopes(theta).max() < 0 < fit.cop_rises(theta).min()              # the COP rules, where the fit checks them
print("fitted model fresh ok")
