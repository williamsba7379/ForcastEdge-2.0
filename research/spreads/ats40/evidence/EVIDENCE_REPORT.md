# ATS 4.0 Final Readiness Repair - Actual Execution Evidence

Generated from real tool execution in the cloud workspace on 2026-12-23 UTC.
Research only. **NO BET.** Prospective only. No production deployment. No real
Week 17/18 lock or grade was created. No paid services were used. No 2027
season outcomes were created. ATS 4.1 was not started.

- Branch: `research/forecastedge-spreads-ats-4-0-readiness`
- Repair base commit: `0592dfb4b76915f4b246e1b9f7861097c74ec99d` (ATS 4.0)
- Original ATS 3.9 base: `5623603588e1f9df8193d997f6c4c2d002f5bbf6`
- Machine summary: `ats40_evidence_summary.json`
- Evidence checksums: `EVIDENCE_SHA256SUMS.txt`

## 1. All 513 previously reported checks reproduced

| Check | Result | Raw evidence |
|---|---|---|
| ATS 4.0 original tests (`ats40.test_ats40`) | 12/12 OK | `test_results_ats40.log` |
| ATS 3.7 suite | 20/20 OK | `test_results_ats37_reproduced.log` |
| ATS 3.8 suite | 8/8 OK | `test_results_ats38_reproduced.log` |
| ATS 3.9 suite with live env | 7/7 OK | `test_results_ats39_reproduced.log` |
| Original Week 16 verifier | 64/64, all passed | `existing_64_checks_original.json` |
| ATS 3.9 live verifier | 31/31 | `ats39_live_verify_reproduced.json` |
| Independent audit | 211/211 | `independent_audit_211_reproduced.json` |
| ATS 4.0 live Week 16 verifier | 30/30 | `ats40_live_week16_verify.json` |
| ATS 4.0 synthetic Week 17 package | 27/27 | `ats40_synthetic_package_verify_week17.json` |
| ATS 4.0 synthetic Week 18 package | 27/27 | `ats40_synthetic_package_verify_week18.json` |
| Synthetic Week 17/18 operational rehearsals | 76/76 PASS | `ats40_rehearsals_week17_week18.json` |
| **Prior checks total** | **513/513** | all files above |

Additional retained checks: ATS39 findings reproduced all six
(`ats39_findings_reproduced.json`); offline portable reproduction under the
network-blocking shim returned `network_blocked: true` and exit 0
(`portable_network_block_probe.json`, `portable_reproduce_offline.json`),
with 16 feature rows SHA-256
`5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c` and 29
historical games SHA-256
`607aef94fd2d9fedc9f8605f1100d5565282a5c418d2b9de15ad87bd07d6475f`.

## 2. Additional targeted tests and repair check matrices

- New targeted tests: **11/11 OK** (`test_results_ats40_final_readiness.log`).
- New targeted check matrices: **104/104 PASS** (`ats40_repair_checks.json`).

| Finding | Targeted checks | Result | Key actual observations |
|---|---|---|---|
| ATS40-01 | 8/8 PASS | PASS | Trusted clock crossing cutoff after reservation, after network TSA work and immediately before immutable write each failed closed with `trusted time crossed the hard cutoff; deadline expired`; no lock/shadow/timestamp files remained. Naive trusted clock rejected (`timezone-naive datetime rejected`). Valid primary and Path runs recorded the actual pre-write trusted time in output and bundle `published_at_utc`/`written_at_utc`; 4 trusted clock rechecks recorded. |
| ATS40-02 | 42/42 PASS | PASS | Real child processes were killed with `SIGKILL` (return code -9) at stages before shadow, after shadow, after lock before manifest, after manifest, before Path archive and after Path archive before bundle. Recovery completed each partial archive with OpenSSL receipt verification; existing frozen lock/shadow/Path record bytes and existing manifest prefix stayed byte-identical; second recovery returned `already_complete` with no rewrite. Tampered frozen shadow rejected and left unchanged; no lock was created. |
| ATS40-03 | 15/15 PASS | PASS | Host-local registry rejected for official primary and Path publication (`official publication requires a shared remote atomic reservation registry`), before reservation, network or write. Git-ref shared remote registry passed policy then failed official synthetic probe as expected. Actual six-process race on an isolated bare Git remote: exactly 1 created reservation, 5 `ReservationConflict`, 1 remote ref. Same-holder 4-worker race: 4 idempotent successes, 0 conflicts, 1 identical reservation digest, 1 ref. Same-holder/same-digest retry idempotent; different holder or digest conflicts; single ref not overwritten. |
| ATS40-04 | 20/20 PASS | PASS | Shared gate rejected missing authority, extra authority, changed operator, changed endpoint, changed root, anchor authority-id mismatch and endpoint override. Actual official primary and Path publication returned identical rejection fragments for every mutation, with zero issuer calls and no files created. Receipt-level operator, endpoint, anchor root and anchor operator mismatches all rejected by actual crypto verification. |
| ATS40-05 | 19/19 PASS | PASS | Week 17 and Week 18 plans contain exact fixed deadlines and all seven gate stages. Eligible evidence at window open accepted; pre-window, at-lock and at-cutoff evidence rejected. Missing prior-week grade blocked Week 18 with `grade.json missing`; verified synthetic Week 17 lock plus real 16/16 grade passed and recomputed from store with 128 rows and 0 Path rows. Runbook exists and contains every required gate. | 

