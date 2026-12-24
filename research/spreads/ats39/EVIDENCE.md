# ATS 3.9.1 Evidence Index and Recorded Results

**Research only. NO BET.** This file records what was actually executed and observed. Synthetic rehearsal results are not real predictions or evidence. No real capture, model retraining, algorithm/threshold change, new training outcome, 2027 outcome, paid service or production deployment occurred.

Exact branch commit SHA is the final commit on this isolated branch (reported in the handoff; a file cannot contain its own Git object hash). Previous ATS 3.9.1 commit: `471b2c24beb0f70c5d74e20f70464fbb1a9231f9`. Base/upstream commits are fixed below. `SHA256SUMS.txt` lists hashes for every package file.

## 1. Fixed identities and preservation

| Item | Value |
|---|---|
| Implemented from commit | `1bb841d5ec69de3527474ec567ca362954d26e03` |
| Previous ATS 3.9.1 commit | `471b2c24beb0f70c5d74e20f70464fbb1a9231f9` |
| Isolated branch | `research/ats391-football-data-readiness-20261224` |
| Base independently audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| ATS 3.7 Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned locked model/feature source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Pin verification | **36/36** pinned hashes verified (`pinned/manifest.json`; 10 upstream code, 6 frozen historical data, 5 team stats, 5 player stats, Week 16 reference/component entries) |
| Week 16 lock SHA-256 | `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9` |
| Week 16 Path shadow SHA-256 | `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db` |
| Week 16 lock / Path shape | 16 games; 128 locked prediction rows; 32 Path rows; `NO BET`; no 2027; unchanged |
| Preparation/preservation | Protected hashes pass; production schedule remains Weeks 15-16; five existing schedules unchanged; all other ForecastEdge projects untouched |

## 2. Executed results

| Check | Result | Evidence file |
|---|---|---|
| Existing unit/regression/football-data quality tests | **30/30 PASS**, exit code 0 | `results/test_ats39_stdout.log`, `results/test_ats39_exit_code.txt`; raw logs under `results/raw_evidence/` |
| New timing/data tests | **14/14 PASS**, exit code 0 (includes 36h/40h/window negative cases and offline execution of Dec 28/29/30 collect CLI commands) | `results/test_ats39_timing_stdout.log`, `results/test_ats39_timing_exit_code.txt`; raw logs under `results/raw_evidence/` |
| Historical pressure exactness | **732/732 exact**, max abs diff 0.0 | `results/pressure_historical_verification.json` |
| Week 16 pressure exactness | **16/16 exact**, max abs diff 0.0 | `results/pressure_week16_verification.json` |
| Pressure checks total | **748/748 exact** (732 + 16) | `results/verification.json` |
| Historical grading archive | **640/640 rows** match archived result/units; matched 62; unique Trenches wins 7; unique Path wins 2; pressure 62 exact | `results/historical_grading.json` |
| Week 16 six-block feature reproduction | **96/96 exact** (16 games x 6 blocks), max abs diff 0.0 | `results/week16_feature_verification.json` |
| Week 16 frozen prediction reproduction | **128/128 locked + 32/32 Path = 160/160 exact**, max abs diff 0.0; 1024 frozen training rows; 1017 Path training rows | `results/week16_prediction_reproduction.json` |
| Frozen model policy | Frozen historical rows through 2026 Week 14; no new outcomes/rows; no algorithm/threshold change; no retraining | `results/week16_prediction_reproduction.json`, rehearsal summary |
| Free nflverse collection | **10/10 files OK**, **10/10 pinned hashes match**; 2026 max team/player week 15 | `results/nflverse_collection.json`; raw logs under `results/raw_evidence/` |
| nflverse original-feature compatibility | **COMPATIBLE** (team quality ok, Week 16 + historical pressure exact, all six Week 16 blocks exact) | `results/nflverse_compatibility.json` |
| Prior-week completeness | **INCOMPLETE** for both weeks: Week 17 needs Week 16, 0/32 teams have valid team or QB Week 16 rows; Week 18 needs Week 17, 0/32 teams have valid team or QB Week 17 rows; 78 2026 QB action rows invalid across 27 teams (warning) | `results/nflverse_prior_week_completeness.json` |
| Free missing-data alternatives | Only **explicit missing/no substitution** compatible; release-tag swap rejected; PBP 2026 max Week 15, `def_sacks` 32/32 exact but `def_qb_hits` **24/32** exact (8 teams differ by 1), rejected; zero-fill/backfill rejected | `results/nflverse_alternatives.json` |
| Original timing enforcement | **PASS**: windows enforced; Week 17/18 synthetic sequences valid at 23.0h interval; exactly 36h rejected, 35h59m59s accepted; early before `freeze-40h` rejected; early/late after cutoffs rejected; late <= early rejected; Monday after cutoff rejected | `results/market_sequence_validation_week17.json`, `week18.json`; `test_ats39_timing.py` |
| Manual collection plans | **PREPARED** for Dec 28/29/30 (Week 17) and Jan 4/5/6 (Week 18); exact real commands contain no test-mode flags; offline synthetic CLI execution passed; no real snapshot generated | `results/market_timing_plan_week17.json`, `week18.json`; `MANUAL_MARKET_COLLECTION.md` |
| Live Week 17/18 availability probe | **NO-GO** overall and for both weeks; pressure 0/16 ok, 16 missing each with explicit reasons | `results/availability_probe.json`; raw live snapshot `results/raw_evidence/live_nfldata_snapshot/` |
| Complete synthetic rehearsal | **23/23 checks PASS**, all 7 subprocess runs exit 0, synthetic_only=true, 30 matched / 2 excluded incomplete full, 12 missing prediction rows with explicit reasons | `rehearsal/artifacts/rehearsal_summary.json`; raw log `results/raw_evidence/rehearsal_stdout.json` |
| End-to-end verification | **34/34 checks PASS**, exit code 0 | `results/verification.json`; raw log `results/raw_evidence/verify_stdout.log` |
| GO/NO-GO certification | **NO-GO** reproducible certification; timing PASS; manual collection tested offline; preservation true | `results/go_no_go_certification.json` |
| Late-season pressure reversal | Recorded as **research observation only**; all use flags false; Weeks 17-18 62 games (7 unique Trenches wins vs 55 others), diff `-0.14535358167139284`; all 732 games diff `+0.2770536559040099` | `results/pressure_reversal_observation.json` |
| Real capture performed | **None** (NO-GO) | `results/availability_probe.json`, `results/go_no_go_certification.json` |

