# ATS 4.0 Final Commitment Security Repair Package

Research only. **NO BET.** Prospective only. Not merged, not deployed, no paid
services, no real Week 17/18 lock or grade.

This security repair continues ATS 4.0 implementation commit
`88c0348` using independent certification audit commit `83a89b` as defect
evidence. It is on the isolated branch
`research/forecastedge-spreads-ats-4-0-commitment-security-repair`. It does
not start ATS 4.1. All ATS 4.0 code remains under `research/spreads/ats40/`.

## Repair scope

The base commit allowed a recovery deadline bypass: the recovery journal was
written with the post-network time before the final pre-write deadline check.
A publication rejected at the cutoff left that journal, and recovery after the
cutoff wrote a late lock using the earlier saved time. Primary and Path were
affected. The journal publication time could also differ from the actual
written bundle time after an interruption.

| Repair | Enforced behavior |
|---|---|
| Mandatory official recovery journals | Official primary and Path publication fail closed without a recovery journal before reservation, network or immutable write. |
| Journal after final deadline check | Journal and commitment are created only after the fresh pre-write trusted check passes and final bytes are built with the same publication time. |
| Non-circular canonical commitment v3 | A random 64-hex `journal_id`, frozen lock/shadow/archive/binding/bundle digests, prediction receipt response digests, reservation identity, schedule digest, pinned remote destination/ref, store identity and cutoff are bound in one canonical commitment. No proof field is inside the commitment digest; there is no circular hash dependency. |
| Separate existence and remote acceptance proofs | Two independent pre-cutoff RFC 3161 receipt sets from two authorities/operators are required: one over the exact commitment digest (existence) and one over an acceptance statement binding commitment digest, live remote record digest and observed remote ref head (durable remote acceptance). Existence alone never authorizes recovery. Acceptance genTime must be at or after existence proof genTime. |
| Chronology and positive authorization | A draft journal carries no authorization. Recovery requires a verified authorization object; publication time must be at or after prediction receipt genTime and before cutoff. Self-reported Git commit times and absence of an abort marker never authorize recovery. |
| Pinned shared remote destination | Official commitment evidence is an atomic create-only ref on the pinned shared Git remote. Recovery requires the pinned remote, rejects wrong or missing remote, verifies the embedded reservation on that remote, and rejects aborted records. |
| Consistent frozen publication bytes | Journal publication time must equal bundle `published_at_utc`/`written_at_utc`; existing frozen files and bundle bytes must match expected bytes exactly; tampered or mismatched journals/bundles are rejected before writes. |
| Fresh trusted-clock enforcement | Recovery samples a fresh trusted clock. Naive clocks and clocks before committed publication time are rejected. A committed pre-cutoff journal may be completed after cutoff using its committed pre-cutoff time, never a new late lock time. |
| Uncommitted, tampered or expired journals | Missing commitment record, missing or tampered proof/statement, digest mismatch, frozen-byte mismatch, remote abort marker or post-commit cutoff crossing are rejected before immutable writes. |
| Fail-closed abort writes | A post-commit cutoff crossing or proof failure attempts a durable remote abort. If the abort write fails, the journal is kept and a durable local `abort-failed-<journal_id>.marker` is written. Recovery rejects that journal before writes. |

## Modules added or updated

- `commitment_proof.py`: non-circular acceptance statement, separate
  existence/remote-acceptance receipt issuance, authorization builder and
  independent verifier with chronology and cutoff checks.
- `reservations.py`: commitment v3 and record v2 validation, observed remote
  head read, local synthetic and pinned Git-ref commitment/abort stores.
- `recovery.py`: journal v2 with mandatory positive authorization, exact
  expected commitment and live remote record/head check, independent proof
  verification, abort-failure marker check, fresh clock and exact frozen bytes.
- `operational.py`: draft journal -> remote record -> readback/head ->
  post-commit trusted check/abort -> separate proofs -> authorization verify ->
  final journal -> immutable write; fail-closed abort marker on abort failure.
- `repair_recovery_commitment_checks.py`: 52 targeted repair checks.
- `test_ats40_recovery_repair.py`: 6 prior recovery tests.
- `test_ats40_commitment_security.py`: 7 adversarial security tests with
  primary/Path subtests for real SIGKILL boundaries, delays, backdating,
  replay, tampering and failed abort writes.
- `evidence/reproduce_ats40_recovery_repair.py`: prior 52-check evidence runner.
- `evidence/reproduce_recovery_bypass_before_fix.py`: base-commit defect repro.

## Evidence

Original baseline evidence remains unchanged in `evidence/` (all 34 original
checksums verify). The security repair reruns all **686 existing reported
checks** plus **49 independent adversarial checks**, the 52 targeted recovery
checks and all existing plus 7 new security tests. New raw evidence is in
`../ats40_security_repair_evidence/`. Key baseline files:

- `EVIDENCE_REPORT.md`: results, observed fail-closed behavior, GO/NO-GO.
- `recovery_bypass_reproduced_before_fix.json`: actual bypass and timestamp
  mismatch reproduced on base commit `fa099ff`.
- `ats40_recovery_repair_checks.json`: new targeted repair matrix.
- `test_results_ats40_recovery_repair.log`: new 6-test suite.
- `ats40_repair_checks.json`: previous 104 targeted checks still pass.
- `week17_readiness_check.json`: current pre-window readiness, no lock created.

## Quick check

```bash
cd forecastedge-ats40-commitment-security-repair/research/spreads
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_final_readiness -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_recovery_repair -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_commitment_security -v
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/reproduce_ats40_recovery_repair.py --out ../ats40_security_repair_evidence/ats40_recovery_repair_checks.json
```

See `PROTOCOL.md`, `RUNBOOK.md`, `WEEK17_WEEK18_RUNBOOK.md`,
`POLICY_APPROVAL.md` and `evidence/REPRODUCE.md`.
