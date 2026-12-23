# ATS 4.0 Runbook (Research Only, NO BET)

All commands run from `forecastedge-ats40/research/spreads` with
`PY=../../../venv/bin/python` and `PYTHONPATH=.`. Do not edit the immutable
Week 16 package at `28c007a` worktree. No command deploys or creates a real
Week 17/18 lock.

## 1. Run ATS 4.0 tests

```bash
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
```

Expected: 12 tests OK.

## 2. Run Week 17/18 synthetic rehearsals

```bash
PYTHONPATH=. ../../../venv/bin/python - <<'PY'
import json
from ats40 import rehearsals
r = rehearsals.run_all_rehearsals()
print(json.dumps({"status": r["status"], "passed": r["checks_passed"],
                  "total": r["checks_total"]}, indent=2))
PY
```

Expected: PASS, 76/76 checks (38 checks per week). Ephemeral keys and synthetic
evidence only; no real lock is created.

## 3. Verify a fixed-week package

```bash
PYTHONPATH=. ../../../venv/bin/python -m ats40.verify_package verify-package \
  --package <package-dir> --roots-dir <independent-roots> \
  --code-repo <forecastedge-ats37-or-ats40 path> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --season 2026 --week 17
```

Use `--week 18` with a Week 18 package; use `--week 16` with a Week 16
package. A package for a different week is rejected.

For live immutable Week 16 verification:

```bash
PYTHONPATH=. ../../../venv/bin/python -m ats40.verify_package verify-package \
  --package "$W/forecastedge-ats37-week16-live/audit/ats37_week16_live" \
  --roots-dir "$W/scratch/ats38_audit/roots" \
  --code-repo "$W/forecastedge-ats37" \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --season 2026 --week 16 \
  --live-repo "$W/forecastedge-ats37-week16-live" \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --repro-dir "$W/scratch/ats39_final_repro" \
  --out ats40/evidence/ats40_live_week16_verify.json
```

Expected: 30/30 checks passed. Wrong-week packages fail closed.

## 4. Reproduce legacy regressions

Set the ATS39 live environment variables documented in
`../ats39/evidence/REPRODUCE.md`, then run:

```bash
PYTHONPATH=. ../../../venv/bin/python -m unittest ats37.test_ats37 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats38.test_ats38 -v
PYTHONPATH=. ../../../venv/bin/python -m unittest ats39.test_ats39 -v
```

Expected: 20/20, 8/8 and 7/7 OK.

## 5. Build evidence and verify checksums

```bash
# With optional ATS40_LIVE_* env vars for live Week 16 verification:
PYTHONPATH=. ../../../venv/bin/python ats40/evidence/build_evidence.py
cd ats40/evidence && sha256sum -c EVIDENCE_SHA256SUMS.txt
```

## 6. Failure handling

All ATS 4.0 gates fail closed with `OperationalGateError`,
`RuntimeGateError`, `ArchiveVerificationError`, `CryptoReceiptError`,
`TimestampError` or TSA/reservation errors. Never bypass a gate, extend an
expired deadline, modify a frozen Week 16 artifact, add Path rows to grading,
or create 2027 outcomes. NO BET.
