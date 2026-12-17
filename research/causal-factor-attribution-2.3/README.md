# ForecastEdge Research 2.3 - Causal-Factor Attribution

Research only. **NO BET.** No production files, frozen picks, KILLA B, or official-pick state were changed. No paid services were used.

## 1. Cohort and source

- Source: Research 2.1 Wednesday 11:00 America/New_York reconstruction, same calibrated Model B specification and calibration pin (`e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`).
- Graded cohort: 894 games, 2023-2026.
- B-FO disagreements: **60** = **31 beneficial** + **29 harmful** (B-FO changed the pick and was right / wrong).
- By season: 2023: 17 (9 beneficial, 8 harmful); 2024: 18 (9, 9); 2025: 17 (7, 10); 2026: 8 (6, 2).
- Per-game rows for all 60 disagreements (metadata, margins, timestamps, totals, all 13 individual factor contributions, evidence-state codes, missing flags): `rows/disagreements_factor_contributions_part01.csv`, `rows/disagreements_factor_contributions_part02.csv`.
- `factor_states` is a pipe-separated list aligned with factor column order: `qb_availability, oline_injuries, defensive_disruption, receivers, rest, matchup, weather_total_penalty, qb_x_opp_disruption, oline_x_opp_disruption, receivers_x_qb, weather_x_pass_matchup, rest_x_oline, rest_x_matchup`. Codes: `NZ` = nonzero, `VZ` = verified zero, `MZ` = missing evidence fail-closed zero.

## 2. Factor attribution across all 60 B-FO disagreements

Contributions are signed points toward the home margin (positive favors home). `weather_total_penalty` is an unsigned total-only penalty, not a margin contribution. First-order factors enter the B-FO margin and first-order part of B-SO. Second-order factors are incremental B-SO modifiers and are **not** added to the B-FO margin.

| Factor | Layer | Enters B-FO margin | Nonzero games | Verified zero | Missing fail-closed | Sum points | Sum abs points |
|---|---|---:|---:|---:|---:|---:|---:|
| qb_availability | first_order | yes | 0 | 1 | 59 | 0.0000 | 0.0000 |
| oline_injuries | first_order | yes | 0 | 1 | 59 | 0.0000 | 0.0000 |
| receivers | first_order | yes | 0 | 1 | 59 | 0.0000 | 0.0000 |
| defensive_disruption | first_order | yes | 60 | 0 | 0 | -0.0140 | 10.0692 |
| rest | first_order | yes | 26 | 34 | 0 | -3.6700 | 11.5900 |
| matchup | first_order | yes | 60 | 0 | 0 | -13.5921 | 101.0113 |
| qb_x_opp_disruption | second_order (B-SO only) | no | 0 | 1 | 59 | 0.0000 | 0.0000 |
| oline_x_opp_disruption | second_order (B-SO only) | no | 0 | 1 | 59 | 0.0000 | 0.0000 |
| receivers_x_qb | second_order (B-SO only) | no | 0 | 1 | 59 | 0.0000 | 0.0000 |
| weather_x_pass_matchup | second_order (B-SO only) | no | 1 | 59 | 0 | 0.1233 | 0.1233 |
| rest_x_oline | second_order (B-SO only) | no | 0 | 1 | 59 | 0.0000 | 0.0000 |
| rest_x_matchup | second_order (B-SO only) | no | 26 | 34 | 0 | 0.5119 | 2.4461 |
| weather_total_penalty | total_only | no | 12 | 48 | 0 | 5.8030 | 5.8030 |

Notes:
- Matchup is the dominant first-order margin factor (nonzero in all 60; absolute total 101.0113 points).
- Rest is nonzero in 26 games; its B-SO interaction `rest_x_matchup` is separate and incremental only.
- The only nonzero weather margin term is `weather_x_pass_matchup` in `2025_09_BAL_MIA` (+0.1233, B-SO only). Weather total penalty is nonzero in 12 games (sum 5.8030) and is total-only.
- The single verified-zero availability game is `2024_17_KC_PIT`: both teams have verified final injury timestamps, but no qualifying QB/OL/receiver status change produced a nonzero adjustment. The other 59 disagreement games have at least one side with missing injury timestamp evidence, so their zero availability adjustments are `missing_fail_closed`, **not** verified zeros.

## 3. Evidence timestamp verification

- All 60 disagreements: `all_evidence_before_cutoff = true`; timestamp errors = **0**.
- Freeze is Wednesday 11:00 America/New_York in UTC; kickoff is after freeze for all 60.
- Latest prior kickoff and prior-game availability timestamps are before freeze for all 60.
- Weather forecast present for all 60; `weather_available_at_utc = weather_valid_at_utc - lead_days*24h`, available before freeze, valid at or before kickoff; lead days range 1-6.
- Injury reports are present for all 120 team-sides, but timestamp verification succeeded for only **3 team-sides** (2 games): `2023_07_JAX_NO` NO side (provisional report, 1 verified row; flagged `NO:injury_final_status_pending_practice_used`) and `2024_17_KC_PIT` (both sides, final reports, 25 verified rows).
- Injury rows across the 60 disagreements: 1,286 total; 26 timestamp-verified; 567 missing timestamps; 693 late timestamps; 117 team-sides unverified (`TEAM:injury_timestamp_unavailable`).

## 4. Double-counting audit

