# Contributing and releases

[![Buy me a coffee on Ko-fi](https://img.shields.io/badge/Buy%20me%20a%20coffee-Ko--fi-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/heronimonimo)

HeishaOpt is a hobby project, free to use and change. Reports, Model data and code help most; a coffee on Ko-fi is welcome too, but never expected.

## Branches

| Branch | Purpose |
|---|---|
| `main` | Stable. Only released versions; HACS installs these by default. |
| `dev` | Development. All changes land here first (via short-lived feature branches), and the maintainer's own installation runs it. |

Feature branches start from `dev` and are merged back into `dev`. `main` only receives `dev` at a release.

**Merging into `dev` (also when several branches land at once):**
1. Merge the latest `origin/dev` into your branch and push it; wait until *Tests* is green on the branch.
2. Push that exact commit to `dev` as a fast-forward (`git push origin HEAD:dev`). Do not create a new merge commit on `dev`.
3. If the push is rejected because `dev` moved meanwhile, go back to step 1 (only the new combination is tested).

*Tests* skips the suite when the same file tree already passed in an earlier run (the `gate` job), so the fast-forward
in step 2 costs no second run. On `dev` and `main` a running *Tests* is never cancelled by a newer push (the newer one
waits); on work branches a newer push cancels the older run.

## Changelog

Every change that a user could notice gets a line in `CHANGELOG.md` under **[Unreleased]**, in *Added*, *Changed*, *Fixed* or *Removed*, in the same commit as the change. Write it for users: what changes for them, and anything they must do after updating (a setting to check, a restart, a dashboard update).

## Tunable values

Every tunable value lives in `custom_components/wp_optimizer/tuning.yaml`, not in the code: thresholds, time limits, windows, fit and control settings, the identified heat-pump behaviour (check clock, step table, frequency model), and the initial model parameters (`model_defaults`). The definition of every setting is in `settings.yaml` (`settings_numbers`, `settings_selects`, `settings_switches`, `settings_times`: name, range, step, unit, default, icon, expert). `config.py` reads both once at import; the modules keep their constant names (`PERIOD_S = CFG["checkctl"]["period_s"]`). Give every new value a comment with its unit, its meaning and the evidence behind it. What stays in code: physics and unit constants, the service manual's deice rule, the capacity tables, entity ids and topic patterns, and numerical guards. `tests/test_settings.py` fails on an entry that no code reads.

The file must stay inside the YAML subset that the fallback parser in `config.py` reads exactly as PyYAML does (it is used where PyYAML is not installed, like the tests): 2-space indentation, plain identifier keys, block lists (`- ...`) and one-line inline lists (`[a, b]`), numbers (`1`, `-2`, `0.5`; an exponent needs a dot and a sign: `1.0e-9`), `true` / `false` / `null`, and double-quoted strings. Unquoted strings, `yes`/`no`/`on`/`off` (also as keys), `1e-9`, leading zeros, tabs, anchors, single quotes and multi-line strings are rejected with the line number.

## Releases

1. On `dev`: move the *[Unreleased]* block to a new version heading `## [YYYY.M.P] - YYYY-MM-DD`, set `version` in `custom_components/wp_optimizer/manifest.json`, update the compare links at the bottom of the changelog, run all tests (`for f in tests/test_*.py; do python3 $f; done`).
1. **Update the README** to match the release: features, settings, sources and sensors that were added, changed or removed.
1. **Check the panel** (`custom_components/wp_optimizer/frontend/heishaopt-panel.js`) against the version: every series, entity key and attribute it reads exists (`panel.PANEL_ATTR_KEYS`, the entity keys), new plan fields or sensors are shown, and renamed or removed settings are updated in its settings rows. Look at the *panel-preview* artifact of the Tests run.
2. Merge `dev` into `main` (fast-forward), tag `vYYYY.M.P`, push both branches and the tag.
3. Publish the GitHub release with the version's changelog block as its notes.

Pushing a `v*` tag runs the *Release check* workflow (`.github/workflows/release-check.yml`): `manifest.json` must be valid and carry the tag's version (`vYYYY.M.P` → `YYYY.M.P`, beta `vYYYY.M.PbN` → `YYYY.M.PbN`; the older semver tags still check), and all tests must pass. Publish the release only when it is green.

Versions follow calendar versioning like Home Assistant, from December 2026: `YYYY.M.P`, the year and month of the release and a patch number that starts at 0 each month (`2026.12.0`, `2026.12.1`, `2027.1.0`). Breaking changes are not signalled by the number: they are listed under *Breaking* in the changelog and the release notes. Before December 2026 the project used semantic versioning (up to 0.28.0-beta.2).

## Pre-releases

To let others test something from `dev` before a release: tag `vYYYY.M.PbN` on `dev` (for example `v2026.12.0b1`) and publish it as a **pre-release**. HACS only offers pre-releases to users who enabled beta versions for this repository. Between releases, `manifest.json` on `dev` carries the next version with a `.devN` suffix (for example `2026.12.0.dev0`); a beta sets it to the beta's version (`2026.12.0b1`).
