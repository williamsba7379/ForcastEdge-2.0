# ATS 3.9 — Approved Option B and Standalone Evidence Packaging (Research Only, NO BET)

This isolated prospective research package is on branch
`research/forecastedge-spreads-ats-3-9`, based on ATS 3.8 commit
`fc4982b591bc6367c92e7c4949e34b43c9540104`. It implements the user-approved
Option B human-review policy `DISCLOSED_ABSENCE_ALLOWED` for prospective ATS
protocol versions only, and repairs standalone evidence packaging. It does not
modify ATS 3.1-3.7 locks, archives, receipts, reservations, schedules,
certification history, existing projects or the original 2027 validation
protocol. Research only, NO BET, no 2027 outcomes, no grading, no paid services,
no production deployment.

## Approval and policy

- `POLICY_APPROVAL.md`: records user approval of Option B on 2026-12-23 for
  prospective protocol versions only; not retroactive; Week 16 evidence unchanged.
- `PROTOCOL.md`: prospective ATS 3.9 protocol, runtime gates, verification and
  packaging requirements.
- `RUNBOOK.md`: prospective runbook and failure handling.
- `policy.py`: single approved-policy evaluator. Accepts consistent
  `true`/`PERFORMED` or `false`/`NOT_PERFORMED` (explicit disclosure). Missing,
  contradictory, unknown or other policy fails closed. Always reports absence as
  not human review.
- `runtime.py`: prospective publication, verification and grade gates using the
  same policy. Rejects missing timestamp proof, NO BET/no-2027 violations,
  retrospective policy claims, out-of-window publication, 2027 grading and early
  grading before `2026-12-29T04:30:00.000Z`.

## Verification and standalone packaging

- `verify_package.py`: ATS 3.9 independent verifier and CLI. Uses ATS 3.8
  hardening primitives, applies the approved ATS 3.9 policy to all five bound
  subjects, and adds standalone verification commands.
- `standalone.py`: creates a derived standalone bundle from an immutable source
  package. Adds missing `nfldata_monday_commit.json` and
  `nfldata_early_commit.json`, rewrites feature provenance and schedule coverage
  paths to package-relative/logical paths, adds portable reproduction scripts,
  recomputes only the derived bundle manifest, and proves source package and
  lock/archive manifest unchanged.
- `portable/build_week16_features_portable.py`: regenerates 16 feature rows from
  package-relative inputs and explicit `--spreads-dir`; refuses market inputs
  outside package root so output provenance remains portable.
- `portable/validate_locked_features_portable.py`: regenerates the 29 historical
  Week 13-14 games from package-relative raw stats and explicit `--spreads-dir`.
- `test_ats39.py`: unit failure-scenario tests plus optional live integration.

## Usage

From `forecastedge-ats39/research/spreads`:

```bash
../../../venv/bin/python -m unittest ats39.test_ats39 -v
```

Live integration env vars (optional):

```text
ATS39_LIVE_PACKAGE=<immutable live package path>
ATS39_ROOTS_DIR=<independent roots dir>
ATS39_CODE_REPO=<forecastedge-ats37 path>
ATS39_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e
ATS39_LIVE_REPO=<forecastedge-ats37-week16-live path>
ATS39_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441
ATS39_REPRO_DIR=<isolated reproduction dir>
ATS39_MONDAY_META=<raw monday commit API JSON>
ATS39_EARLY_META=<raw early commit API JSON>
```

CLI examples:

```bash
# Verify original immutable package under approved ATS 3.9 policy.
../../../venv/bin/python -m ats39.verify_package verify-package \
  --package <package> --roots-dir <roots> --code-repo <code-repo> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo <live-repo> \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --out result.json

# Build and verify a derived standalone bundle.
../../../venv/bin/python -m ats39.verify_package build-standalone \
  --source-package <package> --bundle <new-bundle-dir> \
  --monday-meta <monday-api.json> --early-meta <early-api.json>

../../../venv/bin/python -m ats39.verify_package reproduce-standalone \
  --package <new-bundle-dir> --code-repo <code-repo> --out-dir <repro-dir>

../../../venv/bin/python -m ats39.verify_package verify-standalone \
  --package <new-bundle-dir> --roots-dir <roots> --code-repo <code-repo> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo <live-repo> \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --repro-dir <repro-dir> --out standalone_result.json

# Check Weeks 17-18 isolated coverage.
../../../venv/bin/python -m ats39.verify_package schedule-coverage \
  --coverage <schedule_coverage.json> --raw-snapshot <late_snapshot.bin> \
  --captures <captures.jsonl> --production-schedule <data/nfl-schedule.json>
```

## Notes

- The ATS 3.9 policy is applied prospectively to new protocol runs and to
  explicit ATS 3.9 verification. It is not retroactive and does not relabel the
  ATS 3.7 Week 16 record or create any new Week 16 lock.
- The immutable ATS 3.7 package at `28c007a` remains the original source of
  record. Only derived bundle copies carry the packaging repair.
- Historical bound Path receipt bundles keep their original `ca_path` fields as
  immutable receipt data; ATS 3.9 verification uses independent roots and
  package anchors, not those paths. Feature provenance and reproduction inputs
  are repaired to package-relative paths, and new ATS 3.9 packages must include
  nfldata commit metadata.
- Actual test logs, raw verification evidence, commit metadata and hashes from
  this branch are under `evidence/`; see `evidence/EVIDENCE_REPORT.md` for the
  actual results and GO/NO-GO summary.
