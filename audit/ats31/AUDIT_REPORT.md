# Independent Audit — ForecastEdge Spreads ATS 3.1

**Audited repository:** `williamsba7379/ForcastEdge-2.0`  
**Audited branch:** `research/forecastedge-spreads-ats-3-1`  
**Audited commit:** `eaa1af2ca228662481790bebe46d9a8d173e039d`  
**Audit work branch:** `audit/ats31-independent` (local only)  
**New repair/build commit:** `6334a525d74846ee421fa4037ccc26ca4dcad85e`  
**Audit date:** 2026-12-19  
**Mode:** Offline independent audit and research repairs only. **NO BET.** No production merge, deployment, scheduler, frozen-prediction, Model B, KILLA B or Pareto change. No paid service. No push.

## 1. Decision

**Keep NO BET. Do not merge, deploy, or use for official picks or live wagering.**

ATS 3.1 reproduces exactly from commit `eaa1af2…`: 18,048 decisions, 415 metric rows and 96 paired rows match with **0 mismatches**. Path selective is **104-63-2, +30.993 units, ROI +18.34%** on 169 of 752 games.

This is stronger than the ATS 3.0 movement cell on raw tests: Path beats break-even prices (Poisson-binomial p = 0.00645), no-vig prices (p = 0.000997), a paired week bootstrap interval excludes zero (net improvement over Movement +5.14 to +35.62 units), and a 20,000-permutation selection-adjusted max-statistic test over all 24 model/mode cells gives **p = 0.02085** (main 18 cells p = 0.0190).

It is still **not production evidence**:

- Path's pre-registered primary test (matched full-slate Brier, Path minus Movement) has a point improvement of -0.000749 but the paired week bootstrap 95% interval is **-0.002494 to +0.001006** (includes zero) and permutation p = 0.057.
- The Path rule was chosen after all 2024–2026 outcomes were seen. The same outcomes were also used in ATS 1.0, 2.0 and 3.0. The permutation test covers only the 24 ATS 3.1 cells, not the full research history, team dependence, or execution costs.
- All 2024–2026 full-slate models still lose units. Path full loses 21.895 units.
- No true opening line, timestamped multi-book closing price, official injury/inactive archive, verified disruption/OL archive, or archived weather forecast was found. Monday and near-kick marks are proxies only.
- A single untouched prospective test is locked in `protocol_2027.md` before any 2027 outcome is accessed.

**Research-only continuation is reasonable. Advance Path only to the locked 2027 prospective test.** NO BET remains in force.

## 2. Verification and reproduction

| Check | Result |
|---|---|
| Exact checkout | Remote branch `origin/research/forecastedge-spreads-ats-3-1` = `eaa1af2ca228662481790bebe46d9a8d173e039d`; worktree started at that exact detached commit; base `113ddda…` is its ancestor |
| Package test suite | **58/58 tests passed** (`unittest -v`; includes 46 pre-existing tests, 12 new builder/repair/protocol tests) |
| Package report | `ats31.report` regenerated `metrics.csv` and `paired.csv` byte-for-byte; 18,048 decisions |
| Package audit | `ats31.audit`: independent BFGS refit of 748 Path games, max error `3.12e-10`; regraded 18,048 decisions; 542 Sunday marks |
| Independent audit refit | Reimplemented all **12 ATS 3.1 models** and **11 ATS 3.0 benchmark models** from committed CSVs without importing ATS code; **0 decision mismatches** across 18,048 (max numeric diff 0.0) |
| Independent table check | 415 metric rows: **0 mismatches** (9,431 numeric checks); 96 paired rows: **0 mismatches** (2,208 numeric checks) |
| ATS 3.1 data builder | `ats31.build_data` rebuilt `manifest.csv`, `monday.csv`, `pregame.csv` **byte-for-byte** from `nflverse/nfldata` |
| Builder provenance checks | 167/167 manifest commits matched fixed cutoffs (Monday 11:00 ET, Sunday 13:00 ET, Sunday 16:00 ET); all 167 ancestors of pinned final `51cb580…`; pin is ancestor of `origin/master`; 136/136 inherited ATS 3.0 sources matched fixed Tue/Wed 14:59:59 UTC cutoffs; 136 line/field checks; 8,317 prior-score checks; 1,024 Monday rows; 542 pregame marks; 2024_04_late confirmed absent with 0 qualifying quotes |
| Reproducible cache pipe | `build_data --cache` produced `raw/` and `extra/`; `ats3.verify_sources` verified 136 sources; `ats31.extract`, `ats31.report` and `ats31.audit` all passed and reproduced files/decisions from that cache |
| Legacy regression | `spread.py`, `ats2.report`, `ats3.report`, `ats3.audit`, `ats3.compare` rerun in a disposable copy; all outputs (`replay.csv`, `summary.csv`, `ats2/*`, `ats3/metrics.csv`, `ats3/legacy_sensitivity.csv`, `ats31/metrics.csv`, `ats31/paired.csv`) matched committed files byte-for-byte |
| Leakage protection | 14 checks: changing 2025+ outcomes changes 0 2024 decisions; changing 2026 outcomes changes 0 2024–2025 decisions; changing later weeks changes 0 earlier-week decisions; all timestamps ordered |
| Locked files | No change to ATS 3.0 inputs/scores/sources, ATS 3.1 manifest/monday/pregame, metrics, paired, models, report or protocol |

