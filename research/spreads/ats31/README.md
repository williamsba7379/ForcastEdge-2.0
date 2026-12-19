# ForecastEdge Spreads ATS 3.1

Offline NO BET. Parent 113ddda0088463608289b29a7932f89552bb8ca2.
Methods locked in 50205d9a2c24bddf002ab930d78f055300b1f0dd before scoring.
No 2027 input, scheduler, deployment, odds service or winner-model changes.

## Reproduction

In research/spreads with Python 3.12, NumPy 2.3.5 and SciPy 1.17.0 run

    python -m unittest -v
    python -m ats31.report

Report regenerates metrics.csv, paired.csv and local decisions.csv. The audit
ZIP includes the 18,048 decisions plus raw and extra directories. In an
extracted disposable copy from research/spreads also run

    python -m ats3.verify_sources ../../raw
    python -m ats31.extract ../../extra
    python -m ats31.report
    python -m ats31.audit ../..

Use normal Python with assertions enabled. The audit reconstructs path directly
from archived range files and independently fits SciPy BFGS, without importing
the model or grader. It rechecks the other candidates' directions, outcomes,
returns and marks from reported probabilities. It does not refit every model.

## Evidence and constraints

The 167 new data/games.csv ranges from github.com/nflverse/nfldata are keyed
by commit SHA, UTC timestamp and inclusive line ranges in manifest.csv. Each
cached range in extra starts with that metadata, followed by source rows.
Monday searches end just before 11 Eastern. Sunday windows end before 1 PM
and 4 PM Eastern. No late sample was recovered for 2024 Week 4. Git commit
times show the archived observations, not first publication or tradability.
Four Monday observations lack a complete quote. ATS 3.0's Tuesday and
Wednesday windows and exceptions remain unchanged. Use NFL home margin
required (positive home favorite), signed price and normalized implied price.
The Monday sample is not necessarily opening. All fits use earlier seasons.
Listed QB IDs indicate changes, not medical availability or confirmed starts.

Grading only uses late observations for a Sunday spread comparison. A second
schedule check after lock removed two proxy marks (2024_16_NE_BUF and
2026_09_LV_SF) whose final schedule differed. All 18,048 prediction, grade
and return records were identical before and after this change. 542 marks
remain. No true book close or price-adjusted CLV. The 130 selective path marks
averaged +0.019 points, 43 better, 50 flat and 37 worse.

No historical sack/dropback file with independently proven pre-freeze versions
was verified. The prior research supplied assumed completion times. The
nflverse team-stat releases examined were regenerated after the study weeks.
See https://github.com/nflverse/nflverse-data/releases/expanded_assets/stats_team
and https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html.
No dated full injury panel or complete run-by-run weather sample with
publication proof. Open-Meteo previous runs offer leads, but a lead time
alone does not prove dissemination before the deadline. See
https://open-meteo.com/en/docs/previous-runs-api. No actual weather used.
The limited published leader lists and dates are detailed in protocol.md.
These pilots test list membership only. Their narrow historical coverage and
mutable article sources make them unsuitable for promotion.

## Decision

Retain movement as a benchmark. Advance path for independent review only.
On the same 748 games the full Brier changed from .249046 to .248298.
The within-season week bootstrap interval for the difference includes zero.
Selective path 104-63-2 with 583 passes across the complete 752-game slate.
The 103 shared picks were identical. The 66 additions went 42-23-1, the 20
omissions 8-12. The gain is selection, not changed sides. Weekly paired
resampling (20,000, seed 310) produced a 95% net improvement range of
+5.14 to +35.62 units. This does not adjust for prior exploration, persistent
team dependence, multiple comparisons or unobserved execution costs.
The full path lost 21.895 units. No live advantage established.

Metrics use ATS 3 methodology and Wilson intervals. Overall rates use
decided picks, coverage uses 752, ROI includes refunded pushes in stakes.
Model-specific paired subsets distinguish common eligibility from games both
selected. Side, handicap and confidence splits condition on selections.
The two movement rows in its self-comparison are identical by design.

## Audit repairs and reproducible data pipeline

Added on isolated research branch `audit/ats31-independent` from commit
eaa1af2; original benchmark files and metrics remain unchanged.

- `python -m ats31.build_data <nfldata-clone>` rebuilds manifest.csv,
monday.csv and pregame.csv byte-for-byte from nflverse/nfldata commits.
It checks 167 selected commits (Monday 11:00 ET, Sunday 13:00 ET and
16:00 ET cutoffs), ancestry of pinned final 51cb580, inclusive ranges,
ATS 3.0 inherited source fields/cutoffs/scores (136 sources, 8317 prior
score checks), 1024 Monday rows, 542 Sunday/near-kick proxy marks, and the
2024_04_late missing-window candidate. Optional `--out DIR` writes the
three CSVs; `--cache DIR` writes raw/ and extra/ caches for
`ats3.verify_sources`, `ats31.extract` and `ats31.audit`.
- `python -m ats31.repairs --out DIR` corrects stale rest from actual
scheduled dates (18 games / 29 team-game pairs changed; Week 1 = 7) and
documents listed-QB repair (31 games in 2023_06 and 2024_15 lack QB IDs in
both Monday and Wednesday snapshots; 39 games differ between Monday and
Wednesday; continuity keeps the last listed ID across missing weeks).
Locked CSVs are never overwritten.
- `ats31.evidence` is the evidence-gated replacement for fixed team-list
pilots: it accepts only feature files with captured_at at or before the
freeze, source URI and content SHA256; it fails closed without verified
evidence. The legacy RUSH/PASS/RUN lists remain only for reproducing the
locked benchmark. No verified historical disruption, OL, official QB
availability or weather forecast archive was found; those adapters return
no values rather than invented signals.
- `protocol_2027.md` locks the 2027 prospective primary test (paired full
Brier, Path minus Movement) and secondary gate before any 2027 outcome is
accessed. No 2027 input is present. NO BET remains.
