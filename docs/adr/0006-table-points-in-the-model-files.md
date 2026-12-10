# The manufacturer table points live in the Model files, each with its source; cycling KEYMARK points are kept but marked

Status: accepted (owner, 10 Dec 2026). Extends ADR-0004 (every value with its source; its "reference points").

## Context
- The Panasonic capacity tables were Python dicts (`reference_tables_data.py`, `reference_tables_catalogue.py`, and
  `tools/modelbuild/tables.py` SUPPLEMENT); the HP KEYMARK data were fetched at build time and never committed; a few
  Model files carried a copy of KEYMARK's average-climate points (via the FZJ hplib CSVs) as `reference_points`.
- KEYMARK's EN 14825 declared points are part load on the climate's building load line. Where the unit's minimum
  capacity is above the load it runs on/off and the declared COPd includes the cycling loss (Cdh): such a point is not
  a steady operating point of the cycle model. Check of 10 Dec (studies/ratedcheck.py): the average-climate +7 °C bin
  is mostly cycling, +12 °C always, colder +7 cycling, colder +2 about half; warmer +2/+7 modulate.
- The EN 14511 rated points (A7/W35, A7/W55) of KEYMARK equal the Panasonic table point for nearly every Model.

## Decision
1. Every Model file has a section `table_points` with `sources` (one entry per document: `id`, `kind` panasonic or
   keymark, and its reference: the service manual's order number and section, the catalogue page, the product sheet;
   for KEYMARK the subtype id, certificate number, certification date, unit, holder, CSV URL and fetch date) and `points`
   (each with `src` = a source id). The integration and the model build read only these files.
2. Panasonic: the full-load table as printed (`heat_kw`, `elec_kw` at `outdoor_c`, `water_c`; the source lists the
   table's axes, so a cell outside the operating range stays "outside"). The source marked `reference_table: true` is
   the integration's reference table (`reference_tables_data.TABLES`, unchanged in content); other Panasonic sources
   (a product sheet's EN 14511 points, a medium-confidence reading, a sister Model's catalogue table) are fitted by the
   model build only (`SUPPLEMENT`). Catalogue tables of outdoor units without a Model file stay in
   `reference_tables_catalogue.NO_MODEL_FILE` until one exists.
3. KEYMARK (owner's decision, overriding "KEYMARK never committed" for these points; the raw CSVs stay out of the
   repository): all three climates (average, colder, warmer), both applications (W35, W55), every declared bin
   (A −7, B +2, C +7, D +12, E TOL, F Tbiv, G −15; a Tbiv or TOL on a fixed bin is one point, e.g. `bin: "E=F"`), with
   Pdh (`heat_kw`), COPd (`cop`), `elec_kw` = Pdh/COPd, the water-out temperature of EN 14825's variable-outlet schedule,
   Prated and the building load Ph(Tj) = Prated·(Tj − 16)/(Tdesign − 16) (Tdesign −10 average, −22 colder, +2 warmer).
4. A KEYMARK point with Pdh > 1.02·Ph is kept in the file with `cycling: true` and its reason; fits and scores never use
   it (`tables.keymark_points` leaves it out). Kept rather than dropped so the file shows what was certified and why a
   point is not fitted.
5. The EN 14511 rated point is kept once: where it equals the Panasonic table point (within 1 %) only the table point
   exists and the KEYMARK source notes it (`rated_note`, and the rated values as `rated_w35_*` / `rated_w55_*`, which
   set the EN 14825 flow); where it differs (UD12/16HE5/HE8 at W55: 1.5 %) it is a KEYMARK point of its own.
6. Generated, not hand-edited: `python -m tools.modelbuild.table_points --keymark-cache <dir> --write` (fetches the
   subtypes of `keymark.SUBTYPES`, keeps the Panasonic part), `tools/extract_capacity_tables.py` and
   `tools/extract_catalogue_tables.py` write the Panasonic part (keeping the KEYMARK part). `hardware_config.validate`
   checks the section (source references, point fields, axes, elec = heat/COP, a reason for each cycling point).

## Consequences
- The fits read the filtered KEYMARK points from the files: no KEYMARK fetch in the fit jobs, and the warmer climate,
  the +12 °C bin and Tbiv/TOL enter the table fits where the unit modulates. `reference_points` (the hplib copy) is
  removed: the KEYMARK points replace it.
- Model files grow to about 650 lines; they are read once at import (PyYAML in Home Assistant).
- A new KEYMARK certificate or a Panasonic table for a Model is a pull request on its Model file.
