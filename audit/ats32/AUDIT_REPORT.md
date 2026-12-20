# Independent Audit and Development Package — ForecastEdge Spreads ATS 3.2

**Repository:** `williamsba7379/ForcastEdge-2.0`  
**ATS 3.1 audited base:** `eaa1af2ca228662481790bebe46d9a8d173e039d`  
**ATS 3.1 repair commit:** `6334a525d74846ee421fa4037ccc26ca4dcad85e`  
**ATS 3.2 base:** `6334a525d74846ee421fa4037ccc26ca4dcad85e`  
**ATS 3.2 commit:** `4a28ff251fceef3dfee47ac62ca179d25c5b2245`  
**Date:** 2026-12-19  
**Mode:** Offline research only. **NO BET.** No production merge, deployment, scheduler, Model B, KILLA B, frozen-prediction or Pareto change. No paid services.

## 1. Decision

**Keep NO BET. Reject all ATS 3.2 challengers for promotion on the historical sample. Keep locked ATS 3.1 Path and the locked 2027 protocol unchanged.**

No ATS 3.2 challenger beats Movement select or Path select on both units and Brier. The best challenger selective cells are `market_weather` (+4.016 units, 172 picks, Brier 0.247411) and `market_qb` (+3.596 units, 181 picks, Brier 0.250783); Movement select on matched games earns +9.629 / +10.885 and has lower Brier. `market_trenches` full is +3.202 units and Brier 0.248880, but its selective rule loses 4.923 units. Selection-adjusted permutation max-statistic p is **0.5125** for challengers (0.3364 over all 16 cells including Movement select), so nothing is significant after searching the challenge set.

The strongest exploratory signal is `market_trenches` full units: +44.881 vs Movement on 749 matched games, weekly paired bootstrap 95% CI **[-1.811, +91.149]**, probability delta <= 0 = 0.029; its Brier difference is -0.000115 (95% CI [-0.003028, +0.002796]) and its raw permutation p is 0.0727. The full-mode units CI includes zero, the select rule reverses the gain, and the selection-adjusted p is 0.5125. It is not promotable.

## 2. Phase 1 — Permanent preservation

- `git push` initially failed with `fatal: could not read Username for 'https://github.com'` because no Git credential helper is configured. The available project secret `GH_PUSH_TOKEN` was used through an HTTPS Authorization header; no token was written to a file, printed, or committed.
- Pushed `audit/ats31-independent` without force. Remote SHA verified by `git ls-remote`:
  - `refs/heads/audit/ats31-independent` = **`6334a525d74846ee421fa4037ccc26ca4dcad85e`**
- Preserved the complete ATS 3.1 audit package, test logs and preservation note on isolated branch `research/forecastedge-spreads-ats-3-1-audit`, starting from `6334a52…`. Remote SHA after cleaning a stray Python cache file:
  - `refs/heads/research/forecastedge-spreads-ats-3-1-audit` = **`b2328c04c844a8baa187785776f3c573afba4dd1`** (preservation commit `4293f40…` plus manifest refresh for the rerun test logs)
- Re-ran all **58/58** ATS 3.1 regression tests: passed. Protocol `protocol_2027.md` SHA256 verified:
  - **`9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`**
- Diff from audited base `eaa1af2…` to repair commit `6334a52…` contains only the 8 ATS 3.1 builder/repair/protocol/test/README files under `research/spreads/ats31/`. Locked Path, ATS 3.0 and ATS 3.1 inputs, scores, sources, manifest, Monday, pregame, metrics, paired, models and `protocol.md` are unchanged. Path and all historical benchmarks remain intact.

## 3. Phase 2 — ATS 3.2 development

Isolated branch `research/forecastedge-spreads-ats-3-2` was created from repair commit `6334a52…`. Commit `4a28ff2…` adds only `research/spreads/ats32/`; locked ATS 3.1 and ATS 3.0 files and the 2027 protocol were not modified.

### Sources investigated and accepted or rejected

