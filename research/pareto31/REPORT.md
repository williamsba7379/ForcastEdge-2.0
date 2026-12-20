# ForecastEdge Pareto 3.1 — Independent Timestamp Custody Report

**Research only. NO BET.** No ATS work, paid services, production deployment,
production merge or production schedule change.

- Repository: `williamsba7379/ForcastEdge-2.0`
- New isolated branch: `research/pareto31-timestamp-custody`
- Branch base: `d336ea881ab592cb110613a351beba49a7c5a53a` (accepted Pareto 3.0 head)
- Implementation commit: `014f14f216190a3a35d45a8de55a47d5508e7f5b`
- Live-test path fix commit: `d28cfffe2b21dc071bd87307223b203093d527f0`
- Source-manifest binding verification commit: `80d242e4021b68ead81c1ac343a23ca48d8b38b6`
- Results and report commit: the commit after `80d242e` on this branch (reported in the final handoff and remote branch head).
- Audit run date: 2026-12-20 (UTC).
- Real Week 16 window: `2026-12-22T16:00:00Z` to cutoff `2026-12-23T16:00:00Z`.
  All real timestamps must be issued at or after the lock time and strictly
  before cutoff.

## 1. Result summary

**Implemented and live-tested.** The new module implements free RFC 3161
timestamp custody from three independent timestamp authorities and
OpenTimestamps Bitcoin custody, with pinned trust anchors, exact prediction and
source hash binding, strict deadline enforcement, and rejection of forged,
altered, untrusted, late, early and unconfirmed receipts.

Actual checks:

- New focused unit tests: **15/15 OK** (`results/unit_tests.log`).
- Live synthetic timestamp rehearsal: **PASS**, 3/3 RFC 3161 receipts verified,
  6/6 negative rejections matched, 4/4 OpenTimestamps calendars accepted the
  digest, pending OTS correctly rejected, and a public confirmed OTS proof
  verified against real Bitcoin block 358391. Artifacts and report:
  `results/live_20261220/` and `results/live_20261220.log`.
- Existing regressions: **55/55 OK** (20 + 30 + 5 tests in
  `results/regression_replay.log`), existing Pareto 3.0 readiness **27/27 OK**
  (`results/existing_readiness_unit_tests.log`), existing rehearsal **PASS**
  (`results/existing_rehearsal.log`).
- No real Week 16 lock, timestamp receipt, grade, Model B archive, KILLA B
  prediction, benchmark, production file or production schedule was created or
  changed.

**Certification:** the timestamp-custody software and live synthetic rehearsal
are **GO (research-only)**. The real Week 16 live pilot remains **NO-GO**
because of the inherited Pareto 3.0 blockers plus the independent evidence
reviewer blocker documented below. Timestamp custody does not replace an
independent evidence reviewer.

## 2. What is implemented

### Exact prediction and source binding

`binding.json` is canonical sorted-key compact JSON. Its SHA-256 is the value
submitted to RFC 3161 and OpenTimestamps. Keys:

`protocol`, `season`, `week`, `rehearsal`, `locked`, `cutoff`,
`canonical_digest`, `lock_sha256`, `execution_commit`,
`source_manifest_sha256`, `snapshot_bundle_sha256`, `model_b_commit`,
`model_b_sha256`, `collector`.

- `canonical_digest` and `lock_sha256` bind the exact prediction lock.
- `model_b_sha256` and `model_b_commit` bind the exact original frozen Model B
  archive.
- `source_manifest_sha256` and `snapshot_bundle_sha256` bind the exact source
  snapshots.
- The binder re-checks the lock file SHA-256, the canonical lock digest, the
  handoff fields, the Model B archive SHA-256 and the lock week/locked/cutoff
  before writing.
- At verification, the actual Pareto 3.0 source manifest and snapshot directory
  can be supplied (`--source-manifest`, `--snapshot-dir`). The verifier then
  recomputes every listed snapshot hash, rejects unlisted files and requires
  the actual manifest SHA-256 and snapshot bundle SHA-256 to equal the binding
  values (`SOURCE_BUNDLE_MISMATCH` on any difference).