### Recovered results versus newly executed results

**Recovered (reproduced from commit `eaa1af2…`, not new discovery):**

- 18,048 decisions = 752 games × 12 models × 2 modes.
- Path selective **104-63-2, 169 picks, 583 passes, +30.992772 units, ROI +18.34%**, average price -106.81.
- Path full **372-360-16, -21.895 units, Brier 0.248298**; Movement full **363-370-16, -41.678, Brier 0.248995**.
- Movement selective **70-52-1, +10.885, Brier 0.243329**; 123 picks.
- Paired Path vs Movement: 748 matched games, 103 shared picks, 0 different sides, 66 additions 42-23-1 +15.422 units, 20 omissions 8-12 -4.687 units; paired week bootstrap +5.14 to +35.62 units; Brier difference -0.002494 to +0.001006.
- 542 Sunday/near-kick proxy marks; Path 130 marks +0.019 points (43 better / 50 flat / 37 worse); Path close proxy +0.044 points (50 / 77 / 42).
- 167 manifest rows, 136 inherited ATS 3.0 sources, 1,024 Monday rows, 1,024 inputs/scores.

**Newly executed on the isolated audit branch (`6334a52…`):**

- Full independent raw-source reconstruction and cache pipeline from pinned nfldata commits; byte-for-byte snapshot match.
- Independent refit of **all 12 ATS 3.1 models** (not only Path) and all 11 ATS 3.0 models for repair sensitivity; 0 mismatches.
- Selection-adjusted 20,000-permutation max-statistic test across 24 cells; exact Poisson-binomial break-even and no-vig tests; t-test; pick and week-cluster bootstrap.
- 14 leakage checks; market-movement analysis (Monday/Tuesday/Wednesday/near-kick/final consensus close); CLV proxy breakdown.
- Corrected-rest and listed-QB repair diagnostics; repair sensitivity refits; evidence-gated replacement for fixed team-list pilots; locked 2027 protocol.
- 12 new tests; full 58-test regression run; builder/cache/package/legacy reruns.

## 3. Reproduced standings

### ATS 3.1 (all 752 games; picks exclude missing/PASS)

