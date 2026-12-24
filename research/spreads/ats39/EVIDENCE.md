# ATS 3.9 Evidence Index and Recorded Results

**Research only. NO BET.** This file records what was actually executed and observed. Synthetic rehearsal results are not real predictions or evidence. No model training, threshold change, 2027 outcome access, deployment or paid service occurred.

## 1. Commits, branch and fixed identities

| Item | Value |
|---|---|
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned implementation source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| New isolated research branch | `research/ats39-prospective-football-readiness-20261224` (based on `dba4db9`) |
| Week 17 fixed cutoff | `2026-12-30T16:00:00.000Z` |
| Week 18 fixed cutoff | `2027-01-06T16:00:00.000Z` |
| Synthetic rehearsal source label | `6ef94b606c5ab3216d59e4c0b959c577d7807208` (SHA-256 label, not a Git commit) |
| Synthetic capture clocks | W17 `2026-12-29T18:00:00.000Z`; W18 `2027-01-05T18:00:00.000Z`; grade `2027-01-11T13:00:00.000Z` |

The exact final commit SHA for this published branch is reported with the deliverable; it is a normal commit on the new branch and its parent is `dba4db9`. Only new files under `research/spreads/ats39/` are added.

## 2. Pinned hashes verified

`python3 -m ats39.verify --out ats39/results/verification.json` runs `verify_pin_manifest()`: **24/24 checked, `all_ok=true`, zero failures**. Manifest `pinned/manifest.json` SHA-256 `aea2e17b13671bfd479c5e59dc1168cb91da56c2f7f616f6aa68ec04600ecdce`.

Key pinned hashes (all verified against `week16_feature_provenance.json` at `28c007a` and copied read-only under `pinned/upstream/`):

| Pinned file (source commit `56172bc`) | SHA-256 prefix |
|---|---|
| `ats3/models.py` | `130bac042d801231...` |
| `ats31/models.py` | `7584c0f76041e540...` |
| `ats32/build_features.py` | `8e7a9a72...` |
| `ats33/build_features.py` | `d3d62587...` |
| `ats33/models.py` | `aabfa5baba...` |
| `ats34/models.py` | `c326db81...` |
| `ats37/week16_build.py` | `2092d16b...` |

Full hashes for all 24 entries are in `pinned/manifest.json` and `results/pin_verification.json`.

## 3. Pressure feature exactness

| Verification | Rows checked | Exact | Max abs diff | Artifact |
|---|---:|---:|---:|---|
| Historical matched audit CSV (2024-2026 sample) | 732 | 732/732 | 0.0 | `results/pressure_historical_verification.json` |
| Week 16 reviewed feature rows at `28c007a` | 16 | 16/16 | 0.0 | `results/pressure_week16_verification.json` |
| Historical Weeks 17-18 fixture matched games vs audit CSV | 62 | 62/62 | 0.0 | `results/historical_grading.json` (`pressure_check_vs_audit`) |

Missing rules tested: fewer than 16 prior rows, latest prior week older than `week - 1`, absent team prior rows, raw stats unavailable, target-week rows ignored, no zero filling and no backfill. Base `28c007a` raw stats stop at 2026 Week 15, so real Week 17 pressure on that base is `missing` for 16/16 games (`latest_prior_week_missing`) — test `test_base_raw_stats_mark_week17_pressure_missing`.

## 4. Regression tests (actual run)

Command (from `research/spreads`):

```text
python3 -m unittest -v ats39.test_ats39
```

Result: **21 tests run, 21 OK**, exit code **0**. Raw stdout `results/test_ats39_stdout.log`; raw exit code `results/test_ats39_exit_code.txt` = `0`. Test coverage:

