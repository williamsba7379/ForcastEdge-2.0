# ATS 4.0 Final Readiness Protocol

Research only. **NO BET.** Prospective only. No production deployment. No
real Week 17/18 lock, grade, bet or 2027 outcome is created by this package.

## 1. Scope and isolation

- Branch: `research/forecastedge-spreads-ats-4-0-recovery-repair`.
- Recovery repair base commit: `fa099ff6753ba98cde0bc8553f4c72d6abd6c746`
  (ATS 4.0 final readiness repair).
- Prior ATS 4.0 repair base: `0592dfb4b76915f4b246e1b9f7861097c74ec99d` (ATS 4.0).
- Original ATS 3.9 base: `5623603588e1f9df8193d997f6c4c2d002f5bbf6`.
- All code remains isolated under `research/spreads/ats40/`. No ATS 4.1
  work is started.
- Week 16 frozen predictions, the immutable Week 16 live package at
  `28c007ac5ae9c0fb5e901fb0074e9e961581b441`, all five preserved schedules,
  NO BET, 2027 blind validation, Model B, KILLA B, Pareto and Agent Bridge
  remain unchanged.
- Approved policy remains the exact prior approval:
  > "I approve Option B (DISCLOSED_ABSENCE_ALLOWED) for prospective ATS protocol versions only."
- This policy is prospective only and is not human evidence review.

## 2. ATS39 repairs retained

ATS39-01 through ATS39-06 remain repaired in the actual execution path:
mandatory complete publication timing/season; mandatory actual OpenSSL RFC
3161 receipt verification with two independent authorities/operators and no
Boolean-only proof; week-specific grading deadlines and verified 16/16 final
completion with a 195-minute floor; recursive rejection of unauthorized Path
grading; strict rejection of timezone-naive timestamps; generalized package
verifier for Weeks 16-18.

## 3. ATS40 final readiness repairs

| Finding | Defect repaired | Enforced behavior |
|---|---|---|
| ATS40-01 | Publication used a single pre-network timestamp | `trusted_time.py` samples a trusted clock after reservation, after TSA network issuance and immediately before immutable write. Each sample must be at/after `locked_at_utc` and strictly before hard cutoff. Pre-write failure leaves no lock, shadow or timestamp bundle. Actual publication time is recorded in the bundle `published_at_utc` and output `actual_publication_time_utc`. |
| ATS40-02 | Multi-file write interruption left partial archive with no safe recovery path | `recovery.py` stages Path shadow, lock, manifest record and timestamp bundle; `recovery_journal` saves frozen inputs before write; `recover_from_journal` verifies existing frozen bytes, fails closed on any mismatch, only appends a missing manifest record and writes missing later files, never overwrites frozen records, re-verifies actual receipts, and is idempotent (`already_complete`). Separate Path recovery completes a missing Path timestamp bundle without overwriting the Path record. |
| ATS40-03 | Official publication accepted a host-local reservation registry | `reservations.py` rejects any registry that is not a shared remote atomic `GitRefReservationRegistry` when `official=True`, for both primary and Path publication, before reservation, network or write. Local registry is allowed only for explicitly synthetic rehearsals. Multi-worker remote race has one winner for different holders/digests and one identical idempotent reservation for same holder/digest. |
| ATS40-04 | Path official anchor checks covered only pinned root, not operator/endpoint/authority parity | `authority.py` gives primary and Path publication the identical gate: exact pinned production authority set and exact `authority_id`, `operator`, `endpoint`, `root_der_sha256`; no endpoint override; receipt verification checks operator, endpoint and pinned root metadata. |
| ATS40-05 | No complete real Week 17-18 execution runbook/gates | `WEEK17_WEEK18_RUNBOOK.md`, `readiness.py` and CLI provide fixed real deadlines, eligible evidence collection boundaries, prior-week completion gate (verified prior lock and verified 128-row no-Path grade), reservation, custody, publication, verification, grading and recovery gates. Week 17 readiness check is non-mutating and creates no premature lock. |

## 3a. Recovery deadline repair

The independent audit at `83a89b` found F1-F4 commitment defects: late
journal/commitment acceptance, a SIGKILL gap after remote record but before
any proof, backdated publication time without receipt chronology, and
swallowed abort write failures. It also found absence of independent proof of
commitment existence and durable remote acceptance.

The repair enforces:

- **Mandatory official journals:** official primary and Path publication fail
  closed without `recovery_journal` before reservation, network or write.
- **Journal after final deadline check:** the final pre-write trusted clock is
  sampled and checked first; final frozen bytes are built with that time. A
  draft journal may exist before remote acceptance, but it carries no
  authorization. Recovery requires a verified positive authorization.
