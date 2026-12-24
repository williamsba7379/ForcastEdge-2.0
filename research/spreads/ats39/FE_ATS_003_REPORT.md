# FE-ATS-003 Zero-Denominator Validation Report

**Research only. NO BET.** Assignment: FE-ATS-003. Implemented version: ATS 3.9.2. Source repository: `williamsba7379/ForcastEdge-2.0`. Base commit: `0a8749230ec8fc9f56ed29c9f78cba27eb3aed9c`. Isolated branch: `research/ats392-zero-denominator-20261224`. The final branch commit SHA is reported in the delivery and Agent Bridge `result.json`; a file cannot contain its own Git object hash.

This report separates **actual execution** from **recommendations**. No frozen algorithm, threshold, historical fitting input, source pin, Week 16 prediction, 2027 blind-validation row, schedule, Path separation or other ForecastEdge project was changed. No real market snapshot, prediction or capture was generated. No paid service, new credential, cybersecurity work, activation or deployment was used.

## 1. Independent reproduction of the 515-row finding

Evidence: `results/fe_ats_003_20261224/player_515_zero_denominator.json` (independent raw scan plus loader comparison), probed `2026-12-24T11:53:27.085Z`.

- All **3,272** QB rows in the pinned 2022-2026 player files were scanned independently.
- **515 rows** are flagged by the ATS 3.9.1 strict required-field set.
- The FE-ATS-001 first-error `by_field` counts are reproduced exactly: **132 missing `passing_epa`** and **383 missing `rushing_epa`**, which sum to 515 because the old loader stopped at the first missing field.
- The row detail is **131 passing-only, 383 rushing-only and 1 row missing both**. Field-level row counts are therefore **132 missing `passing_epa`** and **384 missing `rushing_epa`**.
- **Every flagged EPA gap has an explicit numeric zero denominator.** All 132 missing `passing_epa` rows have `attempts=0`; all 384 missing `rushing_epa` rows have `carries=0`; the shared row has both `attempts=0` and `carries=0`.
- **No flagged row has a positive denominator** for its missing EPA: 0 passing and 0 rushing.
- **No flagged row has a missing, invalid or negative opportunity count**: 0 missing attempts and 0 missing carries. A blank denominator is never treated as zero.
- **513 flagged rows are action rows** (attempts plus sacks greater than zero, or carries greater than zero); **2 are no-action rows**. No-action rows are skipped by the original semantics after validation.
- By season: 2022 = 96 rows (95 action), 2023 = 107 (106 action), 2024 = 117, 2025 = 117, **2026 = 78 rows (all action)** across **27 teams** and **50 players**, latest invalid week 15.
- This independently confirms that the 515 rows are not genuine missing-data cases. They are the correct original zero-denominator cases.

## 2. Denominator-aware validation implementation

Code: `ats39/features.py` (`parse_qb_row_checked`, `load_qb_rows_checked`); integration updates in `ats39/nflverse.py`, `ats39/availability.py`, `ats39/market.py` and `ats39/fe_ats_001.py`.

Rules implemented on this isolated ATS 3.9.2 branch:

1. `attempts`, `sacks_suffered`, `carries`, `completions` and `passing_interceptions` are always required finite non-negative numbers. Missing, blank, non-finite, non-numeric or negative opportunity counts fail closed.
2. `passing_epa` is required only when `attempts > 0`; `rushing_epa` is required only when `carries > 0`. Missing or non-finite EPA with a positive denominator rejects the row.
3. When `attempts` or `carries` is an **explicit numeric zero**, the row keeps the exact original ATS 3.2 semantics: `pass_epa=0.0` or `rush_epa=0.0` for that unused rate. The raw CSV is never modified or zero-filled; this is the original denominator-zero semantic, not raw-data zero-filling.
4. A present but malformed/non-numeric numerator with a zero denominator is rejected (`invalid_*_with_zero_denominator`), so corruption is not silently accepted.
5. Invalid QB rows are still excluded and recorded; `_strict_qb_mean` still marks affected prior history missing. Genuine missing EPA with a positive denominator still fails closed.

Results on the pinned data:

- New loader invalid rows: **515 -> 0**.
- Zero-denominator EPA rows accepted: **515**; action rows accepted: **3,270** overall, including all **513** previously flagged action rows; **2** no-action rows skipped.
- New loader histories match the original ATS 3.2 legacy loader **exactly for all 138 players / 3,270 action rows**, including all prior seasons 2022-2026 and every affected QB history.
- `raw_data_zero_fill_used=false`, `raw_rows_mutated=false`; raw file SHA-256 values were unchanged before and after analysis.
- The legacy ATS 3.9.1 strict loader remains available only to reproduce FE-ATS-001 evidence; the prospective loader now uses denominator-aware validation. The original legacy loader used for historical Week 16 reproduction is unchanged.

## 3. Actual tests, regressions and frozen historical reproduction