- A real binding (`rehearsal = false`) must have the official Wednesday
  16:00:00Z cutoff (for Week 16: `2026-12-23T16:00:00Z`) and a lock time inside
  the 24-hour capture window. Any other cutoff is rejected.
- A synthetic binding (`rehearsal = true`) is rejected by the verifier unless
  the caller explicitly passes `--allow-rehearsal`.

### RFC 3161 authorities and trusted certificates

Pinned free authorities (no account, no paid service):

| Authority | Endpoint | Pinned root SHA-256 |
| --- | --- | --- |
| FreeTSA | `https://freetsa.org/tsr` | `2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438` |
| open-tsa.eu | `https://tsr.open-tsa.eu` | `0edd16f56d0dcbdc18742dbaecadbe48a28973cb8b522290a26be40fd99bfff8` |
| Sigstore | `https://timestamp.sigstore.dev/api/v1/timestamp` | `bf6960b216d500905b7f71129be406a60a38a3dd34eea82fad5b36cc22dbb03f` |

Root files live in `trust/` and are pinned both in code and in
`trust/manifest.json`. Any root-file hash change is rejected with
`TSA_TRUST_STORE_INVALID`.

For each RFC 3161 receipt the verifier requires:

- response status `Granted`, SHA-256 hash algorithm and exact message imprint
  equal to SHA-256 of `binding.json`;
- OpenSSL signature and chain verification with only the pinned root trusted;
- explicit check of the signer certificate: critical `Time Stamping` extended
  key usage, `Digital Signature` key usage, and not a CA (Sigstore omits Basic
  Constraints, so absence is allowed; a CA cert is rejected);
- explicit chain verification with `openssl verify -purpose timestampsign` at
  the TSA timestamp time;
- request digest and nonce match when the request is supplied;
- TSA time `>= locked`, strictly `< cutoff`, and not in the future.

### OpenTimestamps

`timestamp_custody.py` contains a self-contained OpenTimestamps v1 proof parser,
serializer, calendar client and verifier. It supports the SHA-256, append,
prepend, reverse, hexlify, SHA-1 and RIPEMD160 proof operations, rejects unknown
operations, enforces size and recursion limits, validates canonical
variable-length integers and rejects trailing data. Its parser round-tripped
the public OpenTimestamps example and a live calendar response byte-for-byte.

Verification requires a **confirmed Bitcoin block header attestation**:

- proof file digest equals SHA-256 of `binding.json`;
- pending-only proofs are rejected with `OTS_UNCONFIRMED`;
- block height and header are fetched from two independent explorers
  (`blockstream.info` and `mempool.space`) and must agree;
- header hash equals the reported block hash, header merkle root equals the OTS
  commitment, and the header satisfies its proof-of-work target;
- block time is `>= locked`, strictly `< cutoff`, and within the Bitcoin future
  bound;
- pending calendar URIs must be HTTPS hosts on the approved calendar list.

### Bundle policy and failure codes

`verify_timestamp_bundle` requires a canonical binding, optional re-check
against handoff/lock/Model B, unique RFC 3161 authorities, at least
`require_rfc3161` valid receipts (default 1; recommend 2 of 3), and any supplied
OTS proof must be confirmed. Failures are explicit codes, including
`TSA_IMPRINT_MISMATCH`, `TSA_SIGNATURE_INVALID`, `TSA_CERT_INVALID`,
`TSA_TRUST_STORE_INVALID`, `REQUEST_MISMATCH`, `LATE_RECEIPT`,
`RECEIPT_BEFORE_LOCK`, `RECEIPT_IN_FUTURE`, `OTS_UNCONFIRMED`, `OTS_LATE`,
`OTS_BEFORE_LOCK`, `OTS_MERKLE_MISMATCH`, `OTS_POW_INVALID`,
`OTS_HEADER_INVALID`, `OTS_DIGEST_MISMATCH`, `REHEARSAL_BINDING` and
`RECEIPT_MISSING`.

