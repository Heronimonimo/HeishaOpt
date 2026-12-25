"""The model build's own data (ADR-0001, Q13): which public monitored units belong to which hardware, per build label.
The hardware itself (refrigerant, displacement, fans, airflow, plate exchanger, rated fan speeds) comes from the
integration's Series and Model files (tools/modelbuild/hw/hardware), read by hardware_config.py.

A build label is a Series (J, TC, L) or, for a Model fitted with its own sizes, a short name for that Model (L9: the
WH-WDG09LE5, a Model of the L Series). LABEL_HW gives the hardware (Series or Model) name of each label.

Which heatpumpmonitor.org systems are used, and why the others are not, is in the unit registry
(config/units.yaml, registry.py; docs/units.md): 'oem' and 'oem_excluded' below are filled from it. MID class-2 heat
meter AND a class-1 electricity meter only (owner's choice, 8 Dec 2026)."""
from __future__ import annotations

from . import core, registry

LABEL_HW = {'J': 'J', 'TC': 'TC', 'L': 'L', 'L9': 'WDG09LE5', 'M': 'M', 'H': 'H', 'H5': 'H5', 'TCH': 'TCH', 'TCH16': 'TCH16',
            'TC16': 'TC16', 'HS5': 'HS5', 'HS': 'HS', 'HS9': 'HS9', 'HS12': 'HS12', 'TCHS': 'TCHS', 'TCHS16': 'TCHS16', 'JS5': 'JS5',
            'JS': 'JS', 'K': 'K', 'K3': 'K3', 'TCK': 'TCK', 'K12': 'K12', 'K16': 'K16',
            'TCK16': 'TCK16'}

