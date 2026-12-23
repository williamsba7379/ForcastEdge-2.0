# Independent Certification Audit — ATS 4.0 Commitment Security Repair

**Audited implementation commit:** `a2e9d62dff5d0a0acff8a144e4beb9b6430f246a`  
**Audited repository:** `williamsba7379/ForcastEdge-2.0`  
**Audited branch:** `research/forecastedge-spreads-ats-4-0-commitment-security-repair`  
**Audit-only branch:** `audit/forecastedge-spreads-ats-4-0-independent-certification`  
**Audit checkout:** fresh clone of the frozen commit; implementation files not modified.  
**Auditor:** Buffy (Freebuff AI auditor). Same-provider independence limitation is disclosed below.  
**Mode:** research only, **NO BET**. No real Week 17/18 lock, no grade, no paid service, no production deployment, no ATS 4.1.

## Final verdict: NO-GO

Commit `a2e9d62` must **not** be certified as fully repaired.

- **AUDIT-B1 (material blocker, dynamically reproduced):** a fabricated client-side remote acceptance statement can be RFC 3161 timestamped before cutoff over a locally precomputed Git commit OID. The matching remote commitment ref is pushed **after cutoff**. Recovery accepts the pre-timestamped claim and writes archive files. This affects primary and Path. The remote acceptance proof proves that the client knew the statement hash before cutoff; it does not prove that the remote ref existed before cutoff.
- **AUDIT-B2 (material source-inspection finding):** official recovery (`official=True`) takes receipt anchors from the journal and checks only equality with the journal anchors. It never compares them with the pinned production anchors. The documented official recovery call omits `anchors`. This finding was confirmed by source inspection; it was not executed end-to-end because Week 17/18 windows are closed and real locks are prohibited.
- **F3 harness defect:** the original audit assertion
  `F3_timestamp_authenticity.timestamp_publication_time_not_before_receipt_gen_time`
  is independently confirmed **unsatisfiable by construction**. The original
  **48/49** result is reported separately. The actual F3 security property
  passes.

## Reproduced checks

| Check | Result | Evidence |
|---|---|---|
| Existing 686 regression checks | **686/686 PASS** | `evidence/reproduction_summary.json`, `evidence/logs/` |
| Original 49 adversarial checks (harness unchanged) | **48/49 PASS** | `evidence/adversarial_audit_49_original.json` |
| Previously failed 11 checks | **10/11 PASS; 1 defective assertion** | `evidence/f3_assertion_analysis.json` |
| Original F3 assertion analysis | **Unsatisfiable by construction** | `evidence/f3_assertion_analysis.json` |
| Independently written F3 security-property test | **PASS: 2 tests, 4 primary/Path subtests** | `test_independent_f3_security_property.py`, `evidence/independent_audit_subtests.json` |
| Seven frozen new security tests | **7/7 tests PASS; 35/35 subtests PASS** | `evidence/frozen_security_subtests.json`, `evidence/logs/frozen_security_subtests.log` |
| Independent adversarial audit suite | **9/9 tests PASS; 18/18 subtests PASS** | `evidence/independent_audit_subtests.json`, `evidence/logs/independent_audit_suite.log` |
| Original 34 evidence checksums | **34/34 OK** | `evidence/logs/original_34_checksums.txt` |
| Frozen repair 39 evidence checksums | **39/39 OK** | `evidence/logs/repair_39_checksums.txt` |
| Preservation and 2027 blind validation | **PASS** | `evidence/preservation_verification.json` |
| Official publication gates | **PASS (source/test gates)** | `evidence/official_authority_review.json` |
| Actual Week 17/18 operational readiness | **NOT DEMONSTRATED** | `evidence/week17_readiness_check.json`, `evidence/week18_readiness_check.json` |

The nine independent audit tests include one defect-confirmation test. Its
PASS means the fabricated remote-acceptance exploit was reproduced, not that the
implementation is secure.

### 686 check breakdown

The 686 total is the sum of:

- Unit suites: `ats40.test_ats40` 12 OK; `ats40.test_ats40_final_readiness`
  11 OK; `ats40.test_ats40_recovery_repair` 6 OK; `ats37.test_ats37` 20 OK;
  `ats38.test_ats38` 8 OK; `ats39.test_ats39` 7 OK.
- Live baseline: `existing_64_checks_original` 64/64; ATS 3.9 live verify 31/31;
  independent 211-check audit 211/211.