- **Non-circular canonical commitment v3:** the canonical commitment binds a
  random 64-hex `journal_id`, destination, season/week,
  locked/cutoff/publication times, frozen lock/shadow/archive/binding/bundle
  digests, prediction receipt response digests, reservation identity,
  schedule digest, anchors, store identity, pinned remote/ref and cutoff. No
  proof field is inside the commitment digest.
- **Separate pre-cutoff RFC 3161 proofs:** an existence proof set timestamps
  the exact commitment digest; a separate remote acceptance proof set
  timestamps an acceptance statement binding commitment digest, live remote
  record digest and observed remote ref head. Both sets need two distinct
  authorities and operators verified by OpenSSL before cutoff. Acceptance
  genTime must be at or after existence genTime. Existence alone is not
  acceptance and never authorizes recovery.
- **Chronology and trustworthy authorization:** publication time must be at or
  after prediction receipt genTime and before cutoff. Existence and acceptance
  proofs must be before cutoff with acceptance after existence. Self-reported
  Git commit times and absence of abort markers never authorize recovery.
- **Pinned shared remote destination:** official commitment evidence is an
  atomic create-only ref on the shared reservation Git remote under
  `refs/ats40-recovery-commitments/...`. Recovery requires the matching pinned
  remote, rejects wrong or missing remote, verifies the embedded reservation
  on that remote, and binds the acceptance statement to the observed remote
  record and ref head.
- **Fail-closed abort writes:** a post-commit cutoff crossing or proof failure
  attempts a durable abort. If the abort write fails, the local journal is
  kept and a durable `abort-failed-<journal_id>.marker` is written; recovery
  rejects it before any immutable write. Abort errors are never swallowed.
- **Fresh trusted clock:** recovery samples a fresh timezone-aware trusted
  clock. Naive clocks and clocks before committed publication time fail closed.
  Recovery after cutoff is allowed only with verified committed pre-cutoff
  evidence and never uses the fresh time as a new publication time.
- **Consistent frozen bytes and rejection:** existing frozen files and
  timestamp bundle must match expected bytes exactly. Uncommitted, tampered,
  replayed, mismatched, aborted, marker-failed or expired journals fail closed
  before immutable writes. Recovery never overwrites frozen files and is
  idempotent (`already_complete`).
- **Synthetic-only local commitment exemption:** explicitly synthetic
  non-official tests may use a local commitment record under the local
  registry root; official recovery always requires the pinned shared remote.

## 4. Fixed week configuration

Publication freeze rule is unchanged: Wednesday 11:00 America/New_York
(16:00 UTC), same 35h30m window and 30 minute target completion rule.

| Week | Window open UTC | Cutoff UTC | Last kickoff UTC | Earliest score capture UTC |
|---|---|---|---|---|
| 16 (fixed ATS 3.6) | 2026-12-22T04:30:00.000Z | 2026-12-23T16:00:00.000Z | 2026-12-29T01:15:00.000Z | 2026-12-29T04:30:00.000Z |
| 17 | 2026-12-29T04:30:00.000Z | 2026-12-30T16:00:00.000Z | 2027-01-05T01:15:00.000Z | 2027-01-05T04:30:00.000Z |
| 18 | 2027-01-05T04:30:00.000Z | 2027-01-06T16:00:00.000Z | 2027-01-10T18:00:00.000Z | 2027-01-10T21:15:00.000Z |

Calendar dates in 2027 are still 2026 season games. No 2027 season outcomes
exist.

## 5. Actual execution path

`operational.py` is the actual entry point:

- `publish_strict`: validate payload -> complete preflight and evidence gates
  -> reject unauthorized grading -> shared remote atomic registry policy ->
  shared pinned anchor gate -> mandatory official recovery journal gate ->
  official prior-week completion gate (Week 17/18) -> duplicate check ->
  binding -> reserve -> trusted time recheck -> TSA receipts -> trusted time
  recheck and actual crypto gate -> trusted pre-write time check -> final
  artifacts -> draft journal -> durable commitment record -> readback/head ->
  post-commit trusted check/abort for pinned remote -> separate existence and
  remote acceptance RFC 3161 proofs -> verify authorization chronology ->
  final journal with authorization -> immutable write -> full archive verify.
- `publish_path_strict`: same gates for separate Path archive plus Path
  no-grading, separate custody and no Path grading.
- `grade_strict`: week-specific deadline, 16/16 verified final scores,
  195-minute completion floor, no Path rows, premature/duplicate rejection.
- `verify_strict`: generalized archive verification.

## 6. Synthetic and real limits

Synthetic Week 17/18 rehearsals and repair tests use ephemeral offline TSAs
and temporary isolated resources only. No real Week 17/18 lock, receipt,
grade, prediction or bet is created. Week 17 readiness at preparation time is
`WAITING_FOR_PUBLICATION_WINDOW` with `premature_lock_created: false`.
Human-review absence remains disclosed under approved Option B and is not
human review.