| Model | Mode | Picks | W-L-Push | Units | ROI % | Brier |
|---|---|---:|---:|---:|---:|---:|
| movement | full | 749 | 363-370-16 | -41.678 | -5.56 | 0.248995 |
| movement | select | 123 | 70-52-1 | 10.885 | 8.85 | 0.243329 |
| lineonly | full | 749 | 357-376-16 | -53.395 | -7.13 | 0.250262 |
| lineonly | select | 71 | 40-31-0 | 5.410 | 7.62 | 0.243874 |
| priceonly | full | 749 | 356-377-16 | -55.667 | -7.43 | 0.250846 |
| priceonly | select | 68 | 34-34-0 | -3.790 | -5.57 | 0.252507 |
| interaction | full | 749 | 366-367-16 | -35.977 | -4.80 | 0.249237 |
| interaction | select | 129 | 74-54-1 | 12.197 | 9.45 | 0.243282 |
| qbnews | full | 749 | 363-370-16 | -41.656 | -5.56 | 0.249071 |
| qbnews | select | 121 | 69-51-1 | 10.932 | 9.03 | 0.242927 |
| continuity | full | 749 | 365-368-16 | -37.948 | -5.07 | 0.249423 |
| continuity | select | 131 | 73-57-1 | 8.399 | 6.41 | 0.245342 |
| **path** | **full** | **748** | **372-360-16** | **-21.895** | **-2.93** | **0.248298** |
| **path** | **select** | **169** | **104-63-2** | **30.993** | **18.34** | **0.239482** |
| reversal | full | 748 | 369-363-16 | -29.656 | -3.96 | 0.249849 |
| reversal | select | 140 | 77-60-3 | 8.957 | 6.40 | 0.249266 |
| combined | full | 748 | 374-358-16 | -17.904 | -2.39 | 0.249420 |
| combined | select | 200 | 111-85-4 | 15.727 | 7.86 | 0.248061 |
| rush (legacy fixed list) | full | 237 | 115-120-2 | -15.147 | -6.39 | 0.248973 |
| rush (legacy fixed list) | select | 37 | 19-18-0 | -0.669 | -1.81 | 0.247779 |
| blocking (legacy fixed list) | full | 92 | 47-43-2 | -0.040 | -0.04 | 0.247713 |
| blocking (legacy fixed list) | select | 11 | 8-3-0 | 4.410 | 40.09 | 0.216778 |
| trenches (legacy fixed list) | full | 92 | 46-44-2 | -1.993 | -2.17 | 0.247507 |
| trenches (legacy fixed list) | select | 14 | 8-6-0 | 1.394 | 9.95 | 0.235935 |

Path selective splits: 2024 **23-14-0, 37 picks, +6.802**; 2025 **46-25-1, 72 picks, +16.441**; 2026 **35-24-1, 60 picks, +7.750**. Wednesday sample 101-62-2, 165 picks, +29.248; Tuesday sample 3-1-0, 4 picks, +1.745. Home 67-42-1 / 110 picks / +18.764; Away 37-21-1 / 59 picks / +12.228. Wilson 95% interval on 104/167 decided: **54.73% to 69.27%**.

### ATS 3.0 benchmarks (same 752 games; read-only)

| Model | Full picks / units / Brier | Select picks / units / Brier |
|---|---|---|
| direct | 749 / -54.431 / 0.250788 | 39 / +4.891 / 0.243306 |
| offense | 749 / -50.112 / 0.251031 | 43 / +0.824 / 0.249769 |
| defense | 749 / -38.813 / 0.250854 | 45 / +0.740 / 0.250131 |
| form | 749 / -32.849 / 0.250979 | 45 / -5.090 / 0.257006 |
| situation | 749 / -98.668 / 0.254209 | 150 / -12.466 / 0.259055 |
| qb | 749 / -56.372 / 0.251162 | 56 / +0.247 / 0.251947 |
| venue | 749 / -51.649 / 0.251741 | 58 / -11.189 / 0.261707 |
| movement | 749 / -41.678 / 0.248995 | 123 / +10.885 / 0.243329 |
| joint | 749 / -42.315 / 0.254167 | 231 / -14.981 / 0.259021 |
| margin | 749 / -32.344 / 0.258705 | 343 / -47.988 / 0.271114 |
| ensemble | 749 / -57.396 / 0.253529 | 184 / -22.655 / 0.261631 |

