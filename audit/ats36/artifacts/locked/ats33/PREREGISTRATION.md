# ForecastEdge Spreads ATS 3.3 pre-registration (research only, NO BET)

Frozen 2026-12-20 before any ATS 3.3 replay, fit or outcome comparison.
Base commit: `4a28ff251fceef3dfee47ac62ca179d25c5b2245` (verified ATS 3.2 development).
This file fixes the challenger definitions, features, nested chronological
validation, selective thresholds, evaluation rules and multiplicity family.
No result from the 2024-2026 evaluation sample was used to choose any item here.

The locked ATS 3.1 Path model, its 104-63-2 / +30.993 unit benchmark, all
ATS 3.0/3.1/3.2 benchmark files, and `ats31/protocol_2027.md` remain unchanged.
All 2024-2026 results in ATS 3.3 are exploratory. NO BET remains in force.
No 2027 outcome is accessed. No production merge, deploy, scheduler, Model B,
KILLA B, frozen prediction or Pareto change is allowed.

## Evidence and timing rules

- Market core and movement use the locked ATS 3.1 consensus snapshots:
  `ats3/inputs.csv` (Monday 11:00 ET freeze line and early Tuesday/near-kick
  line) and `ats31/monday.csv`, verified by `ats31.build_data` and the ATS 3.1
  audit. These are git-commit consensus proxies, not executable multi-book
  opening/closing quotes. Git commit time proves when the snapshot entered the
  archive; it does not prove first sportsbook publication or tradability.
- Base team, QB, rest and weather features are the audited ATS 3.2
  `ats32/features.csv` values, whose source hashes are in
  `ats32/source_manifest.json`. Team and QB weekly stats come from nflverse-data
  releases retrieved after the historical seasons. Their validity is
  **event-time prior-game validity** (strictly earlier seasons/weeks only,
  rolling last 16 prior games), not an archived pregame publication snapshot
  and not proof of pre-freeze publication. Weather is not used by ATS 3.3
  models.
- Injuries are not a model feature: nflverse `injuries_2025` and
  `injuries_2026` lack `date_modified`; `injuries_2023` and `injuries_2024`
  have different timestamp coverage. Listed QB IDs are Monday snapshot IDs,
  not official medical availability or confirmed starters.
- Situational features use only locked schedule fields: `ats3/inputs.csv`
  (`division`, `line`, `date`, `kickoff`, `location`) and audited ATS 3.2
  rest/travel columns. No final score, post-freeze quote or future event is
  used in any feature.

## Feature definitions

Every feature is fixed by formula before replay. No scaling is fitted on the
evaluation outcomes.

### T1 block `disruption` (defensive disruption vs offensive-line matchup)

For each team, take the prior 16-game mean of the nflverse team rates defined
in `ats32/build_features.py` using only seasons/weeks before the target game:
`off_sack_rate`, `off_sack_yards`, `off_pass_epa`, `off_rush_epa`,
`off_rush_yds`, `off_turnover`, `def_pressure`, `def_sack`, `def_tfl`,
`def_takeaway`, `def_epa`. Let `H_x` be the home team mean and `A_x` the away
team mean. Four home-minus-away interaction features are fixed:

1. `t1_pressure_sack = (H_def_pressure * A_off_sack_rate - A_def_pressure * H_off_sack_rate) * 100`
2. `t1_sack_yards = (H_def_sack * A_off_sack_yards - A_def_sack * H_off_sack_yards) * 100`
3. `t1_tfl_rush = (H_def_tfl * (-A_off_rush_epa) - A_def_tfl * (-H_off_rush_epa)) * 10`
4. `t1_def_pass = (H_def_epa * (-A_off_pass_epa) - A_def_epa * (-H_off_pass_epa)) * 10`

The first three use positive-advantage products (home pass rush against weak
away protection minus away pass rush against weak home protection). The fourth
uses prior defensive EPA against prior opponent pass-EPA weakness.