## 3. Actual live synthetic timestamp results

Command:

```sh
cd research/pareto31
PYTHONDONTWRITEBYTECODE=1 python3 live_synthetic_test.py --out-dir results/live_20261220
```

The run used a clearly labelled `rehearsal = true` synthetic binding, not a
real Week 16 lock:

- binding SHA-256: `a338d730253db81c2cd4c5ad787d53a414e935d220cb3e79545dd65b8ea0eba5`
- synthetic locked: `2026-12-20T04:22:09Z`
- cutoff: `2026-12-23T16:00:00Z` (the real deadline is enforced as the cutoff;
  the synthetic lock time is outside the real capture window and the binding is
  marked rehearsal)
- run start/end: `2026-12-20T04:27:09Z` / `2026-12-20T04:27:22Z`
- overall result: `PASS`, failures `[]`.

Live RFC 3161 receipts, all verified against their pinned roots with OpenSSL
and exact binding imprint:

| Authority | TSA time (UTC) | Serial | Policy OID |
| --- | --- | --- | --- |
| FreeTSA | `2026-12-20T04:27:09.870000Z` | `0x0AFAEDF1` | `tsa_policy1` |
| open-tsa.eu | `2026-12-20T04:27:10Z` | `0x05FADF` | `1.3.6.1.4.1.68131.1.1` |
| Sigstore | `2026-12-20T04:27:11Z` | `0xCBDF35F4DBFC97DCF998A34504629DD8422BE0C2` | `1.3.6.1.4.1.57264.2` |

The bundle with all three receipts returned `TIMESTAMP_CUSTODY_VERIFIED`.
The CLI `verify` command returned exit 0 and `TIMESTAMP_CUSTODY_VERIFIED` with
all three receipts plus handoff, lock and Model B checks
(`results/live_20261220/cli_verify.json`). The CLI `bind` command reproduced
the exact live binding bytes, and the CLI `request-rfc3161` command completed a
live FreeTSA request (`RFC3161_OK`). Without `--allow-rehearsal`, the same
synthetic binding was rejected with `REHEARSAL_BINDING`
(`results/live_20261220/cli_rejects_rehearsal.log`).

Live negative tests, all correctly rejected:

| Test | Actual code |
| --- | --- |
| Altered binding with live FreeTSA token | `TSA_IMPRINT_MISMATCH` |
| Forged byte in live FreeTSA token | `TSA_TOKEN_INVALID` |
| Local untrusted TSA response against pinned FreeTSA root | `TSA_CERT_INVALID` |
| Live FreeTSA token issued after a past cutoff | `LATE_RECEIPT` |
| Live FreeTSA token issued before a future lock | `RECEIPT_BEFORE_LOCK` |
| Live pending OpenTimestamps proof | `OTS_UNCONFIRMED` |

Pending OTS proof was also rejected by the CLI (`cli_rejects_pending_ots.log`).

### OpenTimestamps live status

- Submission to all four public calendars succeeded (`4/4`); proof saved at
  `results/live_20261220/binding.ots` (SHA-256
  `1f7a2ff34ba118ca84f954f702582d62be73b2ffa9da6aeea8603ccd5ffcff77`).
- Proof digest: `a338d730253db81c2cd4c5ad787d53a414e935d220cb3e79545dd65b8ea0eba5`.
- Four pending attestations were recorded:
  `alice.btc.calendar.opentimestamps.org`,
  `bob.btc.calendar.opentimestamps.org`,
  `btc.calendar.catallaxy.com`, `finney.calendar.eternitywall.com`.
- Immediate verification correctly returned `OTS_UNCONFIRMED`; an immediate
  upgrade attempt returned HTTP 404 from the calendars (not yet aggregated) and
  the proof stayed pending.
- **Own-binding confirmation:** not confirmed as of the initial live run. See
  section 3a below for the final poll status recorded at handoff.
