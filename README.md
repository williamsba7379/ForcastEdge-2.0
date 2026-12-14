# ForecastEdge 2.0 — NFL PWA and review pipeline

ForecastEdge is a static, offline-capable NFL dashboard served by GitHub Pages.
It also contains a GitHub Actions pipeline that builds an unvalidated,
review-only NFL weekly card. The pipeline has no calibrated model, no
probability calibration, no verified prices and no approved wagers. Every
model row is **NO BET**. Treat all outputs as research review, not betting
advice.

## What the dashboard shows

- **Weekly Picks** — published scoreboard and schedule files.
- **Weekly Draft** — the committed review-only draft. A stale-data banner
  appears when the draft is older than 8 days or from another week.
- **Pool Card** — imported user picks stored on the device only.
- **Wagers** — always displays NO BET because no calibrated, price-verified
  edge exists. No qualified wager can appear until that changes.
- **Performance** — grades only games with a recorded final winner.
- **Model C — Advanced** — saved Week 7 analyst pilot and the automated
  review-only draft with an explicit stale warning when old.
- **Four Models** — shows the current review report when published, otherwise
  an archived frozen card labelled ARCHIVED. A/B are two independent rules;
  C and C-QB are variants of the same baseline unless a sourced adjustment
  applies.

## Pipeline (GitHub Actions)

- `.github/workflows/model-c-draft.yml` — Wednesday delivery. Prepares a
  review-only archive before 11:00 AM Eastern, publishes at 11:00 or 11:07,
  verifies at 11:15 and 11:30, labels manual/late runs as review-only, records
  optional input degradations, and sends a failure alert when the repository
  secret `FORECASTEDGE_ALERT_WEBHOOK` is configured.
- `.github/workflows/forecastedge-history.yml` — refreshes final scores from
  ESPN, then rebuilds the team-strength artifact. Conflicts fail the run.
- `.github/workflows/nfl-four-model-head-to-head.yml` — grades existing frozen
  four-model cards with refreshed finals. Never changes frozen picks.
- `.github/workflows/nfl-freeze-archive.yml` — writes an append-only freeze
  record and the dashboard current-week files after a verified delivery.
- `.github/workflows/nfl-four-model-review-preflight.yml` — manual-only
  read-only monitor. Scheduled failures were removed.
- `.github/workflows/compare-nfl-models.yml` — manual-only Week 7 grader.
- `ops/nfl-backup/` — systemd units and scripts for independent preparation,
  publication, receipt verification and alert retry. Not provisioned by this
  repository.
- `docs/nfl-delivery-reliability-2.md` and `docs/nfl-independent-backup.md` —
  delivery and hosting runbook.

## Data and reports

- `data/nfl-historical-results.json` — completed finals only.
- `data/four-model-head-to-head/` — frozen picks (append-only) and grading.
- `data/nfl-team-strength.json` — regenerated walk-forward baseline.
- `data/forecastedge-health.json` — workflow health snapshot.
- `data/current-week.json` and `data/four-model-review-latest.json` — derived
  dashboard views. They are written only from a verified review archive.

## Local checks

```sh
python3 -m unittest discover -s tests -v
python3 scripts/nfl_team_strength.py --check
python3 scripts/nfl_model_evidence.py --output reports/model-evidence.json
```

## Deploy and secrets

Upload the repository to GitHub and enable Pages from the root of `main`.
Do not put tokens, webhooks or passwords in this repository. Configure
repository secrets/variables in GitHub settings only. The project is public,
so every committed prediction is public; move to a private repository or
server-side delivery before selling access.

Confidence values must come from validated analyses, not guesses. `EDGE` or
`STRONG EDGE` must not be shown without a calibrated, price-verified model.
Records are not updated automatically in the app.
