# Pareto 3.0 prospective pilot readiness package

Research only. **NO BET.** No ATS development, paid services, production merges, production deployment, or production schedule changes.

This package implements the acceptance gates in `research/pareto3/PILOT_READINESS.md` for the manual Weeks 16-18 prospective shadow pilot. It does **not** create a real Week 16 lock or receipt. Historical Model B/KILLA B predictions and benchmarks are untouched.

## Production source findings

- Model B frozen generator candidates:
  - `scripts/nfl_four_model_head_to_head.py` (`freeze()` picks Model B as `pick(0)` with 0% recent weight; archive path `data/four-model-head-to-head/<season>-week-<week>.json`, status `FROZEN_PREKICKOFF`, per-game `picks.B`).
  - `scripts/nfl_prospective_head_to_head.py` (`pick(0.0)` as `experimental0Pick`; archive path `data/prospective-head-to-head/<thursday>.json`, status `frozen_pre_kickoff`, per-game `experimental0Pick` with top-level `comparison` containing `0%`).
- At audit time (2026-12-20 UTC), neither `main` nor `research/pareto3-pilot-readiness-20261219` contains a Week 16 frozen Model B archive. `data/four-model-head-to-head/` stops at `2026-week-8.json`; `data/prospective-head-to-head/` stops at `2026-11-12.json`. No scheduled Model C draft artifact exists.
- Production 2026-12-16 Actions runs failed or skipped freeze commits; see `results/production_availability.json` and `results/production_runs_steps.json`. The four-model workflow failed in the same-run totals grading step before its commit step; Wednesday delivery runs failed window gates or delivery verification; prospective runs skipped the freeze step. Details and run IDs are in `REPORT.md`.
- Production weather capture (`scripts/model_b_research2_fetch.py`) uses a fixed 24-hour lead. For Week 16 that issues forecasts after the Pareto cutoff and the adapter rejects it. Research-only `capture_weather.py` replaces the weather file with a pre-cutoff archived forecast using the pinned `analyze_selective_cohort.weather_lead_days` rule and updates the hash-verified manifest. This does not change production code.
- Deadline conflict: the four-model workflow's first Wednesday slot is 10:15 ET (15:15 UTC, 45 minutes before cutoff) and its second slot is 11:15 ET (after cutoff); the prospective workflow only freezes at 11:00 ET exactly (16:00 UTC), which is not strictly before cutoff. Wednesday delivery verifies after cutoff and is collector-controlled, not independent custody. **Production schedules are not changed.** The research procedure uses only an original archive with `frozenAt < 2026-12-23T16:00:00Z`, recommends capture in advance, lock by 15:30 UTC and reviewer receipt by 15:50 UTC, and records the week missing if B is not ready. `deadline_plan.py` / `results/deadline_resolution.json` records the slot classification.

## Files