- ATS 4.0 baseline: live Week 16 verify 30/30; synthetic Week 17 package verify
  27/27; synthetic Week 18 package verify 27/27; rehearsals 76/76.
- Targeted matrices: prior 104 checks 104/104; new recovery repair 52 checks
  52/52.

All ATS 3.8 and ATS 3.9 live integration tests were rerun with the documented
live-package environment variables, so no test was skipped in the final run.
`ats37.test_ats37` used the documented `LD_PRELOAD` audit clock shim fixed to
`2026-12-23T14:00:00Z` because its fixed fixture cutoff had passed; product and
test code were not modified. The shim source is `clock_shim.c`.

## Independent F3 assertion analysis

Source inspected: `research/spreads/ats40_audit/adversarial_audit.py`, byte-identical
to audit commit `83a89bbc9a4886c9eab7aba300981016550e3b6b`.

- `_base_inputs` sets `real_now`, `now_dt = real_now + 8s`,
  `lock_dt = now_dt - 5 minutes`.
- The F3 fixture sets `forged_pub = lock_dt + 1 minute`, which places the
  attacker-chosen forged time about 232 seconds before the receipts are issued.
- The synthetic RFC 3161 receipts are issued later and cryptographically
  verified. The check asserts `forged_dt >= min_gen`.
- Observed raw run: forged `2026-12-23T20:31:54.000Z`, receipt genTimes
  `2026-12-23T20:35:46.000Z`; forged time is 232 seconds before the first
  receipt. `forged_dt >= min_gen` is false.
- No recovery implementation can change those fixture values. The assertion is
  false by construction.

Original 48/49 result and corrected property are reported separately:

- Original paired check
  `F3_timestamp_authenticity.timestamp_backdated_publication_before_receipts_rejected`
  passes. The forged recovery is rejected with
  `recovery journal commitment mismatch or tampered frozen bytes`; bundle is
  null and archive files are empty.
- The independently written test `test_independent_f3_security_property.py`
  verifies two properties for primary and Path:
  1. A backdated publication clock is rejected with no journal and no archive.
  2. Valid publication chronology is accepted: prediction receipt genTimes <=
     publication time <= existence receipts <= remote acceptance receipts <
     cutoff; independent authorization verification passes; recovery succeeds.

## Material blockers

### AUDIT-B1 — Fabricated remote acceptance statement accepted after late push

Raw result: `evidence/fabricated_acceptance_attack_result.json` and
`evidence/logs/probe_fabricated_acceptance.log`.

Reproduction steps (temporary synthetic TSAs, temporary bare Git remote, temporary
archives; no implementation change):

1. Stop legitimate publication before the remote commitment record is written.
   A draft journal exists with the canonical commitment, reservation and
   prediction receipts; no archive exists.
2. Build the commitment record and its Git commit object **locally** before any
   remote ref exists. This fixes the eventual remote ref head OID.
3. Build the remote acceptance statement using that precomputed OID, and obtain
   existence and acceptance RFC 3161 receipt sets while the remote ref is
   **absent**.
4. Wait until the hard cutoff has passed.
5. Push the precomputed commit object to the pinned remote commitment ref.
6. Call `recovery.recover_from_journal` with the normal fresh trusted clock,
   after cutoff.

Observed result:

| Field | Primary | Path |
|---|---|---|
| Acceptance proof max genTime before cutoff | `true` | `true` |
| Remote ref present before push | `false` | `false` |
| Remote push after cutoff | `true` | `true` |
| Recovery accepted | `true` | `true` |
| Recovery status | `recovered` | `recovered` |
| Fresh recovery clock after cutoff | `true` | `true` |
| Archive files written | 4 files | 2 files |
| Vulnerability confirmed | `true` | `true` |

Exact times from the saved run:

- Primary: statement issued `2026-12-23T20:43:20.088Z`; acceptance receipt
  genTime `2026-12-23T20:43:19.000Z`; cutoff `2026-12-23T20:43:33.000Z`;
  remote push `2026-12-23T20:43:33.699Z`; fresh recovery time
  `2026-12-23T20:43:34.204Z`; recovery returned `recovered` and wrote
  `2026/week-17/lock.json`, `path_shadow.json`, `timestamps.json` and
  `archive_manifest.jsonl`.
