# ForecastEdge Spreads · ATS 2.0

Offline research only. NO BET. Parent b341c7f2a06af024c5b28d957738a77e057abe4e.
Run in research/spreads with the ATS 1.0 Python and NumPy environment.

    python -m unittest -v
    python -m ats2.report
    python -m ats2.quotes event.json decision.json

The report replaces only ats2/results.csv and ats2/calibration.csv. The last
command is optional and writes a new file exclusively. No feed, scheduling,
production reads or changes to winner models. A and B are supplied margins.

## Decision and evidence

Keep the original prior-season fit and strict home score above .55 or below
.45 for away. The challenger also requires the selected side's conditional
score to exceed its American odds break-even probability. No threshold tuning.
The score is uncalibrated. A qualifying side is a research observation.

2023 seeds training. The 654 retrospective tests from 2024 through 2026 Week 14
reuse ATS 1.0's snapshot and exclusions. Historical quote times are unknown.
The 137 selections match ATS 1.0 exactly, so replay.csv's ATS selective rows
also identify every challenger selection. No incremental gain. On those games
the challenger and B margin both won 19, both lost 13 and pushed once.
The challenger alone won 59 and B alone won 45. Home selections went 63–40
and away 15–18 excluding pushes. Keep these exploratory splits for monitoring.

Results show descriptive 95% Wilson intervals on decisions assuming independence.
They omit pushes and passes and do not account for shared teams or prior research.
Units use one hypothetical unit at risk and archived prices. Numbered units
columns regrade fixed sides at flat negative prices without rerunning selection.
Key means exactly 3 or 7 in absolute value. Calibration measures home cover
on non-push games across the full slate. Brier .25046 versus .25 for constant
50% gives no overall improvement. The selected sample interval includes the
52.38% break-even rate at -110. Keep rules fixed for fresh evidence.

## Offline capture example (synthetic)

    {
      "game":"2026_15_AA_BB", "freeze":"2026-12-16T11:00-05:00",
      "kickoff":"2026-12-20T18:00Z", "features_at":"2026-12-16T15:00Z",
      "A_margin":3, "B_margin":3,
      "quotes":[
        {"game":"2026_15_AA_BB","source":"example","captured_at":"2026-12-15T15:00Z",
         "home_handicap":-3,"home_price":-110,"away_price":-110}
      ]
    }

Use one source per series. Supply the declared freeze, actual capture times,
and both prices for the same handicap. Latest unique quote at or before
freeze wins. Missing inputs, late features, ambiguous latest quotes and
incomplete selected prices produce PASS. Preserve each observation under
a new path. The input retains opening and later quotes separately. Record
a later snapshot separately if quotes change. File exclusivity prevents
overwriting that path only. Caller timestamps are trusted, with no proof of
capture, freshness guarantee or independent schedule verification. Use the
pinned history for 2026. Refresh completed prior seasons before later years.