| Check | Actual result | Raw evidence |
|---|---|---|
| Existing ATS 3.9 regressions | **30/30 PASS**, exit 0 | `raw_evidence/test_ats39_*` |
| Market timing regressions | **14/14 PASS**, exit 0 | `raw_evidence/test_ats39_timing_*` |
| FE-ATS-001 regression tests | **2/2 PASS**, exit 0 | `raw_evidence/test_fe_ats_001_*` |
| New FE-ATS-003 tests | **7/7 PASS**, exit 0 | `raw_evidence/test_fe_ats_003_*` |
| Total unit tests | **53/53 PASS** | Combined counts |
| End-to-end verification | **34/34 checks PASS**, exit 0 | `results/fe_ats_003_20261224/verification.json` |
| Source pins | **36/36 verified**, failures empty | `verification.json` and `separate_2026_staging_check.json` |
| Frozen Week 16 features | **16 rows / 96 blocks exact**, max absolute difference **0.0** | `verification.json` |
| Frozen Week 16 predictions | **128 core + 32 Path exact**, max absolute difference **0.0** | `verification.json` |

The 7 new tests cover: independent 515-row zero-denominator reproduction; all affected QB histories including prior seasons against original semantics; genuine missing EPA with positive denominator and missing/invalid/negative denominator rejection; no raw mutation; separate staging with pins intact; market-only versus prediction gate separation; both-week NO-GO availability; and exact frozen Week 16 features and predictions.

**Real versus synthetic distinction:** the 515 analysis, history comparison, separate 2026 collection, live availability probe and frozen Week 16 reproduction use real pinned or genuinely downloaded data. Temporary synthetic QB rows are used only in unit tests to prove rejection of genuine missing EPA or invalid opportunity counts. Existing synthetic rehearsal artifacts remain synthetic-only and are not treated as real evidence.

## 4. Separately staged genuinely updated 2026 data

Commands/evidence: free public nflverse collection to `/tmp/nflverse_fe_ats_003_20261224`, manifest `raw_evidence/separate_2026_collection.json`; analysis `results/fe_ats_003_20261224/separate_2026_staging_check.json` (probed `2026-12-24T11:53:31.521Z`). Fresh raw 2026 team/player files are retained under `raw_evidence/separate_2026_staging/`.

- **10/10 files downloaded OK** from free public nflverse releases during `2026-12-24T11:53:17Z`–`11:53:20Z`; no auth, no paid service; all 10 hashes match the pinned manifest.
- Fresh 2026 team file: SHA-256 `089a0538318b43f52be5f9cf57266eba3e7edf722017feebf441afe375a08ccb`, 60,729 bytes, **max week 15** (max regular week 15), matches pinned.
- Fresh 2026 player file: SHA-256 `7e5319109e805d0901ffe1f862234de4ecaf79bf1d6cef9e3f1a8f5198565c5b`, 1,006,198 bytes, **max week 15**, 531 QB rows, **max QB week 15**, matches pinned.
- Collection was outside the pinned `ats39/data/raw_stats` directory and no pinned file was overwritten. Pin verification stayed **36/36** before and after; manifest SHA-256 stayed `6bba89ef2475d2b93b710cc1e3b127d2d3f6ba76ca6dabc266b580bd87884e`; `separate_staging_without_pin_invalidation=true`.
- Denominator-aware validation on the fresh staged directory: `load_ok=true`, **0 invalid QB rows**, **515 zero-denominator rows**, **78 zero-denominator rows in 2026**, **0 raw-data zero-fills**.
- Fresh-data completeness: **Week 17 requires Week 16 — 0/32 teams have it (team and valid QB)**; **Week 18 requires Week 17 — 0/32 teams have it (team and valid QB)**. No invalid QB warnings remain under the fixed rule.
- **Blocker:** genuinely fetched free 2026 data still stops at Week 15. No real updated Week 16/17 data exists to test yet; this remains a documented blocker, not a synthetic substitute. Existing source pins are not invalidated by separate staging.

## 5. Market-only collection gates versus prediction authorization

Evidence: `results/fe_ats_003_20261224/market_gate_clarification.json` and `market_plan_week17.json` / `market_plan_week18.json`. Code clarification is in `ats39/market.py` (`collection_plan`).

**Market-only collection gate** (independent of football-data readiness):

- Allowed only inside the original Monday/early/late display window using the current system UTC.
- Real collection forbids `--captured-at`, `--offline-csv` and any backdating; output must be a new immutable path.
- Requires a complete 16-game schedule snapshot and documented free source/commit provenance.
- **Allowed even when prediction readiness is NO-GO.** It generates no prediction, does not authorize capture and does not change the prediction GO/NO-GO.

**Prediction authorization gate** (separate and stricter):

- Requires a fresh prediction-readiness **GO**; completed prior-week team stats and valid prior-week QB stats under denominator-aware validation; strict pressure for 16/16 games; all three market roles collected in their original windows; verified frozen model outputs.
- No backdating is permitted at any stage.

