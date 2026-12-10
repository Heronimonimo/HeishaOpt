# AGENTS.md

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues on Heronimonimo/HeishaOpt (gh CLI). See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root (created when needed). See `docs/agents/domain.md`.

## Model build: fit rounds

Fits run only on GitHub Actions, on public data (tools/modelbuild/README.md). A run is a fit round:
`tools/modelbuild/config/rounds/<name>.yaml` (only what differs from `config/base.yaml`), selected by
`tools/modelbuild/config/run.yaml`. Launch: commit on `dev`, `git push origin dev && git push origin dev:modelbuild`
(never force push). Check a round locally with `python -m tools.modelbuild.rounds <name>`.
Every run is on the branch `modelbuild` (one shared data cache; caches are branch-scoped). A study or smoke round on
other code: push the code to its own branch, set `code: "<branch>"` and the round in run.yaml on `modelbuild`, push
`modelbuild`; reset `code: ""` afterwards. No `modelbuild-*` side branches (they started with a cold cache).