### ATS 1.0 / 2.0 legacy benchmarks (654 games; read-only)

| Method | Sample | Picks | W-L-Push | Units | Cover % (95% Wilson) |
|---|---|---:|---:|---:|---:|
| B margin | full | 652 | 340-302-10 | 6.75 | 52.96 (49.09–56.79) |
| ATS direct | full | 654 | 324-320-10 | -25.63 | 50.31 (46.46–54.16) |
| ATS selective | full | 137 | 78-58-1 | 13.16 | 57.35 (48.95–65.35) |
| ATS 2 price | full | 137 | 78-58-1 | 13.16 | 57.35 (48.95–65.35) |
| B margin | selected | 137 | 64-72-1 | -13.33 | 47.06 (38.87–55.41) |
| ATS selective | selected | 137 | 78-58-1 | 13.16 | 57.35 (48.95–65.35) |
| ATS 2 price | selected | 137 | 78-58-1 | 13.16 | 57.35 (48.95–65.35) |

Full comparative CSV: [standings_comparative.csv](results/standings_comparative.csv).

## 4. Path versus Movement, significance and selection adjustment

Matched eligible sample = **748 games**.

| Paired measure | Value |
|---|---:|
| Shared picks | 103 |
| Different sides on shared picks | 0 |
| Path additions (Movement passed) | 66: 42-23-1, +15.4215 units |
| Path omissions (Movement picked) | 20: 8-12, -4.6866 units |
| Full Brier on matched 748: Path | 0.248298 |
| Full Brier on matched 748: Movement | 0.249046 |
| Difference (Path − Movement) | **-0.000749** |
| Paired week bootstrap 95% delta Brier (20,000, seed 310) | **-0.002494 to +0.001006** |
| Paired week bootstrap 95% delta units | **+5.140 to +35.618** |
| Bootstrap probability delta units ≤ 0 | 0.00385 |

### Raw and selection-adjusted tests for Path selective

| Test | Result |
|---|---:|
| Wins / losses / pushes / decided | 104 / 63 / 2 / 167 |
| Break-even expected wins (actual prices) | 87.541 |
| Poisson-binomial p vs break-even | **0.00645** |
| No-vig expected wins (freeze two-way quote) | 83.620 |
| Poisson-binomial p vs no-vig | **0.000997** |
| Binomial p vs 50% | 0.000939 |
| One-sided t-test on unit returns | t = 2.589, p = 0.00524 |
| Pick bootstrap mean-units 95% CI | **+0.0431 to +0.3221** (P(mean ≤ 0) = 0.0056) |
| Week-cluster bootstrap 95% CI (47 weeks) | **+0.0446 to +0.3213** (P(mean ≤ 0) = 0.0042) |
| Permutation raw p (Path units; 20,000 within-season cover-residual shuffles, seed 20261219) | **0.00050** |
| Permutation max-stat p, all 24 cells | **0.02085** |
| Permutation max-stat p, 18 main cells | **0.0190** |
| Null max-stat median / 95th percentile | +7.36 / +24.59 units |
| Observed max-stat | +30.99 units |
| Primary paired Brier permutation p | 0.057 |
| Primary paired Brier bootstrap CI | includes zero (above) |

Top exploratory cells: Path select +30.99 (raw p 0.0005), combined select +15.73 (p 0.0299), interaction select +12.20 (p 0.0443), qbnews select +10.93 (p 0.0572), movement select +10.88 (p 0.0585). The maximum-stat adjustment keeps Path significant at about 2% under this permutation design, but does not cover prior ATS 1–3 exploration, persistent team effects, or costs.

## 5. Market movement and CLV proxies

Using 748 evaluation games with Monday, Tuesday, Wednesday and final nflverse consensus lines:

