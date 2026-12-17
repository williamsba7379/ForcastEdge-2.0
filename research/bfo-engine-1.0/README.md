# ForecastEdge Calibrated B-FO Engine 1.0

Research only. **NO BET.** No production files, official Model B, KILLA B,
frozen picks, or official picks were changed. No paid service was used.

This directory publishes the exact executable calibrated B-FO engine used for
Research 2.1 and Research 2.3, a complete live prediction interface, an
independent reproduction of the 578/894 B-FO Select result under the pinned
Matchup & Rest Guard rule, and a research-only prospective delivery rehearsal.

## 1. Engine source and calibration

The engine source is published unchanged at the paths used by Research 2.1 and
Research 2.3:

- `scripts/model_b_research2.py` — Research 2.0 calibration config, baseline
  model, predictor, and evaluation.
- `scripts/model_b_research2_prepare.py` — timestamp-verified feature builder.
- `scripts/model_b_research2_fetch.py` — free public input acquisition from
  nflverse-data releases and Open-Meteo Previous Runs.
- `scripts/model_b_research2_verify.py` — backtest and artifact verification.
- `research/independent-audit/audit_core.py`, `audit_spec.py`,
  `audit_first_order.py`, `audit_second_order.py`, `audit_parents.py`,
  `audit_predict.py`, `audit_evidence.py`, `audit_causal.py`,
  `audit_fixture.py` — calibrated predictor stages, calibration pin loader,
  evidence checks, and test fixtures.
- `research/independent-audit/provenance/calibration.json` — the calibration
  artifact. The canonical calibration pin is
  `e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`.
  `fit_rows` is 0 and `outcome_data_used_for_calibration` is false.
- `research/selective-cohort-2.1/analyze_selective_cohort.py` — Research 2.1
  analysis, Wednesday 11:00 America/New_York freeze logic, archived weather
  acquisition, and `validate_wednesday_evidence`.
- `research/causal-factor-attribution-2.3/analyze_causal_attribution.py` —
  Research 2.3 causal-factor attribution and factor evidence states.
- `tests/test_model_b_research2.py` and
  `tests/test_model_b_independent_predictor.py` — existing calibrated predictor
  tests.

`engine_manifest.json` records SHA-256 hashes for the published engine source,
new scripts, tests, and actual output artifacts. `verify_publication.py`
verifies the calibration pin, calibration code hashes, manifest hashes,
reproduction result, and rehearsal summary.

### Exactness check

`logs/engine_execution_check.log` records a local re-execution of both analysis
scripts from the published source:

- Research 2.1 regenerated `selective_cohort_results.json` (ignoring only
  `generated_at_utc`) and all 19 CSV part files matched the published bytes.
- Research 2.3 regenerated `summary.json` (ignoring only `generated_at_utc`),
  `five_2026_under1_overrides.json`, and both disagreement CSV part files
  matched the published bytes.

## 2. Live prediction interface

`research/bfo-engine-1.0/live_predict.py` is the complete research-only live
prediction interface. It accepts a pregame snapshot JSON or a document with a
`games` list:

```bash
python3 research/bfo-engine-1.0/live_predict.py \
  --snapshots snapshots.json \
  --cutoff-mode wednesday_1100_et \
  --out predictions.json
```

The default cutoff mode is `wednesday_1100_et`. The interface fails closed
unless:

- `wednesday_freeze_utc` equals Wednesday 11:00 America/New_York of the game
  week, converted to UTC (including daylight-saving time);
- `history_cutoff_utc` equals the Wednesday freeze;
- prior-game history, weather issue time, and admitted injury-row timestamps
  are strictly before the freeze;
- weather valid time is not after kickoff;
- `all_evidence_before_cutoff` is true;
- no forbidden outcome or market keys are present.

`standard` cutoff mode is also supported for the Research 2.0 cutoff
(kickoff minus 195 minutes).

Each returned game record contains:

- `game_id`, season, week, kickoff, freeze, home, away, roof;
- `signed_margins`: Model B, B-FO, and B-SO signed home margins in points;
- `picks`: Model B, B-FO, and B-SO picks;
- `factor_contributions`: all 13 factors with layer, points, evidence state,
  missing flags, source, parent factors, and margin/total entry flags;
- `factor_evidence_states`: `nonzero`, `verified_zero`, or
  `missing_fail_closed` for each factor;
- `evidence_timestamps`: kickoff, freeze, history cutoff, latest prior kickoff
  and availability, weather valid/available and lead time, latest verified
  injury time, and the all-evidence flag;
