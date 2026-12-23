# ATS 4.0 Operational Hardening Package

Research only. **NO BET.** Prospective only. Not merged, not deployed, no paid
services, no real Week 17/18 lock or grade.

ATS 4.0 continues from verified ATS 3.9 commit
`5623603588e1f9df8193d997f6c4c2d002f5bbf6` on branch
`research/forecastedge-spreads-ats-4-0`. It repairs ATS39-01 through ATS39-06
in the actual publication/Path/grading execution path and generalizes archive
and package verification for Weeks 16-18.

## Modules

- `timeparse.py`: strict UTC parsing; rejects timezone-naive timestamps.
- `protocol.py`: fixed Week 16/17/18 windows and grading deadlines; preserves
  approved prospective Option B policy and NO BET.
- `crypto.py`: actual OpenSSL RFC 3161 receipt verification with pinned
  roots, strict time checks, minimum two independent authorities/operators and
  rejection of Boolean-only proof.
- `runtime.py`: mandatory complete timing/season preflight, evidence window
  gate, cryptographic publication/verification gates, recursive unauthorized
  Path-grading rejection and week-specific grading gate.
- `archive.py`: generalized Weeks 16-18 archive and separate Path archive
  verification, binding, manifest chain and explicit Path no-grading checks.
- `operational.py`: actual `publish_strict`, `publish_path_strict`,
  `verify_strict` and `grade_strict` execution path.
- `verify_package.py`: generalized package verifier with `--season` and
  `--week`; supports Week 16 live packages and synthetic Week 17/18 packages.
- `rehearsals.py`: synthetic Week 17/18 operational rehearsals with missing
  evidence, expired deadlines, duplicate reservations, false timestamps,
  tampered receipts, unauthorized Path grading and premature/missing grading.
- `package_fixture.py`: synthetic Week 17/18 package fixture builder for
  end-to-end verifier tests.
- `test_ats40.py`: 12 tests covering ATS39-01..06, integrated publication path
  aborts, generalized verifier and operational rehearsals.

## Evidence

Generated actual execution evidence is in `evidence/`, including
`EVIDENCE_REPORT.md`, `ats40_evidence_summary.json`,
`ats40_rehearsals_week17_week18.json` (76/76 checks),
`ats40_live_week16_verify.json` (30/30 checks),
`ats40_synthetic_package_verify_week17.json` (27/27) and
`ats40_synthetic_package_verify_week18.json` (27/27), plus reproduced legacy
regression logs and offline portable reproduction evidence.

## Quick check

```bash
cd forecastedge-ats40/research/spreads
PYTHONPATH=. ../../../venv/bin/python -m unittest ats40.test_ats40 -v
```

See `PROTOCOL.md`, `RUNBOOK.md`, `POLICY_APPROVAL.md` and
`evidence/REPRODUCE.md`.