- Protocol tests: scope 2026 W17/W18 only, exact cutoffs, freeze rule, rejection of Week 16/19 and season 2027, exact model set and separate Path.
- Pin tests: 24/24 manifest hashes, provenance hash equality, archived alias mapping, locked threshold boundary cases (0.5, 0.55, 0.45, breakeven), exact reproduction of all 640 archived fixture sides, no upstream model imports/fit calls.
- Pressure tests: 732 + 16 exact, last-16 window, target-week exclusion, missing window/stale/none reasons, base raw stats missing Week 17.
- Schema/capture tests: positive bundle validation, 10 output negative cases, 5 input negative cases, cutoff/clock/immutability/out-dir/commit/side failures, missing market and base pressure marked missing with hashes.
- Grading tests: units/push/Brier/missing outcomes, Wilson interval, empty groups undefined, rehearsal grading matched 31 games and 2 missing-pressure games, fail-closed early/incomplete/missing/2027 finals, historical 640 rows and counts.
- Rehearsal/preservation tests: 15/15 summary, synthetic flags, recorded commands, missing counts, isolated schedule 32 games, production schedule Weeks 15-16 only, protected hashes.

## 5. Historical fixture grading (actual run)

Command (from `research/spreads`):

```text
python3 -m ats39.historical --fixture ats39/data/historical_week17_18_fixture.json --raw-stats-dir ats39/data/raw_stats --matched-csv ../../audit/ats38_independent_football_audit/results/matched_games.csv --out ats39/results/historical_grading.json
```

Result summary (`results/historical_grading.json` SHA-256 `612516d53e111468cdf566d9348a9c47172099a624fbbd70d3480db515a91e20`):

| Check | Result |
|---|---|
| Fixture | 64 games, 512 core rows + 128 Path rows = 640 prediction rows; 2024-2025 Weeks 17-18 only; `no_2027=true` |
| Archived results reproduced | **640/640** |
| Archived units reproduced | **640/640** |
| Archived missing-`p` PASS rows | 10 (all `2024_18_HOU_TEN`, archived `pass`, units 0) |
| Matched five-model games | **62** |
| Excluded incomplete full | 1 |
| Excluded pushes | 1 |
| Excluded missing market | 0 |
| Shared losses / all wins | 17 / 18 |
| Unique Market Trenches wins / unique Path wins | 7 / 2 |
| Pressure vs audit CSV | **62/62 exact**, max abs diff 0.0 |
| Status | `PASS`, status `NO BET`, research only |

Descriptive full-mode historical fixture metrics (not confirmatory, not the full 732-game sample):

| Model | Rows | Missing pred | Picks | Pushes | Decided | Wins | Losses | Units | ROI % | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Movement | 64 | 1 | 63 | 1 | 62 | 32 | 30 | -1.180784 | -1.874261 | 0.248415 |
| Path (separate research) | 64 | 1 | 63 | 1 | 62 | 31 | 31 | -3.012008 | -4.780965 | 0.243195 |
| Market Trenches, Disruption, Agreement Only | 64 | 1 | 63 | 1 | 62 | see JSON | see JSON | see JSON | see JSON | see JSON |

Historical fixture primary observations (descriptive, n=62 matched; 18 games with abs spread <=3 vs 44 with >3):

- Unique Path win rate <=3 vs >3: `1/18 = 0.055556` vs `1/44 = 0.022727`; difference `+0.032828`; Wilson 95% intervals `[0.009875, 0.257573]` and `[0.004023, 0.118077]`; `n_matched=62`.
- Mean absolute pressure unique Market Trenches wins minus other matched: `0.306063` (n=7) vs `0.451416` (n=55); difference `-0.145354`; `matched_pressure_missing=0`.
- `no_confirmatory_claim=true`. These are historical subset descriptions only; ATS 3.8 audit found no numeric discrepancies and no confirmatory claims.

## 6. Weeks 17-18 synthetic research rehearsal (actual run)

Command (from `research/spreads`): `python3 -m ats39.rehearsal`. The rehearsal regenerates deterministic synthetic inputs and executes the exact `capture freeze` Week 17, `capture freeze` Week 18 and `grade` commands with `--synthetic`; all three return code 0. Summary SHA-256 `b0d86cbc06b967137df441a5a049c8ddadef395562246a2fcee31c0efe2c7d22`.

