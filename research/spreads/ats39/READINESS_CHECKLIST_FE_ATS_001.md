# Week 17 and Week 18 Readiness Checklist — FE-ATS-001

**Research only. NO BET.** Fresh probe time: `2026-12-24T11:14:36.720Z` (actual execution). Current status: **NO-GO for both weeks**. This checklist is a practical operating aid. It does not collect real snapshots, generate predictions or authorize betting.

## 1. Exact timing rules (Eastern and UTC)

All times below are exact. In December/January, Eastern is EST (UTC-5). A snapshot must have a document timestamp and per-game row timestamps inside its role window.

| Week | Role | Exact window in Eastern | Exact window in UTC | Hard rule |
|---|---|---|---|---|
| 17 | Monday | Recommended Mon Dec 28, 08:00–10:30 EST; hard latest Mon Dec 28, 11:00:00 EST. Safe planning start Sun Dec 27, 21:59:59 EST. | Recommended `2026-12-28T13:00:00Z`–`15:30:00Z`; hard latest `2026-12-28T16:00:00Z`. Safe planning start `2026-12-28T02:59:59Z`. | Document and rows `<=` Monday 11:00 ET cutoff. |
| 17 | Early | Mon Dec 28, 19:00:00 EST through Tue Dec 29, 09:59:59 EST | `2026-12-29T00:00:00Z`–`2026-12-29T14:59:59Z` | Inside original 40-hour pre-freeze window (`freeze - 40h <= early`) and `<=` Tuesday 14:59:59Z cutoff. Actual Monday-to-early interval must be strictly `0 < early - monday < 36h`. |
| 17 | Late | Strictly after actual early through Wed Dec 30, 09:59:59 EST | Strictly after actual early through `2026-12-30T14:59:59Z` | `early < late <= Wednesday 14:59:59Z`. |
| 17 | Freeze | Wed Dec 30, 11:00:00 EST | `2026-12-30T16:00:00Z` | Fixed cutoff; no capture at/after this time. |
| 18 | Monday | Recommended Mon Jan 4, 08:00–10:30 EST; hard latest Mon Jan 4, 11:00:00 EST. Safe planning start Sun Jan 3, 21:59:59 EST. | Recommended `2027-01-04T13:00:00Z`–`15:30:00Z`; hard latest `2027-01-04T16:00:00Z`. Safe planning start `2027-01-04T02:59:59Z`. | Document and rows `<=` Monday 11:00 ET cutoff. |
| 18 | Early | Mon Jan 4, 19:00:00 EST through Tue Jan 5, 09:59:59 EST | `2027-01-05T00:00:00Z`–`2027-01-05T14:59:59Z` | Inside original 40-hour pre-freeze window and `<=` Tuesday 14:59:59Z cutoff. Actual Monday-to-early interval strictly `<36h`. |
| 18 | Late | Strictly after actual early through Wed Jan 6, 09:59:59 EST | Strictly after actual early through `2027-01-06T14:59:59Z` | `early < late <= Wednesday 14:59:59Z`. |
| 18 | Freeze | Wed Jan 6, 11:00:00 EST | `2027-01-06T16:00:00Z` | Fixed cutoff; no capture at/after this time. |

Notes:

- The safe Monday planning start `02:59:59Z` is **Sunday 21:59:59 EST**, not Monday morning Eastern. Any Monday morning Eastern collection before 11:00 ET is valid and still gives less than 36 hours to the latest valid early snapshot.
- The early window begins **Monday 19:00 EST** even though its UTC date is Tuesday. Do not wait until Tuesday afternoon Eastern.
- Exactly 36h Monday-to-early is rejected. Early before `freeze - 40h`, early after `14:59:59Z`, late `<= early`, late after `14:59:59Z`, and Monday after `16:00:00Z` are rejected.
- January 4–6, 2027 are 2026 season Week 18 dates. They are not 2027 season rows.

## 2. Exact manual collection commands (Weeks 17 and 18)

