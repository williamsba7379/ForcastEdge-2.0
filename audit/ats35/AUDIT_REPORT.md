# ForecastEdge Spreads ATS 3.5 Independent Audit Report

**Research only. NO BET. No production deployment, merge or scheduling change.**
**No 2027 outcome accessed. No paid service used. No real 2026 prediction lock,
receipt bundle or grade was created. ForecastEdge Pareto is separate and untouched.**

## 1. Branch ancestry and isolation

Repository: `williamsba7379/ForcastEdge-2.0`

| Ref | Commit |
| --- | --- |
| ATS 3.4 development base (verified) | `e4e6d711e2917a074866b6de9b110f0ef2a97b7e` |
| ATS 3.4 audit base (verified) | `d1c8bca6e7273c74a7ea8ab9e506123e5f1d8aae` |
| ATS 3.5 development branch | `research/forecastedge-spreads-ats-3-5` |
| ATS 3.5 development commit audited | `4a0808b7020fd41cbc5dfebf85883aa7e1b21957` |
| ATS 3.5 audit branch | `research/forecastedge-spreads-ats-3-5-audit` |

`base_commit_verification.json` verifies that the development commit's parent is
the ATS 3.4 development commit, that the audit branch started at the ATS 3.4
audit commit, that the development commit adds only
`research/spreads/ats35/` (30 files), and that it adds no `lock.json`,
`grade.json` or `timestamps.json`. The audit package is also pushed separately
on the isolated audit branch without force. Pareto branches were not imported
or modified.

## 2. Actual test results

### 2.1 Full regression and ATS 3.5 suite

Command from `forecastedge-ats35/research/spreads`:
`../../../venv/bin/python -m unittest discover -v`

Actual result: **Ran 92 tests in 41.237s — OK, exit 0**
(`logs/ats35_unittest.log`).

- 81 existing regression tests passed (ATS 2, ATS 3, ATS 3.1, ATS 3.2, ATS 3.3,
  ATS 3.4 and `test_spread`).
- 11 new ATS 3.5 test groups passed:
  1. locked file hashes, preserved 2027 protocol and fixed models/modes, no 2027
     rows, four distinct pinned anchors, NO BET;
  2. pinned anchor file tamper and receipt root fingerprint mismatch rejected;
  3. live real TSA receipts re-verified and late/forged/single-receipt cases
     rejected; live OTS all pending-only (`PENDING_CALENDAR_RECEIPT_NOT_COMPLETED`);
  4. synthetic TSA crypto and negative cases: missing/invalid/forged/replaced/
     wrong-root/unknown-authority/operator-mismatch/wrong-binding/late/early/
     delayed-retrieval/duplicate-authority/same-operator/future-clock receipts and
     network outage fail closed;
  5. OTS pending and Bitcoin-attestation proofs never completed certification,
     malformed proofs rejected, pending OTS rejected where RFC 3161 is required;
  6. synthetic end-to-end rehearsal and persisted archive/custody/grading
     verification;
  7. archive tampering, missing/extra custody bundle, tampered archive manifest
     and duplicate first-lock write rejected;
  8. mandatory manifest digest, strict evidence time cutoff/lock and missing
     market class rejected;
  9. committed Week 16 readiness, 16 verified game IDs, window deadlines,
     isolated refreshed inputs and locked inputs unchanged;
  10. Week 16 synthetic store cases: pre-window, open window ready, stale
      pre-window captures rejected, passed deadline rejected, missing weather
      rejected, wrong game ID rejected, post-cutoff capture rejected;
  11. source outage manifest missing weather rejected, required-all fails,
      manifest `as_of` at cutoff rejected.

### 2.2 Independent audit

Command from `forecastedge-ats35-package`:
`python3 audit/ats35/independent_audit.py`

Actual result: **status PASS, 913 checks, exit 0, deterministic output**
(`logs/independent_audit.log`, `results/independent_audit_results.json`,
SHA256 `1656c4c1939f1df454c6d780cf6010f25eec78593c45224098dcacb1f18f661d`).

The audit uses Python standard library plus OpenSSL CLI only, does not import
`ats35` or any project module, and independently recomputes from copied
artifacts:

