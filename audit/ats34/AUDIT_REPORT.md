# ForecastEdge Spreads ATS 3.4 independent audit report

**Research only. NO BET. No production deployment, merge or scheduling change.**
**No 2027 outcome accessed. No real 2026 prediction lock was created.**

## 1. Scope and branch ancestry

- Repository: `williamsba7379/ForcastEdge-2.0`
- Verified ATS 3.3 pre-registration: `07ba08fbedd1dda51083464d3b9d10873a331910`
- Verified ATS 3.3 development base: `434cf2fbcebd22519654e0af0555f331185dc9c4`
- Verified ATS 3.3 audit base: `939f42496aa2c3bef4476bf1111b139c9a097902`
- ATS 3.4 development branch: `research/forecastedge-spreads-ats-3-4`
- ATS 3.4 development commit audited:
  `e4e6d711e2917a074866b6de9b110f0ef2a97b7e`
- ATS 3.4 audit branch: `research/forecastedge-spreads-ats-3-4-audit`
- Development parent verified as `434cf2f...`; audit base verified as `939f424...`.
- Development commit adds only `research/spreads/ats34/` (18 files).

## 2. What was checked and actual results

### 2.1 Full test suite (dev worktree, isolated environment)

Command from `forecastedge-ats34/research/spreads`:
`../../../venv/bin/python -m unittest discover -v`

Actual result: **81 tests passed in 48.145s, exit 0** (`logs/ats34_unittest.log`).
- 72 existing regression tests passed (ATS 2, ATS 3, ATS 3.1, ATS 3.2, ATS 3.3,
  `test_spread`).
- 9 new ATS 3.4 test groups passed:
  - protocol and locked benchmarks unchanged / no 2027 rows;
  - extended collector sources, hash chain, duplicate snapshot, source outage,
    post-cutoff request/response and tamper;
  - evidence manifest completeness, provenance, digest and post-cutoff
    rejection;
  - independent custody anchor valid/collector-owned/edited/late/early/missing/
    duplicate/unavailable cases;
  - archive immutability, duplicate lock, strict deadline, 2027 rejection,
    wrong/duplicate game IDs, outcome-field rejection, lock/manifest/snapshot
    tampering and extra lock file;
  - complete synthetic end-to-end rehearsal and persisted artifact verification;
  - automatic grading with missing data, wrong game IDs, early scores, late
    grading, duplicate grade, modified archive and modified score snapshot;
  - fixed secondary comparative reporting (3 challengers x 2 modes, baseline
    Movement, no Path model, cannot promote, NO BET);
  - remaining-2026 feasibility returns `NOT_FEASIBLE_NOW` and no real archive
    exists.

### 2.2 Independent audit (this package)

Command: `python3 audit/ats34/independent_audit.py` (uses Python stdlib only;
**does not import ats34 or any project module**).

Actual result: **status PASS, 629 checks, exit 0**
(`logs/independent_audit.log`, `results/independent_audit_results.json`).