### T2 block `agreement` (market movement and football matchup agreement)

From audited ATS 3.2 diffs and locked movement block:

- `trench_edge = (ol_pass_epa_diff + ol_rush_epa_diff + def_epa_diff) / 3`
- `qb_edge = qb_pass_epa_diff`
- `rest_edge = rest_diff`
- `shift` = locked movement line change (`line - early_line`)
- `juice` = locked movement price-tilt change

Five fixed agreement features:

1. `t2_move_trench = shift * trench_edge`
2. `t2_move_qb = shift * qb_edge`
3. `t2_move_rest = shift * rest_edge`
4. `t2_juice_trench = juice * trench_edge`
5. `t2_move_joint = shift * (trench_edge + qb_edge + rest_edge) / 3`

### T3 block `situation` (situational analysis)

Fixed 18-feature block from locked schedule and ATS 3.2 rest/travel:

`division`, `home_favorite` (line > 0), `home_underdog` (line < 0),
`abs_line` (`abs(line)/7`), `key3` (`abs(line)==3`), `key7` (`abs(line)==7`),
`key10` (`abs(line)==10`), `rest_diff`, `home_short`, `away_short`,
`home_bye`, `away_bye`, `neutral`, `away_travel_miles_1000`,
`away_tz_diff`, `division_x_rest = division * rest_diff`,
`line_x_rest = (line/7) * rest_diff`,
`away_short_x_travel = away_short * away_travel_miles_1000`.

### T4 nested calibration and selective prediction

Base probability model: the ATS 3 fitting rule (ridge logistic regression via
Newton iterations, ridge 10 on non-intercept terms, fit on decided non-push
games from seasons strictly earlier than the outer test season). Outer test
seasons are 2024, 2025 and 2026 only.

Nested chronological validation for each outer season `Y`:

- Let `S = Y - 1` be the most recent training season. Inner validation blocks
  of `S` are weeks 1-6, 7-12 and 13-18.
- Inner fold 0 (skipped when no earlier-season training rows exist, as in
  Y=2024): train on seasons `< S`; validate on `S` weeks 1-6.
- Inner fold 1: train on seasons `< S` plus `S` weeks 1-6; validate on `S`
  weeks 7-12.
- Inner fold 2: train on seasons `< S` plus `S` weeks 1-12; validate on `S`
  weeks 13-18.
- Inner out-of-fold predictions are made only by models fit on data strictly
  before the validation block. No outer-season row is ever in an inner fit or
  inner validation set.

Calibrator candidates are fit on inner out-of-fold decided predictions
(pushes excluded). To keep calibrator selection chronological as well, the
chronologically last inner validation block is held out: fit each candidate on
inner out-of-fold decided rows from all earlier validation blocks, score its
Brier on the last inner validation block, and select the lowest Brier
(tie-break order: `identity`, `platt`, `isotonic`). The selected calibrator is
then refit on all inner out-of-fold decided rows for inner threshold selection
and outer application:

- `identity`: calibrated probability equals base probability.
- `platt`: `sigmoid(a + b * logit(p))`, unregularized two-parameter Newton fit,
  clipped to `[1e-6, 1-1e-6]`.
- `isotonic`: monotone least-squares (PAVA) fit on inner out-of-fold decided
  rows; prediction uses linear interpolation between block-mean knots with
  constant extrapolation at both ends.

Fallback is `identity` if the calibrator fit set has fewer than 60 decided
rows or fewer than 10 rows in either outcome class, if the last validation
block has fewer than 40 decided rows, or if a calibrator fails to converge
numerically. (Y=2024 has folds 1 and 2 only: fold 1 fits and fold 2 selects.)

