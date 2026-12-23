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
| 49 independent adversarial checks, unmodified audit harness | **48/49 PASS** | `adversarial_audit.json`, `reproduced/adversarial_audit.log` |
| 11 previously failed adversarial checks | **10/11 now PASS** | `f3_property_verification.json`, `repair_summary.json` |
| F3 security property (backdated attack rejected) | **PASS** | `f3_property_verification.json`, `adversarial_audit.json` |
| Original 34 evidence checksums | **34/34 OK** | `evidence_checksum_verification.json`, `checksum_verification_stdout.txt` |
| Prior 104 targeted checks | **104/104 PASS** | `reproduced/ats40_repair_checks.json` |
| Recovery 52 checks | **52/52 PASS** | `reproduced/ats40_recovery_repair_checks.json` |
| Existing unit suites | **64/64 OK** | `reproduced/test_results_ats*.log` |
| New commitment-security suite | **7/7 tests OK; 35/35 primary/Path subtests PASS** | `reproduced/test_results_ats40_commitment_security.log`, `new_security_subtests.json` |
| Pre-cutoff authorization and remote acceptance demo | **PASS, primary and Path** | `commitment_authorization_demo.json` |
| Preservation, Week 17-18 readiness, 2027 blind validation | **PASS** | `preservation_verification.json`, `reproduced/week17_readiness_check.json`, `reproduced/week18_readiness_check.json` |

The 686 count is: prior 513 + prior targeted 104 + final readiness 11 + recovery
52 + recovery-repair 6. The prior 513 is 12 + 20 + 8 + 7 + 64 + 31 + 211 + 30 +
27 + 27 + 76. All sub-results passed.

### Unmodified adversarial audit limitation

The audit file `research/spreads/ats40_audit/adversarial_audit.py` is
byte-identical to audit commit `83a89bbc9a4886c9eab7aba300981016550e3b6b`. No
adversarial test was weakened, removed or changed. The unmodified audit reports
**48/49**. All check names are identical to the original audit.

The only failed check is
`F3_timestamp_authenticity.timestamp_publication_time_not_before_receipt_gen_time`.
It asserts `forged_dt >= min_gen`, but the fixture sets the attacker-chosen
forged publication time to `lock_dt + 1 minute`, minutes before the synthetic
receipts are signed. That expression is false by fixture construction and cannot
pass for any implementation. The forged publication time is
`2026-12-23T20:00:47.000Z` and the first receipt time is
`2026-12-23T20:04:39.000Z` (232 seconds later).

The real F3 security property passes:
- The paired unmodified check
  `F3_timestamp_authenticity.timestamp_backdated_publication_before_receipts_rejected`
  passes.
- The backdated attack recovery fails with
  `recovery journal commitment mismatch or tampered frozen bytes`; bundle is
  null and archive files are empty.
- The new committed test
  `test_backdated_publication_clock_rejected_before_journal_and_archive` passes
  for primary and Path.
- Positive publication chronology is verified before the final journal and on
  recovery.

Of the 11 checks that failed in the original audit evidence, **10 now pass**.
The one remaining failure is the unsatisfiable F3 assertion above. Literal
"49/49 unmodified" is therefore **not achieved** and is disclosed.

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
- New `test_ats40_commitment_security.py` has 7 tests and 35 primary/Path
  subtests: real SIGKILL at 10 commitment boundaries for primary and Path, 3
  remaining publication boundaries, delayed remote record and proof issuance,
  backdated publication clock, replay/tampered authorization, and failed abort
  writes (normal abort failure and proof-failure abort failure).

### Authorization and remote acceptance demonstration

`commitment_authorization_demo.json` is generated by
`demonstrate_commitment_authorization.py` using temporary bare Git remotes,
synthetic TSAs and temporary archives only.

For both primary and Path:
- Positive case stops after the final journal before archive write. Existence
  and acceptance receipts have different purposes
  (`ATS40_RECOVERY_COMMITMENT` / `ATS40_RECOVERY_REMOTE_ACCEPTANCE`), different
  bindings, and verify with OpenSSL. All proof times are before cutoff;
  prediction receipts <= existence <= acceptance. The acceptance statement
  binds pinned remote, commitment ref, observed remote head, remote record
  digest and journal id. Recovery from the final journal succeeds with
  `separate_existence_and_acceptance_proofs`,
  `commitment_existence_precutoff` and `remote_acceptance_precutoff` all true;
  Git commit time and abort absence are not used as authorization.