It independently recomputed from package artifacts:
- all 17 locked hashes and copied baseline files, including
  `ats31/protocol_2027.md` SHA256
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`;
  no 2027 row in `ats3/inputs.csv`, `ats32/features.csv` or
  `ats33/features33.csv`; max season 2026;
- source manifest hashes for all copied dev files and protocol;
- collector hash chain for 8 pre-cutoff evidence captures plus 1 post-game
  synthetic score capture: sequence, `prev_record_sha256`, canonical
  `record_sha256`, snapshot SHA256/bytes, HTTP 2xx, collector-owned timestamp
  flags, retrieved/requested order and pre-cutoff evidence timestamps;
- evidence manifest canonical digest `3c2e41c2...`, self-digest, store head,
  complete 6 evidence classes, no missing/rejected entries, all fields matching
  collector records, no independent custody claimed, no first-publication claim;
- immutable archive: lock SHA256
  `65fd5f17711c77517fdf291805282020c56288a27421bc70db42cc7ca956d4b6`,
  archive manifest hash chain, only one lock and no 2027 paths, strict
  `locked_at_utc < cutoff_utc`, fixed models, 16 unique valid game IDs,
  market/prices finite and valid, 128 complete unique predictions, no outcome
  fields, evidence/feature digest binding, synthetic flags;
- independent grading of all 128 predictions from final scores and market
  lines: side/cover/push/win/loss/units/price/handicap/confidence, exact row
  equality, recalculated 8 metric groups and 6 comparative deltas (W/L/push,
  units, ROI, drawdown, bootstrap intervals, Brier, expected confidence), all
  NO BET, CLV unavailable/NA, executable odds false, Path absent;
- synthetic custody anchor: receipt digest equals lock SHA256, canonical
  comment body, reviewer/commit author checks, server timestamp between lock
  and cutoff, unedited, clearly synthetic mock; live GitHub probe shows only
  collector account `williamsba7379` (1 repo `williamsba7379/ForcastEdge-2.0`,
  0 orgs), no `GH_RECEIPT_TOKEN`, no independent reviewer account; free TSA
  probe shows freetsa HTTP 403 and DigiCert no route to host;
- live collector smoke chain: 8 free sources, head SHA256
  `2908488b40796a66ef63c017047641359ac8978739faa26ec6fe5a71bc5e34c1`,
  all 6 evidence classes, collector-owned timestamps true, independent false;
- remaining-2026 feasibility artifact and dev summary PASS flags.

**Limitation stated explicitly:** the independent audit verifies archive
integrity, evidence provenance, grading, metrics, comparative arithmetic,
custody artifacts and locked baselines from copied artifacts. It does not
refit the model coefficients from raw historical feature construction; fixed
model fitting is exercised by the deterministic dev code/tests. No real 2026
or 2027 prediction was independently graded because none was locked.

### 2.3 Synthetic end-to-end rehearsal (clearly synthetic, not a real result)

`python -m ats34.rehearse --out ...` result: **PASS**, all 9 check flags true:
- `collector_owned_anchor_rejected`, `archive_verified`,
  `evidence_manifest_verified`, `grade_verified`, `late_lock_rejected`,
  `duplicate_lock_rejected`, `duplicate_grade_rejected`,
  `post_cutoff_capture_rejected`, `anchor_verified`.
- Synthetic Week 16 slate, 16 games, 4 fixed models x 2 modes = 128 predictions.
- Lock SHA256 `65fd5f17711c77517fdf291805282020c56288a27421bc70db42cc7ca956d4b6`;
  grade SHA256 `704eb2095628c171438a9310062a3749bfd621c868ebf7434b351fce11836c88`.
- Synthetic anchor uses mock repository `reviewer-synthetic/ats34-receipts` and
  is explicitly labelled "Synthetic mock reviewer for rehearsal; not a real
  receipt."

### 2.4 Live free-source collector smoke

Manual pre-window capture on 2026-12-20 of 8 free sources
(`logs/live_collector_capture.log`, `logs/live_collector_verify.log`,
`artifacts/live_captures.jsonl`, `artifacts/live_verify.json`):
- `nfldata_games_commits`, `nfldata_games_raw`, `open_meteo_forecast`,
  `nflverse_injuries_2026`, `nflverse_depth_charts_2026`,
  `nflverse_weekly_rosters_2026`, `nflverse_stats_player_week_2026`,
  `nflverse_stats_team_week_2026`.
- All captured and verified; all 6 evidence classes covered; head SHA256
  `2908488b40796a66ef63c017047641359ac8978739faa26ec6fe5a71bc5e34c1`.
- Captured before the cutoff but **outside the Week 16 prospective window**;
  not used for a lock and not a prediction result.

### 2.5 Remaining-2026 prospective rehearsal

`python -m ats34.remaining` on 2026-12-20 returned **NOT_FEASIBLE_NOW**
(`artifacts/remaining_2026_feasibility.json`):
- Week 15 freeze `2026-12-16T16:00:00Z` passed;
- earliest Week 16 evidence window `2026-12-22T04:30:00Z` after Week 15
  completion + 195-minute buffer is not open;
- Week 16 freeze `2026-12-23T16:00:00Z` is still ahead; no pre-freeze 2026
  market snapshot, completed Week 15 scores/stats or fresh pre-deadline
  evidence exists;
- schedule snapshot contains only weeks 15-16 (missing 17-18);
- locked inputs/features end at 2026 Week 14.
- No real lock or real 2026 prediction archive was created.

## 3. Fail-closed behaviour demonstrated

- Missing evidence class / missing final score / missing snapshots -> reject.
- Source outage (HTTP 503) -> recorded but rejected as evidence; required class
  reported missing.
- Delayed capture (requested or retrieved after cutoff) -> reject; late lock at
  or after cutoff -> reject; score capture before completion buffer -> reject;
  grading before score capture -> reject.
- Incorrect game IDs / wrong week / duplicate game ID / duplicate prediction ->
  reject in archive and grading.
- Modified lock, manifest, record chain, snapshot or evidence entry -> reject.
- Duplicate lock/grade -> reject; first archive/grade immutable.
- Post-cutoff evidence -> reject from manifest/lock.
- Collector-owned timestamp/hash chain -> flagged not independent; collector
  GitHub anchor rejected as independent custody.
- 2027+ season -> archive and grading reject; no 2027 inputs/features.

## 4. Preserved locks and separation

- Locked ATS 3.1 Path and Movement, 2027 primary protocol and all historical
  ATS 2/3/3.1/3.2/3.3 benchmarks: verified unchanged by hashes in
  `logs/ats34_unittest.log`, `artifacts/locked/` and
  `results/locked_copy_inputs.sha256`.
- Model B, KILLA B and frozen predictions untouched (dev commit only adds
  `research/spreads/ats34/`).
- ForecastEdge Pareto untouched and separate.
- ATS 3.4 secondary comparisons are fixed and exploratory only:
  `ats33_market_disruption`, `ats33_market_agreement_only`,
  `ats32_market_trenches` vs `movement`, modes `full` and `select`.

## 5. Remaining blockers

1. **Real remaining-2026 prospective rehearsal not feasible now** (week window
   not open, Week 15 freeze passed, schedule weeks 17-18 missing, locked data
   ends Week 14, no pre-freeze 2026 market snapshot). It must not be run until
   the weekly window is open with verified pre-deadline evidence.
2. **No independent reviewer-owned GitHub account/repository** in this session;
   only collector `williamsba7379` is available. Collector anchors are rejected
   as independent custody. No real independent receipt exists.
3. **Free RFC3161 TSA unavailable** from this environment (freetsa HTTP 403;
   DigiCert no route to host). No TSA receipt exists.
4. **No verified executable multi-book opening/closing odds or true CLV.**
   No CLV value is claimed; `clv` is `NA` / `unavailable`.
5. No paid service, account creation, scheduler, production deployment or merge
   was performed.

## 6. Separate GO / NO-GO certifications

- **ATS 3.4 research infrastructure (isolated development/audit branches):
  GO** for research-only prospective infrastructure, subject to maintaining
  NO BET, no 2027 access, no production/merge/scheduling and locked baselines.
- **Real remaining-2026 prospective rehearsal: NO-GO now.** Blocked by the
  weekly window, freeze timing, missing schedule weeks 17-18, locked data only
  through Week 14 and no pre-freeze market snapshot. Reassess only when the
  window is open.
- **Real independent custody for an actual lock: NO-GO now.** No independent
  reviewer account/receipt; collector-owned anchors and local hash chains are
  not independent proof.
- **2027 primary validation protocol: unchanged / locked.** No 2027 outcomes
  accessed; no methodology change.
- **Production deployment, merge, scheduling, betting or model promotion:
  NO-GO.** Research only; secondary comparisons cannot promote a model.

## 7. Package contents and reproduction

- `independent_audit.py`: independent verifier (stdlib only, no project
  imports).
- `verify_package.py`: verifies `results/package_sha256.txt`.
- `artifacts/dev_ats34/`: exact copies of all 18 dev `ats34` files.
- `artifacts/locked/`: copies of all 17 locked baseline files audited by hash.
- `artifacts/rehearsal/`: complete synthetic rehearsal artifacts.
- `artifacts/live_captures.jsonl`, `live_verify.json`,
  `live_custody_probe.json`, `tsa_probe.json`,
  `remaining_2026_feasibility.json`, `rehearsal_synthetic.json`,
  `source_manifest.json`, `base_commit_verification.json`.
- `logs/`: full unittest log, rehearsal, remaining feasibility, live capture,
  live verify, live custody probe, TSA probe and independent audit logs.
- `results/`: independent audit JSON, locked-copy hashes and package SHA256
  manifest.

Reproduce in package root:
```text
python3 independent_audit.py
python3 verify_package.py
```