| Measure | Value |
|---|---:|
| Monday-to-Wednesday mean absolute move | 0.619 points (409 nonzero) |
| Tuesday-to-Wednesday mean absolute move | 0.316 points (269 nonzero) |
| Monday-to-Tuesday mean absolute move | 0.464 points |
| Wednesday-to-final-close mean absolute move | 0.731 points (461 nonzero) |
| Wednesday equals final close | 287 / 748 |
| Correlation: Mon→Wed move vs Wed→close move | -0.068 |
| Correlation: Tue→Wed move vs Wed→close move | -0.055 |
| Wednesday closer to close than Monday | 267 games (Monday closer: 126) |
| Near-kick rows | 539 |
| Wednesday-to-near-kick mean absolute move | 0.780 points |
| Near-kick-to-final-close mean absolute move | 0.0093 points |
| Near-kick rows correlation Wed→near vs Wed→close | 0.997 |

Path selective marks: 130 marks, mean **+0.01923** points (43 better / 50 flat / 37 worse). Movement selective marks: 94 marks, mean +0.05851 (35 / 36 / 23). Path close proxy: 169 picks, mean +0.04438 (50 / 77 / 42). Movement close proxy: 123 picks, mean +0.05285 (40 / 55 / 28).

**Interpretation:** Monday is not a verified opening line. The Sunday near-kick quote is almost the same as the final nflverse consensus value (mean difference 0.009 points) and is not an independent book close. No verified free timestamped multi-book opening/closing archive for 2023–2026 was found. True executable CLV remains unavailable.

## 6. ATS 3.0 audit findings status in ATS 3.1

| ATS 3.0 finding | Status in ATS 3.1 / this audit |
|---|---|
| HIGH-1: selected result not significant after search | **Improved but still open for production.** ATS 3.1 adds 12 models and Path. Path passes raw break-even/no-vig tests and the 24-cell max-stat permutation (p 0.02085), but all 2024–2026 outcomes were already seen, 24 cells include 3 fixed-list pilots, and primary Brier test is not significant (CI includes 0, p 0.057). Locked single prospective test added in `protocol_2027.md`. |
| HIGH-2: movement is not opening-to-close; weak CLV | **Partly addressed, still open.** Monday snapshot and Sunday near-kick marks were added. Monday is not verified opening; near-kick is not an independent book close; no true executable CLV. |
| HIGH-3: ATS 3.0 primary test failed | **ATS 3.1 has a new predeclared primary** (Path vs Movement full Brier). Point estimate favors Path (-0.000749) but CI includes zero. Protocol says require lower Brier and greater selective units before advancing; both point estimates pass, significance does not. No promotion. |
| MEDIUM-1: data quality (QB, rest, missing roof, season-reset features, venue, absent disruption/OL/weather) | **Partly repaired, still open.** Corrected rest matches all 2,048 final nflverse team-games (18 games / 29 pairs changed in locked inputs). QB continuity repaired for 5 team slots; 31 games (2023_06, 2024_15) still have no listed QB in either snapshot; 159 late-present QB slots differ from final in 146 games. Locked inputs retain old values; repair is separate and exploratory. No verified official availability/injury, disruption, OL or weather archive found; evidence adapter fails closed. 74 missing roofs and season-reset features remain. |
| MEDIUM-2: source semantics and audit-package scope | **Substantially improved, limits remain.** New builder reproduces all 3 ATS 3.1 files byte-for-byte from nfldata and checks ancestry, cutoffs, ranges, fields, scores and prior scores; cache pipeline reproduces package audit. Remaining: ranges are synthetic windows inherited from ATS 3.0 (`early_start/early_end`); 17 of 167 selected commits did not themselves change `games.csv`; commit times are archive times, not first publication or tradability; `ats31.audit` itself still refits only Path (external independent audit refits all 12). |
| LOW-1: execution assumptions | **Still open.** Consensus nflverse odds; no book identity, timestamped executable quote, liquidity/order-size proof or line shopping. Average American odds is not an economic average price. |
| NEW: fixed team-list pilot signals | **Replaced in repaired pipeline.** Legacy `RUSH/PASS/RUN` lists remain only in locked `models.py` to reproduce the locked benchmark. `ats31.evidence` accepts only feature files with pre-cutoff `captured_at`, source URI and matching content SHA256; without verified evidence it returns no signal. No verified historical disruption/OL/weather evidence existed, so those pilots are disabled rather than treated as evidence. |

