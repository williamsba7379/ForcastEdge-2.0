# Frozen Model-Output Schema, Capture Command and Immutable Bundle Contract

**Research only. NO BET.** Applies to 2026 Weeks 17 and 18 only.

## 1. Exact capture command

Run from `research/spreads`. Real evidence invocation (strictly before fixed cutoff and first kickoff; no clock override or synthetic flag):

```bash
python -m ats39.capture freeze \
  --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday <verified_week17_monday_market_json> \
  --early <verified_week17_early_market_json> \
  --market <verified_week17_late_market_json> \
  --frozen-output <verified_week17_frozen_model_outputs_json> \
  --raw-stats-dir <audited_raw_stats_dir_through_week16> \
  --source-commit <40_char_source_commit> \
  --out-dir ats39/captures/2026_week17

python -m ats39.capture freeze \
  --season 2026 --week 18 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday <verified_week18_monday_market_json> \
  --early <verified_week18_early_market_json> \
  --market <verified_week18_late_market_json> \
  --frozen-output <verified_week18_frozen_model_outputs_json> \
  --raw-stats-dir <audited_raw_stats_dir_through_week17> \
  --source-commit <40_char_source_commit> \
  --out-dir ats39/captures/2026_week18
```

For real evidence, `--captured-at` and `--now` default to the process UTC time; `--synthetic` must be absent. Output directory must not exist. The full executed command strings for the synthetic rehearsal are in `README.md` and recorded verbatim in each capture's `frozen_output.json` (`capture.command`) and `capture_manifest.json` (`command`).

Input requirements for each real week:

| Argument | Required content |
|---|---|
| `--schedule` | Isolated 32-game 2026 Weeks 17/18 schedule reference in this package; capture filters the requested week and validates 16 games, `2026_<week>_<HOME>_<AWAY>`, kickoffs, no 2027 IDs |
| `--monday` | Verified Monday role market document: `version="ats391-market-snapshot-1.1"`, `role="monday"`, `synthetic_only=false`, `season=2026`, `week=17|18`, 16 games, document and per-game `captured_at_utc` <= Monday 11:00 ET cutoff (`2026-12-28T16:00:00.000Z` or `2027-01-04T16:00:00.000Z`) and before capture; required for real capture |
| `--early` | Verified early role market document: `role="early"`, 16 games, document and per-game `captured_at_utc` inside original 40-hour pre-freeze window and <= Tuesday 14:59:59 UTC, and Monday-to-early strictly `<36h`; required for real capture |
| `--market` | Verified late role market document: `role="late"`, `synthetic_only=false`, `season=2026`, `week=17|18`, 16 games, document and per-game `captured_at_utc` strictly after early and <= Wednesday 14:59:59 UTC, before capture; each line/price either complete valid values or explicitly null/missing |
| `--frozen-output` | Verified frozen model outputs document matching `frozen_model_outputs_input.schema.json`: `version="ats391-frozen-model-outputs-input-1.1"`, `season=2026`, `week`, `source_commit` matching `--source-commit`, `models` exactly the four canonical locked models, 128 `predictions` with supplied `p`/`side`, and 32 `path_predictions` with `model="path"` |
| `--raw-stats-dir` | Directory of audited `stats_team_week_YYYY.csv.gz` files containing actual completed prior weeks. Missing prior windows are marked missing, never backfilled |
| `--source-commit` | 40-character lowercase hex commit of the external process that produced frozen outputs; must equal input `source_commit` |

## 2. Frozen model-outputs input schema

File: `schemas/frozen_model_outputs_input.schema.json`; canonical Python validator: `ats39.schema.validate_frozen_input(doc, season, week)`.

Top-level required fields:

| Field | Constraint |
|---|---|
| `version` | `"ats391-frozen-model-outputs-input-1.1"` |
| `season` | `2026` |
| `week` | `17` or `18`, must equal CLI `--week` |
| `synthetic_only` | boolean; must be false for real evidence and true when CLI `--synthetic` |
| `source_commit` | 40 lowercase hex; must match CLI `--source-commit` |
| `models` | exactly `["movement", "market_trenches", "market_disruption", "market_agreement_only"]` |
| `path_model` | `"path"` |
| `predictions` | array of prediction rows; must contain every combination of the 4 locked models × games × `full`/`select` (128 rows for 16 games); Path forbidden |
| `path_predictions` | array of Path rows; every game × `full`/`select` (32 rows for 16 games); model must be `path` |

