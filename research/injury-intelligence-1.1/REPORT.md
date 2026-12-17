# ForecastEdge NFL Injury Intelligence 1.1 — Report

Date: 2026-12-17. Base commit: `b5897ee21cb6bea4f7282cdafcd5ea0dc09c2784`.
Branch: `research/nfl-injury-intelligence-1.1`.
Research only. **NO BET.** No production deployment.

## 1. Authentic free-source data

Seventeen free nflverse public release files were acquired (71,700,270 bytes),
with URLs, bytes, and SHA-256 recorded in `data/sources_manifest.json`.
No paid service or credential was used.

Processed outputs (`data/`):

- `qb_game_level_2023_2026.csv` — 2,480 QB game rows across 2023–2026 regular seasons.
  Includes passing attempts/yards/TDs/interceptions/EPA, sacks and sack yards,
  carries/rushing yards/TDs/EPA, opponent, team, player ID, and source URL.
- `team_game_level_2023_2026.csv` — 2,048 team-game rows from 1,024 completed games.
  Includes pre-kickoff team scoring strength, opponent defensive strength,
  opponent pass defense, prior-season team changes, cross-team shrunk QB features,
  baseline starter, listed starter, and exact C-QB comparison fields.
- `starter_evidence_2023_2026.csv` — 39,354 rows: timestamped nflverse depth charts
  for 2025–2026 (36,497 QB1/QB2 rows), timestamped 2023–2024 injury reports (398 rows),
  and actual game starters for all four seasons.
- `qb_team_changes_2023_2026.csv` — 197 player-season team-change rows.
- `week15_official_evidence.json` — verified official pre-freeze and rejected post-freeze evidence.

2026 completed games cover Weeks 1–14 only (208 games); Week 15 is not in the
regression or backtest data.

## 2. Cross-team QB adjustment

The new research adjustment estimates team points from a chronological OLS model:

- Context: team prior scoring strength, opponent prior points allowed strength,
  opponent pass defense EPA allowed, home field.
- Cross-team QB features (all prior teams for the QB, strictly pre-kickoff):
  shrunk passing EPA per dropback, shrunk rushing EPA per carry, shrunk sack rate,
  team-change flag, and a pass-quality × team-change interaction.
- Shrinkage: 100 dropbacks for passing EPA, 40 carries for rushing EPA, 100 dropbacks
  for sack rate toward prior league means.
- Eligibility: QB starter must differ from the team's baseline starter and both QBs
  need at least 24 prior dropbacks.
- Safety: adjustment is the replacement-minus-baseline predicted team-points
  difference, capped at ±3.0 points per team.
- Existing C-QB comparator remains exact: same-team prior AYA difference × 0.35,
  at least 80 same-team attempts for both QBs, capped at ±3.0 points.

Final fit before the freeze (`logs/04_regression_coefficients.json`, 2,048 team-game rows):

| Term | Coefficient | Std. error | t |
|---|---:|---:|---:|
| intercept | 21.0288 | 1.0698 | 19.66 |
| team_off_points_rel | 0.1845 | 0.0717 | 2.57 |
| opp_def_points_rel | 0.4167 | 0.0993 | 4.20 |
| opp_def_pass_epa_rel | -3.7524 | 5.7960 | -0.65 |
| home | 1.9122 | 0.4194 | 4.56 |
| starter_pass_epa_shrunk | 24.7717 | 3.6672 | 6.75 |
| starter_rush_epa_shrunk | 2.0291 | 1.6130 | 1.26 |
| starter_sack_rate_shrunk | 1.9609 | 14.6640 | 0.13 |
| starter_team_changed | -0.6679 | 0.6244 | -1.07 |
| starter_pass_epa_x_changed | -10.8981 | 10.0397 | -1.09 |

In-sample R² = 0.0940, RMSE = 9.4619 team points. Most non-passing coefficients
have wide standard errors; they are reported as observed, not claimed as proven.

## 3. Chronological walk-forward backtest

Every prediction for 2024 Week 1 through 2026 Week 14 was made from a model fit
only on completed team-games strictly before that target week's first kickoff.
Out-of-sample team-games: 1,504.

QB-change events (listed starter differs from the previous game/prior-season
baseline starter): 203. New model eligible: 173 (85.22%). Existing C-QB eligible:
82 (40.39%). Common eligible: 82.

Metrics on team points (`logs/03_backtest_results.json`):

| Slice | Method | n | MAE | RMSE |
|---|---|---:|---:|---:|
| All QB-change events | Base context | 203 | 8.2759 | 10.0556 |
| All QB-change events | Existing C-QB | 203 | 8.2452 | 10.0108 |
| All QB-change events | New cross-team | 203 | 8.1845 | 9.8825 |
| New-model eligible events | Base context | 173 | 8.4951 | 10.2074 |
| New-model eligible events | Existing C-QB | 173 | 8.4590 | 10.1556 |
| New-model eligible events | New cross-team | 173 | 8.3879 | 10.0071 |
| Common eligible events | Base context | 82 | 8.1852 | 9.6710 |
| Common eligible events | Existing C-QB | 82 | 8.1090 | 9.5553 |
| Common eligible events | New cross-team | 82 | 7.9456 | 9.5092 |

