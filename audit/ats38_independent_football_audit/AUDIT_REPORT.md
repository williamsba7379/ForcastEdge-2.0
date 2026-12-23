# Independent Football-Only Audit — ATS 3.8 Historical Validation

**Audited commit:** `de1c773409682c36078f9a2e9f9317b9b70c09a6`  
**Document audited:** `research/spreads/ats38_football_validation/FINDINGS_AND_PROSPECTIVE_PROTOCOL.md`  
**Audit branch:** `research/ats38-football-validation-independent-audit-20261223`  
**Audit date:** 2026-12-23 UTC  
**Scope:** Research-only, football-only, **NO BET**. No prediction model, threshold, frozen prediction, schedule, Week 16 record or 2027 period was changed. No paid service, advanced cybersecurity work or production deployment was used.

## Final decision

| Area | Finding |
|---|---|
| Historical reconstruction and statistical reproduction | **GO** — every reported count, seven point estimates, bootstrap interval, Holm adjusted p-value and stratified value reproduces at displayed precision. **0 numeric discrepancies.** |
| Confirmatory, causal or promotion inference | **NO-GO** — all comparisons are exploratory and selected after seeing historical outcomes. Two Holm p-values below 0.05 are hypothesis-generating only. |
| Prospective Weeks 17/18 protocol as a written descriptive plan | **GO for descriptive research only** — cutoff dates, missing-data rules, grading rules, reporting rules and preservation safeguards are present and consistent. |
| Operational readiness to execute the Weeks 17/18 plan from commit `de1c773` | **NO-GO / INCOMPLETE** — the commit contains only the document; ATS 3.2/3.3 model code, features, a capture/collector script, a frozen-output schema and an explicit five-model lock are absent. |
| **Overall ATS 3.8 certification** | **NO-GO for model promotion, confirmatory claims or operational activation. GO only for research-only descriptive reproduction and a documented observation plan.** |

## 1. Original archives retrieved

All archives were read directly from their pinned Git commits, not from a working copy:

| Archive | Commit | Path | SHA-256 |
|---|---|---|---|
| ATS 3.2 decisions | `ed7519c401f556a55f7e7a4c1424dbc405b072b5` | `audit/ats32/artifacts/decisions.csv` | `4646e1fabf190ee1ab7fe4fb5a29ed1dd5e9a8b8b2c29e357022b045f699106b` |
| ATS 3.2 features | `ed7519c401f556a55f7e7a4c1424dbc405b072b5` | `audit/ats32/artifacts/features.csv` | `f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889` |
| ATS 3.3 decisions | `939f42496aa2c3bef4476bf1111b139c9a097902` | `audit/ats33/artifacts/decisions.csv` | `fb2b5be2ef74999c3ff41425a810ee703fbec6c505e6d3f0d821fe8ed1efd53e` |
| ATS 3.3 features | `939f42496aa2c3bef4476bf1111b139c9a097902` | `audit/ats33/artifacts/features33.csv` | `aaeae9cd35d590330c23ec38f66e25d5a961dd2966c3190eb1125e78dff2bec5` |
| ATS 3.1 Path decisions | `ecc6e84b416a4f269c619106dd919043816ef82a` | `research/spreads/ats31/decisions.csv` | `87b760f3df9ccaab164b2c6bb8d18a9d2f6dda65782acc200026a9095c2f799e` |
| ATS 3.1 inputs | `b2328c04c844a8baa187785776f3c573afba4dd1` | `research/spreads/ats3/inputs.csv` | `eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37` |
| ATS 3.8 document | `de1c773409682c36078f9a2e9f9317b9b70c09a6` | `research/spreads/ats38_football_validation/FINDINGS_AND_PROSPECTIVE_PROTOCOL.md` | `ba474d1b3764ef0f704580075d21932e00df6f8e2357a3316eed5a7e418e3f4b` |

Execution environment: Python 3.12.3, NumPy 2.5.5, SciPy 1.18.1, assertions enabled. Audit exit code: `0`. Independent checks: **14/14 passed**.

## 2. Reconstructed matched sample

