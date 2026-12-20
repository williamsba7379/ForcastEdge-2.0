# Certification - ATS 3.7 Independent Audit GO

Research only. **NO BET.** No paid services. No production changes. No 2027
outcomes.

I certify that the ATS 3.7 independent audit package in `audit/ats37/` is **GO
as an independent operational audit**, with **PASS and 987 checks** using
Python stdlib, OpenSSL and git only, with no project module imports.

Verified independently:

- Remote dev commit `56172bc365918d6ad22f077d93dd3721d8e86c8e`; parent ATS 3.6
  dev `36380d1...`; ATS 3.6 audit base `bdffe25...`; only
  `research/spreads/ats37/` changed; 26 locked baseline hashes match base tree;
  original 2027 protocol preserved; no real lock/grade or 2027 path in dev.
- 22-file source manifest matches dev copy and dev commit blobs.
- 4 live RFC 3161 receipts and 4 remote server timestamps verified with OpenSSL
  against pinned roots; server Date/TSA genTime consistency within 300 seconds;
  probe purpose only, no lock claim.
- Live separate synthetic 32-row Path archive independently verified and its 2
  real receipts (DigiCert, Sectigo) replayed with OpenSSL using the separate
  Path purpose; not graded and not in locked archive rows.
- Actual remote reservation audit PASS 17/17: 8 isolated namespace workers on one
  physical host, one winner, seven conflicts, remote ref SHA
  `8f39a2af1f077c488a8427a3f0bf4ba2d9e1e511` read back online, no real
  reservations, no force.
- Synthetic rehearsal PASS 37/37: lock, complete binding, separate Path archive,
  fallback receipts, grade and fail-closed negative checks independently
  recomputed.
- Week 16 pre-window audit PASS 18/18: 8 sources/6 classes pre-window only,
  Week 15 3/16, 16 verified game IDs, 16 complete market snapshots, 5-model /
  160-row split, 6-stage executable runbook, no force, no placeholders.
- Test log shows 133 tests OK; token not present in package or logs.

Disclosed limitations: 2 pinned TSA endpoints use HTTP transport (signed receipt
genTime is verified cryptographically; HTTP Date is corroboration only); one
physical host only; no independent human evidence review (`NOT_PERFORMED`); no
verified executable multi-book odds or true CLV. Live Week 16 lock remains
NO-GO pre-window.
