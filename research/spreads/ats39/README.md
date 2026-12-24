# ATS 3.9 — Prospective Football Readiness (Research Only, NO BET)

**Status:** Research-only observation and grading implementation. **NO BET.** No model was trained, no algorithm or threshold was modified, no frozen prediction was changed, and no 2027 season outcome was used.

| Item | Value |
|---|---|
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 source component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned model/feature source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Branch | `research/ats39-prospective-football-readiness-20261224` (new isolated branch) |
| Scope | 2026 season Weeks 17 and 18 only |
| Fixed cutoffs (America/New_York 11:00) | Week 17 `2026-12-30T16:00:00.000Z`; Week 18 `2027-01-06T16:00:00.000Z` |
| Status | `NO BET` on every record |
| Model training | None. ATS 3.9 imports no upstream model or feature module and calls no fit method. |
| Synthetic rehearsal | Yes, clearly marked `synthetic_only=true`; not real evidence and not a prediction. |
| 2027 blind validation | Untouched; no 2027 season rows or outcomes exist in any output. |

## What this package does

ATS 3.9 is a research-only capture and descriptive grading layer around **existing frozen football model outputs**. It does not fit models, tune thresholds or make decisions. It pins the five implementations, validates frozen outputs against the locked side thresholds, captures one immutable weekly bundle before the fixed cutoff, computes the original 16-game defensive-pressure feature with explicit missing handling, and grades descriptive outcomes after finals.

Locked model set:

1. `movement` — locked ATS 3.1/3.2/3.3 Movement baseline (`ats3/models.py`, `ats31/models.py`, `ats2/quotes.py`)
2. `market_trenches` — ATS 3.2 (`ats32/models.py`, `ats32/build_features.py`, shared Movement inputs)
3. `market_disruption` — ATS 3.3 T1 (`ats33/models.py`, `ats33/build_features.py`, shared Movement inputs)
4. `market_agreement_only` — ATS 3.3 T2 (`ats33/models.py`, shared Movement inputs)
5. `path` — locked ATS 3.1 Path model, **separate research only** (`ats31/models.py`, shared Movement inputs)

The four locked models appear only in `predictions` (4 models × 16 games × 2 modes = 128 rows). Path is separate in `path_predictions` (16 games × 2 modes = 32 rows) and in separate Path research metrics. Path never appears in locked `predictions` or locked model metrics.

## Layout

```text
research/spreads/ats39/
  README.md                         this file
  PROTOCOL.md                       fixed scope, cutoffs, rules, missing handling, grading rules
  GAP_RESOLUTION.md                 resolution of all four ATS 3.8 audit protocol gaps
  FROZEN_OUTPUT_SCHEMA.md           exact capture command, input/output/manifest schema
  INDEPENDENT_REVIEW.md             review checklist and limitations for independent review
  EVIDENCE.md                       exact hashes, counts and evidence index
  protocol.py                       fixed scope, cutoffs, constants
  pins.py                           pinned manifest verification and locked thresholds
  pressure.py                       original 16-game defensive-pressure feature + missing handling
  schema.py                         canonical validators and missing summary
  schemas/frozen_output.schema.json
  schemas/frozen_model_outputs_input.schema.json
  capture.py                        `python -m ats39.capture freeze` immutable capture CLI
  grading.py / grade.py             `python -m ats39.grade` descriptive grading CLI
  historical.py                     `python -m ats39.historical` archived fixture grading CLI
  rehearsal.py                      `python -m ats39.rehearsal` deterministic Weeks 17/18 rehearsal
  verify.py                         `python -m ats39.verify` end-to-end verification
  test_ats39.py                     21 regression and safety tests
  pinned/
    manifest.json                   model specs, aliases, thresholds, 24 snapshot/reference hashes
    upstream/                       exact read-only snapshots from pinned source commit
  data/
    raw_stats/                      audited raw team-week stats 2022-2026 from 28c007a
    schedule_2026_weeks17_18.json   isolated 32-game schedule reference (not production schedule)
    historical_week17_18_fixture.json  archived 2024-2025 Weeks 17-18 frozen-output fixture
    week16_reference/               read-only references copied from 28c007a Week 16
    preservation_manifest.json      protected existing-file hashes
  rehearsal/
    inputs/                         clearly synthetic markets, frozen outputs, stats extension, finals
    artifacts/                      Week 17/18 captures, grades, report, rehearsal summary
  results/
    historical_grading.json         historical fixture grading result
    verification.json               end-to-end verification result
    test_ats39_stdout.log           raw unittest stdout
    test_ats39_exit_code.txt        raw unittest exit code
    pressure_historical_verification.json
    pressure_week16_verification.json
    pin_verification.json
```