The five-model set that reproduces every reported count is:

1. `movement` (ATS 3.3 decisions; identical to the ATS 3.2 Movement baseline)
2. `market_trenches` (ATS 3.2 decisions)
3. `market_disruption` (ATS 3.3 decisions)
4. `market_agreement_only` (ATS 3.3 decisions)
5. `path` (ATS 3.1 decisions, separate research)

Matched sample rule: all five full-mode decisions exist, are not PASS, and are not pushes; incomplete predictions and pushes are excluded.

| Reconstructed quantity | Computed | Document | Match |
|---|---:|---:|---|
| Matched games | **732** | 732 | Yes |
| Shared losses (all five lose) | **217** | 217 | Yes |
| All wins (all five win) | **232** | 232 | Yes |
| Unique Market Trenches wins (exactly one of five wins, and it is Trenches) | **62** | 62 | Yes |
| Unique Path wins (exactly one of five wins, and it is Path) | **29** | 29 | Yes |

Other matched outcome profiles: unique other wins `14`; mixed 2-to-4 wins `178`. The full 732-row reconstruction is in `results/matched_games.csv`.

## 3. Seven comparisons and bootstrap reproduction

Method reproduced independently: 10,000 week-block bootstrap draws; resample whole weeks within season with 18, 18 and 14 blocks for 2024, 2025 and 2026; LCG seed 3802, multiplier `1664525`, increment `1013904223`, unsigned 32-bit state; block selector `(state * n) >> 32`; percentile indices 250 and 9749 zero-based; approximate two-sided p-value `min(1, 2*(1+min(count<=0, count>=0))/10001)`; Holm step-down across seven comparisons.

| ID | Comparison (first minus second) | Effect | 95% bootstrap CI | Raw p | Holm p | Document match |
|---|---|---:|---|---:|---:|---|
| C1 | Divisional vs nondivisional shared loss rate | 0.088310 | 0.012137, 0.166972 | 0.020398 | 0.101990 | Exact |
| C2 | Spread >7 vs <=7 shared loss rate | 0.107964 | 0.015386, 0.203978 | 0.023598 | 0.101990 | Exact |
| C3 | Unique Trenches wins vs other games mean absolute pressure feature | 0.277054 | 0.118118, 0.444362 | 0.000200 | **0.001400** | Exact |
| C4 | Spread <=3 vs >3 unique Path win rate | 0.042559 | 0.011575, 0.073183 | 0.005399 | **0.032397** | Exact |
| C5 | Shared losses vs others mean absolute OL sack feature | -0.000060 | -0.028524, 0.029450 | 0.993701 | 1.000000 | Exact |
| C6 | Shared losses vs others mean absolute QB EPA feature | -0.014392 | -0.062219, 0.033741 | 0.565543 | 1.000000 | Exact |
| C7 | Shared losses vs others mean absolute Tuesday-Wednesday spread change | 0.066359 | -0.020075, 0.154351 | 0.136186 | 0.408559 | Exact |

**Discrepancies:** none. Every effect, interval and Holm value matches the document to six decimals. Raw p-values are included for audit clarity; the document reports Holm p-values. The actual 10,000 draws for seed 3802 are in `results/bootstrap_draws_seed3802.csv`.

Seed sensitivity: seed **3801** gives the same statistical decisions as seed 3802 — same effect signs, same confidence-interval exclusion-of-zero status and same Holm-below-0.05 set. This confirms the document's statement that the prior seed yielded the same decisions; it does not remove design limitations.

## 4. Stratified checks

All reported descriptive strata reproduce exactly, including their sample sizes:

**Pressure difference for unique Trenches wins vs others within each stratum**