The new model improves MAE and RMSE in all three slices, with its largest
practical advantage being coverage of cross-team backup QBs. The gain on the
common subset is modest (0.16 MAE points). These are observational results,
not a betting edge or calibrated probability.

## 4. Verified pre-freeze Lawrence-versus-Ewers scenarios

Freeze: `2026-12-16T16:00:00Z` (Wednesday 11:00 America/New_York).
Game: `2026_15_JAX_HOU`, kickoff `2026-12-20T18:00:00Z`.

Verified pre-freeze evidence:

- Official Jaguars article, published `2026-12-16T14:53:26.153Z` (before freeze):
  Trevor Lawrence entered concussion protocol; backup Quinn Ewers will start if
  Lawrence cannot play. The article confirms no starter.
- nflverse depth chart snapshot `2026-12-16T07:01:10Z`: JAX lists Lawrence QB1
  and Ewers QB2. This is timestamped depth-chart evidence, not official starter confirmation.
- Texans official Week 15 injury report, published `2026-12-16T23:13:38.486Z`
  (after freeze): rejected by triage as late evidence.

Triage result: Lawrence status `UNCERTAIN` (concussion protocol), starter
`UNCONFIRMED`; Ewers health status `MISSING`, starter status `CONDITIONAL_ONLY`;
team status `UNCERTAIN`; no official starter confirmed; points `null`; NO BET.

Profiles at freeze (strictly prior games only):

| QB | Prior games | Dropbacks | Attempts | Same-team attempts | Team changed |
|---|---:|---:|---:|---:|---:|
| Trevor Lawrence | 56 | 1,925 | 1,811 | 1,811 | 0 |
| Quinn Ewers | 5 | 94 | 86 | 3 | 1 (MIA → JAX) |

Scenarios (`logs/05_scenarios_lawrence_ewers.json`):

- Lawrence cleared and starts: baseline is Lawrence, so adjustment is `0.00` points.
  Conditional JAX team-points context: 23.27. Status remains conditional on clearance;
  no pre-freeze source confirms it.
- Lawrence not cleared, Ewers starts: new cross-team adjustment is **-2.39 points**
  (raw -2.386; passing -1.384, rushing -0.430, sack rate +0.034, team change -0.668,
  interaction +0.062). Conditional JAX team-points context: 20.88.
- Existing C-QB exact formula returns **0.00** because Ewers has only 3 prior same-team
  attempts, below the 80-attempt gate.
- Sensitivity only (not existing C-QB): cross-team AYA difference × 0.35 = -0.24 points.
- Both scenarios remain RESEARCH_ONLY and NO BET.

## 5. Integration into actual staging and B-FO inputs

- Staging input `data/nfl-draft-picks.json` (original SHA-256
  `3276c3639a82cb50aa593e04ce368d210a101458359dc22bd9b3dfb08625651d`) was enriched
  with `injuryTriage` metadata only. Every original field (winner, scores, rating,
  notes, week, source) is unchanged. Integrated SHA-256:
  `677341b032e6191363327a7222953330cb673c35fe1c6efaebda9998164b3779`.
- B-FO Week 15 input (original SHA-256
  `0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156`) was enriched at
  `inputs/bfo_week15_integrated.json` (SHA-256
  `3a936d4199404cac3bbda955394b8c92b7bf0d7f7c2d80482d66b11adf9c41dd`).
  Other 15 games are byte-equivalent at the data level. For JAX-HOU, the JAX side
  now records 1 verified pre-freeze row, 8 total rows, 7 missing timestamps, 0 late,
  provisional mode, and max injury timestamp `2026-12-16T14:53:26.153Z`.
- Actual B-FO engine `live_predict.py` (from research branch commit
  `c1d69addb3eb5be10d167c9db5ac4fd33f4aeb4f`) accepted both inputs with 16 games.
  Picks, signed margins, totals, and adjustments had **0 differences** across all
  16 games. JAX-HOU remains RESEARCH_ONLY and NO BET with JAX in all three models
  (`model_b` margin -6.4200, `b_fo` -6.0987, `b_so` -6.1008).
  The JAX missing-evidence flag changes from `injury_timestamp_unavailable` to
  `injury_final_status_pending_practice_used`; this stays fail-closed because no
  final game status exists before the freeze. See `logs/10_bfo_engine_compat.json`.

## 6. Preserved state and limits

- Protected files unchanged: `data/model-c-qb-shadow.json`,
  `data/model-c-automated-draft.json`,
  `data/four-model-head-to-head/2026-week-8.json`,
  `data/model-c-week7-2026.json`, `data/original-forecastedge-week6-2026.json`.
- Official Model B, frozen predictions, KILLA B, and NO BET are not changed.
- No production deployment, no credentials, no paid sources.
- Limits: observational QB changes are not random; team-points regression is not
  calibrated for betting; common eligible events n=82 is modest; B-FO input still
  lacks verified pre-freeze injury evidence for Houston and final Week 15 statuses;
  no promotion to production is justified.
