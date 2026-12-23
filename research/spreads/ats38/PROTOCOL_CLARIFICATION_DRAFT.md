# DRAFT — Prospective Protocol Clarification for User Approval

**Status: DRAFT ONLY — NOT APPROVED, NOT APPLIED, NOT RETROACTIVE.**

This document prepares a prospective clarification of the confirmed ATS 3.7
human-review conflict. It does not modify `ats37/PROTOCOL.md`,
`ats37/WEEK16_RUNBOOK.md`, `ats37/operational.py`, the ATS 3.7 Week 16 lock,
archives, reservations, receipts, or any existing project. It must not be
applied to the already-published Week 16 evidence. Research only, NO BET.
Original 2027 validation protocol preserved. No 2027 outcomes.

## 1. Confirmed conflict (evidence)

- `forecastedge-ats37/research/spreads/ats37/WEEK16_RUNBOOK.md:137`:
  "pre-window evidence, stale/future timestamps or human review absent: stop. Do
  not extend deadlines, backdate or reconstruct a missed lock."
- `forecastedge-ats37/research/spreads/ats37/PROTOCOL.md:54`:
  "Independent timestamp proof is distinguished from independent human evidence
  review. Human evidence review status is `NOT_PERFORMED`."
- `forecastedge-ats37/research/spreads/ats37/operational.py:182-185`:
  `publish_strict` requires `independent_human_evidence_review is False` and
  `human_evidence_review_status == "NOT_PERFORMED"`. Lines 199-200 reject any
  other human-review claim (`verify_strict`).
- Live Week 16 bundles at commit `28c007ac5ae9c0fb5e901fb0074e9e961581b441`
  record `independent_human_evidence_review=false`,
  `human_evidence_review_status="NOT_PERFORMED"` and
  `independent_timestamp_proof=true` in secondary timestamps, Path timestamps,
  published records and feature provenance flags.
- The runbook's "human review absent: stop" instruction is not enforced by the
  timestamp publication/verification code; the live publication treats human
  review absence as expected while still requiring independent timestamps.

This is a protocol-text and runtime-policy inconsistency, not a hash or archive
tamper finding.

## 2. Proposed prospective policy setting (no default)

Future protocol versions must require an explicit human-review policy setting
in verification configuration/CLI. There is no default; missing or unknown
values fail closed. The policy applies prospectively only to future runs and to
future verification tooling; it does not change Week 16 evidence or certify it
retrospectively.

Allowed values for user decision:

### Option A — `HUMAN_REVIEW_REQUIRED`

Prospective rule:

- Verification requires `independent_human_evidence_review is true` and
  `human_evidence_review_status == "PERFORMED"` in every bound bundle/document.
- Any absence (`false`/`NOT_PERFORMED`) fails verification policy, even when
  independent RFC 3161 timestamps are valid.
- Contradictory, missing, non-boolean or unknown claims fail closed.
- Proposed wording if approved: "Independent timestamp proof does not satisfy
  human evidence review. A run may be certified only when independent human
  evidence review is true and status is PERFORMED; otherwise stop and do not
  publish a lock or archive."

Effect on current Week 16 package under ATS 3.8 verifier: all hash, receipt,
archive and schedule checks still pass, but the run fails policy checks because
the documented status is NOT_PERFORMED. No retrospective label change is made.

### Option B — `DISCLOSED_ABSENCE_ALLOWED`

Prospective rule:

- Verification accepts either consistent pair:
  - `true` + `"PERFORMED"` (human review performed), or
  - `false` + `"NOT_PERFORMED"` (human review absent with explicit disclosure).
- Independent RFC 3161 timestamp proof remains mandatory and separate.
- Any other pair or missing/non-boolean/unknown fields fails closed.
- Proposed wording if approved: "Human review absence is permitted only when
  every bundle/document explicitly discloses `independent_human_evidence_review
  = false` and `human_evidence_review_status = NOT_PERFORMED`; it must not be
  described as human review or used to imply human review. If required by the
  chosen run policy, absence stops publication."

Effect on current Week 16 package under ATS 3.8 verifier: passes all checks with
the absence explicitly disclosed by policy; nothing is retroactively certified
as human-reviewed.

## 3. Implementation status and decision requested

- `ats38/hardening.py` already implements both policy branches with fail-closed
  evaluator behavior and no default policy.
- `ats38/verify_package.py` requires `--policy` and applies it to secondary
  timestamps, Path timestamps, published records and feature provenance flags.
- Tests cover unset/unknown policy, both allowed branches, and contradictory
  claims.
- **User approval is required before any policy choice is treated as operative
  or any ATS 3.7 document/runtime code is changed.** Until approval, ATS 3.8
  remains isolated research verification code only.

Decision requested: choose Option A (`HUMAN_REVIEW_REQUIRED`) or Option B
(`DISCLOSED_ABSENCE_ALLOWED`) for a future prospective protocol version. Do not
backdate or apply the choice to the existing Week 16 record.
