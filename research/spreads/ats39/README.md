# ATS 3.9.1 — Prospective Football Data Quality, Frozen Model Bridge and Readiness (Research Only, NO BET)

**Status:** Research-only observation, data-quality, collection and rehearsal implementation. **NO BET.** No model was retrained, no algorithm or threshold was changed, no new outcome was used for training, no frozen Week 16 prediction was changed, no 2027 blind-validation outcome was used, and no capture is activated.

| Item | Value |
|---|---|
| Implemented from commit | `1bb841d5ec69de3527474ec567ca362954d26e03` |
| Branch | `research/ats391-football-data-readiness-20261224` (isolated research branch) |
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned locked model/feature source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Scope | 2026 season Weeks 17 and 18 for capture; Week 16 read-only reproduction checks |
| Fixed cutoffs (America/New_York 11:00) | Week 17 `2026-12-30T16:00:00.000Z`; Week 18 `2027-01-06T16:00:00.000Z` |
| Status | `NO BET` on every record |
| Model training / retraining | None. Existing locked code is executed unchanged on frozen historical rows through 2026 Week 14 in an isolated subprocess. No new outcome enters training. |
| Real capture readiness as of 2026-12-24 | **NO-GO.** See `GO_NO_GO.md` and `results/availability_probe.json`. |
| Synthetic rehearsal | Complete chain passed 23/23 checks, clearly `synthetic_only=true`; not real evidence. |
| 2027 blind validation | Untouched; no 2027 season rows or outcomes exist in any output. |

## What this package does

ATS 3.9.1 adds four missing capabilities to the ATS 3.9 observation layer while preserving all frozen safeguards:

1. **Strict prospective defensive-pressure data** (`pressure.py`). Required team-stat fields are parsed without a zero default. Missing, blank or non-finite values are rejected and recorded. Invalid prior rows or incomplete/stale 16-game windows mark pressure missing with an explicit reason; values are never zero-filled.
2. **Documented pre-cutoff market timestamps** (`market.py`, `capture.py`, `schema.py`). Every market snapshot requires a document-level and per-game `captured_at_utc` strictly before the fixed cutoff, capture time and kickoff; the frozen output records `market_captured_at_utc` per game plus a documented market block.
3. **Bridge to existing frozen football predictions** (`features.py`, `model_runner.py`). The original six feature blocks (core, movement, path, trenches, disruption, agreement) are rebuilt from documented markets and strict prior stats. The pinned ATS 3.1-3.4 implementations are executed unchanged in a temporary package built only from hash-verified snapshots and frozen historical rows. Week 16 reproduces all 96 feature values and 128+32 predictions with max absolute difference 0.0.
4. **Free nflverse collection, availability and complete rehearsal** (`nflverse.py`, `availability.py`, `rehearsal.py`). Public GitHub release assets are collected without accounts, keys or paid services. Compatibility with the original football features is verified. Live Week 17/18 availability is probed and reported NO-GO. The synthetic rehearsal runs features -> locked model predictions -> capture -> grading end to end.
5. **Late-season pressure reversal observation only** (`observations.py`). The historical Weeks 17-18 matched-sample reversal is stored with `research_observation_only=true` and explicit false flags for training, threshold, feature-selection and betting use.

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
  AVAILABILITY_AND_REHEARSAL.md     live Week 17/18 availability and complete rehearsal chain
  GO_NO_GO.md                       GO/NO-GO findings and blockers as of 2026-12-24
  INDEPENDENT_REVIEW.md             review checklist and limitations
  EVIDENCE.md                       exact hashes, counts, raw evidence index and instructions
  requirements-ats39.txt            NumPy pin for locked-model execution/rehearsal
  protocol.py                       fixed scope, cutoffs, versions, constants
  pins.py                           pinned manifest verification and locked thresholds
  pressure.py                       original 16-game pressure + strict no-zero-fill validation
  market.py                         documented pre-cutoff market snapshot build/validation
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
  test_ats39.py                     30 regression, safety and football-data quality tests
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
    availability_probe.json         live Week 17/18 GO/NO-GO evidence
    pressure_reversal_observation.json  research-only observation
    week16_feature_verification.json    96/96 exact six-block verification
    week16_prediction_reproduction.json 128+32 exact frozen prediction reproduction
    verification.json               end-to-end verification result
    raw_evidence/                   raw stdout/stderr logs and live nfldata snapshot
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

# 3. Free nflverse collection and compatibility
python -m ats39.nflverse collect \
  --out-dir <download-dir> --manifest-out ats39/results/nflverse_collection.json
python -m ats39.nflverse validate \
  --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_compatibility.json

# 4. Live Week 17/18 availability probe
python -m ats39.availability probe \
  --raw-stats-dir ats39/data/raw_stats \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/results/availability_probe.json

# 5. Research-only late-season pressure observation
python -m ats39.observations \
  --matched ../../audit/ats38_independent_football_audit/results/matched_games.csv \
  --out ats39/results/pressure_reversal_observation.json

# 6. Immutable prospective capture (real capture is currently NO-GO; do not pass
#    --captured-at, --now or --synthetic for real evidence)
python -m ats39.capture freeze --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --market <documented-pre-cutoff-market.json> \
  --frozen-output <existing-frozen-outputs.json> \
  --raw-stats-dir ats39/data/raw_stats \
  --source-commit <40-char-source-commit> \
  --out-dir <new-isolated-output-dir>

# 7. Post-finals descriptive grading
python -m ats39.grade --bundles <week17_frozen_output.json> <week18_frozen_output.json> \
  --finals <finals.json> --graded-at <utc> --now <utc> --out-dir <grades-dir>

# 8. Complete synthetic rehearsal and end-to-end verification
python -m ats39.rehearsal
python -m ats39.verify --out ats39/results/verification.json

# 9. Tests
python -m unittest -v ats39.test_ats39
```

## Current GO/NO-GO

As of the live probe on 2026-12-24, real Week 17/18 capture is **NO-GO**:

- nflverse 2026 team and player stats are available only through Week 15. Week 17 requires completed Week 16 stats; Week 18 requires completed Week 17 stats. Strict prospective pressure is missing for 16/16 games in both weeks with explicit reasons.
- nfldata live Week 17 has 16/16 valid quotes and 16/16 both QB IDs, but no documented pre-cutoff three-role (monday/early/late) snapshot set is collected.
- nfldata live Week 18 has 0/16 valid quotes and 0/16 QB IDs, and no documented pre-cutoff three-role snapshots.
- No real capture was performed, no production schedule was changed and no deployment/activation occurred.

See `GO_NO_GO.md` for the full findings and required future actions.
