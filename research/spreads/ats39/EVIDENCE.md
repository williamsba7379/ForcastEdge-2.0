# ATS 3.9.1 Evidence Index and Recorded Results

**Research only. NO BET.** This file records what was actually executed and observed. Synthetic rehearsal results are not real predictions or evidence. No real capture, model retraining, algorithm/threshold change, new training outcome, 2027 outcome, paid service or production deployment occurred.

Exact branch commit SHA is the final commit on this isolated branch (reported in the handoff; a file cannot contain its own Git object hash). Base/upstream commits are fixed below. `SHA256SUMS.txt` lists hashes for every package file.

## 1. Fixed identities and preservation

| Item | Value |
|---|---|
| Implemented from commit | `1bb841d5ec69de3527474ec567ca362954d26e03` |
| Isolated branch | `research/ats391-football-data-readiness-20261224` |
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned locked model/feature source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Pin verification | 36/36 pinned hashes verified (`pinned/manifest.json`; 10 upstream code, 6 frozen historical data, 5 team stats, 5 player stats, Week 16 reference/component entries) |
| Week 16 lock SHA-256 | `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9` |
| Week 16 Path shadow SHA-256 | `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db` |
| Week 16 lock / Path shape | 16 games; 128 locked prediction rows; 32 Path rows; `NO BET`; no 2027; unchanged |
| Preparation/preservation | Protected hashes pass; production schedule remains Weeks 15-16; five existing schedules unchanged; all other ForecastEdge projects untouched |

## 2. Executed results

| Check | Result | Evidence file |
|---|---|---|
| Unit/regression/football-data quality tests | **30/30 PASS**, exit code 0 | `results/test_ats39_stdout.log`, `results/test_ats39_exit_code.txt`, `results/raw_evidence/test_ats39_stdout.log`, `results/raw_evidence/test_ats39_stderr.log` |
| Historical pressure exactness | **732/732 exact**, max abs diff 0.0 | `results/pressure_historical_verification.json` |
| Week 16 pressure exactness | **16/16 exact**, max abs diff 0.0 | `results/pressure_week16_verification.json` |
| Historical grading archive | **640/640 rows** match archived result/units; matched 62; unique Trenches wins 7; unique Path wins 2; pressure 62 exact | `results/historical_grading.json` |
| Week 16 six-block feature reproduction | **96/96 exact** (16 games x 6 blocks), max abs diff 0.0 | `results/week16_feature_verification.json` |
| Week 16 frozen prediction reproduction | **128/128 locked + 32/32 Path exact**, max abs diff 0.0; 1024 frozen training rows; 1017 Path training rows | `results/week16_prediction_reproduction.json` |
| Frozen model policy | Frozen historical rows through 2026 Week 14; no new outcomes/rows; no algorithm/threshold change; no retraining | `results/week16_prediction_reproduction.json`, rehearsal summary |
| Free nflverse collection | **10/10 files OK**, **10/10 pinned hashes match**; 2026 max team/player week 15 | `results/nflverse_collection.json`; raw logs under `results/raw_evidence/` |
| nflverse original-feature compatibility | **COMPATIBLE** (team quality ok, Week 16 + historical pressure exact, all six Week 16 blocks exact) | `results/nflverse_compatibility.json` |
| Live Week 17/18 availability probe | **NO-GO** overall and for both weeks; pressure 0/16 ok, 16 missing each with explicit reasons | `results/availability_probe.json`; raw live snapshot `results/raw_evidence/live_nfldata_snapshot/` |
| Late-season pressure reversal | Recorded as **research observation only**; all use flags false; Weeks 17-18 62 games (7 unique Trenches wins vs 55 others), diff `-0.14535358167139284`; all 732 games diff `+0.2770536559040099` | `results/pressure_reversal_observation.json` |
| Complete synthetic rehearsal | **23/23 checks PASS**, all 7 subprocess runs exit 0, synthetic_only=true, 30 matched / 2 excluded incomplete full, 12 missing prediction rows with explicit reasons | `rehearsal/artifacts/rehearsal_summary.json`; raw log `results/raw_evidence/rehearsal_stdout.json` |
| End-to-end verification | **34/34 checks PASS**, exit code 0 | `results/verification.json`; raw log `results/raw_evidence/verify_stdout.log` |
| Real capture performed | **None** (NO-GO) | `results/availability_probe.json` |