## 3. Live availability evidence (probe time 2026-12-24T09:02:52.032Z)

- nflverse 2026 team and player stats max week = 15; Week 17 requires Week 16 and Week 18 requires Week 17. Team and QB prior-week completeness is 0/32 for the required prior week in both weeks.
- nfldata live raw `games.csv`: SHA-256 `d19f2efb19c6885f24e3f69d597a17ca88354f7e808f58f2ce76d1738bf1c4c0`, 2,197,768 bytes, GitHub commit `a28113fa2972d373a7168b77b62b88bf7d956b8c` at `2026-12-24T08:45:18Z` (retrieved `2026-12-24T09:02:53.691Z`; see meta JSON).
- Week 17 live nfldata: 16 games, 16/16 valid quotes, 16/16 both QB IDs.
- Week 18 live nfldata: 16 games, 0/16 valid quotes, 0/16 both QB IDs.
- No documented pre-cutoff monday/early/late three-role market snapshot set exists for either week.
- Real capture is blocked (`real_capture_allowed_now=false`). See `GO_NO_GO.md` and `results/go_no_go_certification.json`.

## 4. Timing and manual collection evidence

- Original rules sourced from `research/spreads/ats31/protocol_2027.md`, `build_data.py`, `models.py`, `audit/ats31/independent_audit.py`: Monday cutoff Monday 11:00 ET; early inside `freeze - 40h <= early` and <= Tuesday 14:59:59Z; late strictly after early and <= Wednesday 14:59:59Z; Monday-to-early strictly `<36h`.
- Week 17 dates: Monday `2026-12-28` (safe start `02:59:59Z`, cutoff `16:00:00Z`), early Tuesday `2026-12-29` (`00:00:00Z`..`14:59:59Z`), late Wednesday `2026-12-30` (after actual early, <= `14:59:59Z`).
- Week 18 dates: Monday `2027-01-04`, early Tuesday `2027-01-05`, late Wednesday `2027-01-06` (same UTC windows shifted by 7 days).
- Synthetic rehearsal market timestamps were corrected to early `14:45:00Z` (inside the 40h/Tuesday cutoff) and late `17:55:00Z`; sequence interval is 23.0h. Rehearsal capture passes `--monday`, `--early` and `--market`.
- Manual plans (`results/market_timing_plan_week17.json`, `week18.json`) contain exact shell commands. `test_manual_collection_commands_execute_offline_in_test_mode` executed the same CLI syntax offline with `--synthetic --offline-csv` in a temporary directory for Dec 28/29/30 using the committed free nfldata fixture; all three succeeded (`synthetic_only=true`) and a wrong-day Monday command failed closed with no file written. No real snapshot was created.
- `results/market_sequence_validation_week17.json` / `week18.json` validate synthetic rehearsal snapshots, not real market data.

## 5. Synthetic rehearsal chain evidence

`python -m ats39.rehearsal` executed in order: synthetic stats/markets -> `ats39.features` -> `ats39.model_runner predict` -> `ats39.capture freeze --synthetic` -> `ats39.grade --synthetic` for Weeks 17 and 18.

