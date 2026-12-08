"""Series definitions: which model codes share hardware, their service-manual tables, rated fan speed and known
compressor-frequency steps (on the unit's own outdoor reading), and the public monitored systems per series."""
SERIES = {
    'J': {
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
}
