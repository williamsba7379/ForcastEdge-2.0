# ATS 3.9.1 Week 17/18 Availability and Complete Rehearsal

**Research only. NO BET.** No real capture, no production deployment, no autonomous activation.

## 1. Live availability probe

Command:

```bash
python -m ats39.availability probe \
  --raw-stats-dir ats39/data/raw_stats \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/results/availability_probe.json \
  --live-snapshot-dir ats39/results/raw_evidence/live_nfldata_snapshot
```

Probe time: `2026-12-24T09:02:52.032Z`. Live free sources checked:

- nflverse pinned raw stats in `ats39/data/raw_stats`: 2026 team/player max available week = 15. Live collection downloaded 10/10 files with 10/10 pinned hashes matching.
- nfldata live `data/games.csv` raw GitHub copy: saved as raw evidence `results/raw_evidence/live_nfldata_snapshot/nfldata_games_live.csv` with SHA-256 `d19f2efb19c6885f24e3f69d597a17ca88354f7e808f58f2ce76d1738bf1c4c0`, 2,197,768 bytes (see meta JSON), GitHub commit `a28113fa2972d373a7168b77b62b88bf7d956b8c` at `2026-12-24T08:45:18Z` (retrieved `2026-12-24T09:02:53.691Z`).
- Week 17 live nfldata: 16 games, 16/16 valid market quotes, 16/16 both QB IDs.
- Week 18 live nfldata: 16 games, 0/16 valid market quotes, 0/16 both QB IDs.
- Prior-week completeness (`results/nflverse_prior_week_completeness.json`): Week 17 needs Week 16 and Week 18 needs Week 17; 0/32 teams have valid required prior-week team or QB rows in both weeks; 78 invalid 2026 QB action rows across 27 teams are recorded as warnings.
- Free alternatives (`results/nflverse_alternatives.json`): only explicit missing/no substitution is compatible; release-tag swap and PBP derivation are rejected (PBP stops at Week 15 and matches `def_qb_hits` only 24/32 Week 15 teams).

Availability findings (`results/availability_probe.json`):

| Week | Cutoff | Prior stats week required | nflverse team max 2026 | Team prior week available | QB prior week available | Strict pressure ok/missing | Live nfldata quotes | Live both QB IDs | Documented pre-cutoff monday/early/late set | GO/NO-GO |
|---|---|---|---|---|---|---|---|---|---|---|
| 17 | 2026-12-30T16:00:00.000Z | 16 | 15 | No | No | 0/16, 16 missing (`latest_prior_week_missing:...W15,expected>=W16`) | 16/16 | 16/16 | No | **NO-GO** |
| 18 | 2027-01-06T16:00:00.000Z | 17 | 15 | No | No | 0/16, 16 missing (`latest_prior_week_missing:...W15,expected>=W17`) | 0/16 | 0/16 | No | **NO-GO** |

Overall: **NO-GO**; `real_capture_allowed_now=false`. Missing pressure is explicit and null; no zero fill. The required three-role timing relationships are enforced (`Monday-to-early <36h`, 40-hour early window, Monday/early/late cutoffs) and exact manual commands for Dec 28/29/30 and Jan 4/5/6 are prepared and tested offline in `MANUAL_MARKET_COLLECTION.md`; no real snapshot was collected. Required future actions before a real capture: collect completed Week 16 stats (for Week 17) and Week 17 stats (for Week 18), run the manual Monday/early/late commands in their windows, verify all hashes/quality, re-probe to GO and re-certify, then run real capture only inside the fixed pre-cutoff window with `--monday`, `--early` and `--market` (late), no clock override and no synthetic/offline flags.

## 2. Complete synthetic rehearsal chain

Command: `python -m ats39.rehearsal` (NumPy required for locked-model execution). All inputs synthetic except real schedule teams/kickoffs and frozen historical stats; `synthetic_only=true` on every rehearsal output.

Chain per week:

1. Generate synthetic team and player stats: copy pinned 2022-2025 and 2026 Week 1-15 real frozen references; append synthetic 2026 Week 16 rows for all Week 16/17 teams and synthetic Week 17 rows for all teams except ARI; append synthetic QB rows (weeks 1-16 all teams, week 17 all except ARI) for synthetic Monday QB IDs.
2. Build three documented market snapshots per week (monday/early/late) with timestamps before fixed cutoff and kickoff; synthetic early uses `14:45:00Z` (inside the original 40-hour/Tuesday window) and late uses `17:55:00Z`, giving a 23.0h Monday-to-early interval.
3. `python -m ats39.features`: rebuild core, movement, path, trenches, disruption, agreement using original formulas.
4. `python -m ats39.model_runner predict`: execute pinned ATS 3.1-3.4 code unchanged in a temporary package on frozen historical rows through 2026 Week 14; map four canonical models + separate Path; missing blocks give `p=null`, `side=MISSING`, `missing_reason`.
5. `python -m ats39.capture freeze --synthetic --monday ... --early ... --market ...`: validate all three role snapshots and the full timing sequence, strict pressure, schema, immutable bundle hashes.
6. `python -m ats39.grade --synthetic`: descriptive grading after synthetic finals.

Observed results (`rehearsal/artifacts/rehearsal_summary.json`):

- Status PASS, 23/23 checks, all 7 subprocess runs return code 0 (features/model/capture for each week + grade).
- Week 17: all 16 games have all 6 feature blocks; all 16 pressure ok; 0 missing predictions.
- Week 18: ARI Week 17 synthetic stats omitted -> pressure missing for 2/16 games (`2026_18_LV_KC`, `2026_18_SF_ARI`); trenches, disruption and agreement blocks missing with explicit reasons; 12 core prediction rows are `p=null`, `side=MISSING`, `missing_reason=feature_blocks_missing:...`; Path has 32 present rows.
- Grading: 320 captured records, 30 matched games, 2 excluded incomplete full (pressure/feature-missing games), 0 market missing, 0 pushes; no confirmatory claim; `NO BET`.
- Locked implementation run policy in both weeks: `frozen_historical_rows_through="2026 Week 14"`, `new_outcomes_used=false`, `new_training_rows_added=false`, `coefficients_or_algorithms_changed=false`, `thresholds_changed=false`, `retrained_from_scratch=false`.

## 3. Week 16 read-only reproduction

The compact fixture `data/week16_reference/week16_feature_inputs.json` builds from pinned raw stats and documented historical market reference quotes. Results:

- Features: 16 rows × 6 blocks = 96/96 exact, max abs diff 0.0.
- Predictions: 128 locked + 32 Path = 160/160 exact, max abs diff 0.0; 1024 frozen historical training rows; 1017 Path training rows.
- No frozen Week 16 lock or Path shadow file was modified.
