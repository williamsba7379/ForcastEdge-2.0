# ATS 3.9 Prospective Protocol — Approved Option B and Standalone Evidence Packaging

**Research only. NO BET. No paid services. No production changes. No 2027 outcomes.**
Original 2027 blind validation protocol preserved. Existing Week 16 locks,
archives and certification history are immutable.

## 1. Scope and approval

ATS 3.9 is an isolated prospective research protocol on branch
`research/forecastedge-spreads-ats-3-9`, based on ATS 3.8 commit
`fc4982b591bc6367c92e7c4949e34b43c9540104`. It implements the user-approved
Option B policy `DISCLOSED_ABSENCE_ALLOWED` for prospective ATS protocol
versions only. The approval record is in `POLICY_APPROVAL.md`.

The policy is not retroactive. It does not modify the ATS 3.7 Week 16 evidence
at `28c007ac5ae9c0fb5e901fb0074e9e961581b441`, any prior lock, archive, receipt,
reservation, schedule or original certification history. Existing documents are
evaluated explicitly by ATS 3.9 verification; they are not rewritten.

## 2. Approved human-review policy

Every bound bundle/document must disclose a consistent human-review pair:

- `independent_human_evidence_review = true` and
  `human_evidence_review_status = "PERFORMED"`, or
- `independent_human_evidence_review = false` and
  `human_evidence_review_status = "NOT_PERFORMED"` (explicit disclosed absence).

Independent RFC 3161 timestamp proof remains mandatory and separate. It must
never be described as human review. Disclosed absence must never be described
as human review or used to imply human review. Missing fields, non-boolean
values, unknown statuses, contradictory pairs, unknown policies or any policy
other than the approved ATS 3.9 policy fail closed.

The same rule is enforced in:

- `policy.py` (single evaluator used by runtime gates and verification);
- `runtime.py` (prospective publication, verification and grade gates);
- `verify_package.py` (all five bound subjects: secondary timestamps, Path
  timestamps, secondary published, Path published, feature provenance flags);
- `standalone.py` (standalone packaging verification);
- `PROTOCOL.md`, `RUNBOOK.md`, `POLICY_APPROVAL.md` and `README.md`.

## 3. Runtime gates

- Publication gate: requires NO BET, research-only, no-2027 handling,
  independent timestamp proof, no retrospective policy application, no deadline
  extension, valid in-window timing when supplied, and the approved human-review
  disclosure. Human-review absence is accepted only with explicit disclosure
  and remains reported as `human_evidence_review_performed=false`.
- Verification gate: applies the same policy and rejects contradictory claims
  and any Path archive marked as included in grading.
- Grade gate: rejects 2027 season grading and rejects grading before
  `2026-12-29T04:30:00.000Z` (no early grading).
- No runtime gate creates a Week 16 lock or changes existing schedules.

## 4. Standalone evidence packaging repair (prospective)

The ATS 3.7 Week 16 package had a packaging gap: it omitted
`nfldata_monday_commit.json` and `nfldata_early_commit.json`, stored absolute
workspace paths in `feature_provenance.json`, and depended on a fixed workspace
layout for reproduction scripts. The immutable source package is not edited.
ATS 3.9 adds a derived standalone bundle builder (`standalone.py`) and portable
scripts (`portable/`):

- includes `artifacts/provenance/nfldata_monday_commit.json` and
  `artifacts/provenance/nfldata_early_commit.json` matching provenance commit
  SHA and committer time;
- stores Monday, early and late market input paths package-relative and verifies
  their SHA-256 and byte sizes;
- removes the absolute workspace path from `schedule_coverage.json` by replacing
  it with the logical reference `code_repo:data/nfl-schedule.json`;
- adds package-relative portable reproduction scripts that resolve package data
  from the package root and accept `--spreads-dir` for the locked code
  repository;
- recomputes only the derived bundle's `results/package_sha256.txt` after all
  repairs, and records a `standalone_packaging_manifest.json`;
- leaves the source package manifest, lock SHA, archive manifest, receipts and
  reservations unchanged and verifies the source package before and after.

Historical bound Path receipt bundles contain their original `ca_path` fields;
these are immutable bound receipt fields, not reproduction dependencies. ATS 3.9
verification uses independently supplied roots and the package anchors, not
those historical paths. For new ATS 3.9 packages, provenance and reproduction
inputs must be package-relative and include the nfldata commit metadata.

## 5. Verification and reproduction

`ats39.verify_package` verifies the original package or a derived standalone
bundle independently:

- recomputes package hash manifest, canonical lock/binding, Path archive,
  archive manifest chain, model source hashes from the locked dev commit, raw
  timestamps receipts via OpenSSL against independently supplied roots, schedule
  coverage for Weeks 16-18 from the raw late CSV, and reproduction artifacts;
- requires production schedule to remain Weeks 15-16 only (no schedule edits);
- applies the approved Option B policy to all five bound subjects;
- standalone verification adds checks for portable provenance paths, bound
  nfldata commit metadata, path-free portable scripts and manifest coverage.

Portable reproduction regenerates all 16 Week 16 feature rows and the 29
historical Week 13-14 games (14 + 15) from package-relative inputs and the
locked code repository. Rows and historical output must be byte-identical to the
packaged copies. Failure of any check stops with a nonzero exit.

## 6. Preservation constraints

- Existing Week 16 locks, archives, receipts, reservations and certification
  history are not modified or retrospectively certified.
- NO BET remains in force. Path remains ungraded and outside locked ATS 3.4
  archive rows.
- Original 2027 blind validation protocol is preserved; no 2027 outcomes and no
  2027 season rows are created or graded.
- All five production schedules and existing projects are unchanged.
- No paid services, production deployment, force push or early grading.
- Earliest final-score capture remains `2026-12-29T04:30:00.000Z`; ATS 3.9 does
  not grade Week 16 or any future outcomes during this research task.
