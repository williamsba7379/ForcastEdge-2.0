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

Strict prospective QB parsing is also in `features.py`: required QB stats with missing/blank/non-finite values are excluded and recorded; missing Monday QB IDs, invalid prior QB rows, no prior QB rows, or a stale latest prior QB week mark the disruption block missing. The original legacy QB parsing is used only for read-only historical Week 16 exact reproduction, because historical player files contain blank optional fields on non-throwing QB rows.

## 2. Market timestamp requirements

Rules implemented in `market.py` and enforced by `capture.py`, `schema.py` and `features.py`:

- Every market snapshot has `version="ats391-market-snapshot-1.1"`, `status="NO BET"`, `synthetic_only`, `season=2026`, `week` in 17/18, `role` in `monday|early|late`, `source` documentation, and a document-level `captured_at_utc`.
- Every game row requires its own `captured_at_utc`, plus `game_id`, `home`, `away`, `kickoff_utc`, `market_status`, and valid quote fields (half-point line + two American prices with abs >= 100, or all null when missing).
- Validation rejects: missing/invalid timestamps; document timestamp at/after fixed cutoff; row timestamp at/after cutoff; row timestamp after document timestamp; document or row after capture time; row at/after kickoff; wrong synthetic flag; unknown/duplicate/missing schedule games.
- The captured frozen output records each game's `market_captured_at_utc` and top-level `market` provenance (`document_timestamp_utc`, `source`, `role`). The schema re-validates ordering: row <= document <= captured < cutoff, and row < kickoff.

## 3. Tests executed

`python -m unittest -v ats39.test_ats39` executed 30 tests including new `FootballDataQualityTests`:

- `required_num` rejects missing/blank/non-finite/bool values.
- Corrupted prior team row marks affected prospective pressure missing with explicit `invalid_required_stats` reason and null values (no zero fill).
- Documented market timestamps required at document and row level, and pre-cutoff/capture/kickoff ordering enforced; capture rejects missing timestamps.
- Week 16 six-block features (96/96) and frozen predictions (128 core + 32 Path) reproduce exactly with max absolute difference 0.0.
- Rehearsal features record missing pressure/feature blocks for affected Week 18 games and missing predictions carry `feature_blocks_missing` reasons.
- nflverse free collection compatibility with original features.
- Pressure reversal stored as observation only.
- Availability probe marks missing stats and NO-GO.
