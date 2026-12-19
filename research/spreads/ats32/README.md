# ForecastEdge Spreads ATS 3.2 (research only, NO BET)

Branched from verified ATS 3.1 repair commit `6334a525d74846ee421fa4037ccc26ca4dcad85e`
(which is based on audited ATS 3.1 commit `eaa1af2ca228662481790bebe46d9a8d173e039d`).
The locked ATS 3.1 Path model, all ATS 3.0/3.1 benchmark files and the locked
2027 primary protocol are unchanged. ATS 3.2 challengers are separate.

## Sources and pre-deadline rules

Free public sources used (full URLs, sizes, hashes and capture times are in
`source_manifest.json` and `source_assets.json`):

- **nflverse-data `stats_team_week_YYYY.csv.gz` (2022-2026)**: team offense and
  defense weekly rates. For each target game, only rows from earlier seasons or
  earlier weeks than the target week are used (rolling last 16 games). The raw
  files were retrieved after the historical seasons, so this is event-time
  verification (all used games are prior completed games), not proof of an
  archived pregame snapshot. No target-week or future-week rows are used.
- **nflverse-data `stats_player_week_YYYY.csv.gz` (2022-2026)**: QB passing and
  rushing quality from prior games only. The effective listed QB uses the
  Monday pre-freeze snapshot in `ats31/monday.csv`, with the last known Monday
  ID as fallback. Missing IDs remain missing flags; no official starter is
  invented.
- **Open-Meteo Previous Runs API (`gfs_seamless`)**: archived forecast values
  with explicit fixed lead-time offsets `_previous_dayN` (1-7 days). Lead is
  chosen so the forecast issue time is at or before the Monday freeze.
  **732/752** target games (all non-neutral 2024-2026 games) have verified
  forecasts. The 20 neutral-site games are missing. 2023 weather is not used
  because wind/precipitation previous runs are not archived then (GFS 2 m
  temperature only).
- **nflverse-data `injuries_YYYY.csv.gz`**: investigated but rejected as a model
  feature. 2023 and 2024 files include `date_modified`; 2025 and 2026 files do
  not. The files cover different schema periods, so a consistent pre-freeze
  official availability panel is unavailable. Diagnostic only:
  `injury_diagnostic.json` records that 2023/2024 have timestamps and
  2025/2026 do not. No official active/inactive or confirmed-starter claim.
- **Rest and travel**: schedule dates from committed `ats3/inputs.csv`;
  rest = calendar days since the team's previous scheduled game (Week 1 = 7).
  Travel miles and time-zone difference use pinned nfldata airport coordinates
  (`reference/airports.csv`, commit `51cb580…`). No results are used.
- **Market**: locked ATS 3.1 Monday, Wednesday and near-kick nflverse/nfldata
  commit snapshots are used for the Movement baseline and comparison. No free
  verified timestamped multi-book opening/closing archive was found; these
  remain consensus proxies, not true executable opening or closing quotes.

The feature table is `features.csv` (1,024 rows for 2023-2026; 752 target rows
for 2024-2026; 2026 stops at Week 14 as in ATS 3.1). `build_features.py`
recreates it from raw weekly assets; `fetch_sources.py --raw-dir DIR` downloads
the raw nflverse assets and verifies their SHA256 against `source_manifest.json`.
`weather_raw.jsonl.gz` stores the 732 archived API responses and per-game SHA256.

## Competing algorithms

Every model uses the locked market core features (line, price tilt, key-number
indicator) and, except `fundamentals`, the locked Movement movement block.
Each season fits only on earlier seasons (2023 seed for 2024; expanding after).
Ridge logistic coefficients use the ATS 3 fitting rule; no threshold or
coefficient tuning was performed on outcomes.

| Model | Added blocks | Purpose |
|---|---|---|
| `movement` | none | locked benchmark reproduced inside ATS 3.2 |
| `market_rest` | rest, short week, bye, neutral, travel miles, time-zone shift | rest and travel |
| `market_trenches` | OL sack rate/yards, pass/rush EPA, turnovers; defensive pressure/sack/TFL/takeaway/EPA | pressure, disruption, OL blocking |
| `market_qb` | QB prior passing EPA, completion, sack, interception, rush; QB change/missing/known flags | QB quality and listed availability |
| `market_weather` | forecast temperature, wind, precipitation, bad-weather flag (2025-2026 only) | pregame weather forecast |
| `market_verified` | rest + trenches + QB, no weather | all-year verified evidence |
| `market_verified_weather` | rest + trenches + QB + weather | all verified blocks on weather-covered games |
| `fundamentals` | rest + trenches + QB, no market movement | non-market benchmark |

Weather models have no 2024 predictions because 2024 training requires
2023 wind/precipitation, which is not archived; they start in 2025 and have
465 eligible matched target games (all non-neutral 2025-2026 games with a
quote). Neutral-site weather rows are excluded rather than imputed.

## Results (actual replay, 752 games, NO BET)