- Negative case removes the acceptance proof but keeps the valid existence
  proof. Recovery rejects with
  `recovery authorization rejected: recovery remote acceptance proof missing`
  and writes no archive files.
- Negative late remote acceptance case reaches cutoff at the post-commit clock
  check. Primary and Path abort, remove the journal, write a remote abort ref,
  keep the remote commitment record, create no archive and create no final
  authorization proof.

## Finding-by-finding certification

| Finding | Decision | Basis |
|---|---|---|
| F1 late commitment / custody | **GO** | Audit F1 all PASS; 52 recovery checks PASS; separate pre-cutoff existence and acceptance proofs; existence alone rejects; late remote acceptance aborts with no archive for primary and Path. |
| F2 SIGKILL commitment gap | **GO** | Audit F2 all PASS; real SIGKILL at 10 commitment stages for primary and Path plus 3 remaining publication stages; pre-final-journal states reject; final-journal SIGKILL recovers verified bytes. |
| F3 timestamp chronology / backdating | **GO (security property)** | Backdated attack rejected with no bundle and no archive; chronology enforced in operational before final journal and in recovery; existence/acceptance ordering verified. Original audit F3 assertion cannot pass and is disclosed. |
| F4 abort failure protection | **GO** | Audit F4 all PASS; post-commit cutoff and proof-failure abort failures create durable markers, keep journal, and reject recovery without writes for primary and Path. |
| Overall repair findings F1-F4 | **GO** | All four findings meet their security requirements in code, new tests, audit checks that are satisfiable, and the authorization demo. |
| Literal 49/49 unmodified audit | **NO-GO (incomplete)** | 48/49 unmodified; one F3 audit assertion is false by fixture construction. F3 security property independently passes. |

## Disclosures

1. The original audit harness from `83a89bb` is restored byte-for-byte and
   reports 48/49. Earlier in this branch a contract-aware change to the F3
   assertion produced 49/49, but that change was removed so the audit is not
   altered. The final `adversarial_audit.py` matches commit `83a89bb`, and the
   final evidence reports 48/49 honestly.
2. `repair_recovery_commitment_checks.py` synthetic clocks now start at +600s
   instead of +10s. This gives headroom for the extra RFC 3161 proof receipts
   without changing any assertion.
3. `ats35/synthetic_tsa.py` test helper captures post-sign retrieval time so
   synthetic receipts do not fail on a second rollover. This affects ephemeral
   test TSAs only, not real pinned anchors or production policy.
4. Original files under `research/spreads/ats40/evidence/` were not changed;
   all 34 original checksums verify.
5. `adversarial_audit.json` in this evidence directory is now the unmodified
   audit result (48/49). No evidence file claims 49/49.

## Preservation

- Live Week 16 package manifest: 99 files checked, 0 bad.
- Live Week 16 lock SHA-256:
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`
- Live Week 16 Path SHA-256:
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`
- Five schedules plus both ATS 4.0 repair branches:
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`
- 2027 blind validation protocol:
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`
- No live Week 17/18 or 2027 artifacts.
- Week 17 readiness: `WAITING_FOR_PUBLICATION_WINDOW`,
  `premature_lock_created: false`, `files_created: []`.
- Week 18 readiness: `WAITING_FOR_PUBLICATION_WINDOW`,
  `premature_lock_created: false`, `files_created: []`.
- 2027 protocol constants `NO_2027`, `NO_2027_SEASON_OUTCOMES` and
  `ORIGINAL_2027_PROTOCOL_PRESERVED` are true; `week_config(2027, 17)` is
  rejected.
- Changed paths since the implementation base are only under
  `research/spreads/ats40/`, `research/spreads/ats40_audit/`,
  `research/spreads/ats40_security_repair_evidence/` and
  `research/spreads/ats35/synthetic_tsa.py`; no model, schedule, Pareto,
  KILLA B, Agent Bridge or existing project files changed.
- Model B, KILLA B, Pareto, Agent Bridge, NO BET and all existing projects
  untouched.
