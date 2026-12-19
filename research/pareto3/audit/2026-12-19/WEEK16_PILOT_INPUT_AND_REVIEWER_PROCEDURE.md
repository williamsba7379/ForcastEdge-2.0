# Week 16 Prospective Pilot — Input Collection and Independent Reviewer Procedure

**Pilot:** ForecastEdge NFL Pareto 3.0 manual shadow pilot, Week 16  
**Execution code:** exact repaired commit `7665f37685d0bdbe3636c978644c5b204670d31a`  
**Status on 2026-12-19:** window not open; no live inputs, lock, grade or reviewer attestation exist yet  
**Scope:** research only. NO BET. No production trigger. Preserve Model B, KILLA B, frozen predictions, historical benchmarks and production scheduling.

## 1. Fixed protocol

- **Primary endpoint:** Select wins minus B wins across all eligible games, excluding ties. Report pooled paired gains and losses and compute `study.paired` on pooled counts.
- **Secondary:** Trend, Trench, TwoSignals and all other rules. No retuning, early stopping, backfilling or promotion from this small pilot.
- **No promotion:** The defensive-only candidate is not promoted. Do not change the primary endpoint.
- **Missed week:** If a valid lock cannot be made in the window, or finals cannot be verified, record the week as missing and the pilot as incomplete. Do not fill it later.
- **Controls:** Two different people are required: a **collector/data operator** and an **independent reviewer**. The reviewer must not be the collector and must have access to the source snapshots and the lock digest.

## 2. Schedule and boundaries

All timestamps are ISO-8601 with timezone. Eastern Standard Time is UTC-5 in December.

| Event | Eastern | UTC |
|---|---|---|
| Week 16 lock window opens | Tue 2026-12-22 11:00 EST | 2026-12-22T16:00Z |
| Week 16 lock cutoff | Wed 2026-12-23 11:00 EST | 2026-12-23T16:00Z |
| Earliest allowed kickoff | after cutoff | `> 2026-12-23T16:00Z` |
| Latest allowed kickoff | before next cutoff | `< 2026-12-30T16:00Z` |

The program accepts a lock only when the actual current time `now` is in `[cutoff - 24 hours, cutoff)`. Slate, feed and evidence capture timestamps must fall in `[window_start, now]`. Evidence capture must be **strictly before** lock time. Publication and statistics timestamps may be earlier. Capture exactly at `window_start` is accepted; one second earlier is rejected. Late lock at cutoff is rejected.

## 3. Directory layout

Create one dedicated pilot directory outside the repository, for example `~/pareto3-pilot/week16/`. Do not write pilot inputs into the repository.

```text
week16/
  slate.json                         # final reviewed slate input
  feed.json                          # final reviewed feature/evidence input
  source_snapshots/                  # local copies of reviewed source documents
  source_snapshot_manifest.csv       # hashes and capture records for sources
  collector_log.txt                  # collection timeline and commands (no secrets)
  pilot-16.json                      # first lock, exclusive create
  reviewer_attestation.txt           # reviewer's signed/receipted statement
  receipt.json                       # exact digest, recorded, source
  finals.json                        # official finals after games
  grade-16.json                      # grade output, exclusive create
  incident_log.txt                   # only if something fails
```

Do not commit source snapshots or raw pilot inputs to the repository. Do not include credentials, tokens, private keys or restricted data in any artifact.

## 4. Before the window opens

1. **Pin the code.** In a clean clone of the repository, run `git checkout --detach 7665f37685d0bdbe3636c978644c5b204670d31a` and `git rev-parse HEAD`. Confirm the SHA. Do not edit `trial.py`, `study.py`, `test_pilot.py` or `README.md`.
2. **Confirm tests.** Follow `REPRODUCIBLE_TESTS.md` sections 3–5. Require 55/55 replay tests, 17/17 pilot checks and 10/10 fail-closed checks.
3. **Appoint roles.** Record the collector and independent reviewer names/handles and the handoff channel in `collector_log.txt`. The reviewer must be a different person.
4. **Agree source list.** The collector lists the approved sources for slate, kickoff times, features and any QB/OL evidence. Keep the source list and snapshot format fixed before capture.
5. **Start clean.** Confirm no `pilot-16.json`, `receipt.json`, `finals.json` or `grade-16.json` exists in the pilot directory.

## 5. Input collection inside the window (2026-12-22T16:00Z to cutoff)

### 5.1 Slate