- Path: statement issued `2026-12-23T20:43:42.103Z`; acceptance receipt
  genTime `2026-12-23T20:43:41.000Z`; cutoff `2026-12-23T20:43:50.000Z`;
  remote push `2026-12-23T20:43:50.510Z`; fresh recovery time
  `2026-12-23T20:43:50.979Z`; recovery returned `recovered` and wrote
  `2026/week-17/path_archive.json` and `timestamps.json`.

Why this is material: recovery rebuilds the expected acceptance statement from
live remote facts and compares it to the timestamped statement. The live remote
facts can be created after cutoff to match a statement timestamped earlier.
The RFC 3161 receipt proves the statement existed before cutoff, not that the
remote ref or durable acceptance existed before cutoff. Self-reported Git commit
times are explicitly not used, and no remote-side pre-cutoff time proof exists.
Therefore the acceptance proof cannot establish genuine pre-cutoff remote
acceptance. The mechanism does not depend on synthetic anchors; the synthetic
TSAs were used only because real official publication is prohibited in this
audit.

**Impact on F1:** NO-GO. The F1 requirement for independently verifiable
pre-cutoff durable remote acceptance is not met.

### AUDIT-B2 — Official recovery trusts journal-supplied anchors

Raw review: `evidence/official_authority_review.json`.

Source inspected: `research/spreads/ats40/recovery.py`:

- `recover_from_journal` sets `anchors = doc_anchors if anchors is None else anchors`
  and rejects only when provided anchors differ from the journal anchors.
- It does not call `custody.load_anchors()` or
  `authority.validate_pinned_anchors()` / `validate_production_anchors()`.
- `recover_primary` / `recover_path` pass those journal anchors into archive
  verification.
- `WEEK17_WEEK18_RUNBOOK.md` section 8 calls
  `recover_from_journal(..., pinned_remote=..., official=True)` without an
  `anchors` argument.

Official publication does enforce the exact pinned production anchor set
(`freetsa`, `digicert`, `sectigo`, `globalsign`), shared remote atomic registry,
non-synthetic payload and mandatory recovery journal. That publication-side gate
was verified independently. The gap is on official recovery: a crafted official
journal using other anchors is not checked against the production pinned roots.
This was confirmed by source inspection only; it was not executed end-to-end
because the real Week 17/18 windows are closed and real locks are prohibited.

**Impact on official authority enforcement:** NO-GO / incomplete for official
recovery. Required production anchor re-validation is absent.

## Finding-by-finding GO/NO-GO

| Finding | Decision | Basis |
|---|---|---|
| **F1** late commitment / durable remote custody | **NO-GO** | Late commitment creation rejects before journal; post-commit cutoff abort works; but a fabricated pre-timestamped acceptance statement is accepted after the remote ref is pushed post-cutoff, and archive files are written after cutoff for primary and Path (AUDIT-B1). |
| **F2** SIGKILL commitment gap | **GO for SIGKILL behavior** | Original audit F2 checks pass; frozen real SIGKILL at all 10 commitment boundaries for primary and Path passes; independent real SIGKILL at `commit_after_remote_record` rejects and `commit_after_final_journal` recovers verified bytes. Recovery authorization still inherits the F1 acceptance-authenticity blocker. |
| **F3** timestamp authenticity / backdating | **GO for the security property** | Backdated publication rejected with no journal/archive; valid chronology accepted for primary and Path; original paired check passes. Original audit assertion is defective and unsatisfiable; original 48/49 is reported separately. |
| **F4** failed abort protection | **GO** | Audit F4 check passes; frozen and independent failed abort-write tests keep the journal, write a durable marker, and block recovery before writes for primary and Path. |
| Official pinned authority / remote enforcement | **NO-GO / incomplete** | Publication gates pass; official recovery anchor validation is missing by source inspection (AUDIT-B2). |
| Actual Week 17/18 operational readiness | **NOT DEMONSTRATED** | Only synthetic rehearsals (76/76) and synthetic package verification (27/27 per week) pass. Both readiness checks return `WAITING_FOR_PUBLICATION_WINDOW`, `ready_to_publish_now: false`, `premature_lock_created: false`, `files_created: []`. No real official publication was attempted. |
| **Overall certification** | **NO-GO** | AUDIT-B1 is a reproduced material blocker. AUDIT-B2 is an additional material official-recovery finding. |

## Independent challenges executed

