# ATS 4.0 Operational Hardening — Actual Execution Evidence

Generated from real tool execution in the cloud workspace on 2026-12-23 UTC.
Research only. **NO BET.** Prospective only. No production deployment. No real
Week 17/18 lock or grade was created. No paid services were used.

- Branch: `research/forecastedge-spreads-ats-4-0`
- Base commit: `5623603588e1f9df8193d997f6c4c2d002f5bbf6`
- Machine summary: `ats40_evidence_summary.json`
- Evidence checksums: `EVIDENCE_SHA256SUMS.txt`

## 1. ATS39 findings independently reproduced

`reproduce_ats39_findings.py` executed against the verified ATS 3.9 code and
wrote `ats39_findings_reproduced.json`: `all_six_reproduced: true`.

- ATS39-01: optional publication timing/season parameters bypassed the
  mandatory gate.
- ATS39-02: Boolean `independent_timestamp_proof` accepted without actual
  receipts.
- ATS39-03: grading deadline hardcoded to Week 16.
- ATS39-04: Path `graded=true` not explicitly rejected in every case.
- ATS39-05: timezone-naive timestamp accepted.
- ATS39-06: verifier hardcoded to Week 16 (Week 17 probe looked for the Week 16
  archive path).

## 2. Test and regression results

| Check | Result | Raw evidence |
|---|---|---|
| ATS 4.0 tests (`ats40.test_ats40`) | 12/12 OK in 12.4s | `test_results_ats40.log` |
| Existing ATS 3.7 suite | 20/20 OK | `test_results_ats37_reproduced.log` |
| Existing ATS 3.8 suite | 8/8 OK | `test_results_ats38_reproduced.log` |
| Existing ATS 3.9 suite (with live env) | 7/7 OK | `test_results_ats39_reproduced.log` |
| Existing original Week 16 verifier | 64/64, `all_passed: true` | `existing_64_checks_original.json` |
| Existing ATS 3.9 live verifier | 31/31 | `ats39_live_verify_reproduced.json` |
| Existing independent audit | 211/211 | `independent_audit_211_reproduced.json` |
| ATS 4.0 generalized verifier on live Week 16 | 30/30 | `ats40_live_week16_verify.json` |
| ATS 4.0 generalized verifier on synthetic Week 17 package | 27/27 | `ats40_synthetic_package_verify_week17.json` |
| ATS 4.0 generalized verifier on synthetic Week 18 package | 27/27 | `ats40_synthetic_package_verify_week18.json` |

ATS 4.0 tests include: complete timing/season rejection, actual operational
`publish_strict` abort before reservation with forced preflight failure,
Boolean timestamp proof rejection, direct crypto-verifier call in the
publication gate, week-specific deadline/completion tests, recursive Path
grading rejection, timezone-naive rejection, real archive Path `graded=true`
tamper rejection, generalized Weeks 17/18 package verification and wrong-week
rejection, verifier CLI `--week 18`, and full Week 17/18 rehearsals.

## 3. Portable reproduction with networking disabled

- `unshare -n` was not permitted in this VM; networking was disabled with an
  `LD_PRELOAD` shim blocking `socket`, `connect` and `getaddrinfo`.
- Pre-run probe: `{"network_blocked": true, "error": "[Errno 13] Permission denied"}`
  (`portable_network_block_probe.json`).
- `python -m ats39.verify_package reproduce-standalone` ran under that shim and
  returned exit 0, `all_passed: true` (`portable_reproduce_offline.json`).
- Byte-identical results: 16 feature rows SHA-256
  `5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c`;
  29 historical games SHA-256
  `607aef94fd2d9fedc9f8605f1100d5565282a5c418d2b9de15ad87bd07d6475f`.

## 4. Synthetic Week 17 and Week 18 operational rehearsals

`build_evidence.py` executed `rehearsals.run_all_rehearsals()` on the actual
ATS 4.0 publication, Path publication and grading paths. Result: **PASS
76/76** (`ats40_rehearsals_week17_week18.json`), 38/38 in each week.

Actual observed fail-closed results included:

