# ATS 3.9 Protocol — Prospective Football Readiness

**Research only. NO BET.** Season 2026 Weeks 17 and 18 only. This protocol implements the ATS 3.8 prospective observation plan and resolves its four audit gaps without changing any model, feature definition, threshold or frozen prediction.

## 1. Fixed scope and calendar

| Rule | Value |
|---|---|
| Season | `2026` only |
| Weeks | `17`, `18` only |
| Base audited commit | `dba4db99c1c19fc6b2156dbd0914697096928c11` |
| Week 16 component commit | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |
| Pinned implementation source commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Week 17 fixed cutoff | `2026-12-30T11:00:00-05:00` = `2026-12-30T16:00:00.000Z` |
| Week 18 fixed cutoff | `2027-01-06T11:00:00-05:00` = `2027-01-06T16:00:00.000Z` |
| Freeze rule | Wednesday 11:00 America/New_York, 2026-09-09 plus `week - 1` weeks |

January 2027 calendar games are 2026 season Week 18. They are not 2027 season rows. Any request for season 2027, Week 16 or Week 19 is rejected (`ProtocolError`). No 2027 outcome data is used anywhere.

## 2. Locked model set and pinned implementation

Canonical names (exact, in order):

1. `movement` — locked Movement baseline (ATS 3.1/3.2/3.3 shared Movement inputs; sources `ats3/models.py`, `ats31/models.py`, `ats2/quotes.py`)
2. `market_trenches` — ATS 3.2 `market_trenches` (sources `ats32/models.py`, `ats32/build_features.py`, shared inputs)
3. `market_disruption` — ATS 3.3 T1 `market_disruption` (sources `ats33/models.py`, `ats33/build_features.py`, shared inputs)
4. `market_agreement_only` — ATS 3.3 T2 `market_agreement_only` (sources `ats33/models.py`, shared inputs)
5. `path` — ATS 3.1 Path, **separate research model** (sources `ats31/models.py`, shared inputs)

Archived ATS 3.2/3.3 names map to canonical names for validation only:

- `ats32_market_trenches` → `market_trenches`
- `ats33_market_disruption` → `market_disruption`
- `ats33_market_agreement_only` → `market_agreement_only`

`pinned/manifest.json` records exact SHA-256 hashes and byte sizes for 36 entries: pinned upstream source snapshots (10), frozen historical data (6), team stats (5), player stats (5), and Week 16 reference/component entries. Every pinned upstream hash matches `data/week16_reference/week16_feature_provenance.json` at `28c007a`. Capture verifies all 36 hashes before writing anything.

ATS 3.9 does not import, re-run or fit any upstream model. Frozen model outputs are external inputs. No algorithm, feature definition or threshold was changed.

## 3. Locked decision thresholds (validation only)

Applied to the frozen `p` values exactly as in the audited implementations:

| Mode | Rule |
|---|---|
| `full` | `p > 0.5` → HOME; `p < 0.5` → AWAY; `p == 0.5` → PASS |
| `select` | HOME only if `p > 0.55` **and** `p > breakeven(home_price)`; AWAY only if `p < 0.45` **and** `p < 1 - breakeven(away_price)`; otherwise PASS |
| Missing `p` | side is `MISSING` (ATS 3.9 capture) or `PASS` in archived ATS 3.8 fixture rows where archived missing `p` was recorded as PASS |
| Breakeven | `breakeven(a) = -a / (100 - a)` if `a < 0`, else `100 / (100 + a)` |

Capture rejects any frozen input row whose supplied side does not equal the locked rule for its `p`, `mode` and frozen prices. This catches altered or mis-specified sides without changing them. `p = 0.55` and `p = 0.45` remain PASS (strict inequalities unchanged).

## 4. Frozen output contract

One immutable capture bundle is written per week under a new output directory. Bundle files:

- `frozen_output.json` — the full observation record for the week
- `capture_manifest.json` — command, timestamps, cutoff, input hashes, schema hashes, implementation manifest hash, `frozen_output_sha256`, missing counts
- `sources/` — byte-identical copies of the schedule, market file, frozen model outputs and raw stats used
- `SHA256SUMS.txt` — every bundle file hash; verification fails on any mismatch or unlisted file

