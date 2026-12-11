"""The Panasonic heating capacity tables, read from the Model files (ADR-0006): each Model's `table_points` section in
hardware/models/<code>.yaml holds its manufacturer points with their sources (the service manual's 'Heating Capacity
Table', the Aquarea catalogue's capacity tables, a product sheet; and the HP KEYMARK declared points, which only the
model build uses).

TABLES: {code: {name, source, water, outdoor, cap, pin}} for every Model whose Panasonic source is marked
`reference_table: true` (the integration's reference table); cap / pin: [outdoor row][water-out column] in W, None =
outside the operating range; plus the catalogue tables of outdoor units without a Model file yet
(reference_tables_catalogue.NO_MODEL_FILE). SUPPLEMENT: the other Panasonic sources (fitted by the model build, not a reference table).
"""
from __future__ import annotations

from . import hardware_config
from .reference_tables_catalogue import NO_MODEL_FILE


def _tables(reference: bool) -> dict:
    out = {}
    for code, doc in hardware_config.load_models().items():
        for t in hardware_config.panasonic_tables(doc):
            if bool(t["entry"].get("reference_table")) == reference:
                out[code] = {k: v for k, v in t.items() if k != "entry"}
                break
    if reference:
        out.update({k: v for k, v in NO_MODEL_FILE.items() if k not in out})   # catalogue tables without a Model file
    return dict(sorted(out.items()))                  # by model code (the model choice lists them so)


TABLES = _tables(True)
SUPPLEMENT = _tables(False)
