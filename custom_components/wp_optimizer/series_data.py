"""Series models: the refrigerant model (refrigerant.py) fitted once, off this machine, on public monitored units of the
same hardware (tools/modelbuild, GitHub Actions; heatpumpmonitor.org data, CC BY 4.0). A unit then needs only ONE local
number, its power level (series_live.py). Generated from tools/modelbuild/series_Y.json; do not edit by hand."""

SERIES = {
    "J": {
        "name": "Aquarea J monobloc (WH-MDC05/07/09J3E5), R32, 24 cm³ twin rotary",
        "models": ("MDC05J3E5", "MDC07J3E5", "MDC09J3E5"),
        "hz_min": 19.5,              # the J minimum compressor frequency (all three; the owner's HeishaMon experience)
        "newton": True,              # solved to convergence (as fitted)
        "source": ("iteration Y (8 Dec 2026, run 48167405654): 4 MID-metered MDC07J3E5 units on heatpumpmonitor.org "
                   "(159, 548, 607, 731), 1-minute steady rows before 1 Nov 2026, air from the weather archive, one level "
                   "factor per unit (0.95-1.06), soft 19.5 Hz floor; held-out November 2026: 2.4-3.1 % per steady minute "
                   "with a local level factor"),
        "params": {
            "V": 2.4e-05,
            "bwc": 0.0,
            "dis_tau": 0.0,
            "dpd": 502.565658,
            "dpo": 0.0,
            "dps": 2.842851,
            "dto": 0.0,
            "e1": 0.057,
            "e2": 0.3,
            "es": 0.0,
            "eta": 0.893,
            "ev0": 1.0,
            "fan700": 0.103,
            "fg": 1.0,
            "fl": 1.0,
            "flat": 1.0,
            "fx0": 0.0,
            "gmc": 0.0,
            "hzo": 0.0,
            "hzs": 1.044152,
            "ipa": 12.0,
            "ipr": 0.03,
            "k4w": 0.003055,
            "kf1": 0.0,
            "kf2": 0.0,
            "kfr": 0.0,
            "khx": 0.0,
            "kice": 0.269128,
            "kinv": 0.028816,
            "kinv2": 0.0,
            "kl": 0.086,
            "klx": 0.546779,
            "ksh": 0.0,
            "kv": 0.0,
            "kwl": 0.005,
            "nr": 0.8,
            "nw": 0.7,
            "offd": 3.0,
            "offe": 0.0,
            "offh": -1.9,
            "offl": 0.0,
            "paf": 0.0,
            "pcold": 0.0,
            "pref": 0.0,
            "prun": 0.0,
            "rc": 0.0,
            "sbh": 0.0,
            "sh": 0.986735,
            "shh": 0.0,
            "su_a": 0.0,
            "su_tau": 15.0,
            "sub": 0.300916,
            "tcr": 0.0,
            "two": 0.0,
            "uac": 0.681725,
            "uae": 0.367148,
            "uar": 6.410817,
            "uaw": 7.7,
            "uax": 1.261375
        },
    },
}


def for_model(key: str | None) -> tuple[str, dict] | None:
    """(series id, spec) for a capacity-table key (e.g. MDC05J3E5), or None when no series model covers it."""
    if not key:
        return None
    for sid, spec in SERIES.items():
        if key in spec["models"]:
            return sid, spec
    return None
