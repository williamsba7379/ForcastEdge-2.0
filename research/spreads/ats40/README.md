# ATS 4.0 Recovery Deadline Repair Package

Research only. **NO BET.** Prospective only. Not merged, not deployed, no paid
services, no real Week 17/18 lock or grade.

This repair continues ATS 4.0 from commit
`fa099ff6753ba98cde0bc8553f4c72d6abd6c746` on the isolated branch
`research/forecastedge-spreads-ats-4-0-recovery-repair`. It does not start
ATS 4.1. All ATS 4.0 code remains under `research/spreads/ats40/`.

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
| Independently verifiable pre-cutoff commitment evidence | Journal v2 binds a canonical commitment over frozen digests, destination, publication/cutoff/locked times, reservation, receipts and anchors. Actual OpenSSL RFC 3161 receipts from two authorities/operators must verify before any recovery write. |
| Pinned shared remote destination | Official commitment evidence is an atomic create-only ref on the pinned shared Git remote. Recovery requires the pinned remote, rejects wrong or missing remote, verifies the embedded reservation on that remote, and rejects aborted records. |
| Consistent frozen publication bytes | Journal publication time must equal bundle `published_at_utc`/`written_at_utc`; existing frozen files and bundle bytes must match expected bytes exactly; tampered or mismatched journals/bundles are rejected before writes. |
| Fresh trusted-clock enforcement | Recovery samples a fresh trusted clock. Naive clocks and clocks before committed publication time are rejected. A committed pre-cutoff journal may be completed after cutoff using its committed pre-cutoff time, never a new late lock time. |
| Uncommitted, tampered or expired journals | Missing commitment record, digest mismatch, frozen-byte mismatch, remote abort marker or post-commit cutoff crossing are rejected before immutable writes. |

## Modules added or updated

- `reservations.py`: commitment record/abort validation plus local synthetic
  and pinned Git-ref shared remote commitment stores.
- `recovery.py`: journal v2, canonical commitment builder, commit-store and
  abort verification, pre-cutoff receipt verification before writes, fresh
  recovery trusted clock, exact frozen-bundle consistency and tamper checks.
- `operational.py`: mandatory official journal gate, journal/commitment write
  after final pre-write check with matching publication time, post-commit
  cutoff recheck and remote abort marker, consistent primary/Path flow.
- `repair_recovery_commitment_checks.py`: 52 targeted repair checks.
- `test_ats40_recovery_repair.py`: 6 new targeted tests.
- `evidence/reproduce_ats40_recovery_repair.py`: raw matrix evidence runner.
- `evidence/reproduce_recovery_bypass_before_fix.py`: base-commit defect repro.

## Evidence

Generated actual execution evidence is in `evidence/`. All **628 existing
reported checks** were reproduced, plus **52 new targeted checks** (52/52) and
**6 new tests** (6/6). Key files:

- `EVIDENCE_REPORT.md`: results, observed fail-closed behavior, GO/NO-GO.
- `recovery_bypass_reproduced_before_fix.json`: actual bypass and timestamp
  mismatch reproduced on base commit `fa099ff`.
- `ats40_recovery_repair_checks.json`: new targeted repair matrix.
- `test_results_ats40_recovery_repair.log`: new 6-test suite.
- `ats40_repair_checks.json`: previous 104 targeted checks still pass.
- `week17_readiness_check.json`: current pre-window readiness, no lock created.

## Quick check

```bash
cd forecastedge-ats40-recovery-repair/research/spreads
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_final_readiness -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_recovery_repair -v
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/reproduce_ats40_recovery_repair.py
```

See `PROTOCOL.md`, `RUNBOOK.md`, `WEEK17_WEEK18_RUNBOOK.md`,
`POLICY_APPROVAL.md` and `evidence/REPRODUCE.md`.