| Domain | Free source | Pre-deadline verification | Result |
|---|---|---|---|
| Rest and travel | `ats3/inputs.csv` schedule dates + nflverse/nfldata `data/airports.csv` at pinned `51cb580…` | Schedule known before kickoff; Week 1 rest = 7; travel miles/time-zone difference from team airports | Accepted; 1,024 feature rows |
| Offensive line blocking, sacks, pressure, defensive disruption | nflverse-data `stats_team_week_YYYY.csv.gz` (2022-2026) from `stats_team` release | Only REG rows from earlier seasons or earlier weeks than target; rolling last 16 games; no target/future week rows | Accepted as event-time verified; raw files retrieved 2026-12-19 and hashed; not an archived pregame snapshot |
| QB quality and listed availability | nflverse-data `stats_player_week_YYYY.csv.gz` (2022-2026) from `stats_player` release + Monday pre-freeze listed QB in `ats31/monday.csv` | Prior QB games only; Monday snapshot at/before freeze; prior known Monday ID fallback with missing flag; no official starter invented | Accepted as listed availability and prior quality; official inactive/starter status unavailable |
| Official QB injury/availability | nflverse-data `injuries_YYYY.csv.gz` (2023-2026) | 2023/2024 have `date_modified`; 2025/2026 have no timestamp field | **Rejected as model feature**; schema mismatch prevents a consistent pre-freeze panel. Diagnostic only |
| Historical pregame weather forecast | Open-Meteo Previous Runs API, model `gfs_seamless`, variables temperature/wind/precipitation | Fixed lead-time offset `_previous_dayN`, `lead = ceil((kickoff-freeze)/24h)`, 1<=lead<=7, issue = kickoff - lead days <= Monday freeze; verified 0 violations | Accepted; **732/752** target games verified; 20 neutral-site games missing; 2023 unavailable for wind/precip |
| Timestamped opening/closing market quotes | nflverse/nfldata commit snapshots already in locked ATS 3.1 | Monday, Wednesday and near-kick commit times verified | Used as consensus proxies for Movement baseline; **no free verified multi-book timestamped open/close archive found**. True executable CLV unavailable. |

Raw nflverse assets: 16 files in the manifest (team/player weekly stats 2022-2026, injury files 2023-2026, plus unused season player files retained in manifest); URL/size/SHA256/asset `updated_at` in `source_manifest.json`. `fetch_sources.py` verified all 16 files by SHA256. Weather raw archive has 732 responses with per-game SHA256 and retrieval timestamp in `weather_raw.jsonl.gz`.

### Feature construction

- `features.csv`: 1,024 rows (2023-2026); 752 target rows (2024-2026, 2026 stops at Week 14). No 2027 row.
- Rest/travel: rest difference, short week, bye, neutral, away travel miles/1000, away time-zone difference.
- Trenches: OL sack rate allowed, sack yards allowed, pass EPA, rush EPA, rush yards, turnovers; defensive pressure proxy `(def_sacks + def_qb_hits) / opponent_dropbacks`, sack rate, TFL rate, takeaway rate, defensive EPA allowed.
- QB: prior passing EPA/attempt, completion rate, sack rate, interception rate, rush EPA; listed-QB change, missing and history flags.
- Weather: forecast temperature (centered), wind speed, precipitation, bad-weather flag at kickoff. Neutral and missing rows are not filled.
- Injury diagnostic: `injury_diagnostic.json` records 2023/2024 timestamped files and 2025/2026 missing `date_modified`. It is not used in any model.

### Algorithms and replay

Eight models (752 games × 8 models × 2 modes = **12,032 decisions**), fit only on earlier seasons with the locked ridge-logistic rule:

- `movement`: locked ATS 3.1 Movement baseline reproduced.
- `market_rest`: Movement + rest/travel.
- `market_trenches`: Movement + OL/defense pressure/disruption.
- `market_qb`: Movement + QB quality/listed availability.
- `market_weather`: Movement + verified pregame weather; no 2024 predictions because 2024 training would need missing 2023 wind/precip; 465 eligible matched games in 2025-2026.
- `market_verified`: Movement + rest + trenches + QB (all years).
- `market_verified_weather`: Movement + all four blocks (465 eligible matched games).
- `fundamentals`: rest + trenches + QB without market movement.

No locked Path parameters were changed. No established selection threshold was tuned. Weather model absence for 2024 and neutral sites is an explicit fail-closed output (PASS), not imputed.

### Actual results (752 games 2024-2026, NO BET)

