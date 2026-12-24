# FE-ATS-001 Football-Data Readiness Report

**Research only. NO BET.** Assignment: FE-ATS-001. Version: ATS 3.9.1. Base commit: `471b2c24beb0f70c5d74e20f70464fbb1a9231f9`. Isolated branch: `research/ats391-football-data-readiness-20261224`. Final commit SHA is reported in the delivery; this file cannot contain its own Git object hash.

This report separates **actual execution** (fresh read-only probes and tests) from **recommendations** (what must happen before any real capture). No frozen model, threshold, historical fitting input, Week 16 prediction, 2027 blind-validation row, schedule or other ForecastEdge project was changed. No real market snapshot, feature row, prediction or capture was generated.

## 1. Current decisions after fresh execution

Fresh availability probe time: `2026-12-24T11:14:36.720Z`.

| Week | Decision | Main reasons |
|---|---|---|
| 2026 Week 17 | **NO-GO** | nflverse 2026 stats stop at Week 15; Week 17 requires completed Week 16. 0/32 teams have valid Week 16 team or QB rows; pressure is missing 16/16; no pre-cutoff three-role market snapshots exist. Live nfldata has 16/16 quotes and 16/16 QB IDs, but 16 of 32 Monday QB IDs have 2026 invalid required rows. |
| 2026 Week 18 | **NO-GO** | nflverse 2026 stats stop at Week 15; Week 18 requires completed Week 17. 0/32 teams have valid Week 17 team or QB rows; pressure is missing 16/16; live nfldata has 0/16 valid quotes and 0/16 QB IDs; no pre-cutoff three-role market snapshots exist. |
| Overall | **NO-GO** | Both weeks fail required data and market-snapshot gates. |

## 2. Actual fresh execution evidence

All new evidence is under `results/fe_ats_001_20261224/`; earlier ATS 3.9.1 results are not overwritten. Raw stdout, stderr and exit codes are under `results/fe_ats_001_20261224/raw_evidence/`.

| Probe or check | Actual result | Source URL / identity | Time |
|---|---|---|---|
| nflverse free collection to separate staging directory | 10/10 files OK; 10/10 pinned hashes match; 2026 team and player stats max week 15 | `https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2026.csv.gz` and `.../stats_player/stats_player_week_2026.csv.gz` | Fetched `2026-12-24T11:14:05Z`–`11:14:09Z` |
| Fresh 2026 team file | SHA-256 `089a0538318b43f52be5f9cf57266eba3e7edf722017feebf441afe375a08ccb`, 60,729 bytes, max week 15 | Release asset updated `2026-12-24T10:02:34Z` | Fetched `2026-12-24T11:14:09Z` |
| Fresh 2026 player file | SHA-256 `7e5319109e805d0901ffe1f862234de4ecaf79bf1d6cef9e3f1a8f5198565c5b`, 1,006,198 bytes, max week 15 | Release asset updated `2026-12-24T10:02:31Z` | Fetched `2026-12-24T11:14:09Z` |
| Prior-week completeness | INCOMPLETE: Week 17 needs Week 16, 0/32 team and 0/32 QB; Week 18 needs Week 17, 0/32 team and 0/32 QB | `results/fe_ats_001_20261224/nflverse_completeness.json` | Fresh run |
| Free nflverse compatibility | COMPATIBLE with frozen original features; 36 pins intact | `results/fe_ats_001_20261224/nflverse_compatibility.json` | Fresh run |
| Live nfldata `games.csv` | 2,197,768 bytes; SHA-256 `7417cfa1e641ab01d0dc3316f7d7ccfc6ae15cd62ac4d66e7d7a4a388980031d`; GitHub commit `7bd40d6cd74b835ef4624a336a4ca4de13032835` at `2026-12-24T11:05:19Z` | `https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv` | Retrieved `2026-12-24T11:14:38.512Z` |
| Live nfldata Week 17 | 16 games; 16/16 valid quotes; 16/16 home and away QB IDs | Same live snapshot | `2026-12-24T11:14:38.512Z` |
| Live nfldata Week 18 | 16 games; 0/16 valid quotes; 0/16 home and away QB IDs | Same live snapshot | `2026-12-24T11:14:38.512Z` |
| Strict prospective pressure | Week 17: 0/16 available, 16 missing; Week 18: 0/16 available, 16 missing; no zero-fill | `results/fe_ats_001_20261224/availability_probe.json` | `2026-12-24T11:14:36.720Z` |
| Existing tests | 30/30 PASS, exit code 0 | `raw_evidence/test_ats39_*` | Fresh run |
| Timing tests | 14/14 PASS, exit code 0 | `raw_evidence/test_ats39_timing_*` | Fresh run |
| New FE-ATS-001 tests | 2/2 PASS, exit code 0 | `raw_evidence/test_fe_ats_001_*` | Fresh run |
| End-to-end verification | 34/34 PASS, exit code 0; pins 36/36; preservation checks pass | `results/fe_ats_001_20261224/verification.json` | Fresh run |
| Certification | **NO-GO**; both weeks NO-GO | `results/fe_ats_001_20261224/go_no_go_certification.json` | Fresh run |

