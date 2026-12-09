"""The model build's own data (ADR-0001, Q13): which public monitored units belong to which hardware, per build label.
The hardware itself (refrigerant, displacement, fans, airflow, plate exchanger, rated fan speeds) comes from the
integration's Series and Model files (custom_components/wp_optimizer/hardware), read by hardware_config.py.

A build label is a Series (J, TC, L) or, for a Model fitted with its own sizes, a short name for that Model (L9: the
WH-WDG09LE5, a Model of the L Series). LABEL_HW gives the cycle model's hardware name of each label.

heatpumpmonitor.org systems used: MID class-2 heat meter AND a class-1 electricity meter only (owner's choice,
8 Dec 2026). The tests showed non-MID units read ~10-25 % off (15: a step between winters; 1554: 'other' meters)."""
from __future__ import annotations

from . import core

LABEL_HW = {'J': 'J', 'TC': 'TC', 'L': 'L', 'L9': 'WDG09LE5', 'M': 'M'}

UNITS = {
    'J': {
        'name': 'Aquarea J generation monobloc (WH-MDC05/07/09J3E5), R32, 24 cm³ twin rotary',
        # the three variants share the outdoor unit (the tables fit one hardware model: f5ice579, 7 Dec 2026);
        # they differ in the frequency limit and the rated fan speed
        'models': ['MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5'],
        'freq_steps': {'MDC05J3E5': [[-11, 69.0], [-4, 59.0], [4, 47.0], [None, 35.0]]},   # others: learned (stage 2)
        'oem': {159: 'MDC07J3E5', 548: 'MDC07J3E5', 607: 'MDC07J3E5', 731: 'MDC07J3E5'},
        # minimum compressor frequency (Hz) for joint_fit --hz-floor. J monoblocks MDC05/07/09J3E5: 19-20 Hz on all three
        # (the owner's HeishaMon experience, 8 Dec 2026; also in the J Model files). Only set this where it is known for
        # the series: every other type needs its own point (no default).
        'hz_min': 19.5,
        # left out (not MID): 15 (EmonTx electricity, metering step around Dec 2025), 1554 (pulse + 'other' heat meter),
        # 1501 / 1511 (heat-pump integration readings). Unidentified: 407 ('Aquarea' 9 kW R32, MID; J or K?)
        'oem_excluded': {15: 'MDC05J3E5', 1554: 'MDC05J3E5'},
    },
    'TC': {
        'name': 'Aquarea T-CAP J generation monobloc (WH-MXC09/12J), R32, 42 cm³ twin rotary 9JD420XBA22, 1.60 kg',
        # 09 and 12 share compressor, charge, coil and the 38-plate exchanger (service manual PAPAMY2110029CE); they differ
        # in fan speeds and the current limit. The E5 (1-phase) variants: their tables are taken as the E8 ones.
        'models': ['MXC09J3E8', 'MXC12J9E8'],
        'freq_steps': {},                                   # not documented in the service manual: learned
        # MID class-2 heat + class-1 electricity: 354 says MXC09J3E5, 229 MXC12J6E5; 682 'J series TCAP' 12 kW; 241 and
        # 440 'Aquarea T-Cap' 12 kW R32 (the H T-CAP is R410A, so J generation)
        'oem': {354: 'MXC09J3E8', 229: 'MXC12J9E8', 682: 'MXC12J9E8', 241: 'MXC12J9E8', 440: 'MXC12J9E8'},
        # no 'hz_min': not documented for the T-CAP; find it before using --hz-floor
        'oem_excluded': {407: 'unknown (Aquarea R32 9 kW: J monobloc or T-CAP?)', 622: '25 kW T-Cap (cascade?)'},
    },
    'L': {
        'name': 'Aquarea L generation (WH-WDG05/07LE5, hydraulic split: the refrigerant circuit outdoors), R290, 7JD420XAA62',
        'models': ['WDG05LE5', 'WDG07LE5'],
        'freq_steps': {},
        'oem': {375: 'WDG05LE5', 644: 'WDG05LE5', 648: 'WDG05LE5', 405: 'WDG07LE5'},
        'oem_excluded': {},
    },
    'L9': {
        'name': 'Aquarea L generation WH-WDG09LE5, R290, 7JD420XAA62: the L compressor and coil with its own plate '
                'exchanger part, 0.04 kg more charge and a stronger fan (74 m³/min)',
        'models': ['WDG09LE5'],
        'freq_steps': {},
        'oem': {429: 'WDG09LE5', 672: 'WDG09LE5', 936: 'WDG09LE5'},
        'oem_excluded': {},
    },
    'M': {
        'name': 'Aquarea T-CAP M generation (WH-WXG09/12ME5, WXG09/12/16ME8, hydraulic split), R290, scroll with vapour '
                'injection through an economiser (compressor model and displacement not published)',
        # 09/12 share compressor, charge, coil and the 36-plate exchanger (service manual PCZ2411004CE); the 16 has 44 plates
        'models': ['WXG09ME5', 'WXG12ME5', 'WXG09ME8', 'WXG12ME8', 'WXG16ME8'],
        'freq_steps': {},
        # MID class-2 heat + class-1 electricity, 'Aquarea M' 9 kW / 'T-Cap M' 12 kW (the non-T-CAP WDG M exists only as
        # 12/16 kW, so a 9 kW M is a WXG). The phase from the electricity meter: SDM630 (3-phase) -> ME8, SDM120 -> ME5.
        # 1461: about 31 % data coverage. 441: data_flag 1 ('does this system have a booster heater').
        'oem': {441: 'WXG09ME8', 605: 'WXG09ME5', 1461: 'WXG12ME8'},
        'oem_excluded': {},
    },
}


def _view(label: str) -> dict:
    """The label's definition as the build modules use it: the unit lists here, the hardware from the files ('hw': the
    cycle-model constants of the label's hardware, its Series' under its own; 'fan_rated' from the Model files)."""
    HC = core.load_module('hardware_config')
    series, models = HC.load_series(), HC.load_models()
    hw = LABEL_HW[label]
    if hw in series:
        const = HC.constants(series[hw])
    else:
        m = models[hw]
        const = {**HC.constants(series[m['series']]), **HC.constants(m)}
    u = UNITS[label]
    return {**u, 'hw_name': hw, 'hw': const,
            'fan_rated': {c: HC.value(models[c].get('fan_rated_rpm')) for c in u['models'] if c in models}}


class _Series(dict):
    """SERIES[label]: built on first use (the build modules import this before the integration's modules are loaded)."""

    def __missing__(self, label):
        if label not in UNITS:
            raise KeyError(label)
        self[label] = v = _view(label)
        return v

    def __iter__(self):
        return iter(UNITS)

    def __len__(self):
        return len(UNITS)

    def __contains__(self, label):
        return label in UNITS

    def keys(self):
        return UNITS.keys()

    def values(self):
        return [self[k] for k in UNITS]

    def items(self):
        return [(k, self[k]) for k in UNITS]


SERIES = _Series()