Create `slate.json` with exact keys `week`, `games`, `source`, `captured`.

- `week` must be integer `16`.
- `games` must contain exactly 16 unique game IDs in the form `2026_16_{AWAY}_{HOME}`. The 32 teams must be exactly the NFL team set, each once. Kickoffs must be timezone-aware and satisfy `cutoff < kickoff < cutoff + 7 days`.
- `source` must be nonblank text naming the approved slate snapshot.
- `captured` must be timezone-aware and in the capture window.
- Use only the approved research slate. Never include scores or outcomes.

### 5.2 Feed and evidence

Create `feed.json` mapping exactly the same 16 game IDs to rows with exact keys `features`, `matchup`, `rest`, `captured`, `evidence`.

- `features` must contain exactly `B`, `FO`, `SO`, `Select`, `margin`, `protection`, `disruption`, `schedule_delta`, `trend`. All values must be finite numbers; `B`, `FO`, `SO` and `Select` are integer votes `0` or `1`. `Select` must match the program's rule from the approved snapshot. Do not retune or override it.
- `matchup` and `rest` must be finite numbers in home-team direction. Use zero on FO agreement.
- `captured` must be timezone-aware and inside the capture window.
- `evidence` must have exactly the away and home team keys. Each value is either `null` (unknown) or a packet with exact keys `qb` and `ol`, each of which may be `null`.
- Do not include outcomes, post-game fields, forecasts outside the approved snapshot or extra keys.

### 5.3 QB evidence (only if official and reviewed)

If there is no verified QB change, set `qb` to `null` and leave the status unknown. If there is verified evidence, use exact keys:

`starter`, `baseline`, `source`, `team`, `game`, `reviewed`, `official`, `published`, `captured`, `stats_asof`, `same_team_attempts`, `starter_aya`, `baseline_aya`.

- `team` and `game` must match the record. `reviewed` and `official` must both be boolean `true`.
- `source` must be a valid lowercase `https://` URL with a host, no whitespace and a valid port if present.
- `published <= captured < lock time`; `captured` must be in the capture window; `stats_asof <= published`.
- `starter` and `baseline` must be nonblank and different after trim/casefold.
- `same_team_attempts` must contain exactly two integers, each at least 80.
- `starter_aya` and `baseline_aya` must be finite numbers.
- Human review must confirm the starter change, baseline and official designation. URL syntax alone does not prove authenticity.

### 5.4 OL evidence (only if official and reviewed)

If the full line is not verified, set `ol` to `null`. If verified, supply exactly five records in a list, one per position `LT`, `LG`, `C`, `RG`, `RT`, with exact keys:

`player_id`, `player`, `position`, `status`, `source`, `team`, `game`, `reviewed`, `official`, `published`, `captured`.

- `status` must be one of `out`, `doubtful`, `questionable`, `available`.
- `player` and `player_id` must be nonblank text. All five `player_id` values must be distinct after trim. All five player names must be distinct after trim/casefold.
- Each record must satisfy the same team/game, `official=true`, `reviewed=true`, source URL and time rules as QB evidence, including capture strictly before lock and inside the window.
- No partial line, no imputed healthy status and no duplicate player ID or name.

### 5.5 Source snapshots and manifest

For every source used, save a local snapshot under `source_snapshots/` and record it in `source_snapshot_manifest.csv` using the template. Record source URL, publication time, actual capture time, snapshot filename, SHA-256 and reviewer verification. Capture times must reflect real collection, not backfilled or self-asserted convenient times.

## 6. Pre-lock independent review

Before the operator runs `trial.py lock`, the reviewer must:

1. Verify the exact commit SHA `7665f37` and unchanged tracked files.
2. Recheck all 16 game IDs, 32 unique teams, kickoff times and kickoff bounds.
3. Compare every feature (`B`, `FO`, `SO`, `Select`, `margin`, `protection`, `disruption`, `schedule_delta`, `trend`), `matchup` and `rest` against the approved source snapshots. Check no outcome leakage.
4. Verify no duplicate, missing or extra game IDs; no extra keys; all numbers finite; votes valid.
5. Open the source snapshots and verify official/reviewed status for each claimed QB/OL record. Confirm source URL host, no whitespace, times in order, capture inside the window, five distinct OL positions/IDs/names and distinct QB starter/baseline.
6. If any evidence record is not verifiable, require the collector to set that team or component to `null`. Unknown stays unknown. Do not mark it official.
7. Review `source_snapshot_manifest.csv` and recompute snapshot SHA-256 values. Record the review result and the manifest hash.