## Exact capture command

Real (non-synthetic) captures must run from `research/spreads` strictly before the fixed cutoff and before the first kickoff of the week. Do not pass `--captured-at`, `--now` or `--synthetic` for real evidence. The output directory must not already exist. The raw-stats directory must contain the actual audited `stats_team_week_YYYY.csv.gz` files through the latest prior week (Week 17 needs Week 16; Week 18 needs Week 17). If a full 16-game prior window or the latest prior week is not present, pressure is marked missing and is never backfilled.

Week 17 (2026) — exact invocation template:

```bash
cd research/spreads
python -m ats39.capture freeze \
  --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --market <verified_week17_market_json> \
  --frozen-output <verified_week17_frozen_model_outputs_json> \
  --raw-stats-dir <audited_raw_stats_dir_through_week16> \
  --source-commit <40_char_source_commit> \
  --out-dir ats39/captures/2026_week17
```

Week 18 (2026) — exact invocation template:

```bash
cd research/spreads
python -m ats39.capture freeze \
  --season 2026 --week 18 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --market <verified_week18_market_json> \
  --frozen-output <verified_week18_frozen_model_outputs_json> \
  --raw-stats-dir <audited_raw_stats_dir_through_week17> \
  --source-commit <40_char_source_commit> \
  --out-dir ats39/captures/2026_week18
```

The real Week 17/18 external frozen-output files do not exist in this repository (models are external and no model training is done here). They are pinned at capture time: the input schema requires the exact five model names and canonical side thresholds, `--source-commit` must equal the input file's `source_commit`, and capture copies every input (schedule, market, frozen model outputs, raw stats) into the immutable bundle and records its SHA-256 in `capture_manifest.json` and `SHA256SUMS.txt`.

Exact synthetic rehearsal capture commands (actually executed; recorded in `rehearsal/artifacts/week*_capture/frozen_output.json` and `rehearsal_summary.json`):

```bash
cd research/spreads
/usr/bin/python3 -m ats39.capture freeze \
  --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --market ats39/rehearsal/inputs/week17_market_synthetic.json \
  --frozen-output ats39/rehearsal/inputs/week17_frozen_outputs_synthetic.json \
  --raw-stats-dir ats39/rehearsal/inputs/raw_stats_synthetic \
  --source-commit 6ef94b606c5ab3216d59e4c0b959c577d7807208 \
  --captured-at 2026-12-29T18:00:00.000Z --now 2026-12-29T18:00:00.000Z \
  --synthetic --out-dir ats39/rehearsal/artifacts/week17_capture

/usr/bin/python3 -m ats39.capture freeze \
  --season 2026 --week 18 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --market ats39/rehearsal/inputs/week18_market_synthetic.json \
  --frozen-output ats39/rehearsal/inputs/week18_frozen_outputs_synthetic.json \
  --raw-stats-dir ats39/rehearsal/inputs/raw_stats_synthetic \
  --source-commit 6ef94b606c5ab3216d59e4c0b959c577d7807208 \
  --captured-at 2027-01-05T18:00:00.000Z --now 2027-01-05T18:00:00.000Z \
  --synthetic --out-dir ats39/rehearsal/artifacts/week18_capture
```

