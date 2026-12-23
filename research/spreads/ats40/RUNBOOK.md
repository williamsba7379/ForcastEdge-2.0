# ATS 4.0 Recovery Deadline Repair Runbook (Research Only, NO BET)

All commands run from `forecastedge-ats40-recovery-repair/research/spreads`
with `PY=../../../venv/bin/python` and `PYTHONPATH=.`. Do not edit the
immutable Week 16 package at `28c007a` worktree. No command deploys production
or creates a real Week 17/18 lock. The real Week 17-18 operational runbook is
`WEEK17_WEEK18_RUNBOOK.md`.

## 1. Run ATS 4.0 and new repair suites

```bash
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_final_readiness -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_recovery_repair -v
```

Expected: original suite 12/12 OK; prior readiness suite 11/11 OK; new
recovery repair suite 6/6 OK.

## 2. Run repair and readiness evidence

```bash
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/reproduce_ats40_repairs.py
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/reproduce_ats40_recovery_repair.py
```

Expected: prior targeted matrix 104/104 PASS; new targeted repair matrix
52/52 PASS; Week 17 readiness `WAITING_FOR_PUBLICATION_WINDOW`,
`premature_lock_created: false`. Outputs include
`ats40_repair_checks.json`, `ats40_recovery_repair_checks.json`,
`week17_plan.json`, `week18_plan.json`, `week17_readiness_check.json`.

Base-commit bypass reproduction script (run only on commit `fa099ff`):
`ats40/evidence/reproduce_recovery_bypass_before_fix.py`; observed result is
saved in `recovery_bypass_reproduced_before_fix.json`.

## 3. Week 17/18 plan and non-mutating readiness check

```bash
PYTHONPATH=. ../../../venv/bin/python -m ats40.readiness plan --week 17
PYTHONPATH=. ../../../venv/bin/python -m ats40.readiness check --week 17 \
  --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" \
  --archive-root "<primary-archive>" --anchors <anchors.json> \
  --store "<evidence-store>"
```

Do not run real publication before the fixed window opens and the prior-week
completion gate passes. See `WEEK17_WEEK18_RUNBOOK.md`.

## 4. Recover an interrupted publication

Official publication requires `recovery_journal="/secure/ats40/week17_recovery.json"`.
The journal is written only after the final pre-write trusted deadline check
passes and final bytes are built. Its publication time is identical to the
frozen bundle time. Official commitment evidence is committed to the pinned
shared remote registry used for reservation.

Recovery requires the saved journal, evidence store and original pinned shared
remote:

```bash
PYTHONPATH=. ../../../venv/bin/python - <<'PY'
import json
from ats40 import recovery
print(json.dumps(recovery.recover_from_journal(
    "/secure/ats40/week17_recovery.json",
    evidence_store="<evidence-store>",
    pinned_remote="<pinned-shared-remote>",
    official=True), indent=2))
PY
```

Recovery verifies the journal and commitment digest, the pinned shared remote
record, missing/wrong remote, abort marker, shared remote reservation,
OpenSSL pre-cutoff receipts from two authorities/operators, existing frozen
bytes and exact bundle timestamp before any write. It samples a fresh trusted
clock; tests may pass `clock=` or `now_utc=` only as a trusted test clock.
Recovery never overwrites frozen records. A committed pre-cutoff journal may
be completed after cutoff using its committed pre-cutoff time; an uncommitted,
tampered, mismatched, aborted or expired journal fails closed before writes.
A second recovery reports `already_complete`.

## 5. Verify a fixed-week package

```bash
PYTHONPATH=. ../../../venv/bin/python -m ats40.verify_package verify-package \
  --package <package-dir> --roots-dir <independent-roots> \
  --code-repo <forecastedge-ats37-or-ats40 path> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --season 2026 --week 17
```

Use `--week 18` with a Week 18 package; use `--week 16` with the live Week 16
package. Wrong-week packages fail closed.

## 6. Reproduce legacy regressions and full evidence

Follow `evidence/REPRODUCE.md`. Expected reproduced counts: 628 existing
reported checks (513 prior + 104 prior targeted + 11 prior readiness tests),
plus 52 new targeted repair checks and 6 new recovery repair tests.

## 7. Failure handling

All gates fail closed. Never bypass a gate, extend an expired deadline, edit
frozen Week 16 artifacts, overwrite a frozen record, create an uncommitted
journal, add Path to grading, or create 2027 outcomes. NO BET.