Run from `research/spreads` inside each role display window. Real commands must not include `--synthetic`, `--captured-at`, `--now` or `--offline-csv`. The command uses the system UTC clock, writes an immutable file, and fails closed outside the allowed window. Do not run these commands to create backdated snapshots. Full details: `MANUAL_MARKET_COLLECTION.md`.

### Week 17

```bash
# Monday Dec 28, 2026 — latest 16:00Z (11:00 EST)
python3 -m ats39.market collect --season 2026 --week 17 --role monday \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week17/monday_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 \
  --source "nfldata games.csv raw GitHub copy (monday 2026 Week 17)"

# Tuesday Dec 29, 2026 — 00:00Z..14:59:59Z (Mon 19:00..Tue 09:59:59 EST)
python3 -m ats39.market collect --season 2026 --week 17 --role early \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week17/early_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 \
  --source "nfldata games.csv raw GitHub copy (early 2026 Week 17)" \
  --monday ats39/manual_markets/2026_week17/monday_market.json

# Wednesday Dec 30, 2026 — strictly after actual early; latest 14:59:59Z (09:59:59 EST)
python3 -m ats39.market collect --season 2026 --week 17 --role late \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week17/late_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 \
  --source "nfldata games.csv raw GitHub copy (late 2026 Week 17)" \
  --monday ats39/manual_markets/2026_week17/monday_market.json \
  --early ats39/manual_markets/2026_week17/early_market.json
```

### Week 18

```bash
# Monday Jan 4, 2027 — latest 16:00Z (11:00 EST)
python3 -m ats39.market collect --season 2026 --week 18 --role monday \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week18/monday_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 \
  --source "nfldata games.csv raw GitHub copy (monday 2026 Week 18)"

# Tuesday Jan 5, 2027 — 00:00Z..14:59:59Z (Mon 19:00..Tue 09:59:59 EST)
python3 -m ats39.market collect --season 2026 --week 18 --role early \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week18/early_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 \
  --source "nfldata games.csv raw GitHub copy (early 2026 Week 18)" \
  --monday ats39/manual_markets/2026_week18/monday_market.json

# Wednesday Jan 6, 2027 — strictly after actual early; latest 14:59:59Z (09:59:59 EST)
python3 -m ats39.market collect --season 2026 --week 18 --role late \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/manual_markets/2026_week18/late_market.json \
  --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 \
  --source "nfldata games.csv raw GitHub copy (late 2026 Week 18)" \
  --monday ats39/manual_markets/2026_week18/monday_market.json \
  --early ats39/manual_markets/2026_week18/early_market.json
```

## 3. Monday December 28 (Week 17) readiness checklist

### Before Monday — do on Sunday December 27 or earlier

- [ ] Run a fresh read-only collection to a separate staging directory, not over pinned files:
  ```bash
  python3 -m ats39.nflverse collect --out-dir /tmp/nflverse_week17 --manifest-out ats39/results/fe_ats_001_20261224/week17_preflight_collection.json
  python3 -m ats39.nflverse completeness --raw-dir /tmp/nflverse_week17 --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/results/fe_ats_001_20261224/week17_preflight_completeness.json
  python3 -m ats39.availability probe --raw-stats-dir /tmp/nflverse_week17 --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/results/fe_ats_001_20261224/week17_preflight_availability.json
  ```
- [ ] Confirm nflverse 2026 team stats include completed **Week 16**: 32/32 teams have a Week 16 row and at least 16 prior games.
- [ ] Confirm nflverse 2026 player stats include valid Week 16 QB rows for all **32/32** teams.
- [ ] Confirm strict prospective pressure is present for **16/16** Week 17 games.
- [ ] Resolve or explicitly record the 2026 invalid QB action rows. As of the fresh probe, 78 rows across 27 teams miss required `passing_epa` or `rushing_epa`; 16 of 32 live Monday Week 17 QB IDs have at least one such row. Never zero-fill or backfill.
- [ ] Confirm `pinned` source verification is **36/36** and do not modify pinned files.
- [ ] Confirm live nfldata has 16/16 Week 17 valid quotes and 16/16 home and away QB IDs.
- [ ] Confirm every preflight result is **GO** for Week 17 before collecting any Monday snapshot. Current status is **NO-GO**.