| Stratum | n | Difference | Document | Match |
|---|---:|---:|---:|---|
| Division: no | 484 | 0.345427 | 0.345427 | Yes |
| Division: yes | 248 | 0.153816 | 0.153816 | Yes |
| Spread <=3 | 271 | 0.166088 | 0.166088 | Yes |
| Spread >3–7 | 323 | 0.275007 | 0.275007 | Yes |
| Spread >7 | 138 | 0.554033 | 0.554033 | Yes |
| Abs QB <0.35 | 439 | 0.228587 | 0.228587 | Yes |
| Abs QB >=0.35 | 293 | 0.377990 | 0.377990 | Yes |
| Abs OL <0.23 | 417 | 0.170824 | 0.170824 | Yes |
| Abs OL >=0.23 | 315 | 0.480733 | 0.480733 | Yes |
| Market unchanged | 467 | 0.305624 | 0.305624 | Yes |
| Market changed | 265 | 0.198073 | 0.198073 | Yes |

**Unique Path win-rate difference (spread <=3 minus >3) within each stratum**

| Stratum | n | Small-spread unique Path wins / n | Big-spread unique Path wins / n | Difference | Document | Match |
|---|---:|---|---|---:|---:|---|
| Division: no | 484 | 15 / 190 | 7 / 294 | 0.055138 | 0.055138 | Yes |
| Division: yes | 248 | 3 / 81 | 4 / 167 | 0.013085 | 0.013085 | Yes |
| Abs QB <0.35 | 439 | 14 / 197 | 6 / 242 | 0.046273 | 0.046273 | Yes |
| Abs QB >=0.35 | 293 | 4 / 74 | 5 / 219 | 0.031223 | 0.031223 | Yes |
| Abs OL <0.23 | 417 | 11 / 165 | 6 / 252 | 0.042857 | 0.042857 | Yes |
| Abs OL >=0.23 | 315 | 7 / 106 | 5 / 209 | 0.042114 | 0.042114 | Yes |
| Market unchanged | 467 | 15 / 174 | 9 / 293 | 0.055490 | 0.055490 | Yes |
| Market changed | 265 | 3 / 97 | 2 / 168 | 0.019023 | 0.019023 | Yes |
| Abs pressure <0.44 | 440 | 10 / 162 | 9 / 278 | 0.029354 | 0.029354 | Yes |
| Abs pressure >=0.44 | 292 | 8 / 109 | 2 / 183 | 0.062466 | 0.062466 | Yes |

These cutoffs (`0.35`, `0.23`, `0.44`) were chosen while looking at the historical data. They are descriptive splits, not preregistered gates. The document provides no subgroup confidence intervals or joint adjustment.

## 5. Simultaneous confounding and statistical limitations

I examined whether the two Holm-significant associations are explained by measured confounders acting together. These analyses are exploratory and do not change any prediction model.

### Joint adjustment (OLS with HC3 robust standard errors)

**Unique Trenches wins vs mean absolute pressure feature**

- Unadjusted difference: **+0.277054** (95% CI +0.127607 to +0.426500, p = 0.000292).
- Adjusted for division, spread category (<=3, >3–7, >7), absolute QB EPA, absolute OL sack rate, market change and season: **+0.295355** (95% CI +0.151375 to +0.439335, p = 0.000062).
- The measured covariates do not explain away the pressure difference in this linear model; the adjusted estimate is slightly larger. Absolute OL sack feature is also strongly associated with pressure (coefficient +0.354412, p = 0.000527), and absolute pressure correlates with absolute OL at +0.136 and unique Trenches win at +0.203.

**Spread <=3 vs >3 unique Path win rate**

- Unadjusted difference: **+0.042559** (95% CI +0.009635 to +0.075484, p = 0.011365).
- Adjusted for division, absolute QB EPA, absolute OL sack rate, market change, absolute pressure and season: **+0.040845** (95% CI +0.007998 to +0.073693, p = 0.014875).
- The difference attenuates slightly but remains positive after joint adjustment; market change (p = 0.006687), absolute pressure (p = 0.027070) and season 2025 (p = 0.020184) are also associated with unique Path wins.

### Outcome composition and comparator dependence

Unique-win and shared-loss groups are defined from the same outcomes. Their composition differs:

| Outcome profile | n | Mean absolute pressure | Spread <=3 rate | Division rate |
|---|---:|---:|---:|---:|
| Unique Trenches wins | 62 | 0.696745 | 0.354839 | 0.354839 |
| Unique Path wins | 29 | 0.348058 | 0.620690 | 0.241379 |
| Unique other wins | 14 | 0.572150 | 0.285714 | 0.142857 |
| All five win | 232 | 0.392715 | 0.314655 | 0.288793 |
| Shared losses | 217 | 0.424483 | 0.364055 | 0.405530 |
| Mixed 2–4 wins | 178 | 0.448688 | 0.421348 | 0.348315 |

The unique Trenches pressure difference is +0.304029 versus all-wins games, +0.245719 versus non-shared-loss games and +0.124595 versus the 14 unique-other wins. The Path small-spread difference is +0.054485 excluding all-wins games and +0.059694 excluding shared losses, compared with +0.042559 overall. The reported effects therefore depend on the comparator definition. These are descriptive contrasts, not causal effects.

### Sensitivity and limitations

- Leave-one-week-out: C1–C4 and C6–C7 keep their signs in every one of the 50 leave-one-week-out samples. C3 ranges 0.234473 to 0.301547 and C4 ranges 0.036893 to 0.048270; no single week drives them. C5 is effectively zero (-0.000060) and changes sign when weeks are dropped (range -0.005668 to +0.005076), consistent with no meaningful signal.
- **Selection of comparisons:** the seven comparisons, the five-model set, the unique-win/shared-loss outcomes and all strata were chosen with knowledge of these historical results. Holm adjustment covers only these seven selected comparisons, not the larger ATS 1–3 search history, prior model development or exploratory cutoffs.
- **Outcome-defined groups:** shared losses, unique Trenches wins and unique Path wins are conditions on the outcome. They invite selection artefacts and are especially sensitive to comparator choice.
- **Small samples:** only 62 unique Trenches wins and 29 unique Path wins; several strata have single-digit unique-win counts. The smallest-path stratum has 2 and 9 events in the big-spread groups. Estimates are unstable.
- **Bootstrap design:** week blocks are treated as resampling units within season; the 50 week blocks are finite, the p-value has minimum resolution 0.000200 and the percentile interval is not bias-corrected. Team dependence, shared opponents and common weekly shocks are not modeled.
- **Feature timing:** team and QB rates are event-time prior-game rolling means from nflverse files retrieved after the historical seasons; they are not archived pregame publication snapshots. Market values are nflverse consensus Git-commit proxies, not verified executable book opening/closing prices. Weather and official injury availability are not included.
- **No confirmatory claim:** the document itself says "Not independent implementation or confirmatory inference." The two Holm p-values below 0.05 (C3 and C4) are hypothesis-generating only. No tuning, promotion or bet is supported.

## 6. Weeks 17 and 18 prospective observation protocol review

**Calendar and cutoff check:** using the locked 2026 season start rule, Wednesday 11:00 America/New_York cutoffs are:

- Week 16: `2026-12-23T11:00:00-05:00` / `2026-12-23T16:00:00Z`
- Week 17: `2026-12-30T11:00:00-05:00` / `2026-12-30T16:00:00Z`
- Week 18: `2027-01-06T11:00:00-05:00` / `2027-01-06T16:00:00Z`

The document's dates (Dec 30 2026 and Jan 6 2027) match. It correctly states that January 2027 calendar games belong to the 2026 season and that the 2027 season blind protocol is unchanged.

**Safeguards present and verified:** all 28 protocol requirement checks pass. The plan requires capture timestamp, source commit, frozen line/prices, all five full/select decisions, pressure feature and missingness; marks missing data and never backfills it as prospective; grades after finals with frozen lines; excludes pushes and incomplete full predictions; retains coverage and missing counts; reports per-week and combined results; uses Wilson intervals for rates; states no confirmatory significance claim for at most 32 games; defines empty groups as undefined; reports original full/select records separately; prohibits tuning, promotion or betting; preserves the 2027 protocol, Week 16 frozen records and five schedules.

**Gaps and discrepancies (document/protocol, not numeric):**