## 3. Week 17 readiness without a premature lock

`week17_readiness_check.json` at real preparation time reports:

- `phase`: `WAITING_FOR_PUBLICATION_WINDOW`
- `ready_to_publish_now`: `false`
- `prior_week.completed`: `false` (Week 16 grade is not yet due/completed)
- `premature_lock_created`: `false`
- `files_created`: `[]`
- no Week 17 lock exists in the live Week 16 package or repair worktree.

The real Week 17 window opens `2026-12-29T04:30:00.000Z`; hard cutoff is
`2026-12-30T16:00:00.000Z`; grading deadline is `2027-01-05T04:30:00.000Z`.
The complete real sequence is in `WEEK17_WEEK18_RUNBOOK.md`.

## 4. Finding-by-finding GO/NO-GO certification

| Finding | Verdict | Basis |
|---|---|---|
| ATS40-01 trusted time recheck and actual publication time | **GO** | Implemented in actual `publish_strict`/`publish_path_strict`; 8/8 targeted checks; deadline crossings after network and before write fail closed with no immutable files; valid runs record actual publication time in bundle and output. |
| ATS40-02 safe interrupted multi-file recovery | **GO** | Implemented primary and Path recovery with journal, frozen-byte checks, append-only manifest recovery and idempotent re-verification; 42/42 checks including real `SIGKILL` at six stages and tamper rejection. |
| ATS40-03 shared remote atomic reservations for official publication | **GO** | Official primary/Path reject local registry before side effects; multi-worker bare remote race 15/15 checks; one winner for distinct holders/digests and one identical idempotent reservation for same holder/digest. |
| ATS40-04 identical primary/Path pinned authority checks | **GO** | Single shared gate used by both actual paths; 20/20 checks including all authority/operator/endpoint/root mutations and receipt metadata verification; zero side effects on rejection. |
| ATS40-05 Week 17-18 real execution runbook and gates | **GO** | Complete runbook plus executable non-mutating readiness, evidence eligibility, prior-week completion and plan gates; 19/19 checks; Week 17 readiness reports waiting with no premature lock. |

**No NO-GO finding remains in the requested scope.**

## 5. Preservation and limits

- Live Week 16 package manifest `sha256sum -c results/package_sha256.txt`
  exit 0 (99 files).
- Frozen Week 16 lock SHA-256
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`.
- Frozen Week 16 Path archive SHA-256
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`.
- Six checked schedule files (ATS 3.6, 3.7, 3.7 live, 3.8, 3.9, 4.0) all
  have SHA-256
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- All five schedules, Week 16 frozen predictions, approved prospective Option
  B, NO BET, 2027 blind validation, Model B, KILLA B, Pareto, Agent Bridge and
  production are preserved.
- No retrospective changes, no deployment, no paid services, no early
  grading, no Week 17 lock and no 2027 outcomes.
- **Limits:** this is an isolated research branch, not merged or deployed.
  Synthetic TSAs are ephemeral offline test keys; no real Week 17/18 package
  exists before its window. Human-review absence is disclosed under the
  approved Option B policy and is not human review. Recovery requires the
  saved recovery journal and evidence store from the interrupted publication.
