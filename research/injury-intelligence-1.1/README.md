# ForecastEdge NFL Injury Intelligence 1.1

Research only. **NO BET.** No production deployment.
This package is on isolated branch `research/nfl-injury-intelligence-1.1`, based on
commit `b5897ee21cb6bea4f7282cdafcd5ea0dc09c2784`.

It adds an authentic 2023–2026 quarterback dataset, a cross-team quarterback
adjustment with small-sample protection, a chronological walk-forward backtest
against the existing C-QB formula, verified pre-freeze Lawrence-versus-Ewers
scenarios, and timestamped injury triage integrated into the actual Week 15
staging and B-FO inputs.

Official Model B, frozen predictions, KILLA B, and NO BET are preserved.
No production state is changed.

## Quick offline checks

Run from the repository root (or extracted ZIP root):

```bash
python3 research/injury-intelligence-1.1/run_offline.py
```

Expected: 14 tests pass, no network access needed.

Re-run the regression and integration offline:

```bash
python3 research/injury-intelligence-1.1/scripts/run_regression.py
python3 research/injury-intelligence-1.1/scripts/integrate_inputs.py
```

Re-run the full existing repository test suite:

```bash
python3 -m unittest discover -s tests -v
```

Online-only acquisition reproduction (not required for offline tests):

```bash
python3 research/injury-intelligence-1.1/scripts/acquire_data.py
python3 research/injury-intelligence-1.1/scripts/acquire_evidence.py
```

## Layout

- `scripts/acquire_data.py` — downloads the 17 free nflverse public files.
- `scripts/build_dataset.py` — builds the 2023–2026 QB and team-game datasets with pre-kickoff features.
- `scripts/acquire_evidence.py` — fetches official Jaguars and Texans pages and records timestamps.
- `scripts/qb_adjustment.py` — stdlib OLS, cross-team adjustment, small-sample shrinkage, and exact C-QB comparator.
- `scripts/run_regression.py` — chronological walk-forward backtest, final fit, and Lawrence/Ewers scenarios.
- `scripts/injury_triage.py` — fail-closed timestamped triage; exact cutoff rejection.
- `scripts/integrate_inputs.py` — adds triage to actual staging and B-FO Week 15 inputs without changing picks.
- `data/` — authentic processed data, source manifest, official evidence, and dataset manifest.
- `inputs/` — original and integrated staging/B-FO Week 15 snapshots with hashes.
- `logs/` — actual execution logs, regression results, coefficients, scenarios, and test results.
- `tests/test_injury_intelligence_1_1.py` — 14 offline regression tests.
- `REPORT.md` — methods, results, limitations, and preserved-state checks.

## Small-sample and leakage controls

- All QB features use only QB game rows with kickoff strictly before the target kickoff.
- League means and opponent defense use only prior rows/games.
- Passing EPA shrinks with 100 prior dropbacks; rushing EPA with 40 prior carries; sack rate with 100 prior dropbacks.
- A QB change needs at least 24 prior dropbacks for both baseline and replacement.
- Each team adjustment is capped at ±3.0 points.
- Final scenarios use only games strictly before `2026-12-16T16:00:00Z` (Wednesday 11:00 America/New_York).

## Warning

The new adjustment is experimental, observational, and uncalibrated for betting.
All outputs remain RESEARCH_ONLY and NO BET. Do not promote to production.
