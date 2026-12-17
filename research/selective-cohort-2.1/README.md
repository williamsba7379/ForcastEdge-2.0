# ForecastEdge Research 2.1 Selective Cohort Analysis

Research only. **NO BET.** No production files, A/B/C/C-QB, frozen picks,
KILLA B, or official picks were changed.

## Files on branch `research/model-b-first-order-1`

- `research/selective-cohort-2.1/selective_cohort_results.json` — compact
  numerical results for standard and Wednesday cutoffs.
- `research/selective-cohort-2.1/rows/wednesday_1100et/selective_rows_<season>_partNN.csv`
  — 19 small plain-text CSV files, up to 55 rows each. Total: 894 graded
  games (2023: 5 parts, 2024: 5, 2025: 5, 2026: 4).

All 894 graded games are the existing Research 2.0 graded predictions. The
standard-cutoff results use those existing predictions unchanged.

## Definitions

- Threshold: `abs(original Model B predicted margin in points) < threshold`
  for thresholds 1, 3, 5, and 7. Inequality is strict.
- `gated_full`: use the causal model pick only when the game is below the
  threshold; use original Model B outside. The denominator stays 894.
- Standard: existing Research 2.0 cutoff, target kickoff minus 195 minutes UTC.
- Wednesday: Wednesday 11:00 America/New_York of the game week, converted to
  UTC. Prior-game history, injury rows, and weather issue times must be strictly
  before that freeze.
- Kickoff: raw nflverse `gameday` plus `gametime` interpreted as
  America/New_York and converted to UTC.
- Weather: free Open-Meteo Previous Runs API (`jma_seamless`), archived forecast
  valid at kickoff, selecting the smallest `previous_dayN` whose issue time
  (`valid_hour - N*24h`) is before the Wednesday freeze. The local weather cache
  is not committed; its SHA-256 is recorded in the results JSON.
- Injuries: nflverse rows are admitted only with `date_modified` strictly before
  the freeze. Missing timestamps fail closed. Under the Wednesday cutoff only
  28/1,792 predicted team-games have verified injury timestamps (2023: 15/480,
  2024: 13/480, 2025: 0/480, 2026: 0/352). No unverified side receives an
  injury adjustment.

## Provenance

- Calibration pin: `e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`
  (verified).
- Raw input manifest SHA-256 and weather cache SHA-256 are in the results JSON.
- Checks passed: 0 timestamp errors, 896/896 predicted games with weather,
  0 causal parent violations, 0 forbidden outcome/market keys. All 1,024
  completed games passed the evidence-before-freeze check.

## CSV columns

`game_id, season, week, kickoff, wednesday_freeze, history_evidence_ts,
weather_evidence_ts, injury_evidence_ts, original_predicted_margin, b_winner,
b_fo_winner, b_so_winner, actual_winner`

- `history_evidence_ts`: latest prior-game availability time (`kickoff + 195m`).
- `weather_evidence_ts`: archived forecast issue time.
- `injury_evidence_ts`: latest verified injury row timestamp; blank when
  injury evidence fails closed.
- Timestamps are UTC. Kickoff, freeze, history, and weather timestamps are shown
  to the minute; injury timestamps keep their source seconds.
- The CSVs are the individual graded rows for the Wednesday 11:00 ET analysis.
  Standard-cutoff numbers are in `selective_cohort_results.json`.
