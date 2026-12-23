# ATS 4.0 Final Readiness Runbook (Research Only, NO BET)

All commands run from `forecastedge-ats40-readiness/research/spreads` with
`PY=../../../venv/bin/python` and `PYTHONPATH=.`. Do not edit the immutable
Week 16 package at `28c007a` worktree. No command deploys production or
creates a real Week 17/18 lock. The real Week 17-18 operational runbook is
`WEEK17_WEEK18_RUNBOOK.md`.

## 1. Run ATS 4.0 test suites

```bash
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40_final_readiness -v
```

Expected: original suite 12/12 OK; new targeted suite 11/11 OK. The new suite
includes the 104 targeted check matrices for ATS40-01..05.

## 2. Run the targeted repair evidence checks

```bash
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/reproduce_ats40_repairs.py
```

Expected: 104/104 PASS and Week 17 readiness
`WAITING_FOR_PUBLICATION_WINDOW`, `premature_lock_created: false`. Outputs:
`ats40_repair_checks.json`, `week17_plan.json`, `week18_plan.json`,
`week17_readiness_check.json`.

To include real prior-week completion status from the live Week 16 archive
(read-only, no lock creation), set:

```bash
export ATS40_READINESS_ARCHIVE="<live-package>/artifacts/archive"
export ATS40_READINESS_STORE="<live-package>/artifacts/store"
```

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

If publication is interrupted, keep the recovery journal written outside the
archive. Run:

```bash
PYTHONPATH=. ../../../venv/bin/python - <<'PY'
import json
from ats40 import recovery
print(json.dumps(recovery.recover_from_journal(
    "/secure/ats40/week17_recovery.json",
    evidence_store="<evidence-store>"), indent=2))
PY
```

Recovery never overwrites frozen records. A mismatching frozen file fails
closed and is left untouched. A second recovery reports `already_complete`.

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

Follow `evidence/REPRODUCE.md`. Expected reproduced counts: 513/513 prior
checks, plus 104/104 targeted repair checks and 11/11 new tests.

## 7. Failure handling

All gates fail closed with `OperationalGateError`,
`RuntimeGateError`, `ArchiveVerificationError`, `CryptoReceiptError`,
`AuthorityError`, `ReservationPolicyError`, `ReadinessError`,
`RecoveryError`, `TrustedTimeError` or `TimestampError`. Never bypass a gate,
extend an expired deadline, edit frozen Week 16 artifacts, overwrite a frozen
record, add Path to grading, or create 2027 outcomes. NO BET.