## 7. Repairs implemented on `audit/ats31-independent` (commit `6334a52…`)

- **Reproducible timestamped pipeline:** `research/spreads/ats31/build_data.py`
  - Default: rebuilds `manifest.csv`, `monday.csv`, `pregame.csv` byte-for-byte from an nflverse/nfldata clone and validates ATS 3.0 sources/scores/inputs.
  - Checks: 167/167 cutoffs, 167/167 ancestor commits, pinned 51cb580 ancestor of origin/master, 136 inherited source cutoffs/ancestors, 136 line-range/field checks, 8,317 prior-score checks, 1,024 Monday rows, 542 pregame marks, rescheduled games excluded, 2024_04_late window absent.
  - `--out DIR`: writes rebuilt CSVs. `--cache DIR`: writes `raw/` and `extra/` caches for `ats3.verify_sources`, `ats31.extract`, `ats31.audit`.
  - Confirmed: fresh cache produced byte-identical manifest/monday/pregame/metrics/paired and all package audit checks passed.
- **Rest repair:** `ats31.repairs.correct_rest`
  - Rule: calendar days since prior scheduled game; Week 1 = 7.
  - Result: 18 games / 29 team-game pairs changed (2023_15, 2024_16, 2024_17, 2024_18); new values match all **2,048/2,048** final nflverse team-game rest values.
- **QB repair:** `ats31.repairs.repair_qb`
  - Effective ID = Wednesday late ID, else Monday ID. Continuity uses last non-missing listed ID.
  - Result: 62 late-missing slots (all also Monday-missing) across 31 games in 2023_06 and 2024_15; fallback from Monday = 0; Monday/late both present differ in 40 slots / 39 games; Monday has 95 missing slots; repaired continuity changes 5 team slots; 62 slots remain missing in both pre-freeze snapshots. No official starter is invented.
  - Audit diagnostic: late-present QB differs from final in 159 slots / 146 games; Monday-present differs from final in 193 slots / 177 games.
- **Repair sensitivity (exploratory; locked benchmarks unchanged):**
  - ATS 3.1: only `continuity` changes. Full: -37.948 → -34.079 units (+3.869), Brier 0.249423 → 0.249478. Select: 131 picks +8.399 → 130 picks +7.446 (-0.953), Brier 0.245342 → 0.245580. Path changes: **0**.
  - ATS 3.0: situation full +7.606 units (Brier -0.000386); qb full +5.989 (Brier +0.000040); joint full -5.643 (Brier -0.000287); margin full +0.149; ensemble full +1.758 (Brier -0.000177); select changes small (situation +0.024, qb +0.825 with 56→59 picks, joint -0.879, margin -4.859, ensemble -0.051). All full models still lose units. These are sensitivity checks, not new benchmarks.
- **Verified evidence replacement:** `ats31.evidence`
  - Rejects missing source URI, bad content hash, NaN, and any `captured_at` after cutoff.
  - `verified_signal`/`stress_verified` return None with no verified file (fail closed).
  - No verified historical disruption, OL, official QB or weather forecast archive was available; no fixed team list remains in the repaired pipeline.
- **Locked 2027 protocol:** `research/spreads/ats31/protocol_2027.md`
  - Locked 2026-12-19 before any 2027 outcome; SHA256 `9cb2b239…dc26`.
  - Primary: paired full-slate Brier difference (Path minus Movement) on matched 2027 games; paired week-block bootstrap 20,000 resamples, seed 2027; advance only if point estimate negative and 95% interval upper bound below zero.
  - Secondary gate: selective Path units > selective Movement units with locked ATS 2 rule.
  - All other models/modes are exploratory; production still requires external review; NO BET remains.
- **Tests:** 12 new tests in `test_build_data.py`, `test_repairs.py`, `test_protocol.py`; full suite **58/58 passed** (35.6 s).

