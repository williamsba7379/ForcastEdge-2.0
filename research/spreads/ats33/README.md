# ForecastEdge Spreads ATS 3.3 (research only, NO BET)

Branched from verified ATS 3.2 development commit
`4a28ff251fceef3dfee47ac62ca179d25c5b2245`. Locked ATS 3.1 Path, all
ATS 3.0/3.1/3.2 benchmark files and `ats31/protocol_2027.md` are unchanged.
Challenger definitions and evaluation rules were frozen in
`PREREGISTRATION.md` before any ATS 3.3 replay (commit `07ba08f...`).
All 2024-2026 results are exploratory. NO BET. No 2027 outcomes. No production
changes, merges, deployment, scheduler, Model B, KILLA B, frozen-prediction or
Pareto change.

## Contents

- `PREREGISTRATION.md`: frozen challenger definitions, nested chronological
  validation, thresholds, multiplicity family and collector rules.
- `build_features.py`: builds `features33.csv` (1,024 rows; 752 target rows)
  from audited ATS 3.2 base features and raw nflverse team weekly files.
- `models.py`: T1-T4 challengers plus locked `movement` baseline.
- `report.py`: replay, metrics, matched comparisons, weekly bootstrap,
  within-season permutation multiplicity, calibration table and locked
  benchmark check.
- `collector.py`: isolated manual prospective evidence collector.
- `PROSPECTIVE_DATA.md`: free source investigation and rejected options.
- `test_ats33.py`: ATS 3.3 regression, nested validation and leakage tests.

## Data validity

- **Event-time valid, publication-time not proven:** nflverse team and QB
  weekly stats 2022-2026 are used only from strictly earlier seasons/weeks
  (rolling last 16 prior games). Raw files were retrieved after the historical
  seasons; this proves prior-game event order, not a pregame archived snapshot.
- **Archive commit timestamp valid, not executable quote:** locked
  nflverse/nfldata Monday/early/late consensus snapshots. Git commit time shows
  archive entry, not first sportsbook publication or tradability.
- **Schedule-only:** division, favorites/underdogs, key numbers, rest, travel
  and neutral site use locked pre-freeze schedule fields.
- **Not used:** weather (ATS 3.3 models do not use it), injuries (2023/2024
  have `date_modified`, 2025/2026 do not), official QB availability
  (Monday listed IDs are not confirmed starters).

## Results (actual replay, 2024-2026 exploratory, NO BET)

Movement baseline exactly reproduces locked ATS 3.1/3.2: full 749 picks
363-370-16, -41.678 units, Brier 0.248995; select 123 picks 70-52-1,
+10.885 units, Brier 0.243329. Locked ATS 3.1 Path select remains
104-63-2 / +30.993 units / Brier 0.239482.

| Model | Mode | Picks | W-L-Push | Units | ROI % | Brier |
|---|---|---:|---:|---:|---:|---:|
| movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 |
| movement | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 |
| market_disruption | full | 749 | 370-363-16 | -27.861 | -3.72 | 0.249069 |
| market_disruption | select | 156 | 88-63-5 | 16.289 | 10.44 | 0.242403 |
| market_agreement_only | full | 749 | 368-365-16 | -31.820 | -4.25 | 0.249302 |
| market_agreement_only | select | 122 | 71-50-1 | 13.758 | 11.28 | 0.242944 |
| market_agreement | full | 749 | 371-362-16 | -25.790 | -3.44 | 0.252602 |
| market_agreement | select | 312 | 160-145-7 | -0.643 | -0.21 | 0.253980 |
| market_situation | full | 749 | 354-379-16 | -57.961 | -7.74 | 0.252994 |
| market_situation | select | 230 | 112-113-5 | -12.088 | -5.26 | 0.255486 |
| selective_movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 |
| selective_movement | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 |
| calibrated_movement | full | 749 | 366-367-16 | -36.398 | -4.86 | 0.251873 |
| calibrated_movement | select | 137 | 76-58-3 | 10.180 | 7.43 | 0.261522 |
| calibrated_verified | full | 749 | 375-358-16 | -17.739 | -2.37 | 0.250740 |
| calibrated_verified | select | 103 | 53-48-2 | -0.115 | -0.11 | 0.256815 |

T1 `market_disruption` select has the highest exploratory units (+16.289) and
lowest Brier (0.242403) among ATS 3.3 cells, but it does not pass matched
bootstrap or selection-adjusted significance. Paired weekly bootstrap (20,000
draws, seed 330): `market_disruption` full delta units +13.817, 95% CI
[-22.210, +48.976]; select delta units +5.404, 95% CI [-10.807, +22.104];
delta Brier +0.000074, 95% CI [-0.000993, +0.001211]. The two smallest raw
within-season permutation p-values are `market_disruption` select (0.0246) and
`market_agreement_only` select (0.03055), but selection-adjusted max-statistic
p = 0.156 (challenger and all cells), Holm minimum p = 0.3444 and
Benjamini-Hochberg minimum p = 0.21385. No challenger passes a selection-adjusted test. Full tables are in `bootstrap.csv`,
`multiplicity.csv`, `multiplicity_summary.json`, `nested_selection.csv` and
`calibration.csv`.

## Reproduce

From `forecastedge-ats33/research/spreads` (Python 3.12, NumPy 2.3.5, SciPy 1.17.0):

```text
python -m unittest -v
python -m ats33.build_features --raw-dir ../../../scratch/ats32_sources
python -m ats33.report
python -m ats33.collector list
python -m ats33.collector capture --store /tmp/store --source open_meteo_forecast
python -m ats33.collector verify --store /tmp/store
```

`ats33.report` rewrites local `decisions.csv`, `metrics.csv`, `paired.csv`,
`nested_selection.csv`, `bootstrap.csv`, `multiplicity.csv`,
`multiplicity_summary.json`, `calibration.csv`, `benchmark_check.json` and
`report_summary.json`. The complete independent audit is in workspace
`audit/ats33/`. No production or 2027 file is touched.