If a source snapshot cannot be verified, do not lock that evidence. If the full 16-game slate or feed is not ready before cutoff, record the week as missing.

## 7. First lock and reviewer digest attestation

Run the lock once from the dedicated pilot directory, using the exact script path:

```sh
python3 /path/to/pareto3-verify/research/pareto3/trial.py lock slate.json feed.json
```

- The command validates the inputs, writes `pilot-16.json` with exclusive create and prints the canonical JSON SHA-256 digest.
- The `locked` field is the actual time of this run. It must be inside the window and before cutoff.
- If validation fails, no lock is created. Preserve the failure log. Correct the input only with reviewer re-verification and retry before cutoff. Once `pilot-16.json` exists, never edit or overwrite it.
- Immediately hand the lock file and printed digest to the independent reviewer.

The reviewer must:

1. Confirm the lock file was created inside the window and before cutoff, and that the printed digest matches the file.
2. Create `reviewer_attestation.txt` from the template. Record the commit SHA, lock file SHA-256, canonical digest, `locked` timestamp, source-manifest SHA-256, reviewer identity, attestation time and statement that inputs were independently verified.
3. Create `receipt.json` with exact keys `digest`, `recorded`, `source`, for example:

```json
{
  "digest": "<canonical digest printed by lock>",
  "recorded": "2026-12-23T15:50:00Z",
  "source": "reviewer-attestation-sha256:<sha256 of reviewer_attestation.txt>"
}
```

- `recorded` must be the reviewer's independent pre-cutoff timestamp, must satisfy `locked <= recorded < cutoff`, and must come from a channel or receipt outside the collector's control, such as a timestamped message or signed attestation.
- `source` must reference that external attestation. A local self-asserted timestamp is not enough.
- Code alone cannot distinguish a self-consistent forged lock with a recomputed digest and self-asserted receipt from a real one. The independent reviewer's custody of the first lock digest and source snapshots is the binding control.
- Do not run a second lock attempt to replace or improve the first result.

## 8. Finals and grading after games conclude

After all Week 16 games finish and after cutoff:

1. Collector creates `finals.json` mapping exactly the 16 locked game IDs to rows with exact keys `home`, `away`, `final_at`, `source`.
   - `home` and `away` must be nonnegative integers (boolean values rejected).
   - `final_at` must be after that game's kickoff and not after the actual grading time.
   - `source` must be nonblank and reference the official finals source.
   - No missing or extra game IDs.
2. Reviewer independently checks all 16 finals against official sources, verifies `final_at` times and records the finals review in `reviewer_attestation.txt` or a new `finals_review.txt`.
3. Run grade once from the dedicated directory:

```sh
python3 /path/to/pareto3-verify/research/pareto3/trial.py grade pilot-16.json receipt.json finals.json
```

- This writes `grade-16.json` with exclusive create.
- Verify the grade output has the expected digest, wins per method, ties, gains, losses and p-value. Ties are excluded from the paired counts as defined.
- Report Select wins minus B wins for the primary endpoint, plus pooled gains/losses and `study.paired`. All other rules are secondary.
- Do not change the primary endpoint, retune rules or promote a challenger after seeing the result.

## 9. Failure and missing-week rules

- Lock before window opens, at/after cutoff, or with stale/future evidence fails closed. Record the week as missing if no valid lock exists before cutoff.
- Stale/future slate or feed capture, malformed URL, missing/duplicate/blank OL ID, duplicate name, duplicate QB starter/baseline, non-finite number, malformed timestamp, evidence at lock time, or pre-window evidence must stop the lock. Fix inputs only before a first valid lock and only after reviewer re-verification.
- Existing `pilot-16.json`, `receipt.json`, `grade-16.json` must not be overwritten. `write_once` raises `FileExistsError`; do not delete or rename originals to evade it.
- Revised slate, missing finals, late receipt or tampered lock/totals require review and must not silently alter a prior lock.
- Preserve all failed artifacts and logs. Do not backfill a missed week.
- No production trigger, deployment or schedule change is authorized by this pilot.

## 10. Publication and handoff after Week 16

Keep source snapshots and personal reviewer details in the controlled pilot directory. If publishing a research summary later, include only sanitized counts, hashes, commit SHA, logs without secrets or restricted data, and the reviewer's non-sensitive attestation reference. Never commit raw source snapshots, credentials or private reviewer contact details.
