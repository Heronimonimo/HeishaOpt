"""The Series' fan curve rpm(f) for the Simple model (model.py): one shared curve over the compressor frequency
(the J's three rated points: 520 / 560 / 670 rpm at about 33 / 47 / 60 Hz; a Series file's fan_curve replaces it), and
the score grouping helper. The v9b/v9c study fits that lived here (polynomial properties) were removed on 13 Dec 2026.
"""


# rated heating air flow per Model (service manual PAPAMY2003034CE specification tables): 39.8 / 43.3 / 53.2 m³/min at
# 520 / 560 / 670 rpm; the coil air flow g and the fan power scale with it (fan power ~ speed³)
AIR = {'MDC05J3E5': 39.8, 'MDC07J3E5': 43.3, 'MDC09J3E5': 53.2}   # v9b only (reference)
FAN_PTS = [(33.0, 520.0), (47.0, 560.0), (60.0, 670.0)]          # (≈ rated Hz, rated rpm) of 5J / 7J / 9J
FAN_EXP = [0.75]
J_FAN_PTS = list(FAN_PTS)                                       # the default curve (a Series file's fan_curve overrides)


def use_fan_curve(pts) -> None:
    """The fan curve of the Series being fitted ([(Hz, rpm), (Hz, rpm), (Hz, rpm)]); None: the default (J) curve."""
    FAN_PTS[:] = list(pts) if pts else J_FAN_PTS


def rpm(f):
    (f0, r0), (f1, r1), (f2, r2) = FAN_PTS
    if f <= f1:
        return max(300.0, r0 + (r1 - r0) / (f1 - f0) * (f - f0))
    return min(900.0, r1 + (r2 - r1) / (f2 - f1) * (f - f1))


def p_fan(f):
    return min(0.090, 0.020 * (rpm(f) / 520.0) ** 3)


def _grp(es):
    return {'n': len(es), 'mape': round(sum(map(abs, es)) / len(es), 2), 'bias': round(sum(es) / len(es), 2)} if es else {}


