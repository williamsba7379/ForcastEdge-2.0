# ATS 3.9.1 Manual Market Snapshot Collection Runbook

**Research only. NO BET.** Real capture for 2026 Weeks 17/18 is **NO-GO** until all blockers in `GO_NO_GO.md` are lifted. These commands collect documented market snapshots only; they do **not** generate predictions, run features, capture frozen outputs, activate anything or authorize betting. Do not run them to fabricate backdated snapshots. Each real command uses the current system UTC clock and fails closed outside its allowed timing window. The output file and raw evidence are immutable: an existing output is never overwritten.

## 1. Original timing rules (enforced by `market.py`)

Sources: `research/spreads/ats31/protocol_2027.md`, `build_data.py`, `models.py`, `audit/ats31/independent_audit.py`.

| Rule | Exact requirement |
|---|---|
| Monday snapshot | Document and every row `<= Monday 11:00 America/New_York` cutoff. Week 17: `2026-12-28T16:00:00.000Z`. Week 18: `2027-01-04T16:00:00.000Z`. |
| Safe Monday planning start | `Monday cutoff - 36h - 1s`: Week 17 `2026-12-28T02:59:59.000Z`; Week 18 `2027-01-04T02:59:59.000Z`. Collecting at/after this start guarantees `<36h` to any early snapshot at/before the Tuesday cutoff. Monday is not rejected for being earlier, but the actual Monday-to-early interval must still be `<36h`. |
| Early snapshot | Inside the original 40-hour pre-freeze window: `freeze - 40h <= early`, and `early <= Tuesday 14:59:59 UTC`. Week 17: `2026-12-29T00:00:00.000Z` .. `2026-12-29T14:59:59.000Z`. Week 18: `2027-01-05T00:00:00.000Z` .. `2027-01-05T14:59:59.000Z`. |
| Monday-to-early interval | `0 < early_document_ts - monday_document_ts < 36h`, strict. Exactly 36h is rejected; 35h59m59s is accepted. The early command requires `--monday`. |
| Late snapshot | `early < late <= Wednesday 14:59:59 UTC`. Week 17: `2026-12-30T14:59:59.000Z` max. Week 18: `2027-01-06T14:59:59.000Z` max. The late command requires `--monday` and `--early`. |
| Freeze | Week 17 `2026-12-30T16:00:00.000Z`; Week 18 `2027-01-06T16:00:00.000Z` (Wednesday 11:00 America/New_York). |

All timestamps are checked at document level and on every game row. Each real collection must be run inside its role window on the stated UTC date. The commands use free public `nfldata` raw `games.csv` and GitHub commit provenance; no account, key, paid service or security work.

## 2. Exact commands — Week 17: Monday December 28, Tuesday December 29, Wednesday December 30, 2026

Run from `research/spreads`. Run each block only inside its stated window. The late command must run after the actual early snapshot timestamp.

### Monday, December 28, 2026 — allowed `(2026-12-28T02:59:59.000Z, 2026-12-28T16:00:00.000Z]`

```bash
python3 -m ats39.market collect --season 2026 --week 17 --role monday --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week17/monday_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 --source "nfldata games.csv raw GitHub copy (monday 2026 Week 17)"
```

### Tuesday, December 29, 2026 — allowed `[2026-12-29T00:00:00.000Z, 2026-12-29T14:59:59.000Z]`, actual Monday-to-early `<36h`

```bash
python3 -m ats39.market collect --season 2026 --week 17 --role early --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week17/early_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 --source "nfldata games.csv raw GitHub copy (early 2026 Week 17)" --monday ats39/manual_markets/2026_week17/monday_market.json
```

### Wednesday, December 30, 2026 — strictly after actual early and `<= 2026-12-30T14:59:59.000Z`

```bash
python3 -m ats39.market collect --season 2026 --week 17 --role late --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week17/late_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week17 --source "nfldata games.csv raw GitHub copy (late 2026 Week 17)" --monday ats39/manual_markets/2026_week17/monday_market.json --early ats39/manual_markets/2026_week17/early_market.json
```

## 3. Exact commands — Week 18: Monday January 4, Tuesday January 5, Wednesday January 6, 2027

These are 2026 season Week 18 (January 2027 calendar dates), not 2027 season rows.

### Monday, January 4, 2027 — allowed `(2027-01-04T02:59:59.000Z, 2027-01-04T16:00:00.000Z]`

