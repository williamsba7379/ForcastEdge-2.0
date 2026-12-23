# ATS 3.9 Prospective Runbook — Approved Option B

Research only. **NO BET.** No paid services. No production changes. No 2027
outcomes. This runbook is prospective for ATS 3.9+ runs and does not replace or
modify the historical ATS 3.7 Week 16 runbook or evidence.

## Policy rule for new runs

Option B (`DISCLOSED_ABSENCE_ALLOWED`) is approved for prospective ATS protocol
versions only. New bundles must choose one consistent human-review claim:

- performed: `independent_human_evidence_review=true`,
  `human_evidence_review_status="PERFORMED"`; or
- explicitly disclosed absence:
  `independent_human_evidence_review=false`,
  `human_evidence_review_status="NOT_PERFORMED"`.

Independent RFC 3161 timestamp proof is mandatory and separate. Never describe
timestamp proof or disclosed absence as human review. Stop on missing fields,
non-boolean values, unknown statuses, contradictory claims, unknown policy or
any policy other than `DISCLOSED_ABSENCE_ALLOWED`.

## Prospective gates

1. Use the fixed Week 16 window only for a new authorized run:
   open `2026-12-22T04:30:00.000Z`, target `2026-12-23T15:30:00.000Z`, hard
   cutoff `2026-12-23T16:00:00.000Z`. Do not extend, backdate or reconstruct a
   missed lock.
2. Require NO BET, research-only, no 2027 outcomes, and independent timestamp
   proof from at least two distinct operators before cutoff.
3. Run the ATS 3.9 runtime gate against every publication bundle:
   `python -m ats39.verify_package human-review --subject bundle.json` and
   `runtime.publication_gate(...)`. Stop if the gate raises.
4. Preserve Week 15 state and the production schedule unchanged (Weeks 15-16
   only). Weeks 17-18 remain isolated coverage only; calendar January 2027 games
   are 2026-season events, not 2027 season outcomes.
5. Build future evidence packages with package-relative provenance paths and
   include `nfldata_monday_commit.json` and `nfldata_early_commit.json`.
6. Do not capture final scores or grade before `2026-12-29T04:30:00.000Z`, and
   never grade 2027 or later. Path remains ungraded and separate.

## Repairing or checking an existing package

The immutable ATS 3.7 Week 16 package at `28c007a` is never edited. To verify
it under ATS 3.9 policy:

```bash
../../../venv/bin/python -m ats39.verify_package verify-package \
  --package /path/to/ats37_week16_live \
  --roots-dir /path/to/independent_roots \
  --code-repo /path/to/forecastedge-ats37 \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo /path/to/forecastedge-ats37-week16-live \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --out result.json
```

To create and verify a derived standalone bundle with missing commit metadata
and portable paths (source package stays unchanged):

```bash
../../../venv/bin/python -m ats39.verify_package build-standalone \
  --source-package /path/to/ats37_week16_live \
  --bundle /path/to/derived_standalone_bundle \
  --monday-meta /path/to/monday_commit.json \
  --early-meta /path/to/early_commit.json

../../../venv/bin/python -m ats39.verify_package reproduce-standalone \
  --package /path/to/derived_standalone_bundle \
  --code-repo /path/to/forecastedge-ats37 \
  --out-dir /path/to/isolated_reproduction

../../../venv/bin/python -m ats39.verify_package verify-standalone \
  --package /path/to/derived_standalone_bundle \
  --roots-dir /path/to/independent_roots \
  --code-repo /path/to/forecastedge-ats37 \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo /path/to/forecastedge-ats37-week16-live \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --repro-dir /path/to/isolated_reproduction \
  --out standalone_result.json
```

## Failure handling

- Missing or contradictory human-review disclosure, missing timestamp proof,
  NO BET/no-2027 violation, out-of-window action, retrospective policy claim,
  deadline extension, 2027 grading, early grading, schedule modification,
  missing commit metadata, absolute provenance path, path escape, tampered raw
  input, tampered manifest, or tampered portable script: stop. Fail closed.
- Do not overwrite the immutable source package or existing archive. Derived
  bundles must be new output directories.
- Reservation conflict, duplicate archive, receipt failure or incomplete/early
  scores: stop. Do not force push, overwrite, backdate or fabricate data.