## 8. What could not be verified

- Whether archived nflverse consensus odds were executable at a specific sportsbook or whether a better line existed elsewhere.
- True book opening and closing prices with timestamps; the final nflverse close has no book or capture time.
- Official game-day inactive lists, confirmed starting quarterbacks and official OL availability as a free structured historical archive.
- Defensive disruption and offensive-line performance as timestamp-verified pre-freeze features; no verified archive was found. Previously examined nflverse team-stat releases were regenerated after study weeks, and prior research used assumed completion times.
- Archived historical weather forecasts with proof of dissemination before the freeze; realized observations are postgame and Open-Meteo lead time is not publication proof.
- Historical completeness of NFL.com injury/transaction pages; scraping restrictions prevent bulk reliance.
- Exact pregame actual starters: listed QB IDs differ from final postgame IDs for 146 games / 159 slots.

## 9. Artifacts and commands

**Workspace artifacts (relative to workspace root):**

- [AUDIT_REPORT.md](audit/ats31/AUDIT_REPORT.md)
- [independent_audit.py](audit/ats31/independent_audit.py)
- [independent_audit_results.json](audit/ats31/results/independent_audit_results.json)
- [standings_ats31.csv](audit/ats31/results/standings_ats31.csv)
- [standings_comparative.csv](audit/ats31/results/standings_comparative.csv)
- [source_manifest.csv](audit/ats31/results/source_manifest.csv) (167 ATS 3.1 rows with commit-changed and ancestry checks)
- [ats3_source_manifest.csv](audit/ats31/results/ats3_source_manifest.csv) (136 inherited ATS 3.0 source rows)
- [logs/](audit/ats31/logs/)
- Branch code: [build_data.py](forecastedge-ats31/research/spreads/ats31/build_data.py), [repairs.py](forecastedge-ats31/research/spreads/ats31/repairs.py), [evidence.py](forecastedge-ats31/research/spreads/ats31/evidence.py), [protocol_2027.md](forecastedge-ats31/research/spreads/ats31/protocol_2027.md)

**Key artifact SHA256:**

| File | SHA256 |
|---|---|
| `ats3/inputs.csv` | `eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37` |
| `ats3/scores.csv` | `1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f` |
| `ats3/sources.csv` | `f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339` |
| `ats31/manifest.csv` | `3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b` |
| `ats31/monday.csv` | `3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499` |
| `ats31/pregame.csv` | `9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39` |
| `ats31/metrics.csv` | `aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d` |
| `ats31/paired.csv` | `41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a` |
| `ats31/protocol_2027.md` | `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26` |
| `ats31/build_data.py` | `f7f2e9492d01e54aaafb26b2eb9b19e066967b39a4f2cd11696910359f3ea4b7` |
| `ats31/repairs.py` | `cc0c32bf322d61bf31a68de379c2dbbee2bd97093a123f54bbfe2290a0066e5b` |
| `ats31/evidence.py` | `e5b64fc39658e30937d5f0a9c9821f6d47257ad645fd0778c9483f57b768589f` |
| `ats31/models.py` | `7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90` |

**Commands used (from `forecastedge-ats31/research/spreads`, venv Python 3.12 with NumPy 2.3.5, SciPy 1.17.0):**

```text
python -m unittest -v                              # 58 passed
python -m ats31.build_data ../../nfldata            # byte-for-byte snapshot rebuild
python -m ats31.repairs --out DIR                   # repair diagnostics
python -m ats3.verify_sources ../../raw             # cache pipeline check
python -m ats31.extract ../../extra
python -m ats31.report
python -m ats31.audit ../..
```

Independent audit from workspace root:

```text
./venv/bin/python audit/ats31/independent_audit.py
```

**State:** Locked ATS 3.0 and ATS 3.1 benchmark files are unchanged. Branch `audit/ats31-independent` contains commit `6334a52…` on top of audited commit `eaa1af2…`; not pushed. NO BET.