1. The document never explicitly names the five models as a set. The five-model composition above is inferred from the reported counts and source archives. The protocol's phrase "all five full/select decisions" is therefore ambiguous without that inferred context.
2. At commit `de1c773`, the only tracked file under `research/spreads/ats38_football_validation/` is the document. ATS 3.2/3.3 model code, feature builders, decisions and features are absent from this tree and live at external commits `ed7519c`/`939f424`. There is no capture/collector script, no frozen-output file schema, no concrete capture command and no pinned commit/hash for the five Week 17/18 frozen model output files.
3. The pressure feature formula is summarized in the document, but the 16-game rolling-window implementation is external in `research/spreads/ats32/build_features.py` at `ed7519c`.
4. No actual Week 17/18 prospective capture exists yet. This is expected because the cutoff dates are in the future, but operational readiness is not demonstrated. No Week 16 frozen artifact is present in the `de1c773` tree; the separate ATS 3.7 Week 16 live branch remains at commit `28c007ac5ae9c0fb5e901fb0074e9e961581b441` and was not modified.

## 7. Preservation checks

- No existing tracked file at `de1c773` was modified. All audit artifacts are new files under `audit/ats38_independent_football_audit/`.
- `research/spreads/ats31/protocol_2027.md` SHA-256: `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26` (unchanged).
- `data/nfl-schedule.json` SHA-256: `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- All five existing scheduled ForecastEdge workflows match their locked hashes:
  - `forecastedge-prospective.yml` `3aaeaa93…4bda`
  - `forecastedge-health.yml` `9c433591…b5ce`
  - `forecastedge-schedule.yml` `ceb3d4bc…d92`
  - `forecastedge-draft.yml` `61b8f09c…8f13`
  - `forecastedge-scoreboard.yml` `2dab1f49…22b4`
- ATS 3.1 model file SHA-256 `7584c0f7…ca90` and ATS 3.0 model file SHA-256 `130bac04…4c6d` are unchanged.
- Source archives contain no 2027 rows (inputs, scores, features33 and decisions all checked).
- All decision records retain status `NO BET`; no model, threshold, frozen prediction or schedule was changed. The 2027 blind validation period is preserved.

## 8. Artifacts and reproduction

All paths are relative to the repository root:

- `audit/ats38_independent_football_audit/independent_football_audit.py` — independent audit script.
- `audit/ats38_independent_football_audit/AUDIT_REPORT.md` — this report.
- `audit/ats38_independent_football_audit/results/matched_games.csv` — 732 reconstructed matched games.
- `audit/ats38_independent_football_audit/results/comparisons.csv` and `.json` — seven comparisons, CIs, raw/Holm p-values and document comparisons.
- `audit/ats38_independent_football_audit/results/bootstrap_draws_seed3802.csv` — actual 10,000 bootstrap draws for all seven comparisons.
- `audit/ats38_independent_football_audit/results/stratified_checks.csv` and `.json` — all stratified descriptive checks.
- `audit/ats38_independent_football_audit/results/confounding_results.json` — joint adjustment, correlations, outcome profiles and comparator sensitivity.
- `audit/ats38_independent_football_audit/results/leave_one_week_out.json` — leave-one-week-out sensitivity.
- `audit/ats38_independent_football_audit/results/protocol_review.json` — Weeks 17/18 protocol checks and gaps.
- `audit/ats38_independent_football_audit/results/discrepancies.json` — numeric discrepancies (none) and protocol/document gaps.
- `audit/ats38_independent_football_audit/results/verification_summary.json` — 14/14 checks and GO/NO-GO findings.
- `audit/ats38_independent_football_audit/evidence/source_archive_manifest.json` — pinned archive commits, paths and hashes.
- `audit/ats38_independent_football_audit/logs/` — execution logs, exit code and UTC timestamps.
- `audit/ats38_independent_football_audit/SHA256SUMS.txt` — checksum manifest for audit artifacts.

Reproduction from repo root with the project virtual environment:

```text
venv/bin/python audit/ats38_independent_football_audit/independent_football_audit.py
```

The script reads the archives at `ed7519c`, `939f424`, `ecc6e84` and `b2328c` from Git objects, so those commits must exist in the local clone. Research only. NO BET.
