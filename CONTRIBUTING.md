# Contributing and releases

## Branches

| Branch | Purpose |
|---|---|
| `main` | Stable. Only released versions; HACS installs these by default. |
| `dev` | Development. All changes land here first (via short-lived feature branches), and the maintainer's own installation runs it. |

Feature branches start from `dev` and are merged back into `dev`. `main` only receives `dev` at a release.

## Changelog

Every change that a user could notice gets a line in `CHANGELOG.md` under **[Unreleased]**, in *Added*, *Changed*, *Fixed* or *Removed*, in the same commit as the change. Write it for users: what changes for them, and anything they must do after updating (a setting to check, a restart, a dashboard update).

## Releases

1. On `dev`: move the *[Unreleased]* block to a new version heading `## [X.Y.Z] - YYYY-MM-DD`, set `version` in `custom_components/wp_optimizer/manifest.json`, update the compare links at the bottom of the changelog, run all tests (`for f in tests/test_*.py; do python3 $f; done`).
1. **Update the README** to match the release: features, settings, sources and sensors that were added, changed or removed.
1. **Check the dashboard** (`dashboards/wp_optimizer_dashboard.yaml`) against the version: every chart, series and entity it references exists, and new plan fields or sensors are shown; renamed or removed settings are updated in the settings cards. Note in the release notes when users need to re-paste the dashboard.
2. Merge `dev` into `main` (fast-forward), tag `vX.Y.Z`, push both branches and the tag.
3. Publish the GitHub release with the version's changelog block as its notes.

Versions follow semantic versioning: a new minor version for new features or behaviour changes, a patch for fixes only.

## Pre-releases

To let others test something from `dev` before a release: tag `vX.Y.Z-beta.N` on `dev` and publish it as a **pre-release**. HACS only offers pre-releases to users who enabled beta versions for this repository. Between releases, `manifest.json` on `dev` carries the next version with a `.devN` suffix (for example `0.25.0.dev0`).