Each prediction row required fields: `game_id` (`2026_(17|18)_TEAM_TEAM`), `model` (one of the four locked models, or `path` only in `path_predictions`), `mode` (`full` or `select`), `p` (number 0–1 or null), `side` (`HOME`, `AWAY`, `PASS`, `MISSING`), `status` (`NO BET`). If `p` is null or side is `MISSING`, capture normalizes side to `MISSING` with a non-null missing reason. If `p` is present and market is present for that game, supplied `side` must equal the locked threshold rule exactly (`p>0.5`/`p<0.5` for full; strict `p>0.55` + breakeven and `p<0.45` + breakeven for select; otherwise `PASS`). Duplicate `(game_id, model, mode)` rows are rejected; games not in the requested schedule week are rejected; 2027 game IDs are rejected.

Aliases for archived Week 16 references use `pins.ALIAS_TO_CANONICAL` but new Week 17/18 inputs must use canonical names above.

## 3. Frozen output schema

File: `schemas/frozen_output.schema.json` (JSON Schema draft 2020-12); canonical validator: `ats39.schema.validate_frozen_output(doc)`. Written to `<out-dir>/frozen_output.json`.

Required top-level fields and exact values:

| Field | Value |
|---|---|
| `version` | `"ats391-frozen-output-1.1"` |
| `season` | `2026` |
| `week` | `17` or `18` |
| `status` | `"NO BET"` |
| `research_only` | `true` |
| `synthetic_only` | boolean; true only for rehearsal |
| `primary_validation_untouched` | `true` |
| `original_2027_protocol_preserved` | `true` |
| `no_2027` | `true` |
| `path_separate` | `true` |
| `captured_at_utc`, `now_utc`, `cutoff_utc` | ISO UTC `YYYY-MM-DDTHH:MM:SS.mmmZ`; cutoff must equal fixed cutoff; capture/now strictly before cutoff and capture before first kickoff; captured <= now |
| `source_commit` | 40 lowercase hex |
| `implementation_manifest_sha256` | SHA-256 of `pinned/manifest.json` |
| `models` | `["movement", "market_trenches", "market_disruption", "market_agreement_only"]` |
| `path_model` | `"path"` |
| `games` | exactly 16 game objects |
| `predictions` | exactly 128 rows (4 locked models × 16 games × 2 modes), canonical models only, no `path` |
| `path_predictions` | exactly 32 rows (Path × 16 games × 2 modes) |
| `missing` | missing arrays + counts, reconciled to game/prediction rows |
| `capture` | command array, timestamps, cutoff, input source hashes |

Each game object: `game_id` (`^2026_(17|18)_[A-Z]{2,3}_[A-Z]{2,3}$`), `home`, `away`, `kickoff_utc`, `market_status` (`ok`/`missing`), `market_line` (number/null), `home_price`/`away_price` (integer/null; valid American prices with `|price| >= 100` when market ok), and `pressure` object.

Each prediction object: `game_id`, `model` (enum includes `path`, but schema/validator restrict Path to `path_predictions`), `mode` (`full`/`select`), `p` (number 0–1 or null), `side` (`HOME`/`AWAY`/`PASS`/`MISSING`), `status` (`"NO BET"`), `missing_reason` (string or null). Validator requires a non-null `missing_reason` exactly when `p` is null or `side` is `MISSING`; if market is ok and `p` present, side must equal locked rule. Missing prediction rows are still present as canonical rows with `p=null`, `side="MISSING"` so every week has complete 128/32 row grids.

Pressure object: `status` (`ok`/`missing`), `missing_reason` (string exactly when missing, null when ok), `signed_pressure`/`abs_pressure` (numbers when ok, null when missing, `abs_pressure == abs(signed_pressure)`), `games_used_home`/`games_used_away` (0–16), `window_complete` (true only when both used counts = 16), `window=16`. For ok prospective pressure, both used counts must be 16, window_complete true and present. Missing pressure is never zero-filled.

Missing summary object:

```json
{
  "games_missing_pressure": ["game_id", ...],
  "games_missing_market": ["game_id", ...],
  "games_missing_any_prediction": ["game_id", ...],
  "missing_core_rows": 0,
  "missing_path_rows": 0,
  "missing_prediction_rows": 0,
  "counts": {
    "captured_games": 16,
    "core_prediction_rows": 128,
    "path_prediction_rows": 32,
    "games_missing_pressure": 0,
    "games_missing_market": 0,
    "games_missing_any_prediction": 0,
    "missing_prediction_rows": 0,
    "missing_core_rows": 0,
    "missing_path_rows": 0
  }
}
```

## 4. Capture manifest and immutable hash contract

Files written to `<out-dir>`:

1. `frozen_output.json` — schema above.
2. `capture_manifest.json` — `version="ats391-capture-manifest-1.1"`, `status="NO BET"`, `research_only=true`, `synthetic_only`, `season`, `week`, `cutoff_utc`, `captured_at_utc`, `now_utc`, `source_commit`, `command` array, `implementation_manifest_sha256`, `schema_hashes` (input/output schema file SHA-256), `input_sources` (role, filename, sha256, bytes), `frozen_output_sha256`, `missing_counts`, `verification_command`.
3. `sources/metadata.json` — input source index.
4. `sources/schedule.json`, `sources/market.json`, `sources/frozen_model_outputs.json`, `sources/raw_stats/*.csv.gz` — byte-identical copied inputs (or `sources/raw_stats_missing.txt` sentinel if none were supplied).
5. `SHA256SUMS.txt` — sorted `"<sha256>  <relative path>"` lines covering all other bundle files.

`ats39.capture.verify_bundle(bundle_dir)` recomputes every hash in `SHA256SUMS.txt`, fails on any hash mismatch or unlisted file, validates `frozen_output.json` against the canonical validator, checks `capture_manifest.json` `frozen_output_sha256`, synthetic flag equality and `NO BET` status. Verification is fail-closed.

## 5. Grading output schema and exact command

`python -m ats39.grade --bundles <week17>/frozen_output.json <week18>/frozen_output.json --finals <final_scores_json> --graded-at <ISO_UTC_after_all_finals> --out-dir <dir>`

Writes `grade.json` (version `ats39-grade-1.0`) and `report.json` (version `ats39-report-1.0`). Finals document requirements: version `ats39-final-scores-1.0`, `season=2026`, `no_2027=true`, `weeks` keyed by `"17"`/`"18"` with `captured_at_utc` after the last kickoff of that week and exact final scores (integers, non-negative) for every game in the captured bundle; grading time must be at or after each finals capture time. Missing/extra games, early finals, 2027 IDs or non-final statuses fail closed. Grading uses frozen bundle lines/prices and computes descriptive metrics, missing/push/incomplete counts, Wilson 95% intervals and primary observations with `no_confirmatory_claim=true` and `no_confirmatory_claims=true`. Empty groups return null/undefined, never a claim.


## ATS 3.9.1 additions

### Documented market timestamps (required)

Every market snapshot (`schemas/market_snapshot.schema.json`, canonical `ats39.market.validate_market_doc`) must include:

- top-level `version="ats391-market-snapshot-1.1"`, `status="NO BET"`, `synthetic_only`, `season=2026`, `week` in 17/18, `role` in `monday|early|late`, `captured_at_utc`, `source`, and 16 `games`;
- per-game `captured_at_utc`, `game_id`, `home`, `away`, `kickoff_utc`, `market_status`, and quote fields.

Ordering enforced: `row.captured_at_utc <= document.captured_at_utc <= capture.captured_at_utc`, both row and document strictly before fixed cutoff, and row strictly before kickoff. Missing document or row timestamp is rejected.

Captured `frozen_output.json` fields added in 3.9.1:

- top-level `market`: `{"document_timestamp_utc": ..., "source": ..., "role": "monday|early|late"}`;
- per game: `market_captured_at_utc` (ISO UTC).
- `capture_manifest.json` records `market_document_timestamp_utc`, `market_role`, `market_timestamp_required=true`, `market_sequence_validated=true` for three-role captures, `market_timing` (role windows, document timestamps, Monday-to-early interval and all timing checks), and input hashes/roles for copied `sources/market_monday.json` and `sources/market_early.json` in addition to `sources/market.json` (late).
- Real capture requires `--monday` and `--early`; missing roles fail closed. Synthetic-only backward-compatible tests may omit them, but rehearsal supplies and validates all three roles.
- Schema hashes now include `market_snapshot_schema_sha256` and `feature_rows_schema_sha256`.

### Frozen model output input bridge

`ats39.model_runner predict` emits `version="ats391-frozen-model-outputs-input-1.1"` with `status="NO BET"`, `research_only=true`, `synthetic_only`, `runner_version`, `feature_version`, `feature_doc_sha256`, `upstream_implementation` pin/commit record, `training_policy` (frozen historical rows through 2026 Week 14; no new outcomes/rows; no algorithm/threshold change; no retraining), 128 canonical prediction rows, and 32 separate Path rows. Rows with missing blocks have `p=null`, `side="MISSING"`, `missing_reason="feature_blocks_missing:..."`.

### Feature rows

`ats39.features` emits `version="ats391-feature-rows-1.1"` (`schemas/feature_rows.schema.json`, canonical `ats39.features.validate_feature_doc`): 16 rows, `q` (late quote or null), `x` for present blocks only, `blocks_present`, and `missing_blocks` with explicit reasons. Blocks are core(4), movement(3), path(2), trenches(11), disruption(4), agreement(5); no missing values are zero-filled.
