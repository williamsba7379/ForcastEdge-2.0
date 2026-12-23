# ATS 3.8 Independent Verification Hardening (Research Only, NO BET)

This isolated research package adds verification hardening on branch
`research/forecastedge-spreads-ats-3-8`, based on development commit
`56172bc365918d6ad22f077d93dd3721d8e86c8e`. It does not modify ATS 3.1-3.7
code, locks, archives, protocols, schedules, grades, production data, the
original 2027 validation protocol, or any existing project.

## Purpose

1. Independently recompute canonical lock, Path shadow, Path archive and
   timestamp bindings from raw bytes and locked source files at the dev commit.
   Stored custody summaries are checked, never trusted.
2. Verify RFC 3161 receipt records and raw tokens with OpenSSL against
   independently downloaded pinned roots, including message imprint, query and
   reply digest, nonce, genTime, serial, signer certificate chain/EKU and
   response base64/raw file hashes.
3. Enforce an explicit human-review policy on every bundle/document. The policy
   has no default: unset or unknown policy fails closed. Contradictory claims
   (`True` with `NOT_PERFORMED`, `False` with `PERFORMED`, non-boolean values,
   unknown statuses or missing fields) fail closed.
4. Verify the archive manifest hash chain, source lock and Path archive record
   integrity, lock/Path timestamp bundle self-digests and published/verified
   links.
5. Verify isolated Weeks 17-18 schedule coverage from the raw nflData CSV while
   requiring the production schedule to remain Weeks 15-16 only. Calendar 2027
   dates for the 2026 season are distinguished from 2027 season outcomes.
6. Verify regenerated feature rows and historical 29-game reproduction
   artifacts against the committed package.

## Files

- `protocol.py`: fixed constants, model specs and policy names.
  `HUMAN_REVIEW_POLICY_REQUIRED` and `HUMAN_REVIEW_POLICY_DISCLOSED_ABSENCE` are
  prospective policy names; neither is applied retroactively.
- `hardening.py`: independent canonical binding/manifest/Path/receipt/schedule/
  reproduction functions.
- `verify_package.py`: CLI and wall-clock-free package verification. It requires
  `ROOTS_DIR` with independently downloaded TSA root files and fails closed if
  they are missing or do not match pinned DER SHA-256 values.
- `test_ats38.py`: regression tests, including optional live-package
  integration via environment variables.
- `PROTOCOL_CLARIFICATION_DRAFT.md`: prospective clarification draft for user
  approval; marked DRAFT and not approved or applied.

## Usage

Run tests from `forecastedge-ats38/research/spreads`:

```bash
../../../venv/bin/python -m unittest ats38.test_ats38 -v
```

Optional live package integration:

```bash
ATS38_LIVE_PACKAGE=/path/to/live/audit/ats37_week16_live \
ATS38_ROOTS_DIR=/path/to/independently_downloaded_roots \
ATS38_CODE_REPO=/path/to/forecastedge-ats37 \
ATS38_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e \
ATS38_LIVE_REPO=/path/to/forecastedge-ats37-week16-live \
ATS38_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
ATS38_REPRO_DIR=/path/to/isolated_reproduction_dir \
../../../venv/bin/python -m unittest ats38.test_ats38 -v
```

CLI:

```bash
../../../venv/bin/python -m ats38.verify_package verify-package \
  --package /path/to/package \
  --roots-dir /path/to/independently_downloaded_roots \
  --code-repo /path/to/forecastedge-ats37 \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo /path/to/forecastedge-ats37-week16-live \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --repro-dir /path/to/isolated_reproduction_dir \
  --policy DISCLOSED_ABSENCE_ALLOWED \
  --out result.json
```

`--policy` is required. Other subcommands:

```bash
../../../venv/bin/python -m ats38.verify_package human-review \
  --subject bundle.json --policy DISCLOSED_ABSENCE_ALLOWED

../../../venv/bin/python -m ats38.verify_package schedule-coverage \
  --coverage schedule_coverage.json --raw-snapshot late_snapshot.bin \
  --captures captures.jsonl --production-schedule data/nfl-schedule.json
```

## Notes

- The live Week 16 package contains `independent_human_evidence_review=false`
  and `human_evidence_review_status="NOT_PERFORMED"`. Under prospective policy
  `DISCLOSED_ABSENCE_ALLOWED`, the live package passes independent verification
  with the absence explicitly disclosed. Under `HUMAN_REVIEW_REQUIRED`, the
  same package fails only the human-review policy checks; no hashes are
  retroactively changed and no lock is created.
- The committed live package omits `nfldata_monday_commit.json` and
  `nfldata_early_commit.json` needed by its provenance builder and stores
  absolute workspace paths in `feature_provenance.json`. This is documented as a
  packaging gap, not an archive integrity failure. Independent reproduction
  used fresh public commit metadata and packaged raw inputs.
- Research only, NO BET. No 2027 outcomes are created, accessed or graded. No
  production deployment or paid service is used.
