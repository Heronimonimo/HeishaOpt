# The heat pumps' data and the fitted model

What HeishaOpt knows of each heat pump, and the fit of the one model it uses for all of them (ADR-0013). Python ≥ 3.12
with NumPy, no Home Assistant; run from the repository root. Only public data.

| | |
|---|---|
| `hw/data/` | the published points: the KEYMARK certificates (CSV), tested points, Panasonic's tables |
| `hw/hardware/` | per Model, Series and refrigerant what the manuals say; the Frequency logs; HeishaMon's names |
| `config/fitted.yaml` | the fit: which points, the assumptions, the parameters with their bounds |
| `fitted/` | `data.py` (points and values from the files), `fit.py`, `refrigerants.py` |
| `limits.py` | the frequency limits a heat pump uses |
| `limits_page.py` | charts of the limits with every reading behind them (needs SciPy) |
| `catalogue.py` | writes the Model catalogue, `custom_components/wp_optimizer/models/catalogue.json` |
| `support_table.py` | writes `docs/supported-models.md` |
| `check_model.py` | what is still missing for a Model |
| `keymark.py`, `table_points.py` | fetch and read the published points |
| `user_reports.py` | the accepted reports of users (workflow *User reports*) |

## Fitting again

After a change to the points, the heat pumps' values or `config/fitted.yaml` (needs SciPy; about 40 seconds):

    python -m tools.modelbuild.fitted.fit                          # fit and show how good it is
    python -m tools.modelbuild.fitted.fit --held-out               # each Series predicted by a fit without it
    python -m tools.modelbuild.fitted.fit --version 2026.12.27-4   # fit and write models/fitted_model.json

The version is the date and a number. After a change of refrigerant, superheat or subcooling also
`python -m tools.modelbuild.fitted.refrigerants` (needs CoolProp), which writes `models/refrigerants.npz`.
`tests/test_fitted_model_fresh.py` fails when either file no longer follows from the data; it repeats the fit.

The fit also holds a rule: a higher frequency never gives a higher COP (`cop_falls_with_hz` in `config/fitted.yaml`).
`tests/test_fitted_unit.py` checks it, and that the COP rises with warmer air and falls with warmer water.

A new fit changes every plan: look at the held-out error and at Panasonic's tables (never fitted) before shipping it.
Accepting it is the owner's decision.

## How to add a Model

1. **Model file** `hw/hardware/models/<code>.yaml`: copy a Model of the same Series, every value with its source, and
   add the code to the Series file's `models`. Its points: the Panasonic table in `hw/data/panasonic/`, the certificate
   in `hw/data/keymark/subtypes.yaml` (`python -m tools.modelbuild.keymark --refresh --subtypes <id>`).
2. **HeishaMon name**: an entry in `hw/hardware/heishamon_models.yaml` (`outdoor_code` or `same_as`).
3. **Check**: `python -m tools.modelbuild.check_model <code>` lists what is missing.
4. **Fit again** (above), so that the model knows the heat pump's values.
5. **Support it**: `python -m tools.modelbuild.catalogue --add <code>`, the owner's decision.

A new **Series** needs a file `hw/hardware/series/<S>.yaml` first: refrigerant, compressor displacement, coil air flow,
the outdoor temperatures of its frequency limits and the operating range. A Series whose displacement is only an
estimate goes in `estimated_displacement` (`config/fitted.yaml`): the fit then finds it.

After any other change to a Model file: `python -m tools.modelbuild.catalogue --refresh`. It rewrites the catalogue
and `docs/supported-models.md`; `tests/test_supported_models.py` fails while they differ from the files.

## Frequency limits: verified or proposed (ADR-0011)

- **Verified limits** live in the Model file only: `frequency_limits` rows on the Series grid and
  `frequency_max_steps`, every row with `verified: <YYYY-MM-DD>` (the day the owner signed it off) next to its source;
  `hardware_config.validate()` refuses a row or step without it. Verifying is the owner's decision. Which Models have
  them: the steerable ones in `docs/supported-models.md`.
- **Proposals** live in the Series' **Frequency log** (`hw/hardware/frequency_log/<SERIES>.yaml`, `frequency_log.py`):
  `proposals`, at most one per Model, with its date, a note and the same rows and steps, every value with its source.
  The log also keeps every reading behind them, one entry per source (kind cap / step / run / min / dhw / quiet /
  defrost / start; status verified / snippet / unverified / manual), the weak and the contradicting included. A
  research round imports its readings (`python -m tools.modelbuild.frequency_log import FILE.json --round FRn --date
  ... --note ...`), `summary` shows them per Model and outdoor band. `tests/test_frequency_log.py` validates every file.
- **Which value is used** (`limits.py`; `python -m tools.modelbuild.limits <code>` shows it): the verified one, else the
  Proposal. Every value carries its origin. Nine Models have a maximum that the last fit of the unit maps estimated;
  their Proposals say so.
- **In the fit** all Models take part with their points, but only a Steerable Model's limits count, as a lower and an upper
  boundary. No point is taken to be at a limit. After verifying limits: fit again.
- **State** (the catalogue's `state`): *Supported* (shadow mode only) or *Steerable* (the minimum and maximum verified
  at every grid point).

### When a frequency report comes in

1. Add its readings to the Series' log as a new round (`frequency_log import`, above).
2. Draw it: `python -m tools.modelbuild.limits_page <code>.png <code> --new` (needs SciPy and resvg-py). The new
   round stands out, earlier readings are faded; solid lines are the limits now, dotted what the fit suggests,
   diamonds the frequencies the fit needs for the KEYMARK (filled) and Panasonic (open) points. The
   shaded bands lie between Panasonic's usual steps (`page: steps_c` in `config/fitted.yaml`).
3. Adjust the Proposal where the picture asks for it (a maximum below readings that are certain, a step in another
   place), then `catalogue --refresh` and draw it again. Verifying a limit is the owner's decision.
4. Put the picture on the branch `plots` and in the reply on GitHub:
   `![limits](https://raw.githubusercontent.com/Heronimonimo/HeishaOpt/plots/<issue>-<code>.png)`.

Every Model at once: `python -m tools.modelbuild.limits_page OUT.html`; the site has it under *Frequency limits per
Model*.

The files stay in the integration's strict YAML subset (`custom_components/wp_optimizer/config.py`).