- Week 17: all 16 games have all 6 original blocks; all 16 pressure ok; 0 missing predictions.
- Week 18: omitted ARI Week 17 synthetic rows cause pressure missing for `2026_18_LV_KC` and `2026_18_SF_ARI`; trenches/disruption/agreement blocks missing with explicit reasons; 12 core prediction rows are `p=null`, `side=MISSING`, `missing_reason=feature_blocks_missing:...`; Path has 32 present rows; no zero backfill.
- Both weekly captures pass immutable bundle hash verification; both are `synthetic_only=true`, `NO BET`, `no_2027=true`, `path_separate=true`; both record `market_sequence_validated=true` and full timing checks.
- Grading includes 320 records, 30 matched games, 2 excluded incomplete full, 0 market missing, 0 pushes; no confirmatory claim.

## 6. Raw evidence index

```text
results/raw_evidence/
  test_ats39_stdout.log / test_ats39_stderr.log / test_ats39_exit_code.txt
  test_ats39_timing_stdout.log / test_ats39_timing_stderr.log / test_ats39_timing_exit_code.txt
  rehearsal_stdout.json / rehearsal_stderr.log / rehearsal_exit_code.txt
  verify_stdout.log / verify_stderr.log / verify_exit_code.txt
  nflverse_collect_stdout.log / nflverse_collect_stderr.log / nflverse_collect_exit_code.txt
  nflverse_validate_stdout.log / nflverse_validate_stderr.log / nflverse_validate_exit_code.txt
  nflverse_completeness_stdout.log / nflverse_completeness_stderr.log / nflverse_completeness_exit_code.txt
  nflverse_alternatives_stdout.log / nflverse_alternatives_stderr.log / nflverse_alternatives_exit_code.txt
  availability_probe_stdout.log / availability_probe_stderr.log / availability_probe_exit_code.txt
  market_plan_week17_stdout.log / market_plan_week17_stderr.log / market_plan_week17_exit_code.txt
  market_plan_week18_stdout.log / market_plan_week18_stderr.log / market_plan_week18_exit_code.txt
  market_sequence_week17_stdout.log / market_sequence_week17_stderr.log / market_sequence_week17_exit_code.txt
  market_sequence_week18_stdout.log / market_sequence_week18_stderr.log / market_sequence_week18_exit_code.txt
  certify_stdout.log / certify_stderr.log / certify_exit_code.txt
  observations_stdout.log
  live_nfldata_snapshot/nfldata_games_live.csv
  live_nfldata_snapshot/nfldata_games_live_meta.json
```

## 7. Reproduction commands

See `README.md` and `MANUAL_MARKET_COLLECTION.md` for exactly runnable commands. Key commands:

```bash
cd research/spreads
export PYTHONPATH=/tmp/np:.   # or install requirements-ats39.txt (numpy==2.3.5)
python3 -m ats39.nflverse collect --out-dir /tmp/nflverse_live --manifest-out ats39/results/nflverse_collection.json
python3 -m ats39.nflverse validate --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_compatibility.json
python3 -m ats39.nflverse completeness --raw-dir ats39/data/raw_stats --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/results/nflverse_prior_week_completeness.json
python3 -m ats39.nflverse alternatives --raw-dir ats39/data/raw_stats --out ats39/results/nflverse_alternatives.json
python3 -m ats39.availability probe --raw-stats-dir ats39/data/raw_stats --schedule ats39/data/schedule_2026_weeks17_18.json --live-snapshot-dir ats39/results/raw_evidence/live_nfldata_snapshot --out ats39/results/availability_probe.json
python3 -m ats39.market plan --season 2026 --week 17 --out ats39/results/market_timing_plan_week17.json
python3 -m ats39.market plan --season 2026 --week 18 --out ats39/results/market_timing_plan_week18.json
python3 -m ats39.observations --matched ../../audit/ats38_independent_football_audit/results/matched_games.csv --out ats39/results/pressure_reversal_observation.json
python3 -m ats39.rehearsal
python3 -m ats39.verify --out ats39/results/verification.json
python3 -m ats39.certify --out ats39/results/go_no_go_certification.json
python3 -m unittest -v ats39.test_ats39
python3 -m unittest -v ats39.test_ats39_timing
```

## 8. Non-claims and limitations

- Synthetic rehearsal and historical descriptive observations are not real evidence of future performance or a tradeable edge.
- No real capture was performed; GO/NO-GO is based on the recorded live probe and will need re-probing as data arrives.
- The 78 invalid 2026 QB action rows are a quality warning; strict feature handling marks affected prior QB rows missing and never zero-fills them.
- Independent human review is NOT_PERFORMED; all evidence is deterministic and machine-verifiable.
- NumPy is required only for executing pinned models/rehearsal; raw model snapshots are unchanged. Data-quality, market, collection, completeness and certification modules use the standard library.
- `NO BET` is maintained on every record.
