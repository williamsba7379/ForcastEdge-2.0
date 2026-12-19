> Pareto 3.0 maintenance note (19 Dec 2026). The original 19 tests now include one additional QB test for 20 total. The old ZIP had 42 file checksums, not 42 tests. The rebuild pins scheduled kickoff from raw/qb.csv and requires stats_asof <= published <= captured < freeze with timezone-aware datetimes and nonblank evidence. Historical output hashes are unchanged. See ../pareto3/README.md for the current audit.

# ForecastEdge NFL Pareto 2.0 | Buffy verification brief

Research only · 19 December 2026 · NO BET

**Decision.** Retain B and KILLA B. Keep Select in shadow evaluation. No production change is justified. Weighted E trails Select across the paired replay. The data cannot certify an injury-aware model. The external audit is pending.

## Reproduction

Use a disposable copy of the verification branch or extract the supplied ZIP. Python 3.11+ and the standard library suffice. From research/pareto2 run

```sh
python verify.py
python run.py
python -m unittest -v test_research verify
```

The first command checks the shipped outputs. The second regenerates only the four output files in this research directory. Verify checksums from the ZIP root using `sha256sum -c SHA256SUMS` before and after. No credentials, live service, repository write, CI, migrations, alerts, schedule changes or payments are required.

## Reconcile the ledger

894 distinct non-tied games across 2023–26, Weeks 3 onward through Week 14 of 2026. From 1,024 completed games, 128 lacked two prior games per team and two were ties. The test includes 240, 239 and 175 games in 2024, 2025 and 2026. The initial 240 games in 2023 are training only for fitted E. One means home, zero away. IDs end in away_home. Margins are home minus away. The B family comes from archived Wednesday research rows. These are historical replays without proof of live delivery. 

| Winner method | Correct out of 654 | 2026 correct / 175 | Difference vs B | Difference vs Select |
|---|---:|---:|---:|---:|
| A |419|111|−5|−13|
| B |424|115|0|−8|
| C |419|111|−5|−13|
| C-QB fallback |419|111|−5|−13|
| E Equal |419|111|−5|−13|
| E Weighted |428|119|+4|−4|
| B-FO |425|119|+1|−7|
| B-SO |423|117|−1|−9|
| B-FO Select |432|119|+8|0|
| E proposed fixed |425|116|+1|−7|
| Refit selector |430|117|+6|−2|
| Refit selector and E |426|117|+2|−6|

In output/metrics.json each method reports [wins, games, vs B, vs Select]. Each comparison is [wins gained, wins lost, net change, two-sided exact paired p]. All tests are exploratory, uncorrected and subject to correlations across games. Select vs B was 19 gains and 11 losses (p=.20049). Weighted E vs Select was 3 gains and 7 losses (p=.34375). For the fixed Select comparison, the under-one-point group went from 29 to 33 wins in 51 games and the 1 to under 3 group from 62 to 66 in 110. Larger margins were unchanged.

## What the 80/20 hypothesis missed

All available nine-model splits are in disagreements.csv. Of 103 splits, 45 are below one point and another 46 below three. The 60 B/FO differences include 40 Select changes (25 helpful, 15 harmful). Splits and errors have different distributions. The shared.csv file holds every loss common to B/FO/SO. Select always agrees on these. There were 19/80 under one, 56/150 from one to under three, 83/234 from three to under seven and 137/430 at seven or more. The largest group also has the most games. Across 2026 alone those counts were 3/10, 8/25, 14/57 and 29/83. A rescued only 19 of 295 historical common losses and two of 54 this season. Of the 295, 102 ended within three points, 84 by four to eight and 109 by more. These are descriptive tags, not causal diagnoses. No injury attribution without evidence.

## Controls and challenges

