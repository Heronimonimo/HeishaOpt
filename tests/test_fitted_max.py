"""Fitted maxima (tools/modelbuild/fitted_max.py, owner 15 Dec 2026): every Model-file maximum marked as the fit's own
agrees with the set its source names, the bands round to 0.5 Hz and never rise with the outdoor temperature, and an
owner's or a manual's maximum is never overwritten."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild import fitted_max as F

# the shipped files: every fitted row as its named set gives it
assert F.check() == [], F.check()

# bands: 0.5 Hz, the warmer bands capped at the colder one; a set without the Model's bands gives None
par = {"fm_X_c": 67.3, "fm_X_m": 71.0, "fm_X_w": 66.1, "kw": 0.065, "t0": 7.2}
b = F.bands(par, "X")
assert (b["c"], b["m"], b["w"]) == (67.5, 67.5, 66.0), b
assert F.bands(par, "Y") is None
assert [F.band_of(t) for t in (-20, -7, -2, 4.9, 5, 20)] == ["c", "c", "m", "m", "w", "w"]
assert F.fitted_models({**par, "fm_Y_c": 1.0, "fs_X": 1.0}) == ["X", "Y"]

TEXT = '''model: "X"
frequency_limits:
  - outdoor_c: -10
    min_hz: 19.0
    max_hz: 60.0
    source: "minimum: owners; maximum: estimated from the fit (round OLD, set old: a (nested) note); replaces 86 Hz"
    max_hz_confidence: "low"
  - outdoor_c: 2
    min_hz: 19.0
    max_hz: 50.0
    source: "minimum: owners; maximum: an owner's reading"
    max_hz_confidence: "medium"
pump: {}
'''
new, changes = F.update_text(TEXT, "X", par, "NEW", "new_set")
assert changes == [(-10.0, 60.0, 67.5)], changes
assert "max_hz: 67.5" in new and "max_hz: 50.0" in new                    # the owner's row untouched
assert "round NEW, set new_set:" in new and "round OLD" not in new and "; replaces 86 Hz" in new
assert new.endswith("pump: {}\n")
try:                                                                       # a Model with no fitted row: refused
    F.update_text(TEXT.replace("estimated from the fit", "a manual"), "X", par, "NEW", "new_set")
    raise AssertionError("a Model without a fitted maximum must be refused")
except SystemExit:
    pass
print("fitted maxima ok")
