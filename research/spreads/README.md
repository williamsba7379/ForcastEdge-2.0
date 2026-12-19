# ForecastEdge Spreads | ATS 1.0

Isolated offline research. NO BET. No writes to straight-up predictions, KILLA B, schedulers, services or production. The existing straight-up system remains authoritative for winner picks.

## Reproduce

In research/spreads use Python 3.11+ and NumPy (tested with Python 3.12 and NumPy 2.3.5).

    python spread.py
    python -m unittest -v

The run overwrites only replay.csv and summary.csv in this directory. HOME and AWAY indicate the side against the home handicap or its negative respectively. A negative home handicap means the home team gives points. A push returns the stake. PASS means no prediction. The direct_score column is the direct classifier output for that game, including when displayed next to a baseline result. It has not been independently calibrated.

## Design

B margin compares projected home margin with the number required by the market. ATS direct is a separate ridge logistic regression for home cover conditional on no push. It uses the gap between B and market, A minus B for recent form, and the signed handicap, with fixed scales and penalty 10. No betting prices or results enter predictions. ATS selective uses the same scores and passes from .45 to .55 inclusive. Both use only prior seasons for fitting. No threshold search. Prices grade the selected side with one hypothetical unit at risk.

The 2023 season seeds training. Each subsequent season through Week 14 of 2026 is held out in turn with expanding history. This is a retrospective exploratory comparison. Outcomes had been seen in previous winner research. The historical line is not proven available Wednesday. No causal or profitability claim. Missing early-season games and two outright ties excluded by the source cohort remain excluded. Straight-up ties can cover a spread and should be eligible in future ATS collection.

## Baselines and decision

Across 654 games B margin went 340–302–10 with 2 passes. The classifier on every game went 324–320–10. On the 137 selective games it went 78–58–1 versus B margin 64–72–1. In 2026 only 18 games qualified (9–8–1). Research only. Keep the method fixed for new games before evaluating changes. Collect timestamped lines and prices for both teams, preserve opening and later quotes separately, and record missing data as PASS. Check calibration, by-season stability, favorites vs underdogs, key spreads, price sensitivity and paired comparisons on the same games. No scheduled or live feed is enabled.

## Data

history.csv is a compact snapshot. Optional rebuild via python build.py <path-to-NFL-ATS-Game-Log.csv> <path-to-games.csv>. The first file is the prior ForecastEdge ATS export from Pareto 2.0. Market data is nflverse/nfldata data/games.csv at 51cb580ea7888f020599b8ff0b3d197c524e7e7d. Inputs are joined on game ID with team and score checks. The frozen feature set and labels are separate columns. Do not use final_margin in live inference.
