# ATS 3.7 Protocol - Final Operational Certification

Research only. **NO BET.** No paid services. No production changes. No 2027
outcomes. The locked ATS 3.4 archive format and grading, ATS 3.1-3.6 models and
historical benchmarks, the original 2027 validation protocol, Model B,
KILLA B, frozen predictions and ForecastEdge Pareto are preserved and separate.

## Scope

ATS 3.7 adds operational certification around the locked ATS 3.6 machinery:

- strict fail-closed window, evidence, score and custody gates;
- actual remote atomic Git reservation tests under synthetic test refs;
- live remote server-time and RFC 3161 receipt verification;
- a separate, independently timestamped Path research archive;
- Week 16 pre-window input/runbook audit and exact live commands.

Locked archive predictions remain 4 secondary models x 2 modes x 16 games =
**128 rows**: `movement`, `ats33_market_disruption`,
`ats33_market_agreement_only`, `ats32_market_trenches`. Path (`path`) is a
separate 2 modes x 16 games = **32-row** research shadow, never added to the
locked ATS 3.4 archive rows or grading.

## Fixed Week 16 window

| Item | Eastern | UTC |
| --- | --- | --- |
| Evidence window opens | 2026-12-21T23:30:00-05:00 | 2026-12-22T04:30:00.000Z |
| Target completion | 2026-12-23T10:30:00-05:00 | 2026-12-23T15:30:00.000Z |
| Hard cutoff | 2026-12-23T11:00:00-05:00 | 2026-12-23T16:00:00.000Z |
| Earliest final-score capture | - | 2026-12-29T04:30:00.000Z |

Rules enforced by `operational.py`:

1. An official run must use the exact fixed UTC open and cutoff. Official
   bounds cannot be overridden.
2. Lock, reservation, Path archive reservation/publication, score capture and
   grading fail closed before the window opens or at/after cutoff.
3. `locked_at_utc` cannot be before window open, at/after cutoff, or after
   current time. Retrospective lock and deadline extension are forbidden.
4. Evidence must be complete: 8 required sources covering all 6 classes (`qb`,
   `injury`, `offensive_line`, `defensive_disruption`, `weather`, `market`).
   Every source retrieval and manifest `as_of_utc` must be inside the window and
   strictly before the lock time. Pre-window evidence is preserved for review
   but is not lock eligible.
5. `week15_complete=true` is required by the runtime Week 16 readiness gate.
   At 2026-12-20 Week 15 is 3/16 and the gate rejects a lock.
6. Final scores must cover all 16 locked games, be retrieved at/after the last
   kickoff plus 195 minutes, and at/after 2026-12-29T04:30:00.000Z. Incomplete
   or early scores fail closed. Grading time cannot precede score capture.
7. No grade for 2027 or later. Path is not graded. Grading emits `NO BET`
   metrics with `clv: unavailable`; no executable multi-book odds are claimed.
8. Independent timestamp proof is distinguished from independent human
   evidence review. Human evidence review status is `NOT_PERFORMED`.

## Remote reservation protocol

`remote_reservation.py` uses the real repository
`https://github.com/williamsba7379/ForcastEdge-2.0.git` with unique refs under
`refs/ats37-synthetic-tests/<run-id>/`. It uses create-only `git push` without
force via a temporary `GIT_ASKPASS`; credentials are never written to an
artifact. A worker reserves a fixed 32-byte synthetic digest with
`GitRefReservationRegistry`. Checks verify exactly one winner, all conflicts,
first-lock immutability, same-digest/different-holder conflict, same-holder/
different-digest conflict, retry idempotence, replacement conflict, remote
readback, unavailable remote fail-closed, and unchanged production branches and
real reservation ref prefixes. Synthetic test refs are retained in the isolated
namespace and are not real Week 16 reservations or locks.

## Path separation

The separate Path archive:

- has its own archive and binding versions, purpose
  `PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK`, and reservation registry;
- contains only the 32 Path shadow rows, with flags `included_in_grading=false`,
  `included_in_locked_ats34_archive_rows=false`, `graded=false`,
  `separate_research_archive=true`, `original_2027_protocol_preserved=true`,
  `no_2027=true`;
- recomputes its archive, binding and Path shadow digests independently;
- is verified from disk by `path_archive.verify_path_archive_on_disk`;
- is not part of the locked ATS 3.4 archive rows or grading.

The live Path timestamp proof uses a synthetic-only 32-row fixture so no real
Week 16 prediction is written before the window. It uses real pinned anchors
and real RFC 3161 receipts from two distinct operators.
