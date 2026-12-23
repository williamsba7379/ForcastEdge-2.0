# Week 17 and Week 18 Real Execution Runbook (Research Only, NO BET)

This is the real prospective Week 17-18 runbook for the ATS 4.0 repair branch.
It prepares readiness without creating a premature lock. All operations are
research only, NO BET, preserve the 2027 blind validation, and do not deploy
production or create 2027 season outcomes. Do not run any lock command before
the fixed window opens and the prior-week completion gate passes.

## 1. Fixed real schedule and deadlines (UTC)

| Week | Window open | Cutoff (hard deadline) | Last kickoff | Earliest score capture / grading deadline |
|---|---|---|---|---|
| 17 | 2026-12-29T04:30:00.000Z | 2026-12-30T16:00:00.000Z | 2027-01-05T01:15:00.000Z | 2027-01-05T04:30:00.000Z |
| 18 | 2027-01-05T04:30:00.000Z | 2027-01-06T16:00:00.000Z | 2027-01-10T18:00:00.000Z | 2027-01-10T21:15:00.000Z |

The publication freeze rule is Wednesday 11:00 America/New_York
(16:00 UTC), target completion 15:30 UTC. Deadlines are fixed and cannot be
overridden or extended. Calendar dates in 2027 are still 2026 season games.

## 2. Pre-window readiness check (no lock)

Run from `research/spreads` with `PY=../../../venv/bin/python` and
`PYTHONPATH=.`:

```bash
$PY -m ats40.readiness plan --week 17 --out ats40/evidence/week17_plan.json
$PY -m ats40.readiness check --week 17 \
  --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" | tee ats40/evidence/week17_readiness_check.json
```

Before 2026-12-29T04:30:00.000Z the check reports
`WAITING_FOR_PUBLICATION_WINDOW`, `premature_lock_created: false` and creates
no file or lock. Never create a Week 17 lock early.

## 3. Prior-week completion gate

Official Week 17 publication requires verified completion of Week 16, and
official Week 18 publication requires verified completion of Week 17:

1. The prior week lock, archive manifest, Path shadow and timestamp bundle must
   pass `ats40.archive.verify_archive_root` with actual OpenSSL RFC 3161
   receipts and two distinct pinned authorities and operators.
2. The prior week `2026/week-WW/grade.json` must exist, bind the verified lock
   digest, contain 128 secondary model/mode rows (never Path), 8 metric rows,
   `status: NO BET`, `no_2027: true`, `executable_odds_verified: false`,
   `clv: unavailable`, and score capture at/after the fixed deadline.
3. When the collector store is supplied, the grade is recomputed from the
   stored score capture.

If the prior week is not completed and graded, the gate fails closed and no
reservation, receipt or immutable file is created.

```bash
$PY - <<'PY'
import json
from ats36 import custody
from ats40 import readiness
from ats40.timeparse import zulu
from datetime import datetime, timezone
print(json.dumps(readiness.prior_week_completion_gate(
    "artifacts/archive", 2026, 17,
    now_utc=zulu(datetime.now(timezone.utc)),
    anchors=custody.load_anchors(), evidence_store="artifacts/store"),
    indent=2))
PY
```

## 4. Eligible evidence collection gate

Evidence collection for the real lock is eligible only when every required
source is requested at/after the fixed window open and every capture is
retrieved strictly before the chosen `locked_at_utc`, and `locked_at_utc` is
strictly before the fixed hard cutoff. Pre-window, at/after-lock and
at/after-cutoff evidence is rejected. Missing evidence classes fail closed
before reservation and network work.

```bash
$PY - <<'PY'
import json
from ats34 import collector, evidence
from ats40 import readiness, protocol as p40
from ats40.timeparse import zulu
from datetime import datetime, timezone
cfg = p40.week_config(2026, 17)
now = datetime.now(timezone.utc)
lock = now
print(json.dumps(readiness.validate_evidence_capture_eligibility(
    2026, 17, zulu(now), zulu(now), zulu(lock)), indent=2))
# Collect all required sources into the evidence store using the existing
# ats34 collector, each capture using real fetchers inside the window.
PY
```

Use the frozen pipeline to build the Week 17 payload, Path shadow and evidence
manifest. Required evidence classes and the 16-game schedule must match the
verified Week 17 schedule snapshot. All predictions remain NO BET.

## 5. Reservation gate (shared remote atomic required)

Official publication and official Path publication require a shared remote
atomic reservation registry: `ats36.reservation.GitRefReservationRegistry`
with create-only Git ref pushes under a dedicated research ref prefix. A
host-local `LocalFileRegistry` is rejected for official publication. The same
holder and digest may retry idempotently; a different holder or digest fails
closed. Multi-worker races produce exactly one remote reservation.

```bash
git init --bare /path/to/shared-ats40-reservation-remote.git
# Use GitRefReservationRegistry(remote, ref_prefix="refs/ats40-reservations")
```

