# ATS 3.6 Custody and First-Lock Evidence

Research only, NO BET. All synthetic audit evidence uses ephemeral test TSAs
and is clearly marked synthetic. No real 2026 lock exists at 2026-12-20.

## Two Separate Claims

1. **Independent cryptographic timestamp proof**: pinned RFC 3161 TSA receipts
   prove that a specific binding digest existed at or before a TSA genTime and
   that the token signature chains to a pinned root. This binds the complete
   prediction archive, evidence manifest, model versions, game IDs, market
   snapshot, feature/schedule digests and Path shadow digest.
2. **Independent human evidence review**: does not exist in ATS 3.6. Collectors
   are not independent reviewers. Every bundle states
   `independent_timestamp_proof=true`, `independent_human_evidence_review=false`
   and `human_evidence_review_status=NOT_PERFORMED`.

Collector hashes, local chains and embedded store timestamps are not
independent proof. Pending OpenTimestamps proofs are not completed timestamp
certification.

## Live Probe Results (2026-12-20)

- `live_tsa_receipts.json`: all 4 pinned authorities verified (FreeTSA,
  DigiCert, Sectigo, GlobalSign), 4 distinct operators, 4 receipts, purpose
  `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`, no lock created.
- `live_fallback_probe.json`: FreeTSA forced to
  `http://127.0.0.1:9/ats36-unreachable`; two failed FreeTSA attempts, then
  DigiCert and Sectigo verified. Two distinct operators; no lock created.
- Both probes verify offline against `anchors.json` and `anchors/*.pem` with
  pinned root hashes.

## Complete Binding Verification

`custody.prepare_ats36_lock` and `write_ats36_lock` verify:

- payload with locked `archive.validate_payload`;
- season not 2027 or later;
- mandatory evidence manifest: valid digest, all required evidence classes,
  every entry strictly before cutoff and lock time, manifest `as_of_utc`
  strictly before cutoff and not after lock time, store verification;
- Path shadow: correct version/model, research only NO BET, preserves 2027
  protocol, every game and mode exactly once, probabilities valid;
- complete binding equality and digest, including all 5 model versions/sources,
  16 game IDs, 16 market snapshots, manifest summary, feature/schedule/Path
  digests;
- RFC 3161 receipts: valid CMS, valid message imprint, pinned root chain,
  genTime >= lock time, genTime < cutoff, retrieved < cutoff, requested/now not
  future beyond clock skew, at least 2 distinct authorities and 2 operators.

## First-Lock Protection Tests

`concurrency.py` runs separate OS processes from two different worktrees
(`research/` and the separate audit worktree) against shared test paths:

- Local file registry race with conflicting digests: exactly one winner.
- Git ref registry race with conflicting digests on a local bare Git remote:
  exactly one winner, single reservation ref.
- Same payload concurrent submissions to one archive: exactly one writer wins;
  the other receives duplicate lock error; archive verifies with one lock.
- Conflicting digest concurrent submissions: exactly one digest wins; the
  archive verifies only that winner; no second lock exists.
- Duplicate archive copy: identical lock and binding verified; tampering lock,
  shadow or bundle is rejected.
- Replacement attempt: rejected; original lock bytes and digest are unchanged.
- Conflicting reservation: rejected for different digest or holder.
- Network outage: reservation remains with no lock/shadow; conflicting digest
  is still blocked; retry by same holder/digest succeeds.
- Transient TSA failure: retry recovers; permanent primary failure falls back
  to a distinct operator; total outage fails closed.
- Git registry outage/unavailable remote fails closed.
- Separate physical hosts were not available. Cross-host capability relies on
  Git's atomic create-only ref update; it is tested with two process/worktree
  cwds and a local bare remote. Local registry is explicitly one-host/shared
  filesystem only.

## Rehearsal Negative Checks (Synthetic Only)

The synthetic rehearsal (`rehearse.py`, 32/32 checks) verifies rejection of:

- forged receipt response, duplicate authority, missing receipt, replaced
  receipt response, delayed retrieved time, clock manipulation before genTime,
  invalid trust chain;
- tampered model version, game ID, market snapshot, evidence manifest;
- bad/partial manifest, late lock write, post-cutoff evidence and post-cutoff
  capture;
- partial publication (missing timestamp bundle), interrupted execution
  (orphan shadow only), duplicate lock and duplicate grade;
- total network outage with no verified fallback;
- pending OTS classified not completed;
- any claim of independent human review;
- Path shadow invalid/not separate and 2027 lock rejection.

## Residual Limits

- No real lock or receipt bundle for Week 16 exists; window closes are fixed.
- No independent human review, no executable multi-book odds, no true CLV.
- No physical two-host test and no production or paid service usage.
- Three of sixteen Week 15 games are final at capture time; pre-window captures
  are not eligible.