- **Locked baselines:** all 18 copied locked hashes, including
  `ats31/protocol_2027.md` SHA256
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`;
  no 2027 rows in `ats3/inputs.csv`, `ats32/features.csv` or
  `ats33/features33.csv`; max season 2026.
- **Source manifest and dev copy:** every hashed ATS 3.5 dev file copied under
  `artifacts/dev_ats35/` matches `source_manifest.json`; manifest matches the
  dev copy; base commit fields, protocol digest and all no-BET/no-real-lock/
  no-human-review/no-executable-odds/no-CLV/no-2027 claims hold.
- **Live timestamp receipts (real network evidence):** all 4 raw DER responses
  and queries are replayed with OpenSSL (`ts -reply -text`, `ts -verify` against
  each pinned root, `verify -purpose timestampsign`, x509 signer subject/EKU/DER
  fingerprint). Binding digest
  `cf723612ab4e1a231d74cde89d9cc110e77aaf41a11d4aaaecfcd57f361fabbf`
  matches the probe binding, message imprint and query nonce of every receipt.
  All are `Granted`, distinct authorities and distinct operators:
  - DigiCert, Inc. — genTime `2026-12-20T10:33:43.000Z`, serial
    `54EF58E5EAE0A07B4AF0CB784A496451`
  - Free TSA — genTime `2026-12-20T10:33:43.404Z`, serial `0AFCFFBD`
  - GlobalSign nv-sa — genTime `2026-12-20T10:33:44.000Z`, serial
    `06CBFA3C1B6112F5426A947CFBDDD6B3F5A60AA2`
  - Sectigo Limited — genTime `2026-12-20T10:33:44.000Z`, serial
    `2F07C422D466E5D6E9E11556F55504AED8F1FA1B`
  Probe purpose is `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`;
  `independent_timestamp_proof=true`, `independent_human_evidence_review=false`,
  `human_evidence_review_status=NOT_PERFORMED`, `no_lock_created=true`. Pinned
  CA certificates are stored under `artifacts/anchors/` with verified DER
  fingerprints.
- **OpenTimestamps:** four live calendar proofs are parsed independently from
  raw bytes; all contain pending calendar attestations only, zero Bitcoin
  attestations, and are classified `PENDING_CALENDAR_RECEIPT_NOT_COMPLETED`.
  `completed_independent_timestamp_count=0`; pending OTS is not completed
  certification.
- **Availability:** pinned count 4; Certum/Apple/SSL.com HTTP 200 `Granted.`
  informational observations; Entrust returns a Sectigo Limited signer (same
  operator, not independent); FreeTSA GET 403; DigiCert HTTPS and Starfield
  unreachable from this environment; OTS 4 submitted, 0 completed.
- **Live isolated capture and Week 16 readiness:** 8-source live chain
  (`live_captures.jsonl`) re-hashes to head
  `e09c123a24ba82a8ec816c67c5f710e5953e39bd15f3d1ed2077e3fd5817ad75`
  with all six evidence classes, collector-owned timestamps true and
  independent timestamp false; readiness is `NOT_READY_PRE_WINDOW`,
  `window_state=NOT_OPEN`, `ready_for_real_lock=false`, 16 unique verified
  `2026_16_*` game IDs, cutoff `2026-12-23T16:00:00Z`, window start
  `2026-12-22T04:30:00Z`, first kickoff `2026-12-25T01:15:00Z`, last kickoff
  `2026-12-29T01:15:00Z`, earliest score capture `2026-12-29T04:30:00Z`,
  Week 15 3/16 final, all current captures pre-window, missing classes empty,
  missing schedule weeks `[17, 18]`; blockers present. Isolated refresh has
  only 3 completed Week 15 rows (`2026_15_SF_LAC`, `2026_15_SEA_PHI`,
  `2026_15_CHI_BUF`), locked inputs/features max Week 14, 16 pre-window preview
  rows not lock eligible, CSV 1027 rows with final 3 rows having blank `early`.
- **Synthetic rehearsal collector/manifest/archive/custody:** 9-record chain
  (8 evidence + 1 synthetic final score) verified; manifest digest
  `baade1c3540189f6b11fd6108dd6cf13af3cc62c73c6fcf4c2e24c8db43b84bb`;
  strict evidence times before lock `2026-12-20T09:00:00Z` and cutoff
  `2026-12-23T16:00:00Z`; manifest self-digest, store fields, required classes,
  no rejected entries; sole archive lock SHA256
  `11fab3a13d0bc47c3c03483d3e2b937c69016be152dd88c2a30ca5305fcf86d4`;
  schedule/feature/evidence digest bindings; 16 games and 128 complete
  predictions; archive manifest chain; synthetic custody bundle self-hash
  `31d808efe9420b7f8643752c11fa20b158d8192bec308dfc32888daff141474b`;
  binding digest recomputed from lock+manifest; both synthetic TSA receipts
  replayed independently with OpenSSL against copied ephemeral test CAs
  (distinct operators A/B), genTime in [lock, cutoff), requested/retrieved
  before cutoff, bundle flags timestamp proof true / human review false.
- **Independent grading:** all 128 synthetic predictions recomputed from final
  scores and market lines (side, cover, push/win/loss, units, price, handicap,
  confidence); exact equality with `grade.json`; 8 metric rows and 6
  comparative deltas recomputed and matched; all `NO BET`; CLV
  `unavailable`/`NA`; `executable_odds_verified=false`; Path absent; grade
  SHA256 `bc8ddec7be67fbed050cf7f4a0fa74c32ae2ac1c3e77434d1356ec8c17dae370`;
  scores capture satisfies last kickoff + 195 minutes, grading time after scores.
- **Synthetic rehearsal summary:** `PASS`, 19/19 check flags true, including
  forged, duplicate-authority, replaced, missing, late receipt, bad manifest,
  duplicate lock, late lock, future clock, post-cutoff capture, duplicate grade,
  pending OTS not completed and human-review not claimed. Dev summary matches.

**Audit limitation:** this independent audit verifies timestamps, archive
integrity, manifest/store provenance, fixed model outputs and grading arithmetic
from copied artifacts. It does not refit the locked model coefficients from raw
historical feature construction; fixed model fitting is exercised by the
deterministic dev tests. No real Week 16 or 2027 prediction was independently
graded because no real lock exists.

## 3. Synthetic rehearsal (clearly synthetic, not a real result)

`python -m ats35.rehearse --out ...` result: **PASS**, 19/19 checks. It uses
ephemeral test TSA keys, synthetic games, synthetic evidence and synthetic
final scores. Lock SHA256
`11fab3a13d0bc47c3c03483d3e2b937c69016be152dd88c2a30ca5305fcf86d4`;
bundle SHA256
`31d808efe9420b7f8643752c11fa20b158d8192bec308dfc32888daff141474b`;
grade SHA256
`bc8ddec7be67fbed050cf7f4a0fa74c32ae2ac1c3e77434d1356ec8c17dae370`.
It is **not** a real 2026 lock, receipt, grade or bet.

## 4. Separate certifications

### 4.1 Development certification — **GO** (research branch only)

`CERTIFICATION_ATS35_DEVELOPMENT_GO.md`

ATS 3.5 development commit `4a0808b7...` meets the requested code, test,
custody, readiness, refresh, runbook and documentation scope. All 92 tests pass.
GO is limited to the isolated research branch record; it is **not** a GO for
production merge, deployment, scheduling, betting, paid services or 2027 use.

### 4.2 Independent audit certification — **GO**

`CERTIFICATION_ATS35_INDEPENDENT_AUDIT_GO.md`

Independent package audit PASS with 913 checks, including live RFC 3161
verification with pinned roots from 4 distinct operators, pending-only OTS
rejection, archive/manifest/custody verification and independent grading.
GO is limited to the audit of the research package as delivered.

### 4.3 Week 16 real live pilot/lock certification — **NO-GO**

`CERTIFICATION_WEEK16_LIVE_PILOT_NO_GO.md`

At 2026-12-20 the real Week 16 lock window has not opened
(`2026-12-22T04:30:00Z`), Week 15 is incomplete (3/16), all captures are
pre-window and ineligible, the real schedule snapshot lacks Weeks 17–18, no
independent human evidence review exists, no verified executable multi-book
odds or true CLV exist, and pending OTS proofs are not completed certification.
No real Week 16 lock, receipt bundle or grade exists. Re-evaluate only inside
the fixed window; the cutoff `2026-12-23T16:00:00Z` must not be extended and no
retrospective lock may be created.

## 5. Package integrity

`results/package_sha256.txt` lists SHA-256 digests for all package files except
itself; `python3 audit/ats35/verify_package.py` must print
`{"verified": N, "bad": 0, "extra": 0}` with exit 0.
