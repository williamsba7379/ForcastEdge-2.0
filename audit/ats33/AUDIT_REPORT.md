# ForecastEdge Spreads ATS 3.3 independent audit (research only, NO BET)

Audit date: 2026-12-20. Repository: `williamsba7379/ForcastEdge-2.0`.

## Provenance and locked preservation

- ATS 3.2 development base verified at
  `4a28ff251fceef3dfee47ac62ca179d25c5b2245`; ATS 3.2 audit at
  `ed7519c401f556a55f7e7a4c1424dbc405b072b5`.
- ATS 3.3 isolated development branch `research/forecastedge-spreads-ats-3-3`:
  - pre-registration commit `07ba08fbedd1dda51083464d3b9d10873a331910`
    (2026-12-20T02:53:41Z), SHA256 `816020b7a69b3a1204bcc0752c21a05846eff4604fde648792212fba2eb91ea6`;
  - replay/results commit `434cf2fbcebd22519654e0af0555f331185dc9c4`
    (2026-12-20T03:04:30Z), remote verified at
    `434cf2fbcebd22519654e0af0555f331185dc9c4`.
- Diff `4a28ff2..434cf2f` adds only files under `research/spreads/ats33/`.
- Locked ATS 3.1 Path model, 104-63-2 / +30.993 unit benchmark, all
  ATS 3.0/3.1/3.2 benchmark files and `ats31/protocol_2027.md` SHA256
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`
  are unchanged. No 2027 inputs, outcomes, production merge, deploy, scheduler,
  Model B, KILLA B, frozen-prediction or Pareto change.

## Test counts

- `python -m unittest discover -v` on ATS 3.3 branch: **72/72 passed**,
  49.543s. This is all **64 existing regression tests** plus **8 new ATS 3.3
  tests**. Log: `logs/ats33_unittest.log`.
- Independent audit reproduction: **0 decision mismatches**, max probability
  difference **0.0**, 0 feature differences, 0 metric/paired/nested/bootstrap/
  multiplicity mismatches. Log: `logs/independent_audit.log`, JSON:
  `results/independent_audit_results.json`.

## Source manifests and validity

- `artifacts/source_manifest.json`: preregistration hash, 13 locked file
  hashes, 17 nflverse asset URLs/SHA256/sizes/updated_at, features hash
  `aaeae9cd35d590330c23ec38f66e25d5a961dd2966c3190eb1125e78dff2bec5`.
- `artifacts/source_assets.json`: per-asset use and URLs.
- `sources/`: raw nflverse team/player/injury files (16 assets verified by
  independent audit), `ats32_source_manifest.json`, `download_meta.json`.
- Features: 1,024 rows, 752 target rows (2024-2026), 0 rows for 2027;
  T1 complete 1,024, T2 complete 1,019, T3 complete 1,022.
- **Event-time valid, publication-time not proven:** nflverse team and QB
  weekly stats 2022-2026 are used only from strictly earlier seasons/weeks
  (rolling last 16 prior games). Files were retrieved after the historical
  seasons; this proves prior-game event order, not an archived pregame
  snapshot or pre-freeze publication.
- **Archive commit timestamp only:** market core/movement uses locked
  nflverse/nfldata Monday/early/late consensus git-commit snapshots. Git
  commit time proves archive entry, not first sportsbook publication,
  tradability or executable multi-book opening/closing quotes. True executable
  CLV remains unavailable.
- **Schedule-only:** division, favorites/underdogs, key numbers, rest, travel
  and neutral site use locked pre-freeze schedule fields.
- **Not used as model features:** weather and injuries. nflverse
  injuries_2023/2024 include `date_modified`; 2025/2026 do not. Monday listed
  QB IDs are not official medical availability or confirmed starters.

## Challenger definitions and nested chronological validation

Definitions were frozen in `artifacts/PREREGISTRATION.md` before replay.

- T1 `market_disruption`: locked movement + 4 home-minus-away
  defensive-disruption vs OL interaction features from prior 16 games.
- T2 `market_agreement_only` / `market_agreement`: locked movement + market
  movement/football matchup agreement interactions (optionally with rest,
  trenches and QB main effects).
- T3 `market_situation`: locked movement + divisional, favorite/underdog, key
  spread number, rest and travel situational block.
- T4 `selective_movement`, `calibrated_movement`, `calibrated_verified`:
  nested chronological calibration (identity/Platt/isotonic) and nested
  selective threshold selection from fixed grid `[0.55, 0.575, 0.60, 0.625,
  0.65]`, with inner folds inside the prior season only.

| Outer year | Model | Inner blocks | Calibrator | Fallback | Threshold | Thresh fallback | Inner picks | Inner units |
|---|---|---|---:|---:|---:|---:|---:|---:|
| 2024 | selective_movement | 1;2 | identity | True | 0.55 | False | 40 | -0.853 |
| 2024 | calibrated_movement | 1;2 | identity | False | 0.55 | False | 40 | -0.853 |
| 2024 | calibrated_verified | 1;2 | platt | False | 0.55 | False | 41 | +0.251 |
| 2025 | selective_movement | 0;1;2 | identity | True | 0.55 | False | 32 | +1.178 |
| 2025 | calibrated_movement | 0;1;2 | identity | False | 0.55 | False | 32 | +1.178 |
| 2025 | calibrated_verified | 0;1;2 | identity | False | 0.575 | False | 47 | +1.474 |
| 2026 | selective_movement | 0;1;2 | identity | True | 0.55 | False | 38 | +6.542 |
| 2026 | calibrated_movement | 0;1;2 | isotonic | False | 0.575 | False | 55 | +9.627 |
| 2026 | calibrated_verified | 0;1;2 | platt | False | 0.55 | True | 0 | 0.0 |

No outer-season outcome or feature enters inner fitting or inner selection.
The independent audit mutated outer-season covers/margins and verified the 2024
inner selection is unchanged.

## Actual replay results (2024-2026 exploratory, NO BET)

Movement baseline exactly reproduces locked ATS 3.1/3.2: full 749 picks
363-370-16, -41.678 units, Brier 0.248995; select 123 picks 70-52-1,
+10.885 units, Brier 0.243329. Locked ATS 3.1 Path select remains
104-63-2 / +30.993 / Brier 0.239482.

| ATS 3.3 model | Mode | Picks | W-L-Push | Units | ROI % | Brier | ECE 5-bin |
|---|---|---:|---:|---:|---:|---:|---:|
| movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 | 0.055360 |
| movement | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 | 0.061253 |
| market_disruption (T1) | full | 749 | 370-363-16 | -27.861 | -3.72 | 0.249069 | 0.030079 |
| market_disruption (T1) | select | 156 | 88-63-5 | 16.289 | 10.44 | 0.242403 | 0.036782 |
| market_agreement_only (T2) | full | 749 | 368-365-16 | -31.820 | -4.25 | 0.249302 | 0.038109 |
| market_agreement_only (T2) | select | 122 | 71-50-1 | 13.758 | 11.28 | 0.242944 | 0.087449 |
| market_agreement (T2) | full | 749 | 371-362-16 | -25.790 | -3.44 | 0.252602 | 0.057014 |
| market_agreement (T2) | select | 312 | 160-145-7 | -0.643 | -0.21 | 0.253980 | 0.071141 |
| market_situation (T3) | full | 749 | 354-379-16 | -57.961 | -7.74 | 0.252994 | 0.059468 |
| market_situation (T3) | select | 230 | 112-113-5 | -12.088 | -5.26 | 0.255486 | 0.081589 |
| selective_movement (T4) | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 | 0.055360 |
| selective_movement (T4) | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 | 0.061253 |
| calibrated_movement (T4) | full | 749 | 366-367-16 | -36.398 | -4.86 | 0.251873 | 0.043863 |
| calibrated_movement (T4) | select | 137 | 76-58-3 | 10.180 | 7.43 | 0.261522 | 0.135705 |
| calibrated_verified (T4) | full | 749 | 375-358-16 | -17.739 | -2.37 | 0.250740 | 0.020905 |
| calibrated_verified (T4) | select | 103 | 53-48-2 | -0.115 | -0.11 | 0.256815 | 0.097916 |

T1 `market_disruption` select has the highest exploratory units (+16.289) and
lowest Brier (0.242403) of ATS 3.3 cells, but it does not pass matched
bootstrap or selection-adjusted significance. T4 nested methodology did not
improve held-out calibration or selective returns over the locked Movement
select benchmark; `selective_movement` reproduced Movement because the nested
rule selected 0.55 in all three outer years, and `calibrated_verified` 2026
fell back after zero inner threshold picks.

## Matched-game comparisons and weekly bootstrap

Paired weekly within-season bootstrap, 20,000 draws, seed 330, challenger
minus Movement on 749 matched games:

| Candidate | Mode | Delta units | 95% CI units | Delta Brier | 95% CI Brier |
|---|---|---:|---|---:|---|
| market_disruption | full | +13.817 | [-22.210, +48.976] | +0.000074 | [-0.000993, +0.001211] |
| market_disruption | select | +5.404 | [-10.807, +22.104] | +0.000074 | [-0.000993, +0.001211] |
| market_agreement_only | full | +9.858 | [-3.884, +23.519] | +0.000307 | [-0.000214, +0.000850] |
| market_agreement_only | select | +2.874 | [-9.160, +14.610] | +0.000307 | [-0.000214, +0.000850] |
| market_agreement | full | +15.889 | [-42.499, +75.065] | +0.003607 | [-0.000052, +0.007149] |
| market_agreement | select | -11.527 | [-40.509, +17.557] | +0.003607 | [-0.000052, +0.007149] |
| market_situation | full | -16.282 | [-59.827, +27.579] | +0.003999 | [+0.001654, +0.006349] |
| market_situation | select | -22.972 | [-48.974, +1.867] | +0.003999 | [+0.001654, +0.006349] |
| selective_movement | full/select | 0.000 | [0.000, 0.000] | 0.000000 | [0.000000, 0.000000] |
| calibrated_movement | full | +5.281 | [-12.088, +20.389] | +0.002878 | [-0.000530, +0.006600] |
| calibrated_movement | select | -0.704 | [-7.331, +5.787] | +0.002878 | [-0.000530, +0.006600] |
| calibrated_verified | full | +23.940 | [-53.803, +105.811] | +0.001745 | [-0.002204, +0.005640] |
| calibrated_verified | select | -10.999 | [-36.145, +13.766] | +0.001745 | [-0.002204, +0.005640] |

Every challenger confidence interval for delta units includes zero.

## Multiple-comparison corrections and leakage tests

Within-season cover-residual permutation, 20,000 permutations, seed 330,
16 cells (14 challenger cells):

- Selection-adjusted max-statistic p = **0.156** (challenger and all cells).
- Holm-Bonferroni minimum p = **0.3444**; Benjamini-Hochberg minimum p =
  **0.21385**.
- Smallest raw p-values: `market_disruption` select 0.0246 and
  `market_agreement_only` select 0.03055; Movement select baseline raw p
  0.0592. No challenger passes a selection-adjusted test at 0.05.

Leakage audit results (`results/independent_audit_results.json`):

- 0 rows for 2027; all 1,024 feature rows have freeze before kick.
- Independent T1/T2/T3 rebuild from raw nflverse files and locked schedule
  matched committed `features33.csv` with max absolute difference 0.0 and 0
  missing-value mismatches.
- Mutating 2024+ outcomes left 2024 nested selections unchanged; 2024 outer
  predictions fit only 2023 outcomes (unit tests verify zero probability
  change under outcome mutation).
- All 16 raw nflverse asset hashes verified; all 13 locked file hashes
  verified; collector fail-closed and snapshot/chain tamper tests pass.

## Comparative standings

`results/standings_comparative.csv` contains all 56 split-all rows across
ATS 3.1, ATS 3.2 and ATS 3.3 with picks, W-L-push, units, ROI, Brier and
Wilson intervals. Key locked benchmarks remain ATS 3.1 Path select 169 picks
104-63-2 / +30.993 / 18.34% ROI / Brier 0.239482 and ATS 3.2 Movement select
123 picks 70-52-1 / +10.885 / 8.85% ROI / Brier 0.243329. ATS 3.2 best cells
remain `market_trenches` full +3.202 and `market_weather` select +4.016, both
exploratory and rejected for promotion.

## Prospective evidence collector

- Isolated manual collector `ats33/collector.py`; no scheduling, cron,
  workflow, server or production change.
- Source investigation is in `artifacts/source_manifest.json` and branch
  `PROSPECTIVE_DATA.md`. Free sources tested HTTP 200: nflverse injuries 2026,
  depth charts 2026 (rows carry `dt` timestamp), weekly rosters 2026, team
  weekly stats 2026, Open-Meteo forecast, nflverse/nfldata commit metadata and
  games.csv. ESPN public endpoint returned HTTP 403; keyed/paid odds APIs
  rejected.
- Live smoke capture: 7 records, hash-chain head
  `c3d52daaac3f875688f36b2932b9b5e7d7e71d77eca54ee24c67fd10b61e848d`,
  independently verified by audit (record hashes, chain links and snapshots).
- Capture timestamps prove collector receipt only; they do not prove source
  first publication. Historical nflverse team/QB stats remain event-time valid
  only, injuries remain rejected as historical model feature, and true
  timestamped multi-book executable quotes remain unavailable.

## Decision

**NO BET remains. No ATS 3.3 challenger is promoted.** All 2024-2026 results
are exploratory. `market_disruption` and `market_agreement_only` selective
cells are the only descriptive improvements, and neither survives matched
weekly bootstrap or selection-adjusted multiplicity correction. Locked ATS 3.1
Path and the 2027 protocol remain intact for the separate prospective test.
No production changes, merges, deployment, scheduler, Model B, KILLA B,
frozen-prediction or Pareto change were made. Paid services were not used.

## Reproduce

From `forecastedge-ats33/research/spreads`:

```text
python -m unittest discover -v
python -m ats33.build_features --raw-dir ../../../scratch/ats32_sources
python -m ats33.report
```

From workspace root:

```text
./venv/bin/python audit/ats33/independent_audit.py
./venv/bin/python audit/ats33/verify_package.py
```
