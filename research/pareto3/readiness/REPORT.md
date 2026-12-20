# ForecastEdge Pareto 3.0 Final Prospective Pilot Readiness Report

**Research only. NO BET. No ATS development, paid services, production merges, production deployment, or production schedule changes.**

- Repository: `williamsba7379/ForcastEdge-2.0`
- Upstream research branch: `research/pareto3-pilot-readiness-20261219`
- Upstream base commit: `cd7efa929c9c48de0d85dcce76ff3cd98e6b9a87`
- Isolated delivery branch: `buffy/pareto3-final-pilot-readiness-20261219`
- Earlier delivery commit: `31d5cef6e997247bcf1779374c1c6e9733b0d7aa`
- Repair and verification execution commit: `d92e032d1bd46fed600747cd92cc8e8e8613eb03`
- Results and report commit: the commit after `d92e032` on the isolated branch (reported in the final handoff and `branch_metadata.json` in the package).
- Final rehearsal code commit: `36738ae05be85386d9d5ca3971dde01072674883`.
- Synthetic server-timestamp fixture commit: `ea7ffa9ea655f35436ca8760c3035930152f718c`.
- Audit collection time for this repair run: `2026-12-20T01:57Z` (`results/live_adapter_prewindow.log`). No real Week 16 lock or receipt exists.
- Synthetic rehearsal time wall-clock: `2026-12-23T15:00:00Z` lock; receipt recorded `2026-12-23T15:30:00Z`; grade `2026-12-29T12:00:00Z` (all synthetic; no real lock).
- Real Week 16 capture window: `2026-12-22T16:00:00Z` (Dec 22 11:00 America/New_York) through cutoff `2026-12-23T16:00:00Z` (Dec 23 11:00 America/New_York). First lock and independent receipt must exist strictly before cutoff.

## 1. Production Model B frozen generator and archive

Located both production generators and archive formats:

1. `scripts/nfl_four_model_head_to_head.py` - `freeze()` sets Model B to `pick(0)` (0% recent differential, season scoring differential + 1.5 home points), writes `data/four-model-head-to-head/<season>-week-<week>.json`, status `FROZEN_PREKICKOFF`, per-game `picks.B`, with `frozenAt`, `season`, `week`, ESPN event `id`, full team names and no outcome fields. Refresh files include `changesFromOriginal` and are rejected by the adapter.
2. `scripts/nfl_prospective_head_to_head.py` - `pick(0.0)` is `experimental0Pick`, writes `data/prospective-head-to-head/<thursday>.json`, status `frozen_pre_kickoff`, per-game `week`/`experimental0Pick`, top-level `comparison` containing `0%` (no top-level `week`; the adapter supports this schema).

The adapter reads Model B only from one of these immutable archives. It never recomputes a substitute frozen B. It derives the pregame B margin with the pinned engine and fails closed if the margin sign disagrees with the archived B pick.

## 2. Availability of original immutable Week 16 Model B predictions before Wednesday 11 AM ET

**Answer: NOT AVAILABLE / NOT DEMONSTRATED as of the audit time.** No original Week 16 frozen Model B archive exists in the repository or observed artifacts:

- `main` (latest fetched `dd953a2`) and `research/pareto3-pilot-readiness-20261219` (`cd7efa9`): `data/four-model-head-to-head/` contains only `2026-week-8.json` as a frozen week card; `data/prospective-head-to-head/` stops at `2026-11-12.json`.
- GitHub Actions artifacts observed at `2026-12-20T00:02Z`: 33 total; zero artifacts named for the Wednesday review/Model C draft (`model_c_draft_artifacts: []`).
- `nfl-four-model-head-to-head.yml` scheduled runs on 2026-12-16 failed before their commit step (`49926986335`, `49922584659`; job step `Grade frozen four-model totals when final scores are available` failed, `Commit immutable picks and updated results` skipped). Observed log error: `nfl_four_model_totals_grade.py: error: the following arguments are required: --comparison, --history, --output` (exit 2).
- `model-c-draft.yml` Dec 16 scheduled runs failed outside their permitted windows or at delivery verification (`49928568542`, `49927789783` verify failed; observed error `No verified ForecastEdge delivery at the 11:30 Eastern check`; `49926779829` deliver failed; observed error `Trigger ran outside its permitted window`). Step-level failure/skip states are in `results/production_runs_steps.json`.
- `forecastedge-prospective.yml` latest scheduled runs succeeded overall but skipped the freeze step (`49921157446`, `49742245051`, `48479675154`, `48202317198`, `47157380339`): `Freeze pregame predictions or grade completed games` = skipped.

