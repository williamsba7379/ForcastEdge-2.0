# ATS 3.9.1 Football Data Quality

**Research only. NO BET.** No paid service, no advanced cybersecurity work, no production deployment.

## 1. Prospective defensive-pressure statistics

Required team-stat fields (all must be present and finite):

`attempts`, `sacks_suffered`, `sack_yards_lost`, `passing_epa`, `carries`, `rushing_yards`, `rushing_epa`, `passing_interceptions`, `rushing_fumbles_lost`, `receiving_fumbles_lost`, `def_tackles_for_loss`, `def_interceptions`, `def_fumbles_forced`, `def_sacks`, `def_qb_hits`.

Rules implemented in `pressure.py`:

- `required_num()` raises `StatValueError` on `None`, blank strings, booleans, non-finite values and non-numeric values. A missing value is never converted to 0.
- `_checked_team_rates()` skips invalid rows and records `{season, week, team, fields}` in `quality["invalid_rows"]` with `strict_no_missing_to_zero=true`.
- A row whose opponent row is missing/invalid is also recorded (`missing_or_invalid_opponent_row`) and excluded.
- `build_pressure_for_games(..., prospective=true)` fails closed when either team has any invalid prior row: pressure is `status="missing"`, `signed_pressure=null`, `abs_pressure=null`, and `missing_reason` starts with `invalid_required_stats:<team>@<season>_W<week>:<fields>`.
- An incomplete 16-game prior window gives `prior_window_incomplete`. A stale latest prior week gives `latest_prior_week_missing` (Week 17 needs 2026 Week 16; Week 18 needs 2026 Week 17). Missing prior rows are never backfilled.
- Historical exactness with the original formula is preserved: 732/732 matched games and 16/16 Week 16 rows match with max absolute difference 0.0.

ATS 3.9.2 (FE-ATS-003) makes prospective QB parsing denominator-aware in `features.py`: `attempts`, `sacks_suffered`, `carries`, `completions` and `passing_interceptions` are always required finite non-negative numbers. `passing_epa` is required only when `attempts > 0`; `rushing_epa` is required only when `carries > 0`. An explicit numeric zero denominator uses the exact original ATS 3.2 rate semantics (`pass_epa=0.0` or `rush_epa=0.0`) without modifying or zero-filling raw data. Missing/invalid opportunity counts and missing EPA with a positive denominator are rejected and recorded; missing Monday QB IDs, invalid prior QB rows, no prior QB rows, or a stale latest prior QB week mark the disruption block missing. The original legacy QB parsing remains unchanged for read-only historical Week 16 exact reproduction and for comparison evidence. Full FE-ATS-003 evidence and counts are in `FE_ATS_003_REPORT.md` and `results/fe_ats_003_20261224/`; the earlier FE-ATS-001 first-error analysis is preserved under `results/fe_ats_001_20261224/`.

## 2. Market timestamp requirements

Rules implemented in `market.py` and enforced by `capture.py`, `schema.py` and `features.py`:

- Every market snapshot has `version="ats391-market-snapshot-1.1"`, `status="NO BET"`, `synthetic_only`, `season=2026`, `week` in 17/18, `role` in `monday|early|late`, `source` documentation, and a document-level `captured_at_utc`.
- Every game row requires its own `captured_at_utc`, plus `game_id`, `home`, `away`, `kickoff_utc`, `market_status`, and valid quote fields (half-point line + two American prices with abs >= 100, or all null when missing).
- Validation rejects: missing/invalid timestamps; document timestamp at/after fixed cutoff; row timestamp at/after cutoff; row timestamp after document timestamp; document or row after capture time; row at/after kickoff; wrong synthetic flag; unknown/duplicate/missing schedule games.
- The captured frozen output records each game's `market_captured_at_utc` and top-level `market` provenance (`document_timestamp_utc`, `source`, `role`). The schema re-validates ordering: row <= document <= captured < cutoff, and row < kickoff.

### Original Monday/early/late timing relationships (enforced)

