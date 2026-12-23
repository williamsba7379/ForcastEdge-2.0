# ATS 4.0 Final Readiness Repair Package

Research only. **NO BET.** Prospective only. Not merged, not deployed, no paid
services, no real Week 17/18 lock or grade.

This repair continues ATS 4.0 from commit
`0592dfb4b76915f4b246e1b9f7861097c74ec99d` on the isolated branch
`research/forecastedge-spreads-ats-4-0-readiness`. It does not start ATS 4.1.
All ATS 4.0 code remains under `research/spreads/ats40/`.

## Repair scope

| Finding | Repair |
|---|---|
| ATS40-01 | Trusted current time is re-sampled after reservation, after TSA network work and immediately before immutable publication; actual publication time is recorded in the bundle and output. |
| ATS40-02 | Safe interrupted multi-file archive and Path recovery uses a recovery journal, verifies existing frozen bytes, only appends a missing manifest record and writes missing later files, never overwrites frozen files, and is idempotent. |
| ATS40-03 | Official primary and Path publication require a shared remote atomic reservation registry (`GitRefReservationRegistry`); a host-local registry is rejected for official publication. |
| ATS40-04 | Primary and Path publication share one pinned authority gate checking exact authority set, operator, endpoint and root, rejecting endpoint overrides and checking receipt metadata. |
| ATS40-05 | Complete real Week 17-18 execution runbook and readiness gates cover eligible evidence collection, prior-week completion, deadlines, reservation, custody, publication, verification, grading and recovery, without creating a premature lock. |

## Modules added or updated

- `authority.py`: shared pinned authority/operator/endpoint/root checks.
- `trusted_time.py`: trusted clock sampling and hard-cutoff rechecks.
- `reservations.py`: official shared remote atomic reservation policy.
- `recovery.py`: artifact builders, staged immutable writes, safe recovery,
  crash-stage fault hooks and recovery journal support.
- `readiness.py`: Week 17/18 plans, evidence eligibility, prior-week completion
  gate and non-mutating readiness CLI.
- `operational.py`: integrated actual publication/Path/grading path with all
  repairs, recovery journal, fault hooks and trusted time rechecks.
- `archive.py`, `crypto.py`: actual publication time validation and explicit
  receipt operator/endpoint/pinned-root checks.
- `WEEK17_WEEK18_RUNBOOK.md`: complete real execution runbook.
- `repair_*_checks.py`: 104 targeted check matrices used by tests and raw
  evidence generation.
- `test_ats40_final_readiness.py`: 11 targeted repair tests.

## Evidence

Generated actual execution evidence is in `evidence/`. All 513 previously
reported checks were reproduced (513/513), plus 104 new targeted repair checks
(104/104) and 11 new repair tests (11/11). The prior ATS 4.0 12-test suite
still passes 12/12. Key files:

- `EVIDENCE_REPORT.md`: results, observed fail-closed behavior, GO/NO-GO.
- `ats40_repair_checks.json`: deadline crossing, SIGKILL recovery, multi-worker
  remote reservation, pinned anchor parity and readiness results.
- `week17_readiness_check.json`: current pre-window readiness, no lock created.
- `WEEK17_WEEK18_RUNBOOK.md`: real Week 17-18 execution sequence.

## Quick check

```bash
cd forecastedge-ats40-readiness/research/spreads
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_final_readiness -v
```

See `PROTOCOL.md`, `RUNBOOK.md`, `WEEK17_WEEK18_RUNBOOK.md`,
`POLICY_APPROVAL.md` and `evidence/REPRODUCE.md`.