Therefore an original Week 16 B archive cannot currently be certified to exist before the cutoff. If production does not create an original archive with `frozenAt < 2026-12-23T16:00:00Z`, Week 16 must be recorded missing. Backdating, fabricating, extending the cutoff, or using newly generated B predictions is forbidden and unsupported.

## 3. Exact FO/SO algorithms and required live pregame inputs

The adapter uses the existing calibrated research implementation, not a new approximation:

- Snapshot construction: `research/selective-cohort-2.1/analyze_selective_cohort.py:build_wednesday_features`, with Wednesday 11:00 America/New_York freeze (`2026-12-23T16:00:00Z` for Week 16), prior-game completion buffer 195 minutes, same-season prior games only, timestamp-verified injuries only, and archived weather issue time before freeze.
- Prediction: `research/bfo-engine-1.0/live_predict.py:predict_snapshot` -> `research/independent-audit/audit_predict.py:predict_three_models` (pinned calibration and evidence policy).
- Required live pregame inputs:
  - frozen production Model B archive (immutable, before cutoff);
  - fresh nflverse cache: `games.csv.gz` with completed Week 15 scores and empty Week 16 target scores, plus `stats_team_week_2023..2026.csv.gz`, `stats_player_week_2023..2026.csv.gz`, `snap_counts_2023..2026.csv.gz`, `injuries_2023..2026.csv.gz`; every loaded file must be listed with matching bytes/SHA-256 in `input_manifest.json` captured inside the window; no unlisted files;
  - archived pre-cutoff weather snapshot captured inside the window, bound to the cache weather file hash, exact 16-game coverage, finite required values;
  - optional independently reviewed QB/OL evidence in the exact `trial.evidence` schema; unknown sides stay `null` and are not claimed as known. Do not claim historical injury availability without verifiable pre-deadline evidence.
- Adapter features:
  - `B` = archived frozen B pick (not recomputed); `margin` = pinned pregame Model B signed home margin, rounded to 2 decimals, sign verified equal to frozen B;
  - `FO` = B-FO pick, `SO` = B-SO pick from `predict_snapshot`;
  - `protection = awayQB_sack_rate - homeQB_sack_rate`, `disruption = home_def_sack_rate - away_def_sack_rate`, using QB-only `(6+sacks)/(100+dropbacks)` over prior games before freeze;
  - `schedule_delta = opponent_strength(home) - opponent_strength(away)` with four neutral games and head-to-head excluded;
  - `trend = mean(last three signed margins home) - mean(last three signed margins away) + 1.5`;
  - `matchup` and `rest` = pinned engine first-order contributions, set to 0.0 when B=FO; `Select` = pinned rule: on B!=FO use FO iff `direction*matchup >= 1.5 and direction*rest >= 0`, else B. The adapter cross-checks its Select against the engine's pinned selector.
- Exact historical reproduction (`verify_history.py`, cache `modelb_work/cache_r2`, unchanged 2026 ledger rows): **175/175 rows exact** on `B, FO, SO, Select, margin, protection, disruption, schedule_delta, trend`, and all **8 B/FO disagreement rows exact** on `matchup` and `rest`. Zero mismatches in every field. Source hashes are recorded in `results/historical_reproduction.json` (ledger SHA-256 `0a8ee33f...`, form SHA-256 `ff1eaa2b...`, weather SHA-256 `074fc5b2...`, games SHA-256 `184690fd...`).

## 4. Research-only live input adapter and source integrity

Implemented in `live_adapter.py`; emits the exact `slate.json`, `feed.json` and a provenance `adapter_report.json`. It enforces:

- now inside `[cutoff-24h, cutoff)`; schedule verification; frozen B archive present, immutable, for Week 16, `frozenAt < cutoff`, full 16-game coverage matching the verified schedule;
- cache manifest timestamps both inside the window and not in the future; every required source file listed with valid bytes and SHA-256; duplicate/unsafe names rejected; all 17 required engine files hash-bound; weather file hash/bytes bound; GitHub asset metadata file hash bound when listed; unlisted files and symlinks rejected;
- Week 15 complete: exactly 16 games, all 32 teams once, every score present, completion buffer before cutoff;
- target games have empty outcome scores and verified kickoffs/freezes;
- the passed weather path must be the hash-verified cache weather file; weather document has capture `generated_at_utc` inside the window, exact 16-game coverage, issue time before cutoff and before capture, issue time <= valid time <= kickoff, required finite `wind_mph`/`temp_f`/`precip_mm` with no zero defaults, consistent lead metadata;
- all evidence timestamps before cutoff; engine status `RESEARCH_ONLY`; causal audit clear; finite feature values; cross-check against `trial.build` without creating a lock.

I ran the CLI on `2026-12-20T01:57:01Z` before the window; it failed closed: `{"status":"REJECTED","reason":"lock window is not open: now=2026-12-20T01:57:01Z start=2026-12-22T16:00:00Z cutoff=2026-12-23T16:00:00Z"}` (`results/live_adapter_prewindow.log`). No permanent output was written.

### Weather lead repair

Production `scripts/model_b_research2_fetch.py` uses a fixed 24-hour weather lead. For Week 16 that sets `available_at_utc` after the Pareto cutoff, so the adapter rejects it. Research-only `capture_weather.py` uses the pinned `r21.weather_lead_days` rule, fetches only the selected week from the free Open-Meteo Previous Runs API during the window, validates every game and issue time before cutoff, replaces the cache weather file, and updates the verified manifest. It never edits production code or schedules. The positive path is covered by a unit test with an injected fetcher; the real network capture was not run because the window is not open.

## 5. Independent schedule verification

`schedule_verify.py` compared the approved ESPN schedule snapshot (`data/nfl-schedule.json` on the research branch) with the independent nflverse cache (`cache_r2_6/games.csv.gz`, converting nflverse Eastern `gameday`/`gametime` to UTC):