Rules come from the original ATS 3.1 implementations (`research/spreads/ats31/protocol_2027.md`, `build_data.py`, `models.py`, `audit/ats31/independent_audit.py`) and are implemented by `validate_market_roles` / `validate_market_sequence` in `market.py`:

- **Monday**: document timestamp and every row `<= Monday 11:00 America/New_York` cutoff. Week 17 `2026-12-28T16:00:00.000Z`; Week 18 `2027-01-04T16:00:00.000Z`. Safe planning start `cutoff - 36h - 1s` (Week 17 `2026-12-28T02:59:59.000Z`; Week 18 `2027-01-04T02:59:59.000Z`) guarantees `<36h` to any early snapshot at/before Tuesday cutoff.
- **Early**: inside the original 40-hour pre-freeze window: `freeze - 40h <= early` and `early <= Tuesday 14:59:59 UTC` (Week 17 `2026-12-29T00:00:00.000Z..14:59:59.000Z`; Week 18 `2027-01-05T00:00:00.000Z..14:59:59.000Z`).
- **Monday-to-early interval**: strictly `0 < early_document_ts - monday_document_ts < 36h`. Exactly 36h is rejected; 35h59m59s is accepted.
- **Late**: strictly `early < late <= Wednesday 14:59:59 UTC` (Week 17 max `2026-12-30T14:59:59.000Z`; Week 18 max `2027-01-06T14:59:59.000Z`).
- Role document/row checks apply to every individual document; cross-role sequence checks apply when all three are supplied. The feature builder always validates the full three-role sequence. Real capture requires `--monday`, `--early` and `--market` (late); synthetic capture without them remains allowed only with `synthetic_only=true` for backward-compatible tests. The manual collection CLI requires `--monday` for early and both `--monday`/`--early` for late.
- Real collection uses the system UTC clock and refuses clock overrides; `--captured-at` and `--offline-csv` are allowed only with `--synthetic`. Existing outputs are immutable. Exact real commands for Dec 28/29/30 and Jan 4/5/6 are in `MANUAL_MARKET_COLLECTION.md`; they generate no predictions.

Availability and completeness evidence: `results/nflverse_prior_week_completeness.json` (0/32 teams have the required prior week for both Week 17/18; 78 invalid 2026 QB action rows flagged as warnings) and `results/nflverse_alternatives.json` (only explicit missing/no substitution is compatible; PBP `def_qb_hits` matches only 24/32 Week 15 teams and stops at Week 15; release-tag swap provides no 2026 Week 16/17 stats).

## 3. Tests executed

`python -m unittest -v ats39.test_ats39` executed the 30 existing tests including `FootballDataQualityTests`. `python -m unittest -v ats39.test_ats39_timing` executed 14 timing tests covering the original 36h/40h/window rules, exact boundary rejection, feature/capture enforcement, manual plan dates/no test flags, offline execution of the Dec 28/29/30 collect CLI commands and wrong-day fail-closed behavior, prior-week completeness and alternatives. `python -m unittest -v ats39.test_fe_ats_003` executed 7 ATS 3.9.2 tests for 515-row zero-denominator reproduction, all affected QB histories, genuine missing-data rejection, pins, gate separation, availability and frozen Week 16 reproduction. Existing tests include:

- `required_num` rejects missing/blank/non-finite/bool values.
- Corrupted prior team row marks affected prospective pressure missing with explicit `invalid_required_stats` reason and null values (no zero fill).
- Documented market timestamps required at document and row level, and pre-cutoff/capture/kickoff ordering enforced; capture rejects missing timestamps.
- Week 16 six-block features (96/96) and frozen predictions (128 core + 32 Path) reproduce exactly with max absolute difference 0.0.
- Rehearsal features record missing pressure/feature blocks for affected Week 18 games and missing predictions carry `feature_blocks_missing` reasons.
- nflverse free collection compatibility with original features.
- Pressure reversal stored as observation only.
- Availability probe marks missing stats and NO-GO.
