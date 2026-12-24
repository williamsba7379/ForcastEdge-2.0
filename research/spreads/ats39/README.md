# ATS 3.9.1 — Prospective Football Data Quality, Frozen Model Bridge and Readiness (Research Only, NO BET)

**Status:** Research-only observation, data-quality, collection and rehearsal implementation. **NO BET.** No model was retrained, no algorithm or threshold was changed, no new outcome was used for training, no frozen Week 16 prediction was changed, no 2027 blind-validation outcome was used, and no capture is activated.

| Item | Value |
|---|---|
| Implemented from commit | `1bb841d5ec69de3527474ec567ca362954d26e03` |
| Continued from ATS 3.9.1 commit | `471b2c24beb0f70c5d74e20f70464fbb1a9231f9` |
| Branch | `research/ats391-football-data-readiness-20261224` (isolated research branch) |
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned locked model/feature source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Scope | 2026 season Weeks 17 and 18 for capture; Week 16 read-only reproduction checks |
| Fixed cutoffs (America/New_York 11:00) | Week 17 `2026-12-30T16:00:00.000Z`; Week 18 `2027-01-06T16:00:00.000Z` |
| Status | `NO BET` on every record |
| Model training / retraining | None. Existing locked code is executed unchanged on frozen historical rows through 2026 Week 14 in an isolated subprocess. No new outcome enters training. |
| Real capture readiness as of 2026-12-24 | **NO-GO.** See `GO_NO_GO.md`, `results/go_no_go_certification.json` and `results/availability_probe.json`. |
| Original market timing | **Enforced**: Monday 11:00 ET cutoff, original 40-hour early window, `0 < early - monday < 36h` strict, late after early and <= Wednesday 14:59:59Z. See `MANUAL_MARKET_COLLECTION.md`. |
| Manual collection | Exact commands for Dec 28/29/30 (Week 17) and Jan 4/5/6 (Week 18) prepared and tested offline in synthetic mode only; no real snapshot fabricated. |
| Synthetic rehearsal | Complete chain passed 23/23 checks, clearly `synthetic_only=true`; not real evidence. |
| 2027 blind validation | Untouched; no 2027 season rows or outcomes exist in any output. |

## What this package does

ATS 3.9.1 adds four missing capabilities to the ATS 3.9 observation layer while preserving all frozen safeguards:

1. **Strict prospective defensive-pressure data** (`pressure.py`). Required team-stat fields are parsed without a zero default. Missing, blank or non-finite values are rejected and recorded. Invalid prior rows or incomplete/stale 16-game windows mark pressure missing with an explicit reason; values are never zero-filled.
2. **Documented pre-cutoff market snapshots and original timing** (`market.py`, `capture.py`, `schema.py`, `features.py`). Every snapshot requires document-level and per-game `captured_at_utc`; role windows and the full Monday/early/late sequence are enforced: Monday <= Monday 11:00 ET cutoff, early inside the original 40-hour pre-freeze window and <= Tuesday 14:59:59 UTC, late after early and <= Wednesday 14:59:59 UTC, and Monday-to-early strictly `<36h`. Real capture requires `--monday` and `--early`. Exact manual commands are in `MANUAL_MARKET_COLLECTION.md`.
3. **Bridge to existing frozen football predictions** (`features.py`, `model_runner.py`). The original six feature blocks (core, movement, path, trenches, disruption, agreement) are rebuilt from documented markets and strict prior stats. The pinned ATS 3.1-3.4 implementations are executed unchanged in a temporary package built only from hash-verified snapshots and frozen historical rows. Week 16 reproduces all 96 feature values and 128+32 predictions with max absolute difference 0.0.
4. **Free nflverse collection, prior completeness, missing-data alternatives, availability and complete rehearsal** (`nflverse.py`, `availability.py`, `rehearsal.py`). Public GitHub release assets are collected without accounts, keys or paid services; compatibility with original features is verified (36 pins). Per-team/per-QB prior-week completeness is checked (live 2026 stops at Week 15, so Week 17/18 are incomplete). Free alternatives are verified: only explicit missing/no substitution is compatible; release-tag swap and PBP derivation are rejected. Live Week 17/18 availability is NO-GO. The synthetic rehearsal runs features -> locked model predictions -> capture -> grading end to end.
5. **Late-season pressure reversal observation only** (`observations.py`). The historical Weeks 17-18 matched-sample reversal is stored with `research_observation_only=true` and explicit false flags for training, threshold, feature-selection and betting use.
6. **Readiness certification** (`certify.py`). `results/go_no_go_certification.json` combines timing, manual-collection tests, free data, completeness, alternatives, live probe and all executed checks into a reproducible NO-GO certification.