- **Confirmed-verification path proven live:** the public OpenTimestamps
  `hello-world.txt` example was fetched and verified with the new module against
  live block explorers. Result `OTS_VERIFIED`: Bitcoin block `358391`, block
  time `2015-05-28T15:41:18Z`, block hash
  `000000000000000003e892881a8cdcdc117c06d444057c98b6f04a9ee75a2319`,
  merkle root matching the proof, proof of work valid, both explorers in
  agreement. This example is external validation only and is not Week 16
  evidence; the files were not committed.

### 3a. Final OTS confirmation status

The own-binding proof did **not** confirm during the audit. After submission at
`2026-12-20T04:27:18Z`, the upgrade endpoint was polled every ~45 seconds until
`2026-12-20T04:39:45Z`. All four pending calendar endpoints still returned HTTP
404 (not yet aggregated), and the proof remained pending with no Bitcoin block
attestation. The official OpenTimestamps client also reported pending
confirmation at `2026-12-20T04:33Z`.

This is the expected pending state, not a failed verification: the verifier
correctly rejected the proof with `OTS_UNCONFIRMED`. It also shows the real
operational limit: this proof took more than 12 minutes and was still
unconfirmed, while the Bitcoin tip advanced. OTS must not be the only receipt
near the deadline. Confirmed OTS verification itself passed live on the public
example at block 358391 (section 3). The research software is GO; the own
binding OTS confirmation remains pending and is listed as a blocker for any
OTS-only policy.

## 4. Tests and regressions

New unit tests (`results/unit_tests.log`): 15/15 OK. Coverage includes:

- canonical binding round trip, non-canonical/tampered binding rejection,
  handoff/lock/Model B binding mismatches, actual source manifest and snapshot
  bundle match plus tampered-snapshot rejection;
- real binding enforcement of the December 23 cutoff and capture window;
- local RFC 3161 positive verification with request/nonce binding;
- altered binding, forged token signature, untrusted CA, changed root pin,
  non-critical/wrong EKU, wrong request nonce, late, before-lock and future
  receipts rejected;
- OTS pending rejection, confirmed proof verification, digest mismatch,
  merkle mismatch, invalid proof of work, header/hash mismatch, late and
  before-lock block times, invalid proof encoding and calendar whitelist;
- bundle duplicate-authority rejection, missing-receipt policy, mandatory
  confirmed OTS policy, and rejection of rehearsal bindings by default.

Existing regressions:

- `research/pareto3/replay.sh`: exit 0; **55/55 OK** (20 legacy, 30 pilot,
  5 audit/ZIP). Log: `results/regression_replay.log`.
- `research/pareto3/readiness` unit tests: **27/27 OK**.
  Log: `results/existing_readiness_unit_tests.log`.
- Existing synthetic end-to-end rehearsal: `PASS`
  (`results/existing_rehearsal.log`).
- Historical injury timestamp counts remain unchanged (2025 = 0, 2026 = 0).

## 5. Independent evidence reviewer investigation

Read-only live check at `2026-12-20T04:24:54Z`
(`results/reviewer_resources_check.json`):

- Connected GitHub identity: `williamsba7379` (ID `341920399`), the collector.
- Organizations: none.
- Repository access: only `williamsba7379/ForcastEdge-2.0` (public).
- Repository collaborators: only `williamsba7379`.
- `GH_RECEIPT_TOKEN` is unset. No other reviewer credential is present.
- Pending-invitation listing returned HTTP 403 for the token, so pending
  invitations could not be enumerated; there is no evidence of another
  collaborator.
- No account, organization, invitation or receipt was created.

Free resources evaluated (all used or checked live):

- **FreeTSA, open-tsa.eu, Sigstore public TSA**: independent timestamps only.
  They do not review source evidence, injury evidence, schedule inputs or
  Model B.
- **OpenTimestamps calendars and Bitcoin**: independent existence/time anchoring
  only. They do not review evidence.
- **Public block explorers**: header data source only. They are not reviewers.
- **Existing GitHub identity/resources**: collector-only; no independent person
  or organization exists to review.