`6ef94b606c5ab3216d59e4c0b959c577d7807208` is a deterministic synthetic source label, not a Git commit. The synthetic clocks are used only with `--synthetic`; real captures reject clock overrides.

## Grading command

After all Week 17 and Week 18 finals are captured in a combined finals JSON (schema `ats39-final-scores-1.0`, season 2026, final scores for every scheduled game, captured after the last kickoff):

```bash
cd research/spreads
python -m ats39.grade \
  --bundles <week17_bundle>/frozen_output.json <week18_bundle>/frozen_output.json \
  --finals <final_scores_json> \
  --graded-at <ISO_UTC_after_all_finals> \
  --out-dir <grade_output_dir>
```

Grading uses the frozen market lines/prices from the bundle, never current or later market data. Pushes and incomplete five-model full rows are excluded from matched observations; missing predictions, missing markets and missing pressure are counted and reported. Statistical output is descriptive only: no confirmatory significance claim for at most 32 games.

## Reproduce tests, rehearsal, historical grading and verification

All commands run from `research/spreads` with Python 3.12 standard library only (`python3` is available here; `python` works where aliased). No external package, paid service or network is required.

```bash
cd research/spreads
python3 -m unittest -v ats39.test_ats39
python3 -m ats39.rehearsal
python3 -m ats39.historical \
  --fixture ats39/data/historical_week17_18_fixture.json \
  --raw-stats-dir ats39/data/raw_stats \
  --matched-csv ../../audit/ats38_independent_football_audit/results/matched_games.csv \
  --out ats39/results/historical_grading.json
python3 -m ats39.verify --out ats39/results/verification.json
```

The rehearsal regenerates `ats39/rehearsal/inputs/` and `ats39/rehearsal/artifacts/` deterministically. A fresh rerun of `python3 -m ats39.rehearsal` rewrites the captured bundles with identical contents and hashes; capture itself refuses to overwrite an existing capture directory.

## Current recorded results

| Check | Result |
|---|---|
| Regression tests (`unittest`) | **21/21 passed**, exit code 0 (`results/test_ats39_stdout.log`, `results/test_ats39_exit_code.txt`) |
| Pin manifest verification | **24/24 entries match**, `all_ok=true` |
| Pressure historical exactness | **732/732 rows exact**, max abs diff 0.0 |
| Pressure Week 16 exactness | **16/16 rows exact**, max abs diff 0.0 |
| Historical fixture grading | **640/640** archived results and units reproduced; 64 games; 62 matched games; 62/62 pressure exact against audit CSV |
| Weeks 17/18 synthetic rehearsal | **15/15 checks PASS**; Week 17 16 games/128 core/32 Path; Week 18 16 games/128 core/32 Path with 2 missing prediction rows and 2 missing-pressure games recorded, not backfilled |
| End-to-end verification | See `results/verification.json` (25 checks; `PASS` when all pass) |
| Preservation | All existing protected files unchanged; production `data/nfl-schedule.json` remains Weeks 15-16 only; Week 16 references unchanged |

## Safeguards

- **NO BET** in every output, every validation path and every report.
- **No model training or algorithm/threshold change.** Upstream files are read-only pinned snapshots verified by hash. ATS 3.9 applies only the already-locked thresholds and never fits.
- **Week 16 frozen predictions preserved.** Originals at `28c007a` were not modified; reference copies match their pinned hashes and retain `NO BET`.
- **2027 blind-validation period preserved.** No 2027 outcomes or season rows are read or produced. January 2027 calendar kickoffs belong to 2026 Week 18 and game IDs remain `2026_18_*`.
- **Five existing schedules preserved.** Production schedule and all five scheduled workflows remain byte-identical to the audited hashes in `data/preservation_manifest.json`.
- **All changes are new files under `research/spreads/ats39/` on a new isolated branch.** No production deployment, paid service, advanced cybersecurity work or autonomous activation was used.
- **Descriptive only.** Historical and synthetic results do not support promotion, confirmatory claims, betting or activation.
