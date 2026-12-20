# Pareto 3.0 prospective pilot readiness package

Research only. **NO BET.** No ATS development, paid services, production merges, production deployment, or production schedule changes.

This package implements the acceptance gates in `research/pareto3/PILOT_READINESS.md` for the manual Weeks 16-18 prospective shadow pilot. It does **not** create a real Week 16 lock or receipt. Historical Model B/KILLA B predictions and benchmarks are untouched.

## Production source findings

- Model B frozen generator candidates:
  - `scripts/nfl_four_model_head_to_head.py` (`freeze()` picks Model B as `pick(0)` with 0% recent weight; archive path `data/four-model-head-to-head/<season>-week-<week>.json`, status `FROZEN_PREKICKOFF`, per-game `picks.B`).
  - `scripts/nfl_prospective_head_to_head.py` (`pick(0.0)` as `experimental0Pick`; archive path `data/prospective-head-to-head/<thursday>.json`, status `frozen_pre_kickoff`, per-game `experimental0Pick` with top-level `comparison` containing `0%`).
- At audit time (2026-12-20 UTC), neither `main` nor `research/pareto3-pilot-readiness-20261219` contains a Week 16 frozen Model B archive. `data/four-model-head-to-head/` stops at `2026-week-8.json`; `data/prospective-head-to-head/` stops at `2026-11-12.json`. No scheduled Model C draft artifact exists.
- Production 2026-12-16 Actions runs failed or skipped freeze commits; see `results/production_availability.json` and `results/production_runs_steps.json`. The four-model workflow failed in the same-run totals grading step before its commit step; Wednesday delivery runs failed window gates or delivery verification; prospective runs skipped the freeze step. Details and run IDs are in `REPORT.md`.
- Production timing conflict: the four-model workflow's first slot is 10:15 America/New_York (15:15 UTC, before cutoff), but observed delayed runs and failures produced no archive; its second slot is 11:15 ET (after cutoff). The prospective workflow only freezes at 11:00 ET exactly (16:00 UTC), which is not strictly before the Pareto cutoff. Wednesday delivery verifies at 11:15/11:30 ET, after cutoff, and is collector-controlled, so it is not an independent first-lock receipt. Production schedules were not changed. Week 16 must use an original frozen archive with `frozenAt < 2026-12-23T16:00:00Z` or be recorded missing.

## Files

- `schedule_verify.py` - independent comparison of the approved ESPN schedule snapshot with the nflverse schedule cache for all 16 games and 32 teams; converts nflverse Eastern `gameday`/`gametime` to UTC.
- `live_adapter.py` - research-only live input adapter producing `slate.json` and `feed.json` for `trial.py`. Reads frozen Model B only from an immutable production archive; derives B margin and checks its sign agrees with the frozen B pick; runs the pinned calibrated engine (`r21.build_wednesday_features` + `live_predict.predict_snapshot`) for B-FO/B-SO; computes `protection`, `disruption`, `schedule_delta`, `trend`; applies the pinned `Select` rule using engine first-order `matchup`/`rest` (zero on B=FO agreement). No network calls.
- `snapshot_manifest.py` - hashes source snapshot files and verifies the exact manifest header, SHA-256 values, capture window, publication <= capture, safe relative paths, and rejects unlisted files.
- `custody.py` - independent first-lock digest custody via a reviewer-owned GitHub repository/commit. Verifies commit author/committer identity, GitHub commit timestamp, receipt schema, first canonical lock digest, lock file hash, execution commit, source manifest hash, snapshot bundle hash, recorded time, source reference, and rejection of collector repositories. No local self-attestation.
- `pilot_procedure.py` - complete operator wrapper: `lock`, `verify-receipt`, `grade`, `missing`. Only `grade` passes the verified receipt (exactly `digest`, `recorded`, `source`) to `trial.grade` after re-verifying local lock, source manifest and receipt. Duplicate locks/grades/missing records are rejected.
- `rehearse.py` - synthetic Week 16 end-to-end rehearsal and 23-check fail-closed matrix in a temporary directory. Does not write any real lock into the repository.
- `verify_history.py` - read-only exact reproduction check of all 175 historical 2026 Week 3-14 ledger rows through the adapter.
- `test_readiness.py` - 17 focused self-contained unit tests for schedule verification, manifests, frozen archive schemas/fail-closed cases, weather, windows and custody.
- `results/` - logs and JSON results from the audit runs.
- `REPORT.md` - final readiness findings, logs summary, test results and GO/NO-GO certification.

## Required live inputs (window: 2026-12-22T16:00:00Z to 2026-12-23T16:00:00Z)

Collect every source during the 24-hour window. Do not backdate, fabricate, or reuse stale captures. Required cache files in a fresh cache directory with `input_manifest.json` captured inside the window:

- `games.csv.gz` (nflverse schedules; must include completed Week 15 scores and empty Week 16 target scores)
- `stats_team_week_2023..2026.csv.gz`
- `stats_player_week_2023..2026.csv.gz`
- `snap_counts_2023..2026.csv.gz`
- `injuries_2023..2026.csv.gz`
- weather snapshot JSON (`games` mapping keyed by Pareto game ID, with `available_at_utc < cutoff`, `forecast_hour_utc <= kickoff`, finite `wind_mph`, `temp_f`, `precip_mm`). Use an archived forecast issue time before cutoff; never fetch a post-cutoff forecast and label it pre-cutoff. For Week 16 games with late kickoffs, `r21.weather_lead_days` gives the required previous-day lead time.
- immutable production frozen Model B archive (one of the two schemas above) with `frozenAt < cutoff`; if B is delayed to/after cutoff, record missing week.

Optional reviewed QB/OL evidence JSON: mapping game ID -> `{AWAY: packet, HOME: packet}`, where each packet is `{"qb": ... , "ol": ...}` in the exact `trial.evidence` schema. Leave a side `null` when no independently reviewed pre-deadline source exists. Published/captured timestamps must be inside the window and before lock time; future/stale/unreviewed or official=false evidence is rejected. Do not claim historical injury availability without verifiable pre-deadline evidence.

## Commands

Run from `research/pareto3/readiness` with `PYTHONDONTWRITEBYTECODE=1`:

```sh
# Independent schedule check
python3 schedule_verify.py --schedule ../../../data/nfl-schedule.json \
  --independent-schedule <cache>/games.csv.gz --out <out>/schedule.json

# Build and validate slate/feed (refuses outside window; writes no lock)
python3 live_adapter.py --schedule ../../../data/nfl-schedule.json \
  --independent-schedule <cache>/games.csv.gz --frozen-b <production-week16.json> \
  --cache-dir <cache> --weather-cache <weather.json> \
  --evidence-file <reviewed-evidence.json> --out-dir <pilot-dir>

# Operator lock (only inside window, before cutoff): writes pilot-16.json + handoff.json
python3 pilot_procedure.py lock --dir <pilot-dir> \
  --execution-commit <git-HEAD-sha> --collector <collector> --reviewer <reviewer>

# After reviewer commits receipt to reviewer-owned repo; never accept self-attestation
python3 pilot_procedure.py verify-receipt --dir <pilot-dir> \
  --execution-commit <git-HEAD-sha> --receipt-repo <owner/repo> \
  --receipt-commit <40-hex-sha> --receipt-path <path> --reviewer <reviewer>

# Grade only after cutoff and official finals
python3 pilot_procedure.py grade --dir <pilot-dir> --finals <finals.json> \
  --execution-commit <git-HEAD-sha> --receipt-repo <owner/repo> \
  --receipt-commit <40-hex-sha> --receipt-path <path> --reviewer <reviewer>

# If any required input, B, receipt or reviewer is unavailable: record missing; no lock
python3 pilot_procedure.py missing --dir <pilot-dir> --week 16 --reason "<reason>"
```

`GH_RECEIPT_TOKEN` may be set for a private reviewer repository. Never commit tokens.

## Independent reviewer handoff

1. Collector runs `lock`; the lock must be created after window start and strictly before cutoff.
2. Handoff (`handoff.json`) contains `canonical_digest` (first lock digest), `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `locked`, `cutoff`, `collector`, `reviewer`.
3. Reviewer must commit a receipt outside collector control (reviewer-owned repo, reviewer identity; collector repo rejected) with exact keys:
   `digest`, `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `week`, `reviewer`, `recorded`, `source`.
   `source` must be `github-receipt:<owner/repo>@<commit-sha>:<path>` (lowercase repo).
4. The GitHub commit timestamp and `recorded` must both be after lock and strictly before cutoff, and agree within 300 seconds. Reviewer retains original files; no local self-attestation.
5. Collector verifies the receipt via GitHub API before `grade`; missing/forged/replaced/late/wrong-author/collector-repo receipts are rejected and no grade file is written. If the reviewer is unavailable, record missing week.

## Verification commands run for this package

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_readiness
PYTHONDONTWRITEBYTECODE=1 python3 rehearse.py --cache-dir <workspace>/modelb_work/cache_r2_6 --out results/rehearsal_synthetic.json
PYTHONDONTWRITEBYTECODE=1 python3 verify_history.py --cache-dir <workspace>/modelb_work/cache_r2 --out results/historical_reproduction.json
sh ../../pareto3/replay.sh   # from readiness_work root: sh research/pareto3/replay.sh
```

Expected: 17/17 unit tests, 23/23 rehearsal checks, 175/175 historical rows exact, existing replay 55/55 tests pass and `baseline.sha256` still matches. The existing replay needs untracked `raw/` reconstructed inputs; `raw/` is not committed.