Selective threshold candidates are fixed at
`[0.55, 0.575, 0.60, 0.625, 0.65]`. For each candidate on the relevant inner
out-of-fold probabilities (after the selected calibrator for calibrated
models; uncalibrated for `selective_movement`), apply the locked price filter:
pick HOME when `p > t` and `p > breakeven(home price)`, pick AWAY when
`p < 1-t` and `1-p > breakeven(away price)`, else PASS. Choose the candidate
with the highest inner net units (one unit per pick, pushes refunded), require
at least 20 decided inner picks, and tie-break by lower inner Brier on selected
decided picks, then lower threshold. Fallback threshold is `0.55` when no
candidate qualifies.

Outer application: fit the base model on all seasons `< Y`; apply the selected
calibrator fitted on inner out-of-fold predictions; use the selected threshold
for T4 select mode. Store all inner selections in `nested_selection.csv`.

## Challenger specifications (all evaluated only on 2024-2026, NO BET)

| Model | Family | Feature blocks (plus locked `core`) | Select rule |
|---|---|---|---|
| `movement` | locked baseline | `movement` | locked ATS 3.2 rule (`p>.55` / `p<.45` + price) |
| `market_disruption` | T1 | `movement`, `disruption` | locked ATS 3.2 rule |
| `market_agreement_only` | T2 | `movement`, `agreement` | locked ATS 3.2 rule |
| `market_agreement` | T2 | `movement`, `rest`, `trenches`, `qb`, `agreement` | locked ATS 3.2 rule |
| `market_situation` | T3 | `movement`, `situation` | locked ATS 3.2 rule |
| `selective_movement` | T4 | `movement` | nested-selected threshold |
| `calibrated_movement` | T4 | `movement` | nested-selected threshold |
| `calibrated_verified` | T4 | `movement`, `rest`, `trenches`, `qb` | nested-selected threshold |

`full` mode uses `p > 0.5` for HOME and `p < 0.5` for AWAY, except that
`calibrated_movement` and `calibrated_verified` use the nested-calibrated
probability in both modes. All decisions carry status `NO BET`.

## Evaluation and significance rules

- Primary descriptive metrics use the locked ATS 3 `report.stats` method:
  picks, W-L-push, one-unit net units, ROI, Brier on decided picks, coverage,
  Wilson 95% interval. Report every model in `full` and `select` modes and by
  season. 2024-2026 are exploratory; none can promote a model.
- Matched-game comparisons use games where both challenger and `movement` have
  a probability (`eligible`), and the subset where both models picked
  (`both`). Compare units and Brier. Locked ATS 3.1 Path benchmark is replayed
  from the unchanged ATS 3.1 code and reported separately for context.
- Paired weekly within-season bootstrap: 20,000 resamples, seed 330, resample
  weeks within each season with replacement on matched games; report delta
  units (challenger minus movement) and delta Brier percentile 95% intervals
  for every challenger x mode cell.
- Multiple-comparison corrections: challenger family is the 7 challengers x 2
  modes = 14 cells. Raw within-season cover-residual permutation p-values use
  20,000 permutations, seed 330, permuting game cover residuals within each
  season. Report max-statistic Westfall-Young p over the 14 challenger cells
  (and all 16 cells as a secondary check), Holm-Bonferroni and Benjamini-
  Hochberg adjusted p-values across the 14 raw challenger p-values. No
  challenger passes if the max-statistic p is not below 0.05.
- Leakage tests must show: no 2027 rows; freeze < kick; features unchanged
  when target-season/future raw stats or final scores are perturbed; movement
  inputs pre-freeze only; source manifests verify SHA256; collector captures
  fail closed after the freeze cutoff.

## Prospective evidence collector (isolated, no production scheduling)

An isolated collector may be run manually to capture free prospective
evidence with immutable UTC retrieval timestamps, HTTP metadata, content
SHA256 and a hash-chained append-only manifest. It must not run in production,
not install a scheduler, and not access 2027 outcomes. Capture time proves
receipt by this collector, not source first-publication time. Candidate free
sources: nflverse-data releases (injuries, depth charts, weekly rosters, team
weekly stats), Open-Meteo free forecast API, and nflverse/nfldata git commits
for consensus market snapshots. Paid/keyed services are rejected.
