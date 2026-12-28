# ForecastEdge Rivalry & Coaching 1.0 — research report (2026-12-28)

**GO for fixed prospective observation; NO-GO for model integration or wagering.** No production, schedules, frozen predictions or historical records changed. No paid services. 2027 season sealed. No autonomous activation. Local preregistration commit `1147fd788664df4b91919dab8da978c97df03a56` preceded evaluation; the remote protocol commit reproduces the same two files. Historical evaluation is exploratory and retrospectively reconstructed, not a timestamp-certified prospective test.

## Existing-code inspection
- Main `aafe7567dd873fc43c47e928c7b0aaad47f910c8`: `scripts/nfl_four_model_head_to_head.py` and `model_c_engine.py` establish Model B (current-season mean score margin difference +1.5; home fallback before two games per team); no predictive divisional/coach H2H in inspected core scripts. QB adjustments already exist separately in C-QB. Existing KILLA B manual overrides are not replayed as a model.
- Pareto `82b2d82a8e5b9cf09268af05f9bee567f5175941`: `research/pareto2/run.py` has opponent-strength and matchup/rest logic; its head-to-head exclusion is not rivalry modeling. `research/pareto3/study.py` has trend/trench/signal challengers, not coaching H2H. Matched ledger Select is the baseline, not a claim about live Select or production Pareto.
- ATS `59f5b0768f9abc79d5ad7b63ad4beb0230dade4d`: divisional flag already collected by upstream `ats3/verify_sources.py` and `ats31/build_data.py`; no duplicate ingest needed. Locked ATS feature blocks retained; no coaching replacement. Legacy ATS 3.1 archived full comparisons are distinct from supplemental locked-model fixture evaluation. Path separate throughout.

## Data and reproduction
Source: https://nflreadr.nflverse.com/articles/dictionary_schedules.html (1999 onward). The downloaded public data has 7,548 rows including playoffs and upcoming games; 7,191 completed regular-season rows through Dec 22, 2026 are eligible for history/replay. 2026 evaluation stops after Week 15. No target-game realized coach/QB enters features; the coach/QB proxy comes from the most recent completed game at time of freeze. Divisional status is the known scheduled matchup. League realignments are represented by source flag; OAK/LV, SD/LAC, STL/LA grouped by franchise. Past years filtered by season >= target season minus 5 (inclusive). No timestamp-certified pregame injury/roster/coach announcements; RC4 team form is only a roster-strength proxy. No coordinator analysis.

```
curl -L -o games.csv https://raw.githubusercontent.com/nflverse/nfldata/2880f8e04ba1bdf55eeb57b70c4fb85f73a0eff7/data/games.csv
git show 82b2d82a8e5b9cf09268af05f9bee567f5175941:research/pareto2/output/ledger.csv > pareto.csv
git show 59f5b0768f9abc79d5ad7b63ad4beb0230dade4d:research/spreads/ats31/decisions.csv > ats.csv
git show 59f5b0768f9abc79d5ad7b63ad4beb0230dade4d:research/spreads/ats39/data/historical_week17_18_fixture.json > fixture.json
python research/rivalry_coaching/test_run.py
python research/rivalry_coaching/run.py games.csv pareto.csv ats.csv /tmp/rc1
python research/rivalry_coaching/audit.py games.csv /tmp/rc1 pareto.csv fixture.json
```
Requires Python, NumPy and SciPy. Obtain historical refs via `git fetch origin research/pareto32-final-pilot-integration research/ats392-zero-denominator-20261224` if not present locally. Source hashes SHA-256:
- games pinned: `bab30977b5d1925bac649fffbde5a90a164b9e071112a5520c0814917e55b8c4`
- Pareto: `0a8ee33f2a3e743ad92cc155d04c3359d718120c654636b6d780f0533c635383`
- ATS: `87b760f3df9ccaab164b2c6bb8d18a9d2f6dda65782acc200026a9095c2f799e`
- Fixture: `a321689921e480af38196706e40b1f62f13719cf879580403c36fc18fecba7a8`
- full generated predictions.csv: `ff8d2e04ab83e7d64261a7e2aa4716c949ed42df6dbd305038ba6ddb6cff94ff`
The initial master download differed in unrelated bytes from pinned download, but all 7,191 input rows and used columns matched; full rerun outputs matched byte for byte except source digest in results.json. Evaluation game-level rows are included; complete history ledger reproducible locally. No external accounts or API keys required.

## Main result, 2024–2026 evaluation (669 matched decided games with >=2 games per team)
| Model | Correct | Accuracy | Net | Unique wins | Harmful reversals | Raw p |
|---|---:|---:|---:|---:|---:|---:|
| B | 434 | 64.87% | 0 | — | — | — |
| RC1 | 438 | 65.47% | +4 | 11 | 7 | .481 |
| RC2 | 432 | 64.57% | -2 | 9 | 11 | .824 |
| RC3 | 437 | 65.32% | +3 | 17 | 14 | .720 |
| RC4 | 433 | 64.72% | -1 | 15 | 16 | 1.000 |
All Holm-adjusted p=1; all week-block bootstrap CIs include zero. RC1 in 229 division games: 134 to 138 correct, 58.52% to 60.26%; 440 nondivision unchanged. RC1 2024 -4, 2025 +4, 2026 +4. Development 2016–23 RC1 +1/1,833. All-game fallback-inclusive 765 sample: 484 to 488 correct; +0.52 percentage points. RC4 proxy QB pair matched actual starters only 534/669; both coach names matched 669/669 as a posthoc diagnostic in this data. Coach-pair prior history exists for 318/669; division pair history for 229/669. These are historical pool-style picks, not actual standings.

## Pareto and ATS
Select matched 654 records, all Model B margins/picks matched archive to rounding: 432 baseline, RC1 432 (7/7), RC2 429 (7/10), RC3 431 (12/13), RC4 427 (10/15). No benefit.
Legacy ATS 3.1 movement RC1 308/623 to 317/623, RC2 319/623; Path RC1 315/622 to 328/622, not statistically significant. Legacy trenches 74-game pilot; no production or wagering conclusion. Current locked models supplemental 64-game 2024/25 Week 17–18 fixture: 62 decided full per model; RC1 worsens all five including Path. Full and select fixed-coverage results separately in audit.json; no new selections or PASS changes. Historical fixture grades cross-checked across 380 non-PASS archived decisions including pushes. Neither ATS study changes existing algorithms or their NO BET status.

## Verification and disposition
Five unit tests (same-freeze/target result and target coach/QB mutation, early fallback, orientation, divisional gate) passed. Independent audit: 7,191 score margins, 7,191 cutoff/scope checks, 7,191 Model B reproductions, 7,191 actual winners, 28,764 challenger decision checks, 4,428 nondivision invariance checks, 4 paired summaries, 654 archive B/Select matches, 380 locked ATS grades. Full second replay pinned source identical. Audit is a separate implementation of baseline and scoring, not an external human review or full independent feature pipeline. No model promotion: retain RC1 hypothesis unchanged for prospective evaluation only if explicitly authorized; do not optimize thresholds on evaluated period. RC2–4 not recommended for promotion. Keep 2027 blind validation unopened until separate approved protocol.