The independently written audit suite (`test_independent_adversarial_audit.py`
and `test_independent_f3_security_property.py`) passed 9/9 tests and 18/18
primary/Path subtests:

- backdated publication rejected with no archive; valid chronology accepted
  (primary, Path);
- late commitment creation rejected before journal write (primary, Path);
- late remote acceptance at post-commit cutoff aborts, removes journal, writes
  abort ref, writes no archive (primary, Path);
- failed abort write keeps journal and marker; recovery rejects with no writes
  (primary, Path);
- real SIGKILL after remote record (recovery rejected, no archive) and after
  final journal (recovery succeeds) (primary, Path);
- replay of another journal authorization, tampered acceptance statement with
  recomputed hashes, and tampered receipt genTime all reject with no archive
  (primary, Path);
- official pinned-authority, remote registry and synthetic-marker gates reject
  invalid official inputs;
- fabricated pre-cutoff acceptance statement accepted after post-cutoff push
  (primary, Path) — defect confirmed.

The frozen seven-test security suite also passed 7/7 tests and 35/35 subtests,
including real SIGKILL at every commitment boundary (20 subtests), remaining
publication boundaries (3), delayed remote record (2), delayed proof issuance
(2), backdated clock (2), replay/tamper (2) and failed abort writes (4).

## Preservation and 2027 blind validation

- Fresh clone tracked files are unchanged from `a2e9d62`; all audit changes are
  under `research/spreads/ats40_independent_audit/`.
- Live Week 16 package manifest: **99 files checked, 0 bad**.
- Live Week 16 lock SHA-256:
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`.
- Live Week 16 Path SHA-256:
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`.
- 25 existing schedule files across the preserved projects all match
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- 2027 blind validation protocol SHA-256:
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`.
  `NO_2027`, `NO_2027_SEASON_OUTCOMES` and
  `ORIGINAL_2027_PROTOCOL_PRESERVED` are true; `week_config(2027, 17)` is
  rejected.
- No live Week 17/18 or 2027 artifacts exist.
- Model B, KILLA B, Pareto, Agent Bridge, existing projects, frozen predictions
  and NO BET remain untouched.

## Disclosures and limitations

1. **Same-provider independence:** this audit was done by an AI agent (Buffy) in
   a fresh checkout with an audit-only branch and independently written tests.
   The auditor is under the same provider as the repair work. This is not an
   independent human audit or a separate-provider audit.
2. **Original F3 assertion defect:** original harness is unchanged and reports
   48/49. The failed F3 assertion is unsatisfiable by construction. The
   original 48/49 result is reported separately from the corrected independent
   security-property PASS.
3. **AUDIT-B2 is source-inspection evidence:** official recovery anchor gap was
   confirmed by reading `recovery.py` and the runbook; it was not executed
   end-to-end because Week 17/18 windows are closed and real locks are
   prohibited.
4. **No actual official publication:** Week 17/18 readiness checks are waiting;
   synthetic rehearsals and package verification do not prove actual operational
   readiness.
5. **ATS 3.7 clock shim:** `ats37.test_ats37` ran with an audit-only
   `LD_PRELOAD` clock shim at `2026-12-23T14:00:00Z` because its fixed fixture
   cutoff had passed. No product or test code was changed.
6. **No repair performed:** this audit branch contains audit scripts, raw
   evidence, checksums and reports only. It does not modify the implementation.
7. **Prohibited actions:** no ATS 4.1, paid services, premature locks, early
   grading or production deployment was performed.

## Evidence files and checksums

- `evidence/reproduction_summary.json` — complete audit summary and findings.
- `evidence/f3_assertion_analysis.json` — original assertion analysis.
- `evidence/fabricated_acceptance_attack_result.json` — raw two-mode exploit result.
- `evidence/official_authority_review.json` — publication gate verification and
  recovery anchor source review.
- `evidence/preservation_verification.json` — preservation and readiness details.
- `evidence/frozen_security_subtests.json` — seven frozen security tests and 35 subtests.
- `evidence/independent_audit_subtests.json` — independent tests and 18 subtests.
- `evidence/logs/` — raw execution logs and checksum verification output.
- `AUDIT_EVIDENCE_SHA256SUMS.txt` — SHA-256 manifest for audit scripts and raw evidence.
- `clock_shim.c` — audit-only clock shim source for ATS 3.7 fixture.
