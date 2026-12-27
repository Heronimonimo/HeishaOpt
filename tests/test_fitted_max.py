"""Fitted maxima (tools/modelbuild/fitted_max.py, owner 15 Dec 2026; ADR-0011): the bands round to 0.5 Hz and never rise
with the outdoor temperature, the cold band stays under a known colder step; every Proposal maximum that names a fit (the
maxima written into the Model files before ADR-0011, moved into the Frequency logs unchanged) agrees with its set."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import fitted_max as F, limits as LIM

# the Frequency logs: every fitted Proposal maximum as its named set gives it
assert F.check() == [], F.check()

# bands: 0.5 Hz, the warmer bands capped at the colder one; a set without the Model's bands gives None
par = {"fm_X_c": 67.3, "fm_X_m": 71.0, "fm_X_w": 66.1, "kw": 0.065, "t0": 7.2}
b = F.bands(par, "X")
assert (b["c"], b["m"], b["w"]) == (67.5, 67.5, 66.0), b
assert F.bands(par, "Y") is None
assert [F.band_of(t) for t in (-20, -7, -2, 4.9, 5, 20)] == ["c", "c", "m", "m", "w", "w"]
assert F.fitted_models({**par, "fm_Y_c": 1.0, "fs_X": 1.0}) == ["X", "Y"]

# a known step is an upper bound (owner, 15 Dec 2026): the split J's owner step kept by the fit, the bands fitted above;
# the steps now come from the Proposal (limits.inputs), as they came from the Model file
from tools.modelbuild.cycle_model import model as M
assert M.known_cold_steps("UD09JE5") == [(-11.0, 98.5), (-4.0, 73.5), (4.0, 69.5), (9.0, 63.5)] and M.known_cold_steps("UD07JE5") == [(-11.0, 86.0)]
assert M.step_cap({"steps": [(-11.0, 95.0)], "ta": -15.0}) == 95.0 and M.step_cap({"steps": [(-11.0, 95.0)], "ta": -7.0}) is None
assert M.step_cap({"steps": [(-11.0, 68.5), (None, 33.5)], "ta": 12.0}) == 33.5 and M.step_cap({"ta": 0.0}) is None
assert F.model_cap("UD09JE5") == 98.5 and F.model_cap("MDC05J3E5") == 68.5     # the J: its verified cold-band steps
assert F.model_cap("UDZ05KE5") == 69.5 and F.known_cap([{"up_to_c": -4, "max_hz": 60.0}]) is None   # a warmer step: no cap
fitted = [{"up_to_c": -11, "max_hz": 86.0, "source": "an owner"},
          {"up_to_c": None, "max_hz": 63.5, "source": LIM.FIT_TAG + "round X, set x)"}]
assert F.known_cap(fitted) == 86.0 and F.known_cap(fitted[1:]) is None
assert F.bands({"fm_X_c": 99.0, "fm_X_m": 70.0, "fm_X_w": 60.0}, "X", cap=86.0)["c"] == 86.0
print("fitted maxima ok")