- First-order part sums equal `first_order_total` for 60/60; second-order part sums equal `second_order_total` for 60/60.
- B-FO margin equals original Model B margin + `first_order_total` for 60/60; B-SO margin equals original Model B margin + `total_adjustment_so` for 60/60. Maximum decomposition error: 0.0000.
- No first-order, second-order, or total-adjustment clamping in any of the 60 games.
- Player bucket exclusivity: 120 team-sides checked, 0 cross-bucket overlaps. Forbidden outcome/market keys: 0.
- Scope separation: `matchup` is the only matchup term in B-FO; `rest_x_matchup` is an incremental B-SO modifier; weather total penalty enters total only; weather's margin effect is limited to `weather_x_pass_matchup` in B-SO. Second-order rows must not be added to B-FO attribution.

## 5. Exact factors for the five successful 2026 under-one-point overrides

These are the five 2026 graded games with original Model B margin under 1 point where B-FO changed the pick and was correct. Detailed per-factor evidence states and timestamps are in `five_2026_under1_overrides.json`; their rows are also in the two CSV parts.

| Game (home vs away) | Orig margin -> B-FO margin | B pick -> B-FO pick (actual) | Primary flip factor(s) | Supporting / offsetting first-order factors |
|---|---|---|---|---|
| 2026_03_BAL_DAL (DAL vs BAL) | +0.50 -> -1.5037 | DAL -> BAL (BAL) | matchup -1.8000 | defensive_disruption -0.2037 supporting; rest 0 verified |
| 2026_04_KC_LV (LV vs KC) | +0.16 -> -1.0573 | LV -> KC (KC) | matchup -1.6057 | defensive_disruption +0.3884 opposing; rest 0 verified |
| 2026_05_HOU_TEN (TEN vs HOU) | +0.75 -> -1.1585 | TEN -> HOU (HOU) | matchup -1.6823 | defensive_disruption -0.2262 supporting; rest 0 verified; weather_total_penalty 0.0660 total only |
| 2026_05_IND_PIT (PIT vs IND) | -0.50 -> +1.5580 | IND -> PIT (PIT) | rest +0.6600; matchup +1.1134 | defensive_disruption +0.2846 supporting; rest_x_matchup +0.0954 B-SO only |
| 2026_09_BUF_MIN (MIN vs BUF) | +0.78 -> -0.7600 | MIN -> BUF (BUF) | matchup -1.8000 | defensive_disruption +0.2600 opposing; rest 0 verified |

For all five games:
- QB availability, offensive-line injuries, and receiver availability are **missing_fail_closed** zeros (both teams flagged `injury_timestamp_unavailable`), not verified zeros. Their second-order interactions with disruption/QB are also missing_fail_closed; `rest_x_oline` is missing_fail_closed.
- `qb_x_opp_disruption`, `oline_x_opp_disruption`, `receivers_x_qb`, and `rest_x_oline` are missing_fail_closed in every one of the five games.
- `weather_x_pass_matchup` is verified zero in every one of the five games; `weather_total_penalty` is 0 except +0.0660 total-only in `2026_05_HOU_TEN`.
- `rest_x_matchup` is zero in four games and +0.0954 in `2026_05_IND_PIT` (B-SO only, not part of the B-FO margin of +1.5580).
- In `2026_05_IND_PIT`, both rest (+0.66) and matchup (+1.1134) individually flip the pick; defensive_disruption adds support. In the other four games, matchup alone flips the pick; defensive_disruption is aligned in DAL/BAL and HOU/TEN, and offsets in KC/LV and BUF/MIN.

## 6. Candidate selective rules (developed from 2023-2025 only)

Rules use pregame causal features only and are evaluated on B-FO disagreement games; when B and B-FO agree, the pick is unchanged. Rule definitions/thresholds were set from the 2023-2025 development seasons (719 graded games). 2026 is reported separately as a later-season check, not used to select rules and not a production recommendation.

| Rule | Development 2023-2025 (baseline 453/719) | Later check 2026 (baseline 115/175) | All 894 (baseline 568/894) |
|---|---|---|---|
| `matchup_rest_guard`: use B-FO only if abs(matchup) >= 1.5 and matchup sign matches override and rest is zero or aligned | +6 -> 459/719 (34 overrides: 20 beneficial, 14 harmful) | +4 -> 119/175 (6 overrides: 5 beneficial, 1 harmful; selects 4 of 5 under-1 successes) | +10 -> 578/894 |
| `matchup_support_1_5`: use B-FO only if abs(matchup) >= 1.5 and matchup sign matches override | +4 -> 457/719 (44 overrides: 24, 20) | +3 -> 118/175 (7 overrides: 5, 2; selects 4 of 5) | +7 -> 575/894 |
| `matchup_1_5_all_factors_agree`: same as above and no nonzero first-order factor opposes override | +1 -> 454/719 (11 overrides: 6, 5) | +2 -> 117/175 (2 overrides: 2, 0; selects 2 of 5) | +3 -> 571/894 |

The leading development candidate is `matchup_rest_guard`. It keeps the matching matchup filter but prevents an override when rest opposes the override direction. This is a research candidate only; it must not be promoted to production, frozen picks, KILLA B, or NO BET.

## 7. Published plain-text files (branch `research/model-b-first-order-1`)

- `README.md`: this methodology and results summary.
- `summary.json`: cohort counts, factor summary, evidence and double-count audits, compact five-game results, candidate rules, provenance, and file manifest for the data files.
- `five_2026_under1_overrides.json`: exact per-game 2026 five-game factor contributions, evidence states, timestamps, and responsibility classification.
- `rows/disagreements_factor_contributions_part01.csv`, `rows/disagreements_factor_contributions_part02.csv`: 60 disagreement games with margins, picks, evidence timestamps, totals, all 13 per-factor contributions, evidence-state codes, and missing flags.

No ZIP, tar, base64 transport, or paid service was used.