| Scenario | Week 17 observed result |
|---|---|
| Missing weather evidence | `OperationalGateError`: required evidence classes missing `['weather']`; no receipts, no reservation, no files |
| Expired publication deadline | `OperationalGateError`: publication deadline expired at/after hard cutoff; no calls/reservation/write |
| Duplicate reservation | `OperationalGateError`: first-lock reservation conflict; existing holder/digest preserved; no calls/write |
| Boolean timestamp proof | `RuntimeGateError` at publication and verification gates; Boolean claim insufficient |
| False timestamp claim (tampered genTime) | Rejected after actual crypto verification; no lock, Path shadow or timestamp files written |
| Tampered receipt bundle | Rejected by actual archive/OpenSSL verification |
| Path `graded=true` tamper | `ArchiveVerificationError`: unauthorized grading claim `archive.graded=True`; Path must never be graded |
| Path graded shadow publication | Rejected before reservation/write |
| Premature grading | Rejected: final scores captured before all games complete with completion buffer; no grade file |
| Old Week 16 deadline used for Week 18 | Rejected before Week 18 deadline/completion |
| Missing final score | Rejected: incomplete final scores, missing 1 game |
| Week deadline with completion floor already met | Rejected by fixed Week 17/18 grading deadline when scores are 5 minutes early |
| Valid grading after week deadline and 16/16 completion | Accepted; 128 result rows (no Path), 8 metric rows, NO BET, `no_2027`, Path not graded |
| Duplicate grade | Rejected |
| Wrong-week archive verification | Rejected |
| Actual publication/Path gate integration | `preflight`, `evidence`, `post_receipt_crypto` gates recorded on actual published outputs; OpenSSL RFC 3161 verified; Boolean-only rejected |

Synthetic publication windows are near the real clock because ephemeral TSAs
sign real current time. Official Week 17/18 windows, deadlines, before-window,
at-cutoff and completion-floor behavior were tested separately with fixed
protocol configs. No real lock/receipt/grade/prediction/bet was created.

## 5. Finding-by-finding GO/NO-GO certification

| Finding | Verdict | Basis |
|---|---|---|
| ATS39-01 complete timing/season gates | **GO** | Mandatory complete parameters enforced in preflight/evidence/publication gates; actual `publish_strict` forced-preflight test aborts before reservation/reserve registry and archive files; rehearsals reject missing/expired timing. |
| ATS39-02 cryptographic receipt binding | **GO** | Actual OpenSSL RFC 3161 verification required in publication/verification/archive paths with two independent authorities/operators; Boolean-only proof rejected; tampered receipts rejected; live Week 16 archive verified 30/30. |
| ATS39-03 week-specific deadlines and final-game completion | **GO** | Fixed Week 16/17/18 configs from verified schedule; week-specific deadline and 195-minute completion/16-of-16 scores enforced; old-week, premature, missing and early probes rejected; valid Week 17/18 grades accepted; 76/76 rehearsal checks. |
| ATS39-04 unauthorized Path grading rejection | **GO** | Recursive rejection across runtime gates, Path publication and archive verification; explicit `graded=false`/inclusion false checks; tampered `graded=true` Path archive rejected; live Week 16 Path archive verified not graded. |
| ATS39-05 timezone-naive timestamp rejection | **GO** | Strict UTC parser/recursive field scan rejects naive timestamps at publication, verification, grading, archive and package verifier; tests cover multiple naive forms. |
| ATS39-06 generalized verifier Weeks 17-18 | **GO** | `verify_package.py --season --week` has no hardcoded Week 16 paths; live Week 16 30/30; synthetic Week 17 27/27; synthetic Week 18 27/27; wrong-week requests fail closed; CLI Week 18 succeeds. |

**No NO-GO finding remains in the requested scope.** No real Week 17/18
official package exists yet by design; official boundaries are protocol-tested
and synthetic operational rehearsals are complete.

## 6. Preservation and limits

- Live Week 16 package manifest `sha256sum -c results/package_sha256.txt` exit
  0; frozen lock SHA-256
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`;
  Path archive SHA-256
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`.
- Six checked schedule files (ATS 3.6-4.0 worktrees and live worktree) all have
  SHA-256 `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- Week 16 frozen predictions, approved prospective Option B, NO BET, 2027 blind
  validation, Model B, KILLA B, Pareto, Agent Bridge, production and all five
  schedules are preserved; no retrospective changes, no deployment, no paid
  services, no early grading, no 2027 outcomes.
- **Limitation:** the implementation is an isolated research branch, not merged
  or deployed; human-review absence is disclosed under the approved Option B
  policy and is not human review; synthetic TSAs are ephemeral and only
  synthetic/near-current windows are exercised for live OpenSSL signing.