- Status `VERIFIED`; 16 games; 32 teams each once; 0 mismatches.
- ESPN schedule SHA-256: `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- nflverse schedule SHA-256: `ca26344ffa25d3e825f4a1fa293a5281541137358b42e3de5d88bc1769e1c196`.
- `origin/main` snapshot (updated 2026-12-19T15:32:47Z) and research branch snapshot (updated 2026-12-16T19:59:32Z) have identical Week 16 game-ID sets, matchups and kickoffs (`results/schedule_main_vs_branch.json`).
- Output: `results/schedule_verification.json` / `.log`.

## 6. Source snapshot hashing, manifest verification and independent custody

- `snapshot_manifest.py` enforces the exact template columns, SHA-256 recomputation, safe relative paths, no unlisted files, capture inside the window and before cutoff, capture <= now, published <= captured, valid HTTPS URL, nonblank reviewer, and boolean reviewed_official. Header, duplicate ID/file and malformed hash cases are rejected.
- `custody.py` implements first-lock digest custody outside collector control:
  - collector writes `pilot-16.json` then `handoff.json` containing canonical digest, lock file SHA-256, exact execution commit, source manifest SHA-256, snapshot bundle SHA-256, locked/cutoff, collector and reviewer;
  - reviewer commits receipt to a reviewer-owned GitHub repository. The repository owner must match the reviewer GitHub account and cannot be the collector account (`williamsba7379` or a configured collector owner);
  - receipt file has exact 8 keys: `digest, lock_sha256, execution_commit, source_manifest_sha256, snapshot_bundle_sha256, week, reviewer, recorded`. The file does not contain its own commit SHA, so a real Git commit can be created (this fixed an impossible self-referential requirement found during the final rehearsal);
  - reviewer posts a commit comment on that commit with the same 8 keys plus `source` exactly `github-receipt:<repo>@<sha>:<path>`. Verification via GitHub API checks comment author is the reviewer, exact body match against the computed receipt, `updated_at == created_at` (unedited), server `created_at` after lock and strictly before cutoff, not in the future, and within 300 seconds of `recorded`. This prevents a backdated git commit timestamp from satisfying custody without a server-timestamped pre-cutoff comment;
  - verification also checks commit author/committer reviewer identity, collector-repo rejection, commit date after lock and before cutoff, and exact digests/hashes/commit/week/reviewer/source;
  - only after verification does `pilot_procedure.grade` pass `{digest, recorded, source}` to `trial.grade`; missing/forged/late/replaced/backdated-comment/missing-comment/unavailable receipts are rejected before grading and no grade file is written.
- **Existing free resource chosen:** reviewer-owned GitHub repository/commit plus GitHub commit comment provides independent, server-timestamped custody at zero cost; no paid service. The local mock GitHub API tests pass. A **real** GitHub commit and server-timestamped comment were also demonstrated with synthetic data on collector-owned repo `williamsba7379/ForcastEdge-2.0` (commit `ea7ffa9...`, comment ID `216227718`, server `created_at` `2026-12-20T03:10:51Z`); the independent verifier correctly rejects it as collector-owned. **No real independent reviewer receipt exists.**

## 7. Forged, replaced, late or missing receipts rejected by the complete procedure

The complete procedure (`pilot_procedure.grade_pilot` / `verify_receipt_pilot`) was exercised against the synthetic bundle (30/30 rehearsal checks PASS, `results/rehearsal_synthetic.json`). Receipt/custody rejections include:

- forged digest (`FORGED_RECEIPT`);
- replaced/tampered lock (`LOCK_REPLACED_OR_TAMPERED`);
- late recorded receipt and late commit (`LATE_RECEIPT`);
- missing commit/file (mock HTTP 404, `RECEIPT_MISSING`);
- wrong reviewer identity/author and collector-controlled receipt repository or owner;
- backdated commit with a late server comment, missing commit comment, mismatched comment body, edited comment, wrong comment author and comment time mismatch;
- receipt for wrong execution commit;
- unavailable reviewer channel (mock HTTP 503, `REVIEWER_UNAVAILABLE`);
- modified source snapshot (`snapshot hash mismatch`) and modified manifest (`TAMPERED_MANIFEST`);
- duplicate lock attempt rejected and original lock unchanged.

In every rejected grade case, no `grade-16.json` was created. When the reviewer is unavailable, `record_missing` records `MISSING_WEEK` with no lock; a duplicate missing record is rejected.

## 8. Synthetic end-to-end rehearsal (no real Week 16 lock)

`rehearse.py` ran entirely in a temporary directory with real Week 16 schedule IDs/teams/kickoffs but clearly synthetic Week 15 scores, synthetic pre-cutoff archived weather, synthetic frozen B card and a mock reviewer. No real Week 16 data or lock was written to the repository.

- Adapter `INPUTS_VALIDATED`; 16 games; all features computed; frozen archive expected 14:00Z; schedule `VERIFIED`; prior Week 15 complete; cache manifest complete and weather file bound.
- Synthetic lock at 15:00Z: SHA-256 `194566e12d90264ac35281f361f629650241404cadb67f58f7c6d19360789df6`; canonical digest `2dac9333c78e5adb08896a34cf516c0f2cf63f6308d5775f0657bd2a4f9112bd`; source manifest SHA-256 `4b504a6abbc01dc2b85ff13c0a7cd7ce4891a9b2679c4ef231cff1ec3a682b96`; snapshot bundle SHA-256 `7e87d75bc6a7885b02e01cc91a8687f6d570a9194969591c1156dd9635bc1ef6` (from the `36738ae` run).
- Synthetic reviewer receipt: mock repo `reviewer-synthetic/pareto3-receipts`, mock commit `60389c2943093ba4b540fe54f7816e5e6710a7c8`, path `week16/receipt.json`, recorded 15:30Z, server comment `2026-12-23T15:30:05Z`, verified via HTTP mock. The receipt file has 8 keys; the mock commit comment has the same receipt plus the computed `source`. Grade `GRADED` (synthetic scores only; not a performance claim): wins `{B:7, Select:7, Trend:7, Trench:8, TwoSignals:7}`, ties 0, gains 0, losses 0.
- Output: `results/rehearsal_synthetic.json`, `results/rehearsal.log`.

## 9. Fail-closed matrix

Tested required categories with expected rejections:

- missing inputs (missing feed game; missing weather game; missing weather wind field);
- delayed Model B (`frozenAt == cutoff` rejected; future timestamp rejected);
- incomplete coverage (15-game frozen archive rejected);
- stale evidence (pre-window slate capture; weather issue at/after cutoff; production 24-hour weather lead; stale cache manifest);
- deadline violations (lock at exact cutoff rejected; adapter before window rejected);
- source integrity (unlisted cache file rejected; missing required cache file rejected; cache hash/bytes/timestamp tampering rejected; weather hash mismatch rejected);
- duplicate locks (second lock attempt rejected, no overwrite);
- tampered snapshots and manifests;
- unavailable reviewer (mock 503 -> reject; missing-week record created without lock);
- forged, replaced, late, missing, backdated, missing-comment, wrong-body and edited-comment receipts (see section 7);
- wrong execution commit and duplicate attempt rejection.

All 30 synthetic checks pass. In addition, 27 focused unit tests pass (`results/unit_tests.log`), including both production frozen archive schemas, no-outcome enforcement, schedule mismatch/duplicate/incomplete rejection, manifest tampering/stale checks, weather fields/lead/window/capture checks, cache manifest completeness and unlisted files, Week 15 completeness, deadline plan, weather capture positive/negative paths, source bundle creation, Tuesday/Wednesday archive retrieval with mock commits, window boundaries and revised real-commit receipt custody cases.

## 10. Existing regressions and preserved historical hashes

Full existing regression replay ran with untracked reconstructed `raw/` inputs:

- `sh research/pareto3/replay.sh` -> exit 0; 20 legacy tests + 30 pilot tests + 5 audit/ZIP tests = **55/55 OK**.
- `baseline.sha256` verification: all four historical output hashes OK (`disagreements.csv`, `ledger.csv`, `metrics.json`, `shared.csv`); tracked historical diff exit 0 (`results/historical_hashes_check.txt`).
- Historical Model B, KILLA B, frozen predictions, benchmarks, NO BET and production scheduling were not modified. Existing `rehearse`/tests did not alter historical outputs.
- Historical injury availability is not claimed: the audit's injury evidence rows show 2025 and 2026 timestamped injury rows = 0 (2023: 197, 2024: 201), and no official team confirmation flags; reviewed live QB/OL evidence remains unknown unless independently provided pre-deadline.

## 11. Deadline conflict and research-only resolution

**The production timing conflict is real. Production schedules are preserved and were not changed. The manual pilot procedure resolves it without extending the cutoff:**

- Pareto requires lock and independent reviewer receipt **strictly before** `2026-12-23T16:00:00Z` (Wednesday 11:00 ET), with capture starting `2026-12-22T16:00:00Z`.
- `nfl-four-model-head-to-head.yml` is scheduled at 10:15 ET (`15 15 * * 3`), 11:15 ET (`15 16 * * 3`) and Tuesday 04:30 ET (`30 9 * * 2`). The Tuesday slot is before the window and is the preferred source if production committed the original archive. The 10:15 ET slot is 45 minutes before cutoff and could supply a pre-cutoff archive only if the run completes and commits; the 2026-12-16 run failed/delayed before committing. The 11:15 ET slot is after cutoff and rejected.
- `forecastedge-prospective.yml` (`0 15,16 * * 2,3`; phase guard freezes only on Wednesday when local hour is `11`) freezes at **11:00 ET exactly = 16:00Z**, which is at the Pareto cutoff, not strictly before it. Even if it ran successfully, it cannot satisfy the Pareto deadline for Week 16.
- `model-c-draft.yml` schedules prep at 10:17/10:37 ET and delivery at 11:00/11:07 ET, verify at 11:15/11:30 ET. Dec 16 scheduled runs failed window gates; delivery verification is after cutoff and collector-controlled, not independent custody.
- **Research-only operational resolution (`deadline_plan.py`, `results/deadline_resolution.json`):** capture fresh cache/weather/source snapshots in advance; use only an original frozen B archive with `frozenAt < cutoff` (Tuesday archive preferred, or Wednesday 10:15 archive only if committed and verified before cutoff); recommended latest lock checkpoint `2026-12-23T15:30:00Z`, reviewer receipt target `2026-12-23T15:50:00Z`, hard cutoff `2026-12-23T16:00:00Z`; if no eligible B exists, record Week 16 missing. Do not use the 11:00 ET prospective freeze, extend the deadline, backfill, or substitute newly computed B.

## 12. Isolated research branch

All code, docs and results are committed only on `buffy/pareto3-final-pilot-readiness-20261219`, branched from upstream `cd7efa9`. The upstream research branch and `main` were not modified. No production merge, deployment or scheduling change was made. Earlier repair code commit: `d92e032d1bd46fed600747cd92cc8e8e8613eb03`. Final rehearsal code commit: `36738ae05be85386d9d5ca3971dde01072674883`; synthetic receipt fixture commit: `ea7ffa9ea655f35436ca8760c3035930152f718c`. Results and report commit and pushed remote SHA are reported in the final handoff.

## 13. Operational GO/NO-GO certification

**Research software / synthetic rehearsal: GO (research-only).** The schedule verifier, strict adapter, source manifest verifier, source bundle builder, archive retrieval tool, live network audit, weather capture tool, deadline plan, corrected independent custody wrapper with server-timestamped commit comment, complete procedure, 27 unit tests, 30-check synthetic E2E matrix, real GitHub synthetic server-timestamp rehearsal, 175/175 historical reproduction and 55/55 existing regression replay all pass. The real GitHub synthetic receipt was correctly rejected as collector-owned. No production behavior was changed.

**Real Week 16 live prospective pilot: NO-GO as of this audit.** Reasons:

1. No original immutable Week 16 Model B archive exists before cutoff; live retrieval on `main` and the upstream research branch returned `MISSING` for both four-model and prospective Week 16 paths on 2026-12-20. Production runs failed or skipped freeze commits earlier.
2. Production prospective workflow freezes at the cutoff itself (16:00Z), not strictly before it; four-model workflow is failing in its totals-grade step; Wednesday delivery is failing and is not independent custody.
3. Fresh window inputs (completed Week 15 scores/stats, captured exports, real pre-cutoff archived weather, reviewed QB/OL snapshots) cannot exist before the window opens Dec 22 16:00Z; the Dec 17 cache correctly fails the window and Week 15 checks. The production 24-hour weather fetch also cannot satisfy the cutoff; the research capture tool is ready and the API connection is proven on a 2025 historical fixture, but the real Week 16 capture must happen inside the window.
4. No real independent reviewer-owned repository/account is available. The only connected GitHub account is collector `williamsba7379`, which owns only `williamsba7379/ForcastEdge-2.0` and has no organizations. The real GitHub server-timestamp rehearsal is collector-owned and is correctly rejected by independent custody. The real reviewer must supply a separate account and repo, commit the 8-key receipt file, and post the exact comment with computed `source` before cutoff.
5. ESPN's production scoreboard host `site.api.espn.com` returned HTTP 403 from this machine. The alternate official host `site.web.api.espn.com` returned all 16 approved Week 16 game IDs. The pilot uses the approved local schedule snapshot, but live production-host fetches from this machine are blocked.
6. Historical injury evidence lacks pre-deadline timestamps for 2025-2026; unknown QB/OL evidence correctly stays null and cannot be claimed as available without verifiable sources.

**Conditional path to GO for Week 16 (no deadline extension):** before `2026-12-23T16:00:00Z`, appoint an independent reviewer with a separate GitHub account and reviewer-owned repo; obtain an original frozen Model B archive with `frozenAt < cutoff`; collect fresh source snapshots inside the window with verified timestamps and hashes; run `capture_weather.py` for real pre-cutoff archived forecasts; run the adapter with valid inputs and optional reviewed evidence; build the source bundle; create the first lock by the recommended checkpoint; obtain the reviewer's 8-key receipt commit plus exact server-timestamped commit comment with computed `source` strictly before cutoff; verify via `pilot_procedure verify-receipt`; if any condition fails, run `pilot_procedure missing` and do not backfill. Grading occurs only after cutoff and official finals. Exact commands are in `COMMANDS_WEEK16.md`.

## 14. Final live infrastructure rehearsal (2026-12-20)

All tests below ran from the readiness directory on code commit `36738ae...` (fixture commit `ea7ffa9...`), before the real window. No real Week 16 prediction lock, official receipt, grade, production change or schedule change was created.

- **Actual weather API connection (historical fixture):** `network_audit.py` called the free Open-Meteo Previous Runs API with the pinned lead rule on a separate 2025 Week 16 fixture (16 games, all 32 teams). Result `PASS`: 16/16 games returned, leads 2–6 days, all issue times strictly before the fixture freeze, finite values, no 2026 weather snapshot written. Log: `results/network_reachability.json` / `.log`.
- **Free source reachability:** all 17 required nflverse release assets reachable (HEAD probes plus release metadata); GitHub API and repository reachable; ESPN alternate host returned 16/16 approved Week 16 game IDs; ESPN production host returned HTTP 403 from this machine (blocker for production-host fetch; pilot uses approved local schedule). Log: `results/network_reachability.json`.
- **Independent reviewer availability:** collector token identity is `williamsba7379` (ID 341920399); owned/collaborator repo list is only `williamsba7379/ForcastEdge-2.0`; organizations list is empty; `GH_RECEIPT_TOKEN` is unset. No genuinely independent reviewer-owned account/repo is available. No account was created.
- **Real server-timestamped synthetic rehearsal:** commit `ea7ffa9ea655f35436ca8760c3035930152f718c` contains clearly labeled synthetic fixture under `research/pareto3/readiness/rehearsals/server_timestamp_20261220/`. GitHub commit comment ID `216227718` was created at server time `2026-12-20T03:10:51Z`, is unedited (`updated_at == created_at`), author `williamsba7379`, exact synthetic receipt JSON with computed `source`. The independent verifier rejected it with `receipt repository must be outside collector control; collector repo rejected`. Logs: `results/server_timestamp_rehearsal.json` / `.log`.
- **Model B archive retrieval:** live checks on `main` (`dd953a2...`) and upstream research branch (`cd7efa9...`) returned `MISSING` for four-model `data/four-model-head-to-head/2026-week-16.json` and prospective `data/prospective-head-to-head/2026-12-24.json`. Synthetic Tuesday (04:30 ET) and Wednesday (10:15 ET) archive tests pass, including rejection of delayed, refresh, non-bot and missing archives. Logs: `results/archive_retrieval_live.json` / `.log`, `results/unit_tests.log`.
- **Test totals:** 27/27 unit tests OK; 30/30 synthetic E2E checks PASS; existing replay 55/55 OK; historical injury timestamp counts unchanged (2025 and 2026 timestamped = 0). Logs: `results/unit_tests.log`, `results/rehearsal.log`, `results/regression_replay.log`.
- **Manual intervention required:** yes. The independent reviewer must act from their own GitHub account. The operator must check the production archive after the Tuesday and Wednesday slots and choose run or record missing. Weather/cache fetch, adapter, bundle and lock can be scripted, but unattended end-to-end execution is not possible because of external reviewer custody and conditional archive availability.
- **Remaining blockers:** (1) no original Week 16 Model B archive yet; (2) no independent reviewer-owned GitHub account/repo; (3) ESPN production host HTTP 403 from this machine; (4) real window not open, so real fresh cache, Week 15-complete scores, pre-cutoff weather capture, source snapshots, lock and receipt cannot be produced yet; (5) unknown QB/OL evidence stays null.

## Verification package files

- Code and runbook: `research/pareto3/readiness/{README.md,schedule_verify.py,snapshot_manifest.py,live_adapter.py,capture_weather.py,custody.py,pilot_procedure.py,deadline_plan.py,rehearse.py,verify_history.py,test_readiness.py}`
- Results in `research/pareto3/readiness/results/`:
  - `production_availability.json`, `production_runs_steps.json`
  - `schedule_verification.json`, `schedule_verification.log`, `schedule_main_vs_branch.json`
  - `unit_tests.log`
  - `rehearsal_synthetic.json`, `rehearsal.log`
  - `historical_reproduction.json`, `historical_reproduction.log`
  - `live_adapter_prewindow.log`
  - `regression_replay.log`, `historical_hashes_check.txt`
  - `deadline_resolution.json`
- This report: `research/pareto3/readiness/REPORT.md`.

All files are synthetic/research-only. NO BET.
