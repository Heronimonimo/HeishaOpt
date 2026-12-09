"""Series definitions: which model codes share hardware, their service-manual tables, rated fan speed and known
compressor-frequency steps (on the unit's own outdoor reading), and the public monitored systems per series."""
SERIES = {
    'J': {
        'hw': {'_fluid': 'R32', 'V': 2.4e-05, 'fan700': 0.103},
        'name': 'Aquarea J generation monobloc (WH-MDC05/07/09J3E5), R32, 24 cm³ twin rotary',
        'models': ['MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5'],
        # the three variants share the outdoor unit (the tables fit one hardware model: f5ice579, 7 Dec 2026);
        # they differ in the frequency limit and the rated fan speed
        'fan_rated': {'MDC05J3E5': 520.0, 'MDC07J3E5': 560.0, 'MDC09J3E5': 670.0},
        'freq_steps': {'MDC05J3E5': [[-11, 69.0], [-4, 59.0], [4, 47.0], [None, 35.0]]},   # others: learned (stage 2)
        # heatpumpmonitor.org systems used: MID class-2 heat meter AND a class-1 electricity meter only (owner's choice,
        # 8 Dec 2026). The tests showed non-MID units read ~10-25 % off (15: a step between winters; 1554: 'other' meters)
        'oem': {159: 'MDC07J3E5', 548: 'MDC07J3E5', 607: 'MDC07J3E5', 731: 'MDC07J3E5'},
        # minimum compressor frequency (Hz) for stage2 --hz-floor. J monoblocks MDC05/07/09J3E5: 19-20 Hz on all three
        # (the owner's HeishaMon experience, 8 Dec 2026; not found in the extracted service-manual tables). Only set this
        # where it is known for the series: every other type needs its own point (no default).
        'hz_min': 19.5,
        # left out (not MID): 15 (EmonTx electricity, metering step around Dec 2025), 1554 (pulse + 'other' heat meter),
        # 1501 / 1511 (heat-pump integration readings). Unidentified: 407 ('Aquarea' 9 kW R32, MID; J or K?)
        'oem_excluded': {15: 'MDC05J3E5', 1554: 'MDC05J3E5'},
    },
    'TC': {
        'hw': {'_fluid': 'R32', 'V': 4.2e-05, 'fan700': 0.206,   # 2 fans (60 W each, top / bottom)
               'air520': 78.2 / 60.0},     # m³/s at 520 rpm: 69.2 m³/min at 440/480 (09), 76.8 at 490/530 (12)
        'name': 'Aquarea T-CAP J generation monobloc (WH-MXC09/12J), R32, 42 cm³ twin rotary 9JD420XBA22, 1.60 kg',
        # 09 and 12 share compressor, charge, coil and the 38-plate exchanger (service manual PAPAMY2110029CE); they differ
        # in fan speeds (two fans, heating 440/480 vs 490/530 rpm: the mean used) and the current limit. The E5 (1-phase)
        # variants have the same charge and COPs (no E5 manual found): their tables are taken as the E8 ones.
        'models': ['MXC09J3E8', 'MXC12J9E8'],
        'fan_rated': {'MXC09J3E8': 460.0, 'MXC12J9E8': 510.0},
        'freq_steps': {},                                   # not documented in the service manual: learned
        # heatpumpmonitor.org, MID class-2 heat + class-1 electricity: 354 says MXC09J3E5, 229 MXC12J6E5; 682 'J series
        # TCAP' 12 kW; 241 and 440 'Aquarea T-Cap' 12 kW R32 (the H T-CAP is R410A, so J generation)
        'oem': {354: 'MXC09J3E8', 229: 'MXC12J9E8', 682: 'MXC12J9E8', 241: 'MXC12J9E8', 440: 'MXC12J9E8'},
        # no 'hz_min': not documented for the T-CAP; find it before using --hz-floor
        'oem_excluded': {407: 'unknown (Aquarea R32 9 kW: J monobloc or T-CAP?)', 622: '25 kW T-Cap (cascade?)'},
    },
    'L': {
        'hw': {'_fluid': 'R290', 'V': 4.2e-05, 'fan700': 0.103,  # V inferred from the part number
               'air520': 53.6 / 60.0},     # m³/s at 520 rpm: 45.0 m³/min at 440 (05), 51.0 at 490 (07)
        'name': 'Aquarea L generation (WH-WDG05/07LE5, hydraulic split: the refrigerant circuit outdoors), R290, 7JD420XAA62',
        # service manual PAPAMY2307068CE: one compressor for all three, charge 0.96/0.96/1.00 kg, 05 and 07 identical
        # but for the main board, the 09 has another plate exchanger part; the pump is in the indoor unit
        'models': ['WDG05LE5', 'WDG07LE5'],
        'fan_rated': {'WDG05LE5': 440.0, 'WDG07LE5': 490.0},
        'freq_steps': {},
        'oem': {375: 'WDG05LE5', 644: 'WDG05LE5', 648: 'WDG05LE5', 405: 'WDG07LE5'},
        'fluid': 'R290',
        'oem_excluded': {},
    },
    'L9': {
        'hw': {'_fluid': 'R290', 'V': 4.2e-05, 'fan700': 0.103,
               'air520': 68.7 / 60.0},     # m³/s at 520 rpm: 74.0 m³/min at 560 (another fan duty than the 05/07)
        'name': 'Aquarea L generation WH-WDG09LE5, R290, 7JD420XAA62: the L compressor and coil with its own plate '
                'exchanger part, 0.04 kg more charge and a stronger fan (74 m³/min)',
        'models': ['WDG09LE5'],
        'fan_rated': {'WDG09LE5': 560.0},
        'freq_steps': {},
        'oem': {429: 'WDG09LE5', 672: 'WDG09LE5', 936: 'WDG09LE5'},
        'fluid': 'R290',
        'oem_excluded': {},
    },

}
