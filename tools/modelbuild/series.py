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
        # heatpumpmonitor.org systems with a class-2 heat meter (id: model code); 1554 has an 'other' meter
        'oem': {15: 'MDC05J3E5', 159: 'MDC07J3E5', 548: 'MDC07J3E5', 607: 'MDC07J3E5', 731: 'MDC07J3E5', 1554: 'MDC05J3E5'},
    },
}