**Conclusion:** an independent evidence reviewer cannot be established from the
existing connected free resources alone. No free timestamp or transparency
service can be truthfully called an independent evidence reviewer. A genuine
reviewer needs a separate accountable identity controlled by another person
(for example their own GitHub account and reviewer-owned repository) who
explicitly reviews the 16-game source/evidence bundle before lock. If no such
reviewer exists before the cutoff, the pilot can rely on timestamp custody for
timing only, but it must not claim independent evidence review. The Week 16
pilot therefore stays NO-GO on evidence review until a reviewer is appointed.

## 6. December 23 execution readiness

Exact commands are in `README.md`. Operational rules:

- Create the real binding only after the first lock and handoff exist inside
  `2026-12-22T16:00:00Z`–`2026-12-23T16:00:00Z`.
- Request RFC 3161 timestamps from all three pinned authorities before cutoff;
  require at least two distinct valid receipts. TSA times must be at or after
  the lock time and strictly before `2026-12-23T16:00:00Z`.
- OTS is optional and must be submitted early if used. A pending proof never
  satisfies the deadline. Only a confirmed Bitcoin block header with time
  before cutoff is accepted.
- Verify with the CLI, including handoff, lock and Model B, before cutoff. If
  any item is missing, late, untrusted or unconfirmed, do not claim timestamp
  custody and preserve the failure logs.
- No deadline extension, backfill, backdating or receipt substitution is
  allowed.

## 7. Remaining blockers and limitations

1. **No independent evidence reviewer identity exists** (section 5). Timestamp
   custody does not fix this.
2. **Inherited Pareto 3.0 blockers remain:** no original frozen Week 16 Model B
   archive exists yet; the real window is not open; fresh cache, completed
   Week 15 scores and pre-cutoff weather cannot exist yet; ESPN production host
   returned HTTP 403 from this machine; unknown QB/OL evidence stays `null`.
3. **Own-binding OTS confirmation latency:** see section 3a. Bitcoin
   confirmation usually takes minutes to hours, so OTS is unsafe as the only
   receipt near the cutoff. RFC 3161 receipts are immediate and are the
   primary deadline mechanism.
4. **Trust anchors are third-party free services.** Availability, rate limits
   and policy changes are outside collector control. Pinned roots must be
   deliberately reviewed if a service rotates certificates; verification then
   fails closed.
5. **OTS header source limitation:** headers come from two public explorers,
   not a local Bitcoin full node. The verifier checks proof of work, merkle
   root, header hash and cross-source agreement, but does not independently
   validate the full chain.
6. **What is proven:** timestamps prove that the exact binding hash existed at
   the proven time. They do not prove that the underlying data, evidence review
   or predictions are correct.

## 8. Preserved invariants

- Model B, KILLA B, frozen predictions, historical benchmarks, NO BET and
  production scheduling were not modified.
- No ATS code, paid service, production deployment or merge was made.
- All new files are on the isolated branch `research/pareto31-timestamp-custody`.
- The 3.0 branch and upstream branches were not changed.

## 9. Artifacts

- Code and docs: `research/pareto31/{timestamp_custody.py,timestamp_procedure.py,live_synthetic_test.py,reviewer_resources_check.py,test_timestamp_custody.py,README.md,REPORT.md}`
- Trust: `research/pareto31/trust/{manifest.json,freetsa-root.pem,open-tsa-root.pem,open-tsa-chain.pem,sigstore-root.pem}`
- Live artifacts: `research/pareto31/results/live_20261220/` (binding, fixture,
  requests `.tsq`, responses `.tsr`, per-authority verification JSON, CLI
  verification logs, OTS proof, live report); `results/live_20261220.log`
- Regression and reviewer logs: `research/pareto31/results/{unit_tests.log,regression_replay.log,existing_readiness_unit_tests.log,existing_rehearsal.log,reviewer_resources_check.json}`

All synthetic artifacts are labelled synthetic. NO BET.