### Monday December 28 — collect Monday snapshot

- [ ] Collect Monday inside the window, recommended 08:00–10:30 EST (`13:00–15:30Z`), hard latest 11:00 EST (`16:00Z`).
- [ ] Open the saved JSON and check the document and every row timestamp is `<= 16:00:00Z` and the file is in `ats39/manual_markets/2026_week17/`.
- [ ] Do not edit the snapshot or overwrite an existing file.

### Tuesday December 29 — collect early snapshot

- [ ] Collect early between `2026-12-29T00:00:00Z` and `2026-12-29T14:59:59Z` (Monday 19:00 to Tuesday 09:59:59 EST).
- [ ] Confirm the command validates `--monday`, the 40-hour early window and actual Monday-to-early `<36h`.
- [ ] If Monday was collected on Monday morning EST, the interval is normally about 23–28 hours; verify the actual value.

### Wednesday December 30 — collect late snapshot

- [ ] Collect late only after the actual early timestamp and no later than `2026-12-30T14:59:59Z` (09:59:59 EST).
- [ ] Fixed freeze is `2026-12-30T16:00:00Z` (11:00 EST). Do not run capture at/after freeze.
- [ ] Capture only if a fresh availability probe is **GO**, all three snapshots validate and frozen outputs are verified. If not, **NO BET** and no capture.

## 4. Monday January 4 (Week 18) readiness checklist

### Before Monday — do on Sunday January 3 or earlier

- [ ] Run the same fresh collection/completeness/availability commands with a new staging directory and Week 18 outputs.
- [ ] Confirm nflverse 2026 team stats include completed **Week 17**: 32/32 teams have a Week 17 row and at least 16 prior games.
- [ ] Confirm nflverse 2026 player stats include valid Week 17 QB rows for all **32/32** teams.
- [ ] Confirm strict prospective pressure is present for **16/16** Week 18 games.
- [ ] Re-check invalid QB rows, including any new Week 16/17 rows; require valid required passing/rushing EPA rows for the relevant Monday QB IDs or keep the week NO-GO.
- [ ] Confirm live nfldata has 16/16 Week 18 valid quotes and 16/16 home and away QB IDs. Current live status is 0/16 for both.
- [ ] Confirm 36/36 source pins and separate staging checks pass.
- [ ] Confirm every preflight result is **GO** for Week 18. Current status is **NO-GO**.

### Monday January 4, Tuesday January 5, Wednesday January 6, 2027

- [ ] Monday: collect by 11:00 EST (`2027-01-04T16:00:00Z`), recommended 08:00–10:30 EST.
- [ ] Early: collect `2027-01-05T00:00:00Z`–`2027-01-05T14:59:59Z` (Monday 19:00 to Tuesday 09:59:59 EST), with `--monday` and actual interval `<36h`.
- [ ] Late: collect strictly after actual early and `<= 2027-01-06T14:59:59Z` (09:59:59 EST); fixed freeze `2027-01-06T16:00:00Z` (11:00 EST).
- [ ] Capture only after a fresh **GO**; otherwise **NO BET** and no capture.

## 5. Current blockers from actual fresh probe

Fresh probe time: `2026-12-24T11:14:36.720Z`. Overall, Week 17 and Week 18 decisions are **NO-GO**.