- `schedule_verify.py` - independent comparison of the approved ESPN schedule snapshot with the nflverse schedule cache for all 16 games and 32 teams; converts nflverse Eastern `gameday`/`gametime` to UTC.
- `live_adapter.py` - research-only live input adapter producing `slate.json`, `feed.json` and `adapter_report.json` for `trial.py`. It reads frozen Model B only from an immutable production archive; derives B margin and checks its sign agrees with the frozen B pick; runs the pinned calibrated engine (`r21.build_wednesday_features` + `live_predict.predict_snapshot`) for B-FO/B-SO; computes `protection`, `disruption`, `schedule_delta`, `trend`; applies the pinned `Select` rule using engine first-order `matchup`/`rest` (zero on B=FO agreement). It also requires Week 15 complete, a hash-bound manifest covering every loaded file, and a pre-cutoff archived weather document. No network calls.
- `capture_weather.py` - research-only fetch of the selected week's archived forecasts from the free Open-Meteo Previous Runs API using pre-cutoff lead times; validates everything, replaces the cache weather file and updates the manifest. Fails closed outside the window or if any forecast is missing/late.
- `snapshot_manifest.py` - hashes source snapshot files and verifies the exact manifest header, SHA-256 values, capture window, publication <= capture, safe relative paths, and rejects unlisted files.
- `prepare_sources.py` - copies all validated primary sources into `<pilot-dir>/source_snapshots/`, writes the hash-bound `source_snapshot_manifest.csv`, and refuses overwrite, outside-window calls, or lock creation. Raw snapshots stay outside the repository.
- `archive_retrieval.py` - reads the oldest commit that added a production Week 16 archive from GitHub, fetches the original bytes at that commit, requires the production GitHub Actions bot identity and `load_frozen_model_b` acceptance, and reports missing/rejected without creating a lock. Covers Tuesday 04:30 ET and Wednesday 10:15 ET four-model paths; the prospective 16:00Z freeze remains too late.
- `network_audit.py` - real live probe of Open-Meteo historical Week 16 weather, all 17 nflverse release assets, ESPN production and alternate hosts, and GitHub identity/reviewer availability. Read-only; writes no cache or pilot file.
- `server_receipt_rehearsal.py` - posts and reads back a real GitHub commit comment on a clearly marked synthetic rehearsal commit, then confirms the independent verifier rejects it because the repository is collector-owned. Not an official receipt.
- `COMMANDS_WEEK16.md` - exact copy-paste commands for December 22–23, including window guard, fresh fetch, pre-cutoff weather, archive retrieval, adapter, source bundle, lock, reviewer receipt/comment, missing-week record, official finals and grading.
- `custody.py` - independent first-lock digest custody via a reviewer-owned GitHub repository/commit plus a reviewer commit comment. The receipt file has 8 keys (`digest`, `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `week`, `reviewer`, `recorded`); it does not contain its own commit SHA, so a real commit can be created. The reviewer posts a commit comment with the same 8 keys plus `source = github-receipt:<owner/repo>@<commit-sha>:<path>`. The repository owner must match the reviewer account and must not be the collector account. Verification checks commit author/committer identity, GitHub commit timestamp, exact receipt file schema, exact comment JSON (`created_at`, unedited, after lock and before cutoff, within 300 seconds of `recorded`), first canonical lock digest, lock hash, execution commit, source manifest hash, snapshot bundle hash, recorded time, source reference, and rejection of collector repositories. No local self-attestation.
- `pilot_procedure.py` - complete operator wrapper: `lock`, `verify-receipt`, `grade`, `missing`. Only `grade` passes the verified receipt (exactly `digest`, `recorded`, `source`) to `trial.grade` after re-verifying local lock, source manifest and receipt. Duplicate locks/grades/missing records are rejected.
- `deadline_plan.py` - research-only classification of production slots against cutoff and operational checkpoints. Does not edit production.
- `rehearse.py` - synthetic Week 16 end-to-end rehearsal and 30-check fail-closed matrix in a temporary directory. Does not write any real lock into the repository.
- `verify_history.py` - read-only exact reproduction check of all 175 historical 2026 Week 3-14 ledger rows through the adapter.
- `test_readiness.py` - 27 focused self-contained unit tests for schedule verification, manifests, frozen archive schemas/fail-closed cases, weather lead/fields/window, cache manifest completeness, Week 15 completeness, deadline plan, weather capture, source bundle creation, Tuesday/Wednesday archive retrieval, windows and custody.
- `results/` - logs and JSON results from the audit runs.
- `REPORT.md` - final readiness findings, logs summary, test results and GO/NO-GO certification.

## Required live inputs (window: 2026-12-22T16:00:00Z to 2026-12-23T16:00:00Z)

Collect every source during the 24-hour window. Do not backdate, fabricate, or reuse stale captures.

Fresh cache directory requirements:

- `input_manifest.json` captured inside the window, before cutoff.
- `files` must list and hash-bind every required file: `games.csv.gz` plus `stats_team_week_2023..2026.csv.gz`, `stats_player_week_2023..2026.csv.gz`, `snap_counts_2023..2026.csv.gz`, `injuries_2023..2026.csv.gz` (17 files). Every entry needs valid `bytes` and `sha256`.
- `weather_file`, `weather_file_bytes` and `weather_file_sha256` must be present and match the cache weather file. `github_release_assets_file` and its SHA-256, when present, must also match.
- No unlisted files or symlinks in the cache directory.
- `games.csv.gz` must have completed Week 15 scores for all 16 games (32 teams), empty Week 16 target scores, and the verified Week 16 schedule.

Weather snapshot requirements:

- Use `capture_weather.py` inside the window; it selects archived forecasts with issue time strictly before cutoff (not the production 24-hour lead).
- Top-level `generated_at_utc` inside the window and before `now`/cutoff.
- Exact coverage of the 16 game IDs; every entry has `available_at_utc < cutoff`, `available_at_utc <= generated_at_utc`, `available_at_utc <= forecast_hour_utc <= kickoff`, finite nonnegative `wind_mph`/`precip_mm`, finite `temp_f`, and consistent `lead_days`/`lead_time_hours` when present.
- The weather path passed to the adapter must be the hash-verified cache weather file.

Optional reviewed QB/OL evidence JSON: mapping game ID -> `{AWAY: packet, HOME: packet}`, where each packet is `{\"qb\": ... , \"ol\": ...}` in the exact `trial.evidence` schema. Leave a side `null` when no independently reviewed pre-deadline source exists. Published/captured timestamps must be inside the window and before lock time; future/stale/unreviewed or official=false evidence is rejected. Do not claim historical injury availability without verifiable pre-deadline evidence.

Frozen Model B archive: one of the two production schemas, original and immutable, exact 16-game coverage matching the verified schedule, `frozenAt < cutoff` and not in the future. If B is missing or late, record missing week.

## Commands

Run from `research/pareto3/readiness` with `PYTHONDONTWRITEBYTECODE=1`. For complete copy-paste commands for December 22-23, use `COMMANDS_WEEK16.md`:

```sh
# Pre-window live network audit (historical weather, nflverse, ESPN, reviewer availability)
python3 network_audit.py --out results/network_reachability.json

# Live check/retrieval of an original Week 16 Model B archive (no lock)
python3 archive_retrieval.py --branch main --schema four-model \
  --save-archive <pilot-dir>/model_b_2026_week16.json

# Independent schedule check
python3 schedule_verify.py --schedule ../../../data/nfl-schedule.json \
  --independent-schedule <cache>/games.csv.gz --out <out>/schedule.json

# After the fresh cache fetch inside the window: install pre-cutoff weather
python3 capture_weather.py --cache-dir <cache> --week 16

# Build and validate slate/feed (refuses outside window; writes no lock)
python3 live_adapter.py --schedule ../../../data/nfl-schedule.json \
  --independent-schedule <cache>/games.csv.gz --frozen-b <production-week16.json> \
  --cache-dir <cache> --weather-cache <cache>/weather_pregame.json \
  --evidence-file <reviewed-evidence.json> --out-dir <pilot-dir>

# Build hash-bound source snapshots and manifest in the pilot directory
python3 prepare_sources.py --pilot-dir <pilot-dir> --cache-dir <cache> \
  --model-b <pilot-dir>/model_b_2026_week16.json \
  --schedule ../../../data/nfl-schedule.json --reviewer <reviewer> \
  --model-b-commit <model-b-commit-sha> \
  --model-b-repo-path data/four-model-head-to-head/2026-week-16.json

# Operator lock (only inside window, before cutoff): writes pilot-16.json + handoff.json
python3 pilot_procedure.py lock --dir <pilot-dir> \
  --execution-commit <git-HEAD-sha> --collector <collector> --reviewer <reviewer>

# After reviewer commits receipt and posts the commit comment; never accept self-attestation
python3 pilot_procedure.py verify-receipt --dir <pilot-dir> \
  --execution-commit <git-HEAD-sha> --receipt-repo <owner/repo> \
  --receipt-commit <40-hex-sha> --receipt-path <path> --reviewer <reviewer>

# Grade only after cutoff and official finals
python3 pilot_procedure.py grade --dir <pilot-dir> --finals <finals.json> \
  --execution-commit <git-HEAD-sha> --receipt-repo <owner/repo> \
  --receipt-commit <40-hex-sha> --receipt-path <path> --reviewer <reviewer>

# If any required input, B, receipt or reviewer is unavailable: record missing; no lock
python3 pilot_procedure.py missing --dir <pilot-dir> --week 16 --reason "<reason>"

# Research-only deadline classification
python3 deadline_plan.py --week 16 --out results/deadline_resolution.json
```

`GH_RECEIPT_TOKEN` may be set for reading a private reviewer repository. Never commit tokens.

## Independent reviewer handoff

1. Collector runs `lock`; the lock must be created after window start and strictly before cutoff.
2. Handoff (`handoff.json`) contains `canonical_digest` (first lock digest), `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `locked`, `cutoff`, `collector`, `reviewer`.
3. Reviewer must commit a receipt outside collector control in a repository owned by the reviewer's GitHub account (repository owner must equal the reviewer handle; collector account repositories are rejected) with exact 8 keys:
   `digest`, `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `week`, `reviewer`, `recorded`.
   The file cannot contain its own commit SHA. After committing, the reviewer posts a commit comment with those same 8 keys plus `source` set to `github-receipt:<owner/repo>@<commit-sha>:<path>` (lowercase repo).
4. Reviewer must post that commit comment on the receipt commit as exact compact sorted JSON (`custody.make_comment_receipt` + `custody.receipt_comment_body`). The verifier reads the GitHub API commit-comment list and requires the reviewer as comment author, exact JSON match with the computed source, `updated_at == created_at`, and server `created_at` after lock and strictly before cutoff, within 300 seconds of `recorded`. A backdated commit without a pre-cutoff server comment is rejected.
5. The GitHub commit timestamp and server comment time must both be after lock and strictly before cutoff. Reviewer retains original files; no local self-attestation.
6. Collector verifies the receipt via GitHub API before `grade`; missing/forged/replaced/late/wrong-author/collector-repo/backdated-comment/missing-comment receipts are rejected and no grade file is written. If the reviewer is unavailable, record missing week.

## Operational deadline resolution

No production schedule is changed. Inside the window:

- Capture the fresh nflverse cache, run `capture_weather.py`, and build the source snapshot manifest before waiting for B.
- Prefer the Tuesday 04:30 ET original four-model archive if production produced it. Otherwise, if the Wednesday 10:15 ET original four-model archive appears before cutoff, run the adapter and lock immediately.
- Recommended operational lock checkpoint: `2026-12-23T15:30:00Z` (10:30 ET). Reviewer receipt target: `2026-12-23T15:50:00Z` (10:50 ET). Hard cutoff remains `2026-12-23T16:00:00Z` and equality is rejected.
- The prospective 11:00 ET freeze equals cutoff and cannot be used. If no original frozen B exists with `frozenAt < cutoff`, record missing week without backfill or deadline extension.

## Verification commands run for this package

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_readiness
PYTHONDONTWRITEBYTECODE=1 python3 rehearse.py --cache-dir <workspace>/modelb_work/cache_r2_6 --out results/rehearsal_synthetic.json
PYTHONDONTWRITEBYTECODE=1 python3 verify_history.py --cache-dir <workspace>/modelb_work/cache_r2 --out results/historical_reproduction.json
sh ../../pareto3/replay.sh   # from readiness_work root: sh research/pareto3/replay.sh
```

Expected: 27/27 unit tests, 30/30 rehearsal checks, 175/175 historical rows exact, existing replay 55/55 tests pass and `baseline.sha256` still matches. The existing replay needs untracked `raw/` reconstructed inputs; `raw/` is not committed.

## Final infrastructure rehearsal results (2026-12-20)

- `network_audit.py`: Open-Meteo historical 2025 Week 16 fixture PASS (16 games, lead days 2–6); nflverse 17/17 assets reachable; ESPN alternate public host returned all 16 approved Week 16 IDs; ESPN production host `site.api.espn.com` returned HTTP 403 from this machine; no separate reviewer GitHub account/repo available.
- `archive_retrieval.py`: live checks on `main` and the upstream research branch returned `MISSING` for both four-model and prospective Week 16 archives. Tuesday and Wednesday archive retrieval paths pass with synthetic fixtures in `test_readiness.py`.
- Real GitHub server-timestamped rehearsal: a synthetic receipt file and matching commit comment were posted on a clearly labeled rehearsal commit in `williamsba7379/ForcastEdge-2.0`; the independent verifier rejected it because the repository is collector-owned. See `results/server_timestamp_rehearsal.json`.
- No real Week 16 lock, official receipt, or grade exists. Real pilot remains **NO-GO** until an eligible original Model B archive and an independent reviewer-owned GitHub account/repository are available before cutoff.
