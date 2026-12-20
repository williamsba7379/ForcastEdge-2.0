# ForecastEdge Spreads ATS 3.4 prospective validation protocol

**Research only. NO BET. No production changes, merge, deployment or scheduling.**

Frozen 2026-12-20 before any ATS 3.4 prospective capture, lock or grade.
Base development commit: `434cf2fbcebd22519654e0af0555f331185dc9c4` (verified
ATS 3.3 development). Base audit commit:
`939f42496aa2c3bef4476bf1111b139c9a097902` (verified ATS 3.3 audit).

ATS 3.4 is prospective validation infrastructure. It does not optimize a model
against known historical outcomes. It does not change the locked ATS 3.1 Path
model, the locked ATS 3.1 Movement model, their 104-63-2 / +30.993 Path
benchmark, all earlier benchmarks, or `ats31/protocol_2027.md`.

## Primary validation remains locked and separate

- The sole prospective primary validation rule remains
  `ats31/protocol_2027.md` (SHA256
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`).
- ATS 3.4 does not access 2027 outcomes. ATS 3.4 rejects season 2027 or later
  in its research archive. No 2027 input, prediction, grade or result is
  produced by ATS 3.4.
- Primary 2027 Path versus Movement analysis is not modified by ATS 3.4.

## Fixed secondary research comparisons

Only these models are compared in ATS 3.4 prospective research reporting. Their
specifications are inherited unchanged from the named earlier commits. No new
coefficients, features, thresholds, calibration or price rule are selected in
ATS 3.4.

| ATS 3.4 research name | Source specification | Feature blocks | Mode selection |
|---|---|---|---|
| `movement` | locked ATS 3.1 Movement | `movement` | locked ATS 3.2/3.3 rule |
| `ats33_market_disruption` | ATS 3.3 T1 `market_disruption` | `movement`, `disruption` | locked ATS 3.2/3.3 rule |
| `ats33_market_agreement_only` | ATS 3.3 T2 `market_agreement_only` | `movement`, `agreement` | locked ATS 3.2/3.3 rule |
| `ats32_market_trenches` | ATS 3.2 `market_trenches` | `movement`, `trenches` | locked ATS 3.2/3.3 rule |

Each model is reported in `full` and `select` modes. These secondary comparisons
are exploratory research only. They cannot promote a model, cannot replace the
2027 primary validation, and remain `NO BET`. Locked ATS 3.1 Path and Movement
benchmarks are preserved and are not re-estimated by ATS 3.4.

## Deadline, evidence and lock rules

- The weekly freeze is Wednesday 11:00 America/New_York, the same locked ATS
  3.1/3.2/3.3 freeze rule. For 2026 Week 16 this is
  `2026-12-23T16:00:00Z`.
- A prospective prediction lock timestamp must be strictly before the cutoff.
  Equality, late locks and backfills are rejected.
- Evidence used by a lock must be captured before the lock and strictly before
  the cutoff. A capture that finishes after the cutoff is rejected and must not
  enter a lock.
- The first lock for a season-week is final. A duplicate lock or duplicate
  archive record is rejected. A modified lock fails hash and archive checks.
- A lock must contain no final score or outcome field. Game IDs must match the
  approved schedule. Missing evidence, missing games and wrong game IDs fail
  closed.
- No executable multi-book opening/closing quotes or true closing-line value
  are claimed. Market evidence is a single consensus snapshot proxy. Git commit
  time proves when a snapshot entered an archive, not first sportsbook
  publication or tradability. `CLV` remains `NA` / unavailable.

## Evidence classes and timestamp limits

The collector records these free evidence classes where available:

- `qb`: nflverse depth charts, weekly rosters and player weekly stats.
- `injury`: nflverse weekly injury reports.
- `offensive_line` and `defensive_disruption`: nflverse team weekly stats.
- `weather`: Open-Meteo forecast or previous-runs response.
- `market`: nflverse/nfldata consensus games snapshot and commit metadata.

Collector receipt timestamps and local hash chains prove collector integrity and
receipt time only. They are not independent proof of source first publication.
Historical nflverse team/QB stats prove prior-game event-time validity only;
listed QB IDs are not official medical availability or confirmed starters.
Weather and injury evidence, when captured, is pre-deadline prospective
evidence only and does not retroactively verify historical publication times.

## Independent timestamp and digest custody

ATS 3.4 does not treat a collector-owned timestamp or a local hash chain as
independent proof. An optional external anchor must be verified from a free
external service:

- `github_commit_comment`: a reviewer-owned GitHub repository/commit with an
  unedited server-timestamped commit comment containing the exact lock digest.
  The reviewer account and repository owner must be outside collector control.
  Collector-owned repositories or accounts are rejected as independent proof.
- Free RFC 3161 timestamp authorities were tested from this environment on
  2026-12-20; `freetsa.org` returned HTTP 403 and `timestamp.digicert.com` was
  unreachable. They are not used or claimed.
- No paid timestamp, odds or data service is used. No independent reviewer
  account was created.

## Grading and comparative reporting

- Grading runs only after final scores are available from a verified capture
  retrieved after all games in the lock and after the completion buffer.
- Missing scores, wrong game IDs, modified locks, modified snapshots, duplicate
  grades and pre-completion score captures are rejected.
- Grading uses the locked line and price, one unit per pick, pushes refunded.
  Brier is computed on decided picks with pushes excluded, using the locked ATS
  `stats` rule. All outputs remain `NO BET`.
- Comparative reporting is limited to the fixed secondary research set above.
  It reports model metrics and matched-game deltas against Movement. It does
  not alter the locked 2027 primary validation.

## Remaining 2026 games

A real prospective research rehearsal for remaining 2026 games is done only if
the weekly window is open and valid pre-deadline evidence is available. If not,
ATS 3.4 records the feasibility blockers and does not fabricate or backdate a
lock. The complete end-to-end rehearsal is synthetic and clearly separated
from any real or 2027 result.