Locked model set: `movement`, `market_trenches`, `market_disruption`, `market_agreement_only`; `path` remains separate research-only in `path_predictions`. Path never appears in locked `predictions` or locked model metrics.

## Layout

```text
research/spreads/ats39/
  README.md                         this file
  PROTOCOL.md                       fixed scope, cutoffs, 3.9.1 data-quality and bridge rules
  GAP_RESOLUTION.md                 resolution of ATS 3.8 and ATS 3.9.1 gaps
  FROZEN_OUTPUT_SCHEMA.md           exact commands and input/output/manifest schema
  FOOTBALL_DATA_QUALITY.md          strict pressure and market-timestamp rules and tests
  NFLVERSE_COLLECTION.md            free collection URLs, tags, hashes and compatibility
  AVAILABILITY_AND_REHEARSAL.md     live Week 17/18 availability, completeness/alternatives and rehearsal chain
  MANUAL_MARKET_COLLECTION.md       exact Dec 28/29/30 and Jan 4/5/6 manual commands, windows, fail-closed rules
  GO_NO_GO.md                       GO/NO-GO findings and blockers as of 2026-12-24
  INDEPENDENT_REVIEW.md             review checklist and limitations
  EVIDENCE.md                       exact hashes, counts, raw evidence index and instructions
  requirements-ats39.txt            NumPy pin for locked-model execution/rehearsal
  protocol.py                       fixed scope, cutoffs, versions, constants
  pins.py                           pinned manifest verification and locked thresholds
  pressure.py                       original 16-game pressure + strict no-zero-fill validation
  market.py                         documented pre-cutoff market snapshots, original timing windows/sequence validation and manual collection CLI
  certify.py                        reproducible GO/NO-GO certification from recorded evidence
  features.py                       original six-block feature builder with missing reasons
  model_runner.py                   isolated bridge to pinned ATS 3.1-3.4 implementations
  nflverse.py                       free nflverse collection + feature compatibility checks
  availability.py                   live Week 17/18 input availability probe
  observations.py                   research-only late-season pressure reversal observation
  capture.py                        `python -m ats39.capture freeze`
  grading.py / grade.py             `python -m ats39.grade`
  historical.py                     `python -m ats39.historical`
  rehearsal.py                      `python -m ats39.rehearsal` complete synthetic chain
  verify.py                         `python -m ats39.verify`
  test_ats39.py                     30 existing regression, safety and football-data quality tests
  test_ats39_timing.py              14 new timing, manual-command and prior-completeness tests
  pinned/
    manifest.json                   36 hash-checked pins: upstream code, frozen data, stats
    upstream/                       exact read-only snapshots from 56172bc
    upstream_data/                  frozen historical rows through 2026 Week 14
  data/
    raw_stats/                      pinned team and player weekly stats 2022-2026
    schedule_2026_weeks17_18.json   isolated 32-game schedule reference
    historical_week17_18_fixture.json  archived 2024-2025 Weeks 17-18 fixture
    week16_reference/               read-only Week 16 lock/Path/features + compact input fixture
    preservation_manifest.json      protected existing-file hashes
  rehearsal/
    inputs/                         synthetic stats, markets, features, frozen outputs, finals
    artifacts/                      Week 17/18 captures, grades, report, rehearsal summary
  results/
    nflverse_collection.json        live free collection manifest and hashes
    nflverse_compatibility.json     original-feature compatibility result
    nflverse_prior_week_completeness.json  per-team/per-QB prior-week completeness
    nflverse_alternatives.json      free alternative-source compatibility verification
    availability_probe.json         live Week 17/18 GO/NO-GO evidence
    market_timing_plan_week17.json / week18.json  exact manual commands and windows
    market_sequence_validation_week17.json / week18.json  synthetic timing-sequence validation
    go_no_go_certification.json     reproducible GO/NO-GO certification
    pressure_reversal_observation.json  research-only observation
    week16_feature_verification.json    96/96 exact six-block verification
    week16_prediction_reproduction.json 128+32 exact frozen prediction reproduction
    verification.json               end-to-end verification result
    raw_evidence/                   raw stdout/stderr logs, exit codes and live nfldata snapshot
```

## Exact commands

Run from `research/spreads` (with `PYTHONPATH=/tmp/np:.` or an installed `numpy==2.3.5` for model execution/rehearsal):