UNITS = {
    'J': {
        'name': 'Aquarea J generation monobloc (WH-MDC05/07/09J3E5), R32, 24 cm³ twin rotary',
        # the three variants share the outdoor unit (the tables fit one hardware model: f5ice579, 7 Dec 2026);
        # they differ in the frequency limit and the rated fan speed
        'models': ['MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5'],
        'freq_steps': {'MDC05J3E5': [[-11, 69.0], [-4, 59.0], [4, 47.0], [None, 35.0]]},   # others: learned (stage 2)
        'oem': {},                                          # from the registry
        # minimum compressor frequency (Hz) for --hz-floor. J monoblocks MDC05/07/09J3E5: 19-20 Hz on all three
        # (the owner's HeishaMon experience, 8 Dec 2026; also in the J Model files). Only set this where it is known for
        # the series: every other type needs its own point (no default).
        'hz_min': 19.5,
        'oem_excluded': {},                                 # from the registry: {id: reason}
    },
    'TC': {
        'name': 'Aquarea T-CAP J generation monobloc (WH-MXC09/12J), R32, 42 cm³ twin rotary 9JD420XBA22, 1.60 kg',
        # 09 and 12 share compressor, charge, coil and the 38-plate exchanger (service manual PAPAMY2110029CE); they differ
        # in fan speeds and the current limit. The E5 (1-phase) variants: their tables are taken as the E8 ones.
        'models': ['MXC09J3E8', 'MXC12J9E8'],
        'freq_steps': {},                                   # not documented in the service manual: learned
        # MID class-2 heat + class-1 electricity: 354 says MXC09J3E5, 229 MXC12J6E5; 682 'J series TCAP' 12 kW; 241 and
        # 440 'Aquarea T-Cap' 12 kW R32 (the H T-CAP is R410A, so J generation)
        'oem': {},                                          # from the registry
        # no 'hz_min': not documented for the T-CAP; find it before using --hz-floor
        'oem_excluded': {},                                 # from the registry: {id: reason}
    },
    'L': {
        'name': 'Aquarea L generation (WH-WDG05/07LE5, hydraulic split: the refrigerant circuit outdoors), R290, 7JD420XAA62',
        'models': ['WDG05LE5', 'WDG07LE5'],
        'freq_steps': {},
        'oem': {},                                          # from the registry
        'oem_excluded': {},                                 # from the registry: {id: reason}
    },
    'L9': {
        'name': 'Aquarea L generation WH-WDG09LE5, R290, 7JD420XAA62: the L compressor and coil with its own plate '
                'exchanger part, 0.04 kg more charge and a stronger fan (74 m³/min)',
        'models': ['WDG09LE5'],
        'freq_steps': {},
        'oem': {},                                          # from the registry
        'oem_excluded': {},                                 # from the registry: {id: reason}
    },
    'M': {
        'name': 'Aquarea T-CAP M generation (WH-WXG09/12ME5, WXG09/12/16ME8, hydraulic split), R290, scroll with vapour '
                'injection through an economiser (compressor model and displacement not published)',
        # 09/12 share compressor, charge, coil and the 36-plate exchanger (service manual PCZ2411004CE); the 16 has 44 plates
        'models': ['WXG09ME5', 'WXG12ME5', 'WXG09ME8', 'WXG12ME8', 'WXG16ME8'],
        'freq_steps': {},
        'oem': {},                                          # from the registry (441, 605, 1461: out until M1/M1U decide)
        'oem_excluded': {},
    },
    # The H generation (R410A): no public monitored unit (heatpumpmonitor.org public list, 9 Dec 2026: no Panasonic
    # R410A system), so these labels are fitted on the service manual's capacity tables only (start_values, plain from
    # <label>_prior.json or --anchored on the shipped fitted model; fit round H1).
    'H': {
        'name': 'Aquarea H generation monobloc (WH-MDC07/09H3E5), R410A, 5KD240XCC21 24 cm³ twin rotary, 1.35 kg',
        'models': ['MDC07H3E5', 'MDC09H3E5'],
        'freq_steps': {},
        'oem': {},
        'oem_excluded': {},
    },
    'H5': {
        'name': 'Aquarea H generation monobloc WH-MDC05H3E5, R410A, 5RD132XBE21 (13.2 cm³ from the part code), 1.3 kg',
        'models': ['MDC05H3E5'],
        'freq_steps': {},
        'oem': {},
        'oem_excluded': {},
    },
    'TCH': {
        'name': 'Aquarea T-CAP H generation monobloc (WH-MXC09H3E8, MXC12H9E8), R410A, 5JD420XBA22 (42 cm³), 2.30 kg',
        'models': ['MXC09H3E8', 'MXC12H9E8'],
        'freq_steps': {},
        'oem': {},
        'oem_excluded': {},
    },
    'TCH16': {
        'name': 'Aquarea T-CAP H generation monobloc WH-MXC16H9E8, R410A, 5JD650XBA22 (65 cm³), 2.35 kg',
        'models': ['MXC16H9E8'],
        'freq_steps': {},
        'oem': {},
        'oem_excluded': {},
    },
}


# Table-only labels (fit round TF1, 10 Dec 2026): every other Series with reference tables and no public monitored unit,
# fitted on its Panasonic tables (service manual or catalogue) and HP KEYMARK data like the H family. The models and
# hardware come from the Series files; the labels below are the Series themselves.
for _sid in ('TC16', 'HS5', 'HS', 'HS9', 'HS12', 'TCHS', 'TCHS16', 'JS5', 'JS', 'K', 'K3', 'TCK', 'K12', 'K16', 'TCK16'):
    UNITS[_sid] = {'name': None, 'models': None, 'freq_steps': {}, 'oem': {}, 'oem_excluded': {}}


for _label in UNITS:
    UNITS[_label]['oem'], UNITS[_label]['oem_excluded'] = registry.for_label(_label)


def _view(label: str) -> dict:
    """The label's definition as the build modules use it: the unit lists here, the hardware from the files ('hw': the
    constants (the first cycle model's (v9) names) of the label's hardware, its Series' under its own; 'fan_rated' from the Model files)."""
    HC = core.load_module('hardware_config')
    series, models = HC.load_series(), HC.load_models()
    hw = LABEL_HW[label]
    if hw in series:
        const = HC.constants(series[hw])
    else:
        m = models[hw]
        const = {**HC.constants(series[m['series']]), **HC.constants(m)}
    u = dict(UNITS[label])
    if hw in series:                                        # a table-only label: name and Models from its Series file
        u['name'] = u['name'] or series[hw].get('name')
        u['models'] = u['models'] or list(series[hw].get('models') or [])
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