Per week the output contains:

- 16 games from the isolated 32-game schedule reference (`2026_17_*` and `2026_18_*` only), with kickoff, frozen market line and prices, market status, and 16-game defensive-pressure feature
- 128 locked prediction rows (4 models × 16 games × 2 modes) in `predictions`
- 32 separate Path rows (Path × 16 games × 2 modes) in `path_predictions`
- Missing summary, capture metadata, source commit, pinned manifest hash and fixed `NO BET` status

Exact normalization: missing input predictions remain present as canonical rows with `p=null`, `side="MISSING"`, `missing_reason="not_present_in_frozen_outputs"`; missing market values remain `market_status="missing"`, line/prices `null`; missing pressure has `status="missing"`, values `null` and a non-null reason. Nothing is filled from later weeks or zero. Full schema details are in `FROZEN_OUTPUT_SCHEMA.md` and `schemas/frozen_output.schema.json`.

## 5. Capture timing and immutability

A capture succeeds only if all of these hold:

1. Scope is 2026 Week 17 or 18.
2. `captured_at_utc <= now_utc`.
3. Both `captured_at_utc < cutoff_utc` and `now_utc < cutoff_utc` (strictly before the fixed cutoff).
4. `captured_at_utc < first kickoff of the week`.
5. Output directory does not exist (capture is immutable; it refuses overwrite).
6. All pinned manifest hashes verify.
7. Clock overrides (`--captured-at` / `--now`) are used only with `--synthetic`.
8. Source commit is 40 lowercase hex characters and matches the frozen input file's `source_commit`.
9. Frozen input schema is valid: exact four locked models + separate `path`, exact 16 games × 2 modes for each model, no duplicates, no 2027 IDs, `p` in `[0,1]`, supplied sides match locked rules.
10. Market timestamps and role windows are valid: every document and row is at/before its role window/cutoff and before capture time; Monday <= Monday 11:00 ET cutoff, early inside `freeze - 40h <= early` and <= Tuesday 14:59:59 UTC, late after early and <= Wednesday 14:59:59 UTC, and Monday-to-early strictly `<36h`. Missing lines/prices remain marked missing.
11. All three role snapshots are supplied (`--monday`, `--early`, `--market` for late); real capture rejects missing roles. The full sequence is validated and its timing checks are recorded in the frozen output and manifest.

The capture records the exact command, timestamps, cutoff, and input/source hashes, making each bundle independently verifiable with `ats39.capture.verify_bundle`.

## 6. Original 16-game defensive-pressure feature

Exact formula copied from audited `research/spreads/ats32/build_features.py` at pinned source commit `56172bc` (hash matches `28c007a` provenance):

```text
opponent_dropbacks = opponent.attempts + opponent.sacks_suffered
def_pressure(team) = (team.def_sacks + team.def_qb_hits) / opponent_dropbacks
team_prior_mean = mean of team's prior team-game rates over the last 16 valid
                  prior team games (strictly earlier season/week)
signed_pressure = (home team_prior_mean - away team_prior_mean) * 10
abs_pressure = abs(signed_pressure)
```

Only prior games with strictly earlier `(season, week)` are eligible. The target week and later rows are never used. Rates with missing or non-positive denominators are skipped, as in the original builder. Units: defensive pressure events per opponent dropback, mean over 16 prior team games, signed difference × 10.

Historical mode uses the original last-up-to-16 valid prior games (no minimum count), reproducing the archived feature exactly.

Prospective mode (2026 Weeks 17/18 capture) adds explicit fail-closed requirements:

- Both teams must have at least 16 valid prior team games; otherwise `status="missing"`, reason `prior_window_incomplete:<team>=<n><16`.
- Each team's latest prior game must be in the target season and at least Week `week - 1` (Week 17 needs Week 16; Week 18 needs Week 17); otherwise `status="missing"`, reason `latest_prior_week_missing:<team>=...`.
- No prior rows for a team → `status="missing"`, reason `no_prior_team_games:<team>`.
- Raw stats unavailable → all games `status="missing"`, reason `raw_stats_unavailable:...`.
- Missing values are `null`, never 0, and never backfilled. `games_used_home`/`games_used_away`, `window_complete` and `window=16` are recorded.