```bash
# 1. Build original six-block features for one week (pure standard library)
python -m ats39.features --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday <week17_monday_market.json> --early <week17_early_market.json> \
  --late <week17_late_market.json> \
  --schedule-history <schedule_history.json> \
  --raw-stats-dir ats39/data/raw_stats \
  --source-commit <40-char-source-commit> \
  --out <out/week17_features.json>

# 2. Run the existing pinned frozen models unchanged in an isolated subprocess
python -m ats39.model_runner predict \
  --features <out/week17_features.json> \
  --source-commit <40-char-source-commit> \
  --out <out/week17_frozen_outputs.json>

# 3. Free nflverse collection, compatibility, prior-week completeness and alternatives
python -m ats39.nflverse collect \
  --out-dir /tmp/nflverse_live --manifest-out ats39/results/nflverse_collection.json
python -m ats39.nflverse validate \
  --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_compatibility.json
python -m ats39.nflverse completeness \
  --raw-dir ats39/data/raw_stats \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/results/nflverse_prior_week_completeness.json
python -m ats39.nflverse alternatives \
  --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_alternatives.json

# 4. Live Week 17/18 availability probe
python -m ats39.availability probe \
  --raw-stats-dir ats39/data/raw_stats \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --live-snapshot-dir ats39/results/raw_evidence/live_nfldata_snapshot \
  --out ats39/results/availability_probe.json

# 5. Manual market timing plan and sequence validation
#    (exact real commands for Dec 28/29/30 are in MANUAL_MARKET_COLLECTION.md)
python -m ats39.market plan --season 2026 --week 17 \
  --out ats39/results/market_timing_plan_week17.json
python -m ats39.market plan --season 2026 --week 18 \
  --out ats39/results/market_timing_plan_week18.json

# 6. Research-only late-season pressure observation
python -m ats39.observations \
  --matched ../../audit/ats38_independent_football_audit/results/matched_games.csv \
  --out ats39/results/pressure_reversal_observation.json

# 7. Immutable prospective capture (real capture is currently NO-GO; do not pass
#    --captured-at, --now or --synthetic for real evidence). Real capture requires
#    all three role snapshots: --monday, --early and --market (late).
python -m ats39.capture freeze --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday <verified-week17-monday-market.json> \
  --early <verified-week17-early-market.json> \
  --market <verified-week17-late-market.json> \
  --frozen-output <existing-frozen-outputs.json> \
  --raw-stats-dir <audited-raw-stats-through-week16> \
  --source-commit <40-char-source-commit> \
  --out-dir <new-isolated-output-dir>

# 8. Post-finals descriptive grading
python -m ats39.grade --bundles <week17_frozen_output.json> <week18_frozen_output.json> \
  --finals <finals.json> --graded-at <utc> --now <utc> --out-dir <grades-dir>

# 9. Complete synthetic rehearsal, end-to-end verification and certification
python -m ats39.rehearsal
python -m ats39.verify --out ats39/results/verification.json
python -m ats39.certify --out ats39/results/go_no_go_certification.json

# 10. Tests (30 existing + 14 new timing/data tests)
python -m unittest -v ats39.test_ats39
python -m unittest -v ats39.test_ats39_timing
```

## Current GO/NO-GO

As of the live probe on `2026-12-24T09:02:52.032Z` (certified in `results/go_no_go_certification.json`), real Week 17/18 capture is **NO-GO**:

- nflverse 2026 team and player stats are available only through Week 15 (10/10 files collected; 10/10 pinned hashes match). Prior-week completeness: 0/32 teams have valid Week 16 team or QB rows for Week 17, and 0/32 have valid Week 17 team or QB rows for Week 18; strict prospective pressure is missing for 16/16 games in both weeks with explicit reasons. 78 2026 QB action rows have invalid required fields across 27 teams and are recorded as warnings; strict feature handling marks affected prior QB rows missing.
- Free alternatives verified: only explicit missing/no-substitution is compatible; release-tag swap offers no 2026 Week 16/17 stats; PBP 2026 stops at Week 15 and reproduces `def_sacks` exactly 32/32 but `def_qb_hits` only 24/32 (8 teams differ by 1), so it is rejected as a drop-in replacement; zero-fill/backfill is prohibited.
- nfldata live snapshot (`2026-12-24T08:45:18Z` commit `a28113fa2972d373a7168b77b62b88bf7d956b8c`, SHA-256 `d19f2efb19c6885f24e3f69d597a17ca88354f7e808f58f2ce76d1738bf1c4c0`): Week 17 has 16/16 valid quotes and 16/16 both QB IDs; Week 18 has 0/16 valid quotes and 0/16 QB IDs. No documented pre-cutoff three-role snapshot set is collected for either week.
- Original timing is enforced and the exact Dec 28/29/30 manual commands are prepared and tested offline in synthetic mode; no real snapshot or real prediction was generated.
- No real capture was performed, no production schedule was changed and no deployment/activation occurred.

See `GO_NO_GO.md`, `MANUAL_MARKET_COLLECTION.md` and `results/go_no_go_certification.json` for full findings and required future actions.