| Model | Mode | Picks | W-L-Push | Units | ROI % | Brier | Cover % (95% Wilson) |
|---|---|---:|---:|---:|---:|---:|---:|
| movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 | 49.52 (45.91-53.14) |
| movement | select | 123 | 70-52-1 | +10.885 | 8.85 | 0.243329 | 57.38 (48.51-65.80) |
| market_rest | full | 749 | 379-354-16 | -10.866 | -1.45 | 0.250780 | 51.71 (48.09-55.30) |
| market_rest | select | 169 | 87-80-2 | -1.792 | -1.06 | 0.251704 | 52.10 (44.56-59.54) |
| market_trenches | full | 749 | 386-347-16 | +3.202 | 0.43 | 0.248880 | 52.66 (49.04-56.25) |
| market_trenches | select | 245 | 123-116-6 | -4.923 | -2.01 | 0.251719 | 51.46 (45.16-57.73) |
| market_qb | full | 749 | 369-364-16 | -30.536 | -4.08 | 0.250707 | 50.34 (46.73-53.95) |
| market_qb | select | 181 | 95-82-4 | +3.596 | 1.99 | 0.250783 | 53.67 (46.33-60.86) |
| market_weather | full | 465 | 234-218-13 | -7.086 | -1.52 | 0.249183 | 51.77 (47.17-56.34) |
| market_weather | select | 172 | 92-78-2 | +4.016 | 2.34 | 0.247411 | 54.12 (46.62-61.43) |
| market_verified | full | 749 | 375-358-16 | -18.356 | -2.45 | 0.252279 | 51.16 (47.54-54.76) |
| market_verified | select | 314 | 157-150-7 | -8.256 | -2.63 | 0.254863 | 51.14 (45.57-56.68) |
| market_verified_weather | full | 465 | 240-212-13 | +4.768 | 1.03 | 0.253316 | 53.10 (48.49-57.65) |
| market_verified_weather | select | 250 | 126-116-8 | -2.809 | -1.12 | 0.257016 | 52.07 (45.79-58.28) |
| fundamentals | full | 752 | 372-364-16 | -27.493 | -3.66 | 0.253740 | 50.54 (46.94-54.14) |
| fundamentals | select | 291 | 143-142-6 | -12.953 | -4.45 | 0.257490 | 50.18 (44.41-55.94) |

### Matched-game comparisons vs locked Movement

Paired weekly within-season bootstrap on matched eligible games, 20,000 draws, seed 320; delta = challenger minus Movement:

| Challenger | Mode | Matched | Delta units (95% CI) | Delta Brier (95% CI) | P(delta units <= 0) |
|---|---|---:|---:|---:|---:|
| market_rest | full | 749 | +30.812 [-5.689, +69.323] | +0.001785 [+0.000285, +0.003337] | 0.051 |
| market_rest | select | 749 | -12.677 [-29.135, +4.095] | +0.001785 | 0.931 |
| market_trenches | full | 749 | +44.881 [-1.811, +91.149] | -0.000115 [-0.003028, +0.002796] | 0.029 |
| market_trenches | select | 749 | -15.808 [-39.844, +10.124] | -0.000115 | 0.891 |
| market_qb | full | 749 | +11.142 [-26.569, +48.077] | +0.001712 [-0.000191, +0.003733] | 0.281 |
| market_qb | select | 749 | -7.289 [-25.785, +11.434] | +0.001712 | 0.779 |
| market_weather | full | 465 | -3.734 [-35.339, +28.219] | +0.001487 [-0.002131, +0.005090] | 0.589 |
| market_weather | select | 465 | -5.612 [-32.098, +20.977] | +0.001487 | 0.660 |
| market_verified | full | 749 | +23.323 [-35.178, +81.984] | +0.003284 [-0.000317, +0.006860] | 0.214 |
| market_verified | select | 749 | -19.141 [-46.142, +7.321] | +0.003284 | 0.919 |
| market_verified_weather | full | 465 | +8.120 [-40.166, +56.122] | +0.005620 [-0.001703, +0.012371] | 0.373 |
| market_verified_weather | select | 465 | -12.437 [-43.321, +18.789] | +0.005620 | 0.782 |
| fundamentals | full | 749 | +11.398 [-50.451, +73.946] | +0.004971 [+0.000641, +0.009262] | 0.358 |
| fundamentals | select | 749 | -24.790 [-57.486, +8.371] | +0.004971 | 0.930 |

### Selection-adjusted significance

Within-season permutation of cover residuals (margin minus line), 20,000 permutations, seed 20261220, fixed picks/lines/prices:

- 16 cells (8 models × 2 modes): largest observed cell units = **+10.885** (Movement select, not a new challenger); max-statistic p = **0.3364**.
- 14 challenger cells: largest observed cell units = **+4.768** (`market_verified_weather` full); max-statistic p = **0.5125**; null median +5.112, null 95th percentile +28.129.
- Raw permutation p: `market_trenches` full 0.0727; `market_weather` select 0.1489; `market_qb` select 0.1797; `market_verified_weather` full 0.0958; Movement select 0.0585.

### Comparative standings