* Assign history at kickoff plus 195 minutes before each Wednesday freeze. That is an availability assumption, not a capture receipt. A uses 70% season scoring differential plus 30% last three, plus 1.5 home. C rounds that edge to two decimals without unsupported overrides. B uses archived rounded team differentials. C-QB allows only reviewed official game/team-specific starter evidence before freeze, same-team attempts at least 80 each, 0.35 times AYA difference capped at three points per team. Source review is a human input. No verified starters cleared the gate. All C-QB picks use C. Equal E votes A/B/C/C-QB with A breaking ties. Identical picks do not establish independent model strength.
* Proposed E votes Select/B/C-QB/FO/A at 40/25/20/10/5, ties to B. Weighted E searches 1,001 nonnegative ten-point partitions plus the proposal, maximizing prior-season wins, then minimizing squared distance to the proposal. Equal scores retain first enumeration. Each year trains on all earlier years only. Weights were 40/25/20/10/5 for 2024 and 40/20/20/20/0 for 2025 and 2026. In 2026 fitted E repeated every Select pick.
* Fixed Select requires a directional matchup contribution of at least 1.5 points and neutral or supporting rest. This cutoff was already researched on historical data. NestedSelect reselects minimum from 0, .5, 1, 1.5, 1.8, 2 and rest requirement before each season. It chose 1.8 with rest each time. NestedE refits the ensemble using this alternative. The existing underlying FO/SO predictions and model design were available before this analysis. The replay isolates chronological fitting, not a prospective blind trial.
* Match and Rest separately remove the other condition. Protection and Disruption use prior offensive sacks allowed or opponent sacks generated per dropback, shrunk by six sacks over 100 prior dropbacks. These are proxies, not line injuries. Each blocks a Select change if the opposing rate gap exceeds one percentage point. Pressure combines both. PressureEdge independently shifts close B margins by 0.15 points per rate point, capped at one. Weather adds 0.1 to the matchup threshold per archived outdoor penalty point on disagreements. Only 12 FO disagreements have positive penalties. Weather changed no test selections. Combined adds Pressure to Weather. Schedule adjusts B for prior opponents' point differentials excluding head-to-head, with four neutral games. WideSchedule applies it at three or more and Select elsewhere. Neither schedule test changed a single 7+ pick. No new challenger beat fixed Select over 654.
* Do not use actual starters, final scores, split tags, future reports or missing-as-healthy assumptions as predictors. Signals contain 828 recent QB1 depth-chart observations and five same-week team report flags, chosen by latest eligible timestamp per team/type. A team flag is not necessarily about the starter. No 2025–26 injury-report rows in this source have usable timestamps. No verified lineman-status feed or full weather cache was available.

## Provenance and external review

Original branch parent b2160ac49ec411ee204dad0166d7353f153b2c5e in williamsba7379/ForcastEdge-2.0. Replay sources under research/selective-cohort-2.1/rows/wednesday_1100et and research/causal-factor-attribution-2.3/rows are included in the ZIP. Source scoring formulas are in scripts/nfl_four_model_head_to_head.py and scripts/model_c_engine.py on that parent.

Optional rebuild using `python prepare.py ../../raw` in the ZIP. Raw history.json is inputs/history.json from four-model-review.tar.gz in GitHub artifact 16311205768. Files 5.csv through 8.csv are the decompressed graded score chunks from parent research/model-b-first-order-1/package/research-2.0 archives 05–08. Only final scores are imported from them. The shared score entries matched. qb.csv and evidence.csv are qb_game_level_2023_2026.csv and starter_evidence_2023_2026.csv from research/injury-intelligence-1.1/data at 18a013a3eac0b1cf87f32ccdebf817a5504e716c with transfer line endings normalized. The ZIP contains the required local extracts. No outside access is needed.

**For Buffy** Independently rebuild form and signals. Recalculate votes from sources before inspecting metrics. Check denominators, signs, Wednesday cutoffs, assumed completion times, tie rules, prior-only weights and inherited calibration risks. Challenge every changed selection and every shared-loss group. Report discrepancies by game ID, source and severity. Separate software reproducibility from predictive validity. Stop before any live action.