| Check | Result |
|---|---|
| Rehearsal checks | **15/15 PASS** |
| Synthetic-only | true on inputs, captures, grade and report; source label synthetic; not a Git commit |
| NO BET / no 2027 / Path separate | true everywhere |
| Week 17 capture | 16 games, 128 core rows, 32 Path rows; 0 missing predictions, 0 missing market, 0 missing pressure; all 16 pressures `ok`; all model sides validate |
| Week 18 capture | 16 games, 128 core rows, 32 Path rows; 2 missing prediction rows in 1 game (`2026_18_ATL_CAR`, `market_disruption`, both modes); 2 missing-pressure games (`2026_18_LV_KC`, `2026_18_SF_ARI`, missing due to omitted synthetic ARI Week 17 row); 0 missing market |
| Bundle hash verification | Week 17 and Week 18 `verify_bundle` both `all_ok=true` |
| Grade | 320 records (2 weeks × 160), combined matched **31 games**, 1 excluded incomplete full, 0 pushes, 0 missing market, 4 shared losses, 4 all wins, 5 unique Trenches wins, 6 unique Path wins |

Synthetic rehearsal primary observations (descriptive, synthetic only, `no_confirmatory_claim=true`):

- Pressure: unique Trenches wins n=4 mean `0.401340`; other matched n=25 mean `0.380895`; difference `+0.020445`; matched pressure missing=2 (`2026_18_LV_KC`, `2026_18_SF_ARI`); n_matched=31.
- Path unique win rate: <=3 spread n=15, 2 wins, rate `0.133333`, Wilson `[0.037361, 0.378820]`; >3 spread n=16, 4 wins, rate `0.250000`, Wilson `[0.101821, 0.494983]`; difference `-0.116667`; n_matched=31.
- Movement full synthetic metrics: 32 rows, 0 missing/pushes/passes, 12 wins, 20 losses, units `-9.013567`, ROI `-28.167398%`, Brier `0.2674`, coverage `100%`. Synthetic only; no inference.

Artifacts and SHA-256:

| Artifact | SHA-256 |
|---|---|
| `rehearsal/artifacts/week17_capture/frozen_output.json` | `7991c108ae61a6332b6ed7a38a6a965da3c68d32485b864c2e3956426f74bddd` |
| `rehearsal/artifacts/week18_capture/frozen_output.json` | `a7c7a51cecb66ff5a7530acd77b7c32656d032fc4ede8eba8ae782152f580392` |
| `rehearsal/artifacts/grades/grade.json` | `76a6d21e401d5caf721b6491c2299fb33e9f573bd8fdbe4a24ebb2a14c26a3e0` |
| `rehearsal/artifacts/grades/report.json` | `77cf869d96fc64609d895d887c1426297a574a818e2d6ca5050a50727e66558b` |
| `rehearsal/artifacts/rehearsal_summary.json` | `b0d86cbc06b967137df441a5a049c8ddadef395562246a2fcee31c0efe2c7d22` |
| `schemas/frozen_output.schema.json` | `aade84ea83537227c40b7f73799188fd4a7db43b962d8bb6d245778d85238b87` |
| `schemas/frozen_model_outputs_input.schema.json` | `3c2416cc75dadb665272833c8366e926ab8f4af7a8ef35768d620f1e4f4f4465` |

Each capture manifest also records `implementation_manifest_sha256 = aea2e17b...ecdce`, both schema hashes above, input source hashes, and `frozen_output_sha256`.

## 7. End-to-end verification

Command (from `research/spreads`): `python3 -m ats39.verify --out ats39/results/verification.json`. It runs **25 checks** covering pin hashes, 732+16 pressure exactness, historical 640-row exactness and 62 matched, rehearsal 15/15, bundle verification and schema, no 2027 scans, manifest/schema hash equality, Week 16 reference shape, protected file hashes, production schedule Weeks 15-16, all five workflows, no training imports, docs present, exact commands documented, fixed cutoffs, exact models, separate Path and NO BET. Result is stored in `results/verification.json` (expected `status="PASS"` with `passed=25`); raw test/rehearsal/historical outputs are alongside under `results/` and `rehearsal/artifacts/`.