## 6. Custody and pinned authority gate

Primary and Path publication enforce identical pinned authority rules:

- exactly the pinned production authority set,
- exact pinned `authority_id`, `operator`, `endpoint` and `root_der_sha256`,
- no endpoint override for a pinned authority,
- actual OpenSSL RFC 3161 verification of at least two receipts from two
  distinct authorities and two distinct operators,
- Boolean-only timestamp proof is rejected,
- receipt operator, endpoint and pinned root must match the anchor.

## 7. Publication gate and trusted time

Use `ats40.operational.publish_strict` for the primary lock and
`ats40.operational.publish_path_strict` for the separate Path archive. Do not
bypass these gates. Both:

1. run complete preflight and evidence-window gates,
2. validate the shared remote atomic registry and pinned anchors,
3. check the prior-week completion gate for Week 17/18,
4. reserve remotely, issue TSA receipts, and recheck trusted current time
   after reservation and after network operations,
5. recheck trusted current time immediately before immutable publication and
   record the actual publication time in the bundle,
6. write immutable files without overwriting any existing lock, shadow,
   timestamp bundle or Path record,
7. verify the archive with actual receipt custody after write.

Pass `clock=` only with a trusted time source for tests; production uses the
system UTC clock. Official primary and Path publication require
`recovery_journal="/secure/ats40/week17_recovery.json"` outside the archive;
publication fails closed without it before reservation, network or write. The
journal is written only after the final pre-write trusted deadline check
passes, with the same publication time as the frozen timestamp bundle; it
binds a canonical commitment over frozen digests, destination, reservation,
receipts and anchors. Official commitment evidence is committed to an atomic
create-only ref on the pinned shared reservation Git remote under
`refs/ats40-recovery-commitments/...`. A fresh trusted check runs after the
remote commitment; a cutoff crossing writes an immutable abort ref, removes
the local journal and leaves no archive files. The Path is never graded and
`graded`, `included_in_grading` and
`included_in_locked_ats34_archive_rows` must all be false.

## 8. Interrupted multi-file recovery gate

If a process is killed or interrupted during the multi-file write, run
`ats40.recovery.recover_from_journal(journal_path, evidence_store=...,
pinned_remote="<pinned-shared-remote>", official=True)`.
Recovery:

- requires journal v2, canonical commitment and a matching commitment record
  on the pinned shared remote; missing/wrong remote or abort marker fails
  closed,
- verifies the embedded reservation on that pinned shared remote,
- verifies OpenSSL RFC 3161 pre-cutoff receipts from two distinct authorities
  and operators before any immutable write,
- samples a fresh trusted clock; naive clocks, clocks before committed
  publication time, uncommitted, tampered, mismatched or expired journals are
  rejected before writes,
- verifies every existing frozen file and timestamp bundle byte-for-byte and
  fails closed on any mismatch,
- never overwrites an existing lock, shadow, manifest record, timestamp
  bundle or Path archive record,
- only appends a missing manifest record and writes missing later files,
- keeps the committed pre-cutoff publication time in recovered frozen bytes;
  recovery after cutoff never creates a new late lock time,
- re-verifies the complete archive with actual receipt custody,
- is idempotent and reports `already_complete` without rewriting files.

Do not delete or replace a frozen file to repair an archive.

## 9. Verification gate

After primary, Path and grading operations, verify with the fixed week:

```bash
$PY -m ats40.verify_package verify-package --package <package-dir> \
  --roots-dir <independent-roots> --code-repo <forecastedge-ats37-or-ats40> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --season 2026 --week 17
```

Use `--week 18` for Week 18. Wrong-week packages fail closed. Also run
`ats40.archive.verify_archive_root` and
`ats40.archive.verify_path_archive_root`; Path must verify separately and must
never be graded.

## 10. Grading gate

Grading is allowed only after the fixed week grading deadline and the verified
final-game completion floor:

- Week 17: last kickoff 2027-01-05T01:15:00.000Z plus the 195-minute
  completion buffer equals the 2027-01-05T04:30:00.000Z deadline.
- Week 18: last kickoff 2027-01-10T18:00:00.000Z plus 195 minutes equals the
  2027-01-10T21:15:00.000Z deadline.

`ats40.operational.grade_strict` requires verified archive custody, the exact
lock SHA-256, 16/16 usable final scores, score retrieval at/after the fixed
deadline and completion floor, and grading at/after retrieval. Premature,
old-week-deadline, missing-score, duplicate and Path-graded attempts fail
closed. Output remains NO BET, no 2027 outcomes, and Path rows are excluded.

## 11. Failure handling

All gates fail closed. Never bypass a gate, extend an expired deadline, edit
the frozen Week 16 package or predictions, grade Path, create 2027 outcomes,
deploy production, use paid services, or make retrospective changes. NO BET.
