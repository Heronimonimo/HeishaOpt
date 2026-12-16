# HP KEYMARK data (raw CSV exports)

Each `<subtype>.csv` here is the unmodified CSV export of one certified heat pump subtype from the HP KEYMARK
database at [heatpumpkeymark.com](https://www.heatpumpkeymark.com/), downloaded on the date `subtypes.yaml` gives
as `fetched`. Certificate holder: Panasonic Marketing Europe GmbH; certification body: DIN CERTCO. The data is
published by the HP KEYMARK certification scheme.

**These files are not covered by this repository's licence.** They are kept here unchanged, with their source, so
the model build is reproducible and every fitted point can be traced to the certified data. All rights of the scheme
owner and the certificate holder are unaffected; for the authoritative and current data, use the KEYMARK database
itself.

- `subtypes.yaml`: which Models take their data from which subtype (certificate, certification date, fetch date),
  plus the points the fit leaves out (`exclusions`) and corrects (`corrections`), each with its reason and source.
- Nothing derived is stored: the declared points (EN 14825 part load, EN 14511 rated points, declared standby
  powers) are computed from these files by `tools/modelbuild/hw/keymark_data.py` (ADR-0011).
- Refresh: `python -m tools.modelbuild.keymark --refresh`, then review `git diff` of this folder.
