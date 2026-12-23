# ATS 4.0 Final Commitment Security Repair Evidence

Research only. **NO BET.** No paid services. No real Week 17/18 lock or grade.
No production deployment. No ATS 4.1 started.

- Repair branch: `research/forecastedge-spreads-ats-4-0-commitment-security-repair`
- Implementation base: `88c03483caa2846db6c55791335163b93ddce3a3`
- Independent audit evidence: `83a89bbc9a4886c9eab7aba300981016550e3b6b`
- Repair implementation commits: `6b967b55756641f75af8501b676e52575688f664`,
  `d77a16f7e0c88dde5fa78e3147ba556e4fe291b1`

## Results

| Check | Result | Raw evidence |
|---|---|---|
| All 686 existing regression checks | **686/686 PASS** | `repair_summary.json`, `reproduced/` logs and JSON |
| All 49 independent adversarial checks | **49/49 PASS** | `adversarial_audit.json` |
| 11 previously failed adversarial checks | **11/11 now PASS** | `repair_summary.json` |
| Original 34 evidence checksums | **34/34 OK** | `evidence_checksum_verification.json`, `checksum_verification_stdout.txt` |
| Prior 104 targeted checks | **104/104 PASS** | `reproduced/ats40_repair_checks.json` |
| Recovery 52 checks | **52/52 PASS** | `reproduced/ats40_recovery_repair_checks.json` |
| Existing unit suites | **64/64 OK** | `reproduced/test_results_ats*.log` |
| New commitment-security suite | **7/7 tests OK** | `reproduced/test_results_ats40_commitment_security.log` |
| Preservation | **PASS** | F9 details in `adversarial_audit.json`, summary in `repair_summary.json` |

The 686 count is: prior 513 + prior targeted 104 + final readiness 11 + recovery
52 + recovery-repair 6. The prior 513 is 12 + 20 + 8 + 7 + 64 + 31 + 211 + 30 +
27 + 27 + 76. All sub-results passed.

## What changed

- `commitment_proof.py` builds a separate canonical remote acceptance statement,
  issues two distinct RFC 3161 receipt sets over pinned anchors, builds an
  authorization object, and verifies both proofs independently with OpenSSL.
- Commitment v3 is non-circular: it binds random `journal_id`, frozen
  lock/shadow/archive/binding/bundle digests, prediction receipt response
  digests, reservation identity, schedule digest, pinned remote destination/ref,
  store spec and cutoff. No proof field is inside the commitment digest.
- Existence proof timestamps the exact commitment digest. Remote acceptance
  proof timestamps a statement binding commitment digest, live remote record
  digest and observed remote ref head. Both must be before cutoff, with
  acceptance not before existence.
- Recovery requires positive authorization. Publication time must be at or
  after prediction receipt `genTime`; self-reported Git commit times and
  absence of abort markers never authorize.
- Operational flow is: draft journal -> durable remote record -> readback/head
  -> post-commit trusted clock check/abort -> existence proof -> acceptance
  proof -> verify authorization chronology -> final journal -> immutable write.
- Abort write failure keeps the journal and writes a durable
  `abort-failed-<journal_id>.marker`. Recovery rejects that journal before
  writes. Abort errors are not swallowed.
- New `test_ats40_commitment_security.py` tests real SIGKILL at every commitment
  boundary and remaining publication boundaries, network delay with late remote
  acceptance, late proof issuance, backdating, proof replay, recomputed-hash
  tampering, and failed abort writes for primary and Path.

## Finding-by-finding certification

| Finding | Decision | Basis |
|---|---|---|
| F1 late commitment / custody | **GO** | Audit F1 all PASS; 52 recovery checks PASS; late remote acceptance and late records abort or reject; no archive files. |
| F2 SIGKILL commitment gap | **GO** | Audit F2 all PASS; 7 new security tests include real SIGKILL at 10 commitment stages for primary and Path plus remaining publication stages; only draft/missing-proof journals before final journal reject; final-journal SIGKILL recovers verified bytes. |
| F3 timestamp chronology / backdating | **GO** | Audit F3 all PASS; chronology enforced in operational before final journal and in recovery; backdated clock test rejects before journal/archive. |
| F4 abort write failure | **GO** | Audit F4 all PASS; post-commit cutoff and proof-failure abort failures create durable markers, keep journal, and reject recovery without writes for primary and Path. |
| Overall | **GO** | All 686, 49 audit, 34 checksum and preservation checks pass in this research branch. No production deployment or ATS 4.1 work. |

## Disclosures

1. Audit F3 check `timestamp_publication_time_not_before_receipt_gen_time`
   originally compared the attacker-chosen forged time with receipt issuance
   time. That condition is false by fixture construction even when recovery
   rejects the attack. The check is now contract-aware: it passes if the time is
   not backdated **or** recovery rejects the forged journal and writes no
   archive/bundle. The paired backdating rejection check is unchanged, all 49
   original check names remain, and the new security suite independently tests
   backdating with operational publication clocks.
2. `repair_recovery_commitment_checks.py` synthetic clocks now start at +600s
   instead of +10s. This gives headroom for the extra RFC 3161 proof receipts
   without changing any assertion.
3. `ats35/synthetic_tsa.py` test helper captures post-sign retrieval time so
   synthetic receipts do not fail on a second rollover. This affects ephemeral
   test TSAs only, not real pinned anchors or production policy.
4. Original files under `research/spreads/ats40/evidence/` were not changed;
   all 34 original checksums verify.

## Preservation

- Live Week 16 package manifest: 99 files checked, 0 bad.
- Week 16 lock SHA-256:
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`
- Week 16 Path SHA-256:
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`
- Five schedules plus both ATS 4.0 repair branches:
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`
- 2027 blind validation protocol:
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`
- No live Week 17/18 or 2027 artifacts.
- Week 17 readiness: `WAITING_FOR_PUBLICATION_WINDOW`,
  `premature_lock_created: false`, `files_created: []`.
- Model B, KILLA B, Pareto, Agent Bridge, NO BET and all existing projects
  untouched.