## 3. Live availability evidence (probe time 2026-12-24T03:45:49.789Z)

- nflverse 2026 team and player stats max week = 15; Week 17 requires Week 16 and Week 18 requires Week 17.
- nfldata live raw `games.csv`: SHA-256 `e2713d4030e914945a079fbe3e13b6dcfaca4eaacbbd831e2ff27228373eaffb`, 2,197,768 bytes, GitHub commit `36187aa34d665e9b407cb875c3b1b81ffe360ffc` at `2026-12-24T03:45:19Z`.
- Week 17 live nfldata: 16 games, 16/16 valid quotes, 16/16 both QB IDs.
- Week 18 live nfldata: 16 games, 0/16 valid quotes, 0/16 both QB IDs.
- No documented pre-cutoff monday/early/late three-role market snapshot set exists for either week.
- Real capture is blocked (`real_capture_allowed_now=false`). See `GO_NO_GO.md`.

## 4. Synthetic rehearsal chain evidence

`python -m ats39.rehearsal` executed in order: synthetic stats/markets -> `ats39.features` -> `ats39.model_runner predict` -> `ats39.capture freeze --synthetic` -> `ats39.grade --synthetic` for Weeks 17 and 18.

- Week 17: all 16 games have all 6 original blocks; all 16 pressure ok; 0 missing predictions.
- Week 18: omitted ARI Week 17 synthetic rows cause pressure missing for `2026_18_LV_KC` and `2026_18_SF_ARI`; trenches/disruption/agreement blocks missing with explicit reasons; 12 core prediction rows are `p=null`, `side=MISSING`, `missing_reason=feature_blocks_missing:...`; Path has 32 present rows; no zero backfill.
- Both weekly captures pass immutable bundle hash verification; both are `synthetic_only=true`, `NO BET`, `no_2027=true`, `path_separate=true`.
- Grading includes 320 records, 30 matched games, 2 excluded incomplete full, 0 market missing, 0 pushes; no confirmatory claim.

## 5. Raw evidence index

```text
results/raw_evidence/
  test_ats39_stdout.log / test_ats39_stderr.log / test_ats39_exit_code.txt
  rehearsal_stdout.json / rehearsal_stderr.log / rehearsal_exit_code.txt
  verify_stdout.log / verify_stderr.log / verify_exit_code.txt
  nflverse_collect_stdout.log / nflverse_collect_stderr.log
  nflverse_validate_stdout.log / nflverse_validate_stderr.log
  observations_stdout.log
  availability_stdout.log / availability_stderr.log
  live_nfldata_snapshot/nfldata_games_live.csv
  live_nfldata_snapshot/nfldata_games_live_meta.json
```

## 6. Reproduction commands

See `README.md` for exactly runnable commands. Key commands:

```bash
cd research/spreads
export PYTHONPATH=/tmp/np:.   # or install requirements-ats39.txt (numpy==2.3.5)
python -m ats39.nflverse collect --out-dir /tmp/nflverse_live --manifest-out ats39/results/nflverse_collection.json
python -m ats39.nflverse validate --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_compatibility.json
python -m ats39.availability probe --raw-stats-dir ats39/data/raw_stats --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/results/availability_probe.json
python -m ats39.observations --matched ../../audit/ats38_independent_football_audit/results/matched_games.csv --out ats39/results/pressure_reversal_observation.json
python -m ats39.rehearsal
python -m ats39.verify --out ats39/results/verification.json
python -m unittest -v ats39.test_ats39
```

## 7. Non-claims and limitations

- Synthetic rehearsal and historical descriptive observations are not real evidence of future performance or a tradeable edge.
- No real capture was performed; GO/NO-GO is based on the recorded live probe and will need re-probing as data arrives.
- Independent human review is NOT_PERFORMED; all evidence is deterministic and machine-verifiable.
- NumPy is required only for executing pinned models/rehearsal; raw model snapshots are unchanged.
- `NO BET` is maintained on every record.