```bash
python3 -m ats39.market collect --season 2026 --week 18 --role monday --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week18/monday_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 --source "nfldata games.csv raw GitHub copy (monday 2026 Week 18)"
```

### Tuesday, January 5, 2027 — allowed `[2027-01-05T00:00:00.000Z, 2027-01-05T14:59:59.000Z]`, actual Monday-to-early `<36h`

```bash
python3 -m ats39.market collect --season 2026 --week 18 --role early --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week18/early_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 --source "nfldata games.csv raw GitHub copy (early 2026 Week 18)" --monday ats39/manual_markets/2026_week18/monday_market.json
```

### Wednesday, January 6, 2027 — strictly after actual early and `<= 2027-01-06T14:59:59.000Z`

```bash
python3 -m ats39.market collect --season 2026 --week 18 --role late --schedule ats39/data/schedule_2026_weeks17_18.json --out ats39/manual_markets/2026_week18/late_market.json --raw-evidence-dir ats39/results/raw_evidence/manual_markets/2026_week18 --source "nfldata games.csv raw GitHub copy (late 2026 Week 18)" --monday ats39/manual_markets/2026_week18/monday_market.json --early ats39/manual_markets/2026_week18/early_market.json
```

## 4. Generated plans and validation evidence

```bash
python3 -m ats39.market plan --season 2026 --week 17 --out ats39/results/market_timing_plan_week17.json
python3 -m ats39.market plan --season 2026 --week 18 --out ats39/results/market_timing_plan_week18.json
python3 -m ats39.market validate-sequence --season 2026 --week 17 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday ats39/rehearsal/inputs/week17_market_monday_synthetic.json \
  --early ats39/rehearsal/inputs/week17_market_early_synthetic.json \
  --late ats39/rehearsal/inputs/week17_market_late_synthetic.json \
  --captured-at 2026-12-29T18:00:00.000Z --synthetic \
  --out ats39/results/market_sequence_validation_week17.json
python3 -m ats39.market validate-sequence --season 2026 --week 18 \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --monday ats39/rehearsal/inputs/week18_market_monday_synthetic.json \
  --early ats39/rehearsal/inputs/week18_market_early_synthetic.json \
  --late ats39/rehearsal/inputs/week18_market_late_synthetic.json \
  --captured-at 2027-01-05T18:00:00.000Z --synthetic \
  --out ats39/results/market_sequence_validation_week18.json
python3 -m unittest -v ats39.test_ats39_timing
```

Recorded evidence:

- `results/market_timing_plan_week17.json` / `week18.json`: exact UTC dates, windows and shell commands. No real snapshot is generated by `plan`.
- `results/market_sequence_validation_week17.json` / `week18.json`: synthetic three-role sequence valid, Monday-to-early interval 23.0h, all timing checks true. These reference synthetic rehearsal snapshots, not real market snapshots.
- `test_ats39_timing.py`: 14 regression tests. They include rejection of exactly 36h and of early/late outside windows; feature/capture fail-closed enforcement; real capture requires `--monday` and `--early`; and execution of the exact collect CLI syntax offline with `--synthetic --offline-csv` for December 28/29/30 using the committed free nfldata fixture. The wrong-day test fails closed and writes no file.
- Raw logs: `results/raw_evidence/market_plan_week17_*`, `market_plan_week18_*`, `market_sequence_week17_*`, `market_sequence_week18_*`, `test_ats39_timing_*`.

## 5. Fail-closed behaviour and post-collection gates

- Real commands reject `--captured-at`, `--now`, `--synthetic`, `--offline-csv`; these are only for synthetic/offline tests. Do not add them to real evidence.
- A command before/after its role window fails with exit code 2 and writes no snapshot.
- Early requires `--monday`; late requires both `--monday` and `--early`; the full sequence is re-validated with the original 36h/40h/window rules.
- Each existing snapshot is immutable; delete/overwrite is not offered. Collect into a fresh date-appropriate path only if no earlier snapshot exists.
- Raw evidence is saved only after timing and content validation pass (`<role>_nfldata_games_raw.csv`, `<role>_meta.json`).
- Snapshot documents contain no predictions. Do not run `ats39.features`, `ats39.model_runner` or `ats39.capture freeze` unless a fresh availability probe returns GO and all blockers in `GO_NO_GO.md` are lifted. Features/capture require all three role snapshots and complete prior-week stats; missing data remains explicitly missing.
- **NO BET.** No paid service, advanced cybersecurity work, autonomous activation or production deployment.