## 3. The 515 flagged player-stat rows

Evidence: `results/fe_ats_001_20261224/player_stat_515_analysis.json` (full 515-row list plus aggregates). Actual probe time: `2026-12-24T11:14:41.372Z`.

- **All 515 rows are QB rows missing a required field.** 132 miss `passing_epa`; 383 miss `rushing_epa`. Both are in `QB_REQUIRED_FIELDS`.
- **513 are action rows** (attempts plus sacks greater than zero, or carries greater than zero); **2 are no-action rows**. The strict loader checks required fields before the action-row skip, so it flags both no-action rows too.
- By season: 2022 = 96 rows (95 action); 2023 = 107 (106 action); 2024 = 117 (117 action); 2025 = 117 (117 action); **2026 = 78 rows (all 78 action)**.
- **2026:** 78 rows across **27 teams** and 50 players; latest invalid week is 15. Four Week 15 rows are Jameis Winston (NYG), Marcus Mariota (WAS), Mac Jones (SF) and Cade Klubnik (NYJ).
- **Required quarterback inputs are affected:** yes. Strict loading skips each invalid row and marks an affected QB prior history missing instead of zero-filling.
- **Week 17 live Monday QB impact:** 16 of 32 live Monday QB IDs have at least one 2026 invalid required row. Affected teams: BUF, CAR, CLE, DAL, DET, GB, KC, LA, MIN, NE, NO, NYG, NYJ, SEA, SF, TB. This is a direct risk to the disruption feature block for those teams even after Week 16 stats arrive, unless the upstream rows are corrected or the affected QB history is explicitly handled as missing.

## 4. Free alternatives and official NFL statistics

Evidence: `results/fe_ats_001_20261224/nflverse_alternatives.json` and `results/fe_ats_001_20261224/official_nfl_stats_probe.json`.

### nflverse play-by-play

- URL: `https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2026.csv.gz`
- Release asset updated `2026-12-24T10:01:33Z`; downloaded and inspected this run.
- Size 15,653,502 bytes; SHA-256 `299b4366c50f2f30e588ee34bbbea66e95376fe4eae440b52ae0eaf25191048c`.
- 372 columns; 224 games; 2026 weeks 1–15 only.
- Required Week 16 and Week 17 are absent.
- Week 15 field comparison: `def_sacks` matches exactly for 32/32 teams; `def_qb_hits` matches exactly for only 24/32 teams. BAL, BUF, DET, GB, KC, MIN, NYJ and SF differ by 1.
- **Rejected** as a drop-in replacement; using it would change frozen feature inputs.

### nflverse release-tag swap

- `stats_team` and `stats_player` tags supply the same 2026 assets stopping at Week 15.
- `player_stats` release has no 2026 weekly assets.
- **Rejected**; provides no required Week 16/17 data.

### Official NFL statistics

- Probed at `2026-12-24T11:14:43.402Z`, without credentials.
- `https://api.nfl.com/v1/editorial/content/stats/player` and `https://api.nfl.com/v1/editorial/stats/team` return **HTTP 401 Unauthorized**.
- `https://www.nfl.com/stats/player-stats/` and `https://www.nfl.com/stats/team-stats/` return HTTP 200 aggregate 2026 pages (275,834 and 252,749 bytes). Titles: "NFL 2026 Player Stats | passing Stats | NFL.com" and "NFL 2026 REG - offense passing stats". Probed pages contain no weekly stats marker and no "QB hit" marker.
- Publication timing and per-week completeness cannot be verified without authorized API access. Public HTML is not a documented weekly machine-readable source and does not expose required weekly defensive-pressure fields such as `def_qb_hits` and `def_sacks`.
- **Rejected**; no new credentials or paid access were used or permitted.

### Other alternatives

- Only **explicit missing/no substitution** is compatible with the frozen pipeline.
- Zero-fill and backfill are prohibited.
- nflverse compatibility confirms original historical and Week 16 features still reproduce; the free collection path remains valid for data that actually exists.

## 5. Separate updated 2026 collection and frozen source pins

Evidence: `results/fe_ats_001_20261224/separate_2026_collection_check.json`.