| Check | Week 17 | Week 18 |
|---|---|---|
| nflverse 2026 team/player stats max week | 15 | 15 |
| Required prior completed week | 16 | 17 |
| Teams with valid prior-week team row | 0/32 | 0/32 |
| Teams with valid prior-week QB row | 0/32 | 0/32 |
| Strict pressure available | 0/16 (16 missing) | 0/16 (16 missing) |
| Live nfldata valid market quotes | 16/16 | 0/16 |
| Live nfldata both QB IDs | 16/16 | 0/16 |
| Live Monday QBs affected by 2026 invalid required rows | 16/32 | 0/32 (0 QB IDs present) |
| Documented pre-cutoff three-role snapshots | None | None |
| Decision | **NO-GO** | **NO-GO** |

Free alternative results:

- nflverse PBP 2026 stops at Week 15, `def_sacks` matches 32/32 teams but `def_qb_hits` matches only 24/32 (BAL, BUF, DET, GB, KC, MIN, NYJ, SF differ by 1). Rejected as a drop-in replacement.
- nflverse release-tag swap provides no 2026 Week 16/17 team/player asset. Rejected.
- Official NFL API endpoints return HTTP 401 without authorization; public NFL stats pages are 2026 aggregate HTML, contain no weekly data or `QB hits` field on the probed pages, and expose no verified weekly publication timing or completeness. No new credentials permitted. Rejected as a substitute.
- Only explicit missing/no-substitution is compatible. Zero-fill and backfill are prohibited.
- Updated 2026 files can be collected separately: fresh 2026 team/player files matched pinned hashes, and pin verification stayed 36/36 before and after. Never overwrite pinned files.

## 6. Contingency procedures

1. **Prior-week team or QB stats unavailable at the role window:** stop. Keep **NO-GO** and **NO BET**. Do not run `features`, `model_runner` or `capture freeze`. Save the fresh probe and message output as raw evidence. Do not use PBP, release-tag swaps, official NFL HTML, zero-fill or backfill.
2. **Prior-week rows exist but required QB fields are invalid:** strict loading skips invalid rows and marks affected QB prior history missing. Do not repair with zeros. If the Monday QB or a required prior row is affected, keep **NO-GO** and do not capture. Require an upstream correction or an explicit documented missing/deferred week.
3. **Market quote or QB ID incomplete on nfldata:** do not fabricate the missing quote or ID. Do not capture. Re-probe within the allowed window only; if still incomplete at cutoff, keep **NO-GO** and **NO BET**.
4. **Network or GitHub unavailable during a role window:** retry only inside that same role window. Never backdate a snapshot or use test overrides. If the window closes without a valid snapshot, week is **NO-GO**.
5. **Schedule mismatch or flex change:** compare the schedule snapshot and live nfldata games before collection. If game IDs, teams or kickoffs mismatch, fail closed, record the mismatch and do not capture or hand-edit schedule rows.
6. **Missing or unverified frozen outputs:** capture is not allowed. Do not generate premature predictions to fill the gap.
7. **Week 17 fails or is postponed:** do not carry forward or backfill Week 17 stats into Week 18. Re-run the Week 18 preflight after actual Week 17 completion; keep Week 18 **NO-GO** until it passes.
8. **At any cutoff:** if any blocker remains, stop cleanly. The correct output is a recorded **NO-GO**, not an incomplete capture. Maintain **NO BET**.

## 7. Evidence references

- Fresh probe and results: `results/fe_ats_001_20261224/`
- 515-row analysis: `results/fe_ats_001_20261224/player_stat_515_analysis.json`
- Official NFL probe: `results/fe_ats_001_20261224/official_nfl_stats_probe.json`
- Separate 2026 staging/pin check: `results/fe_ats_001_20261224/separate_2026_collection_check.json`
- Fresh availability: `results/fe_ats_001_20261224/availability_probe.json`
- Fresh nflverse evidence: `results/fe_ats_001_20261224/nflverse_collection.json`, `nflverse_completeness.json`, `nflverse_alternatives.json`, `nflverse_compatibility.json`
- Certification: `results/fe_ats_001_20261224/go_no_go_certification.json`
- Earlier runbook: `MANUAL_MARKET_COLLECTION.md`
- Summary: `FE_ATS_001_REPORT.md`