This corrects the FE-ATS-001 checklist wording "Confirm every preflight result is GO for Week 17 before collecting any Monday snapshot." Collection of a market snapshot is permitted independently inside its original window; only features, predictions and capture require prediction authorization. **NO BET.**

Original timing windows are preserved unchanged (all UTC; Eastern EST = UTC-5):

| Week | Monday cutoff | Early window | Late window | Fixed freeze |
|---|---|---|---|---|
| 17 | `2026-12-28T16:00:00Z` (11:00 EST) | `2026-12-29T00:00:00Z`–`2026-12-29T14:59:59Z` | after actual early through `2026-12-30T14:59:59Z` | `2026-12-30T16:00:00Z` |
| 18 | `2027-01-04T16:00:00Z` (11:00 EST) | `2027-01-05T00:00:00Z`–`2027-01-05T14:59:59Z` | after actual early through `2027-01-06T14:59:59Z` | `2027-01-06T16:00:00Z` |

Exact commands for both weeks remain in the generated market plans and earlier runbook; they were not executed in real mode. No real snapshot was collected or backdated.

## 6. Fresh readiness probe and separate Week 17 / Week 18 decisions

Fresh read-only probe time: **`2026-12-24T11:53:31.875Z`**. Live free nfldata `games.csv`: SHA-256 `56f47b9335527b5797e8c5b2297f2dd3a6ece1bbaa1f2fcff8a605e84b84690a`, GitHub commit `05c6204d566ae268d1bddfe96c98ca710fa675ee` (commit time `2026-12-24T11:35:17Z`), retrieved `2026-12-24T11:53:35.022Z`. Evidence: `results/fe_ats_003_20261224/availability_probe.json`, raw snapshot under `raw_evidence/live_nfldata_snapshot/`.

| Gate | Week 17 | Week 18 |
|---|---|---|
| nflverse 2026 team/QB max week | 15 | 15 |
| Required prior completed week | 16 | 17 |
| Teams with required prior-week team stats | 0/32 | 0/32 |
| Teams with valid required prior-week QB stats | 0/32 | 0/32 |
| Strict prospective pressure | 0/16 available, 16 missing | 0/16 available, 16 missing |
| Live nfldata valid quotes | 16/16 | 0/16 |
| Live nfldata both QB IDs | 16/16 | 0/16 |
| QB invalid rows under ATS 3.9.2 | 0 (515 zero-denominator rows valid) | 0 (same pinned data) |
| Documented pre-cutoff three-role snapshots | none | none |
| Prediction authorization | **NO-GO** | **NO-GO** |
| Market-only collection policy | allowed inside window independent of prediction gate | allowed inside window independent of prediction gate |

Week 17 blockers: nflverse team/QB stats max week 15 while Week 17 needs completed Week 16 (0/32 teams); prospective pressure missing 16/16; no pre-cutoff three-role market snapshots.

Week 18 blockers: nflverse team/QB stats max week 15 while Week 18 needs completed Week 17 (0/32 teams); prospective pressure missing 16/16; live nfldata Week 18 quotes 0/16 and both QB IDs 0/16; no pre-cutoff three-role market snapshots.

**No real market snapshot, feature row, prediction or capture was produced. NO BET.**

## 7. Evidence index and deliverable

- `results/fe_ats_003_20261224/player_515_zero_denominator.json`
- `results/fe_ats_003_20261224/market_gate_clarification.json`
- `results/fe_ats_003_20261224/separate_2026_staging_check.json`
- `results/fe_ats_003_20261224/availability_probe.json`
- `results/fe_ats_003_20261224/market_plan_week17.json`
- `results/fe_ats_003_20261224/market_plan_week18.json`
- `results/fe_ats_003_20261224/verification.json`
- `results/fe_ats_003_20261224/go_no_go_certification.json`
- `results/fe_ats_003_20261224/raw_evidence/` (raw logs, exit codes, collection manifest, live snapshot, fresh 2026 staged files)
- `results/fe_ats_003_20261224/SHA256SUMS.txt`

Agent Bridge result: `research/fe-ats-003/result.json` on branch `research/fe-ats-003` in `williamsba7379/forecastedge-agent-bridge-rehearsal`, including the final ATS research commit SHA and exact raw evidence paths.

## 8. Preservation and non-claims

- No frozen algorithm, threshold, coefficient, feature definition or training outcome change; no retraining.
- Historical inputs and all 36 source pins unchanged; separate 2026 staging only.
- Week 16 frozen predictions unchanged: 160/160 exact reproduction.
- 2027 blind validation untouched; Path remains separate; Model B and KILLA B untouched; all five schedules unchanged; other ForecastEdge projects untouched.
- No paid service, new credential, advanced cybersecurity work, autonomous activation, production deployment or production change.
- Raw data was not zero-filled, backfilled or overwritten. No live edge, profitability or betting claim is made. **NO BET.**