- Locked ATS 3.1 Path select remains the strongest historical cell: **104-63-2, 169 picks, +30.993 units, ROI 18.34%, Brier 0.239482** (not modified).
- Locked ATS 3.1 Movement select: 123 picks, 70-52-1, +10.885, 8.85%, Brier 0.243329.
- Best new selective cells: `market_weather` +4.016 (Brier 0.247411); `market_qb` +3.596 (Brier 0.250783).
- Full-slate new positive units: `market_verified_weather` +4.768 (465 picks, Brier 0.253316); `market_trenches` +3.202 (749 picks, Brier 0.248880). All other new full-slate cells lose units; locked Movement full -41.678 and Path full -21.895.
- ATS 1.0/2.0 legacy benchmarks unchanged: ATS selective 137 picks 78-58-1 +13.16 units (57.35%, 95% CI 48.95-65.35); ATS direct 654 picks -25.63; B margin full 652 picks +6.75.

## 4. Independent verification and tests

- Full suite: **64/64 tests passed** (58 existing ATS 1/2/3/3.1 tests + 6 new ATS 3.2 tests), 29.98 s.
- Independent ATS 3.2 audit (does not import `ats32.models`):
  - Rebuilt market core/movement features directly from committed CSVs; refit all 8 models with an independent Newton solver; regraded **12,032** decisions.
  - **0 mismatches** across 12,032 decisions, 280 metric rows and 56 paired rows; max probability difference `1.67e-16`.
  - `movement` baseline reproduces locked ATS 3.1 Movement metrics exactly (full 749 picks 363-370-16 -41.678 Brier 0.248995; select 123 picks 70-52-1 +10.885 Brier 0.243329).
  - Feature audit: 1,024 feature rows; 752 target rows; 732 target weather rows verified; 20 target neutral games missing; 292 total missing includes 272 2023 rows; **0 weather/cutoff violations**; no 2027 row; all source hashes match manifest.
  - All 10 locked ATS 3.0/3.1 file hashes verified unchanged, including `protocol_2027.md`.
  - Injury diagnostic: 2023/2024 have `date_modified`, 2025/2026 do not; rejected from model features.
- `build_features.py` rerun from raw assets reproduced `features.csv` byte-for-byte (`f83df853…`).
- `fetch_sources.py` verified all 16 nflverse raw files plus weather raw, airports and features hashes.
- Tests include no-future stats leakage tests, weather lead/issue-before-freeze checks, locked-file hashes, source manifest integrity, benchmark reproduction and no-2027 check.

## 5. Unresolved limits

- Team and player weekly stats were retrieved after the historical seasons. Prior-game filtering is event-time verified (no target or future week rows), but not proof of a historical pregame snapshot; public data corrections remain a limitation.
- True timestamped sportsbook opening/closing quotes are still unavailable. Monday/Wednesday/near-kick nflverse consensus snapshots are proxies, not executable multi-book prices.
- Official game-day QB inactive lists and confirmed starters are unavailable. Listed-QB snapshots and prior known fallback are not official medical/availability status. The 2023-2024 injury files with `date_modified` do not cover 2025-2026 with timestamps; no consistent official panel was built.
- Neutral-site weather (20 target games) and 2023 weather wind/precip were not available; weather models start in 2025 and exclude neutral games rather than impute.
- Weather archive is Open-Meteo previous model runs with fixed lead offsets; this verifies forecast issue time relative to the cutoff, not proof that a sportsbook or team used that forecast.
- No 2027 outcome was accessed; the locked 2027 protocol is unchanged. NO BET remains.

## 6. Audit package

Workspace files:

- [AUDIT_REPORT.md](audit/ats32/AUDIT_REPORT.md)
- [independent_audit.py](audit/ats32/independent_audit.py)
- [independent_audit_results.json](audit/ats32/results/independent_audit_results.json)
- [standings_comparative.csv](audit/ats32/results/standings_comparative.csv)
- [artifacts/](audit/ats32/artifacts/) (features, decisions, metrics, paired, source manifests, weather raw, injury diagnostic, airports)
- [sources/](audit/ats32/sources/) (16 raw nflverse assets + weather responses + download metadata)
- [logs/](audit/ats32/logs/) (unittest, independent audit, feature build, source verification)

Remote branches and commits:

- ATS 3.1 repair branch `audit/ats31-independent`: `6334a525d74846ee421fa4037ccc26ca4dcad85e`
- ATS 3.1 audit package branch `research/forecastedge-spreads-ats-3-1-audit`: `b2328c04c844a8baa187785776f3c573afba4dd1`
- ATS 3.2 branch `research/forecastedge-spreads-ats-3-2`: `4a28ff251fceef3dfee47ac62ca179d25c5b2245`
- ATS 3.2 audit package branch: see the push report in the final message and package branch `research/forecastedge-spreads-ats-3-2-audit`.

**Final status: NO BET. No production merge, deployment, push of main/production, paid service, or Pareto change.**