Movement baseline exactly matches locked ATS 3.1: full 749 picks 363-370-16,
-41.678 units, Brier 0.248995; select 123 picks 70-52-1, +10.885 units, Brier
0.243329. Locked ATS 3.1 Path select remains 104-63-2, +30.993 units, Brier
0.239482.

| Model | Mode | Picks | W-L-Push | Units | ROI % | Brier | Cover % |
|---|---|---:|---:|---:|---:|---:|---:|
| movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 | 49.52 |
| movement | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 | 57.38 |
| market_rest | full | 749 | 379-354-16 | -10.866 | -1.45 | 0.250780 | 51.71 |
| market_rest | select | 169 | 87-80-2 | -1.792 | -1.06 | 0.251704 | 52.10 |
| market_trenches | full | 749 | 386-347-16 | +3.202 | 0.43 | 0.248880 | 52.66 |
| market_trenches | select | 245 | 123-116-6 | -4.923 | -2.01 | 0.251719 | 51.46 |
| market_qb | full | 749 | 369-364-16 | -30.536 | -4.08 | 0.250707 | 50.34 |
| market_qb | select | 181 | 95-82-4 | +3.596 | 1.99 | 0.250783 | 53.67 |
| market_weather | full | 465 | 234-218-13 | -7.086 | -1.52 | 0.249183 | 51.77 |
| market_weather | select | 172 | 92-78-2 | +4.016 | 2.34 | 0.247411 | 54.12 |
| market_verified | full | 749 | 375-358-16 | -18.356 | -2.45 | 0.252279 | 51.16 |
| market_verified | select | 314 | 157-150-7 | -8.256 | -2.63 | 0.254863 | 51.14 |
| market_verified_weather | full | 465 | 240-212-13 | +4.768 | 1.03 | 0.253316 | 53.10 |
| market_verified_weather | select | 250 | 126-116-8 | -2.809 | -1.12 | 0.257016 | 52.07 |
| fundamentals | full | 752 | 372-364-16 | -27.493 | -3.66 | 0.253740 | 50.54 |
| fundamentals | select | 291 | 143-142-6 | -12.953 | -4.45 | 0.257490 | 50.18 |

No ATS 3.2 challenger beats Movement select or Path select on both units and
Brier. `market_trenches` full has +3.202 units (Brier 0.248880), but its
selective rule loses 4.923 units. Paired comparisons against Movement on
matched games (weekly within-season bootstrap, 20,000 draws, seed 320):

- `market_trenches` full: delta units +44.881, 95% CI [-1.811, +91.149],
  P(delta <= 0)=0.029; delta Brier -0.000115, 95% CI [-0.003028, +0.002796].
  Its select: delta units -15.808, 95% CI [-39.844, +10.124]; delta Brier
  -0.000115.
- `market_rest` full: delta units +30.812, 95% CI [-5.689, +69.323]; delta
  Brier +0.001785, 95% CI [+0.000285, +0.003337] (worse). Select: delta units
  -12.677, 95% CI [-29.135, +4.095].
- `market_qb` select: delta units -7.289, 95% CI [-25.785, +11.434]; delta
  Brier +0.001712, 95% CI [-0.000191, +0.003733].
- `market_weather` select on 465 matched games: delta units -5.612, 95% CI
  [-32.098, +20.977]; delta Brier +0.001487, 95% CI [-0.002131, +0.005090].
- `market_verified` select: delta units -19.141, 95% CI [-46.142, +7.321];
  delta Brier +0.003284, 95% CI [-0.000317, +0.006860].
- `market_verified_weather` select on 465 matched games: delta units -12.437,
  95% CI [-43.321, +18.789]; delta Brier +0.005620, 95% CI [-0.001703, +0.012371].

Selection-adjusted within-season cover-residual permutation (20,000
permutations, seed 20261220, 16 cells): the largest challenger observed units
are +4.768 (`market_verified_weather` full); max-statistic p = **0.5125**
(challenger cells) / **0.3364** (all cells, where Movement select is the
largest observed +10.885). `market_trenches` full raw permutation p = 0.0727;
`market_weather` select raw p = 0.1489; Movement select raw p = 0.0585. No
challenger passes a selection-adjusted significance test.

## Decision

**NO BET remains. No production merge, deployment, scheduler, Model B, KILLA B,
frozen-prediction or Pareto change.** ATS 3.2 challengers are rejected for
promotion on this historical sample. The locked ATS 3.1 Path model and 2027
protocol remain intact for the separate prospective test.

## Reproduce

From `forecastedge-ats32/research/spreads` (Python 3.12, NumPy 2.3.5, SciPy 1.17.0):

```text
python -m unittest -v
python -m ats32.report
python -m ats32.build_features --raw-dir ../../../scratch/ats32_sources
python -m ats32.fetch_sources --raw-dir DIR   # checks raw asset SHA256 and refreshes missing files
```

`python -m ats32.report` rewrites local `ats32/decisions.csv`, `ats32/metrics.csv`
and `ats32/paired.csv`. The complete independent audit is in workspace
`audit/ats32/` (report, independent audit script, results JSON, comparative
standings, source manifest and logs). Locked ATS 3.1/3.2 benchmark files remain
unchanged from their audited commits.