## 8. Preservation hashes and Week 16 / 2027 safeguards

`data/preservation_manifest.json` stores the full hashes checked by `verify.py` and tests. All match:

| Protected item | SHA-256 |
|---|---|
| `data/nfl-schedule.json` (production, remains Weeks 15-16 only) | `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351` |
| `research/spreads/ats31/protocol_2027.md` | `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26` |
| `research/spreads/ats31/models.py` | `7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90` |
| `research/spreads/ats3/models.py` | `130bac042d80123181499d20d8d9b95fc3c88ec83e16ed51996014a1e8e34c6d` |
| `forecastedge-prospective.yml` | `3aaeaa93e8363f80f27cb0a0de45af3d1ccf2229bdf84d5c6f49a83cd7f24bda` |
| `forecastedge-health.yml` | `9c4335918613102d45b94b335f88798a5a9a9d0ff7cbe717c51b83ee6051b5ce` |
| `forecastedge-schedule.yml` | `ceb3d4bc23fcdad7f6c7d1d649645c7e88eb9a77e84732d98f302c25016d3c92` |
| `forecastedge-draft.yml` | `61b8f09c0659ab95fcaac72e9ce6ed26f7ada58738b47fff8bfde2e4bc4b8f13` |
| `forecastedge-scoreboard.yml` | `2dab1f4906714b110d575b13c3209d596d680348896740cf1b2ad55c4c0e22b4` |

Week 16 frozen references copied read-only from `28c007a` (originals untouched; all `NO BET`; no 2027):

| Reference copy | SHA-256 |
|---|---|
| `data/week16_reference/week16_lock.json` (16 games, 128 predictions) | `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9` |
| `data/week16_reference/week16_path_shadow.json` (32 Path predictions) | `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db` |
| `data/week16_reference/week16_reviewed_feature_rows.json` (16 rows) | `5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c` |
| `data/week16_reference/week16_feature_provenance.json` | `e38773f56cbbfccbc1dc4255b503c253dff12e311e1c169ed0ac977e1db1515e` |

Isolated new references (new files, not modifications of existing schedules):

| New reference | SHA-256 |
|---|---|
| `data/schedule_2026_weeks17_18.json` (32 games, 2026 W17/W18) | `c36bbaf662b5dea5754f70bd6cd33dbbbfd72ae4bb2419fb2af6243399dd99fa` |
| `data/historical_week17_18_fixture.json` (64 games, 640 rows) | `a321689921e480af38196706e40b1f62f13719cf879580403c36fc18fecba7a8` |

No 2027 season rows, 2027 outcomes or 2027 game IDs were produced. January 2027 kickoffs are 2026 Week 18 (`2026_18_*`); `no_2027=true` and `original_2027_protocol_preserved=true` on every output. Only new files under `research/spreads/ats39/` are added on the isolated branch; all other ForecastEdge projects, Week 16 frozen records, production schedule and workflows are untouched.

## 9. Commands actually used to produce evidence

From repository root `/workspace/chats/7ea56122bc2648ad4a96f3a9/forecastedge-ats38-independent-audit/research/spreads`:

```bash
python3 -m unittest -v ats39.test_ats39 > ats39/results/test_ats39_stdout.log 2>&1
python3 -m ats39.rehearsal
python3 -m ats39.historical \
  --fixture ats39/data/historical_week17_18_fixture.json \
  --raw-stats-dir ats39/data/raw_stats \
  --matched-csv ../../audit/ats38_independent_football_audit/results/matched_games.csv \
  --out ats39/results/historical_grading.json
python3 -m ats39.verify --out ats39/results/verification.json
```

The environment uses Python 3.12 standard library only (`python3`); the earlier workspace `venv` is absent. No external dependencies, network calls, paid services or model training were used.