The audited base raw stats from `28c007a` contain 2026 through Week 15. Therefore real Week 17 capture with that base directory intentionally marks all 16 Week 17 pressures as missing (latest prior Week 16 unavailable); the real run must supply actual audited Week 16 (and then Week 17) team stats. The synthetic rehearsal extends stats explicitly and marks `synthetic_only=true`.

## 7. Missing-data handling

| Missing item | Capture behavior | Grading/reporting behavior |
|---|---|---|
| Frozen prediction row absent | Canonical row added with `p=null`, `side="MISSING"`, `missing_reason="not_present_in_frozen_outputs"`; counted in `missing_prediction_rows` and `games_missing_any_prediction` | Row counts as `missing_prediction`; excluded from picks, scores and matched five-model set |
| Market line or price absent | `market_status="missing"`, `line/prices=null`; counted in `games_missing_market` | Row counts as `missing_market`; excluded from matched observations; counts retained |
| Pressure window/prior week missing | `pressure.status="missing"`, values `null`, reason recorded; game listed in `games_missing_pressure`; never zero-filled | Pressure comparison uses only matched games with non-missing pressure; missing pressure games are counted and listed; if a group is empty the difference is `null`/undefined |
| Push (cover exactly 0) | Not a missing value; side and line retained | Excluded from matched five-model set; push count reported |
| Incomplete five-model full decisions | Input validation requires all rows; if missing, the game is incomplete | Excluded from matched five-model set; count reported |
| Entire group empty | Not applicable | Group rate/difference is undefined (`null`), never fabricated |

## 8. Historical grading and descriptive comparisons

Historical fixture (`data/historical_week17_18_fixture.json`) contains 64 archived 2024/2025 Week 17-18 games: 512 locked core prediction rows and 128 Path rows = 640 rows. 10 rows with archived missing `p` were archived as `PASS` with `result="pass"` and `units=0`; ATS 3.9 reproduces all 640 archived sides/results/units exactly and checks pressure against `audit/ats38_independent_football_audit/results/matched_games.csv` (62 matched games, all exact, max diff 0.0).

Grading rules (prospective and historical):

- Use frozen market lines/prices from the bundle; never current/later lines.
- Unit convention unchanged from audited code: win on HOME/AWAY at price `p` yields `100/abs(price)` for negative American price or `price/100` for positive; loss yields `-1`; push/pass/missing yield `0`.
- Five-model matched set: all five full-mode decisions exist, are not PASS, and are not pushes; incomplete full predictions and pushes are excluded.
- Matched game classifications: `all_wins` (all five win), `shared_losses` (all five lose), `unique_trenches_wins` (exactly one wins and it is Market Trenches), `unique_path_wins` (exactly one wins and it is Path); other profiles are retained in counts.
- Locked model metrics are computed separately for each of the four locked models in `full` and `select` modes: rows, picks, passes, pushes, wins, losses, missing prediction rows, missing market rows, decided, units, ROI %, Brier score and coverage %. Path metrics are reported separately under `path_research_metrics` and are not mixed into locked model metrics.
- Primary descriptive observations (reporting only, at most 32 prospective games):
  1. Mean absolute 16-game pressure among unique Market Trenches wins minus mean among other matched games; missing-pressure games excluded and counted.
  2. Unique Path win rate at absolute spread <=3 minus >3 among five-model matched games, with Wilson 95% intervals for each rate. Empty groups are undefined.
- No confirmatory significance claim is made for at most 32 games. No p-values, promotion claims, tuning or betting are produced. Per-week and combined results are reported with coverage and missing counts.

## 9. Reporting and preservation rules