- `factor_source_timestamps`: source timestamp mapping for each factor;
- `research_selector`: pinned Matchup & Rest Guard pick preview;
- `status: RESEARCH_ONLY`, `wager: NO BET`.

## 3. Independent B-FO Select reproduction: 578/894

`research/bfo-engine-1.0/reproduce_bfo_select.py` rebuilds the Wednesday graded
cohort from raw cached nflverse games and scores, derives the 894-game graded
cohort without reading Research 2.0 output files, runs the calibrated B-FO
engine, and applies the pinned rule directly from first-order matchup and rest
contributions.

Pinned rule `matchup_rest_guard` (not retuned):

> On B-FO disagreement games, use the B-FO pick only when abs(matchup
> contribution) >= 1.5 points, the matchup contribution sign matches the
> override direction, and the rest contribution is zero or matches the override
> direction; otherwise keep Model B. On games where B and B-FO agree, the pick
> is unchanged.

Reproduction result (`logs/reproduction_results.json`, `logs/reproduction.log`):

| Cohort | Graded | Model B baseline | B-FO Select | Delta | Overrides (B/H) |
|---|---:|---:|---:|---:|---:|
| Development 2023-2025 | 719 | 453 | 459 | +6 | 34 (20/14) |
| Later 2026 check | 175 | 115 | 119 | +4 | 6 (5/1) |
| All 894 | 894 | 568 | 578 | +10 | 40 (25/15) |

All checks passed: 60 B-FO disagreements, 0 timestamp errors, 0 causal
violations, 0 forbidden keys, and the published cross-check matches.

## 4. Prospective delivery rehearsal: 2026 Week 15

`research/bfo-engine-1.0/prospective_rehearsal.py` was executed on the 16
unplayed 2026 Week 15 regular-season games using authentic available inputs:

- Wednesday freeze: `2026-12-16T11:00:00-05:00` = `2026-12-16T16:00:00Z`;
- kickoffs: 2026-12-18T01:15Z through 2026-12-22T01:15Z;
- inputs: cached nflverse schedule, team stats, player stats, snap counts, and
  injuries, filtered by timestamp-verified pre-freeze rules;
- weather: free Open-Meteo Previous Runs API archived forecast fetched with the
  exact Research 2.1 Wednesday lead-time rule (issue time strictly before the
  Wednesday freeze);
- outcomes: never read; every target game had empty scores in the source cache.

Rehearsal audits (`rehearsal/summary_week15.json`, `logs/rehearsal.log`):

- 16/16 games predicted with `status: RESEARCH_ONLY` and `wager: NO BET`;
- 16/16 games have all evidence strictly before the Wednesday freeze;
- 16/16 games have archived weather with available time before the freeze;
- 0/32 team sides have verified injury timestamps; availability and related
  interaction factors therefore fail closed as `missing_fail_closed`;
- 0 timestamp errors, 0 forbidden outcome/market keys, 0 causal violations;
- all 16 games have 13 factor contributions, 13 factor evidence states, signed
  margins for Model B/B-FO/B-SO, and source timestamps.

Rehearsal outputs:

- `rehearsal/summary_week15.json` — metadata, audits, provenance, per-game
  signed margins, picks, selector pick, missing flags, and factor-state counts.
- `rehearsal/week15_predictions.csv` — compact wide table with all 16 games,
  signed margins, picks, all 13 factor contributions, evidence-state codes,
  source timestamps, and missing flags.
- `rehearsal/weather_2026_week15.json` — authentic archived weather values,
  issue/valid timestamps, lead times, and retrieval log.

## 5. Published logs

- `logs/unit_tests.log` — 42 unit tests passed (existing calibrated predictor
  tests plus live interface, Wednesday validation, pinned rule, reproduction
  artifact, and rehearsal artifact tests).
- `logs/reproduction.log` and `logs/reproduction_results.json` — independent
  578/894 reproduction.
- `logs/rehearsal.log` — prospective 2026 Week 15 delivery rehearsal.
- `logs/engine_execution_check.log` — re-execution check of Research 2.1 and
  Research 2.3 scripts.
- `logs/verification.log` — publication verification result.
- `logs/exit_codes.json` — exit codes for all logged runs.

## 6. Scope and limitations

This is a research package, not a production promotion. The rule is pinned and
not retuned. Raw input caches are not committed; the Research 2.1 and Research
2.3 scripts expect the cache layout documented in their arguments and the
Research 2.0 provenance. The prospective rehearsal demonstrates delivery
behavior on authentic available inputs with fail-closed missing-evidence
handling. No production, official Model B, KILLA B, frozen picks, or NO BET
status was changed.