- Fresh 2026 files were collected to `/tmp/nflverse_fe_ats_001_20261224`, outside `ats39/data/raw_stats`.
- The fresh 2026 team and player files matched the pinned 2026 hashes; all 36 pins verified before and after.
- The pinned manifest SHA-256 did not change.
- The fresh directory is separate from pinned raw stats.
- **Conclusion:** newly updated 2026 files can be collected separately and supplied to features/capture through `--raw-stats-dir` without invalidating existing source pins. Do not overwrite pinned files. The pins remain valid for separately staged data; a real capture still requires a fresh GO.

## 6. Original Monday, early and late market timing

Timing is enforced by `market.py`, `features.py`, `capture.py` and the manual collection CLI; 14 timing tests pass. Full exact runbook and commands are in `MANUAL_MARKET_COLLECTION.md` and `READINESS_CHECKLIST_FE_ATS_001.md`.

| Week | Snapshot | Exact Eastern window | Exact UTC window |
|---|---|---|---|
| 17 | Monday | Recommended Dec 28 08:00–10:30 EST; hard latest Dec 28 11:00:00 EST | Recommended `2026-12-28T13:00:00Z`–`15:30:00Z`; hard latest `2026-12-28T16:00:00Z` |
| 17 | Early | Mon Dec 28 19:00:00 EST through Tue Dec 29 09:59:59 EST | `2026-12-29T00:00:00Z`–`2026-12-29T14:59:59Z` |
| 17 | Late | Strictly after actual early through Wed Dec 30 09:59:59 EST | Strictly after actual early through `2026-12-30T14:59:59Z` |
| 17 | Freeze | Wed Dec 30 11:00:00 EST | `2026-12-30T16:00:00Z` |
| 18 | Monday | Recommended Jan 4 08:00–10:30 EST; hard latest Jan 4 11:00:00 EST | Recommended `2027-01-04T13:00:00Z`–`15:30:00Z`; hard latest `2027-01-04T16:00:00Z` |
| 18 | Early | Mon Jan 4 19:00:00 EST through Tue Jan 5 09:59:59 EST | `2027-01-05T00:00:00Z`–`2027-01-05T14:59:59Z` |
| 18 | Late | Strictly after actual early through Wed Jan 6 09:59:59 EST | Strictly after actual early through `2027-01-06T14:59:59Z` |
| 18 | Freeze | Wed Jan 6 11:00:00 EST | `2027-01-06T16:00:00Z` |

Hard relationships: Monday at or before Monday 11:00 ET; early inside the original 40-hour pre-freeze window and at or before Tuesday 14:59:59Z; `0 < early - monday < 36h` strict; late strictly after early and at or before Wednesday 14:59:59Z. Exactly 36 hours is rejected. The `02:59:59Z` safe planning start is Sunday 21:59:59 EST, not Monday morning Eastern; Monday morning Eastern collection before 11:00 ET is valid and still less than 36 hours to the latest valid early snapshot.

Exact commands for December 28/29/30 and January 4/5/6 are published in `MANUAL_MARKET_COLLECTION.md` section 2–3 and reproduced in `READINESS_CHECKLIST_FE_ATS_001.md` section 2. They were tested offline only; no real snapshot was collected or fabricated.

## 7. Readiness checklist, contingency and recommendations

Practical Monday December 28 and Monday January 4 checklists, preflight gates, fail-closed rules and eight contingency procedures are in `READINESS_CHECKLIST_FE_ATS_001.md`.

Recommended actions before each cutoff (not yet executed):

1. Re-run separate-directory collection, completeness, alternatives, availability and 515-row analysis as close to the cutoff as practical.
2. Require completed prior-week team and valid QB rows for 32/32 teams, strict pressure for 16/16 games, and no unresolved required QB invalid rows for the Monday QBs.
3. Require live nfldata quotes and both QB IDs for 16/16 games, then collect Monday, early and late snapshots inside the exact windows with the runbook commands.
4. If any blocker remains at the window or cutoff, keep **NO-GO**, maintain **NO BET**, and do not capture. Do not substitute PBP, official HTML, release-tag swaps, zeros or backfill.

## 8. Preservation and non-claims

- No model retraining, no algorithm or threshold change, no new outcome used for training.
- Week 16 frozen predictions unchanged (160/160 exact reproduction check passes).
- 2027 blind validation untouched; no 2027 season rows or outcomes produced.
- Five existing schedules and production schedule unchanged.
- No paid service, new credentials, advanced cybersecurity work, autonomous activation or production deployment.
- Every output remains **NO BET**.
- No live edge, profitability or betting claim is made. Synthetic rehearsal remains synthetic and is not real evidence.