- Every record, report and output carries status `NO BET` and `research_only=true`.
- Per-week and combined results are shown in `rehearsal/artifacts/grades/grade.json` and `report.json`.
- Week 16 frozen records at `28c007a` are untouched; ATS 3.9 keeps read-only reference copies with matching hashes.
- 2027 blind-validation period untouched: no 2027 season outcomes read, no 2027 game IDs produced; `no_2027=true` and `original_2027_protocol_preserved=true`.
- Production `data/nfl-schedule.json` remains Weeks 15-16 only. The isolated Weeks 17/18 schedule is a new file under `research/spreads/ats39/data/`.
- All five existing scheduled ForecastEdge workflows remain byte-identical to audited hashes.
- No model training, algorithm or threshold modification, paid service, advanced cybersecurity work, autonomous activation or production deployment.


## ATS 3.9.1 addendum (preserves all ATS 3.9 rules)

- **Strict prospective pressure**: Required team-stat fields are validated with no zero default. Invalid prior rows or incomplete/stale 16-game windows make pressure missing with explicit reasons (`invalid_required_stats`, `prior_window_incomplete`, `latest_prior_week_missing`, `raw_stats_unavailable`); values are null, never zero or backfilled. Historical formula outputs remain exact (732/732 and 16/16).
- **Market timestamps**: Every market snapshot requires documented document-level and per-game `captured_at_utc`, strictly before fixed cutoff, capture time and kickoff. No timestamp means rejection.
- **Frozen model connection**: Original formulas rebuild the six feature blocks; the pinned ATS 3.1-3.4 implementations are executed unchanged in an isolated temporary package assembled from hash-verified snapshots. Frozen historical rows end at 2026 Week 14. No new outcomes, no coefficients/algorithms/thresholds changes, no retraining. Missing blocks yield `p=null`, `side=MISSING`, explicit `missing_reason`.
- **Original market snapshot timing**: Enforced in `market.py` and used by `features.py`, `capture.py` and the manual collection CLI. Role windows: Monday document/rows <= Monday 11:00 America/New_York cutoff (Week 17 `2026-12-28T16:00:00.000Z`; Week 18 `2027-01-04T16:00:00.000Z`); early inside the original 40-hour pre-freeze window `freeze - 40h <= early` and <= Tuesday 14:59:59 UTC (Week 17 `2026-12-29T00:00:00.000Z..14:59:59.000Z`; Week 18 `2027-01-05T00:00:00.000Z..14:59:59.000Z`); late strictly after early and <= Wednesday 14:59:59 UTC (Week 17 `2026-12-30T14:59:59.000Z`; Week 18 `2027-01-06T14:59:59.000Z`); Monday-to-early strictly `0 < early_ts - monday_ts < 36h` (exact 36h rejected). Real collection uses system UTC only and is immutable. Exact manual commands and fail-closed rules for Dec 28/29/30 and Jan 4/5/6 are in `MANUAL_MARKET_COLLECTION.md`; no premature real snapshots or predictions are generated.
- **Free collection**: nflverse public release assets only; mixed release tags per pinned hashes documented in `NFLVERSE_COLLECTION.md`; no account, auth, paid service or security work.
- **Prior-week completeness and alternatives**: Per-team/per-QB completeness is recorded in `results/nflverse_prior_week_completeness.json`; free alternatives are verified in `results/nflverse_alternatives.json`. Only explicit missing/no-substitution is compatible; release-tag swap and PBP derivation are rejected; zero-fill/backfill is prohibited.
- **Availability and GO/NO-GO**: Live probe reports explicit blockers and NO-GO when required prior stats or documented pre-cutoff market snapshots are unavailable.
- **Pressure reversal observation**: Historical late-season reversal (Weeks 17-18 matched sample 62 games: 7 unique Trenches wins vs 55 others; mean abs pressure diff -0.1453535817; overall 732-game diff +0.2770536559) is stored as research observation only with training/threshold/feature-selection/betting use flags false.
- **Preserved protections**: Week 16 frozen lock/Path, 2027 blind validation, five existing schedules, production schedule Weeks 15-16, all other ForecastEdge projects, and NO BET status are unchanged.
