# ATS 3.7 Week 16 Live Independent Audit Report

**Audit date (UTC):** 2026-12-23 (audit started ~09:23Z; no grading performed).
**Audited live commit:** `28c007ac5ae9c0fb5e901fb0074e9e961581b441`
**Locked dev commit (model/feature source):** `56172bc365918d6ad22f077d93dd3721d8e86c8e`
**Audit report branch:** `research/forecastedge-spreads-ats-3-7-week16-independent-audit`
**(branch created from `28c007a` worktree; existing live evidence package is unchanged)**
**ATS 3.8 isolated hardening commit:** `fc4982b591bc6367c92e7c4949e34b43c9540104`
**Research only, NO BET. Original 2027 blind validation preserved. No 2027 outcomes accessed or created.**

## 1. Executive result

The live Week 16 evidence package at `28c007a` is internally consistent and
its archive, canonical bindings, raw receipts, remote reservations, historical
reproduction, live feature rows, and isolated Weeks 17-18 coverage reproduce
from independent raw evidence. **64/64 package checks pass and 211/211
independent audit checks pass.** No archive hash tamper, broken canonical
binding, invalid receipt signature, wrong chain, or remote ref mismatch was
found.

Two non-integrity findings remain:

1. **Human-review policy conflict (NO-GO pending user policy approval).** The
   runbook says stop when human review is absent, while the protocol and
   `operational.py` require `NOT_PERFORMED`/`false` for this publication. The
   live bundles explicitly disclose `independent_human_evidence_review=false`
   and `human_evidence_review_status="NOT_PERFORMED"`. Independent timestamp
   proof is verified; independent human review is not claimed and must not be
   claimed. A prospective clarification with two policy choices is prepared in
   `ats38/PROTOCOL_CLARIFICATION_DRAFT.md` on the ATS 3.8 branch for **user
   approval**. It is DRAFT, not approved, and not applied retroactively.
2. **Packaging completeness gap (NO-GO for standalone package reproduction
   without external metadata).** The committed package omits
   `nfldata_monday_commit.json` and `nfldata_early_commit.json` required by
   `build_week16_features.py`, and stores original workspace absolute paths in
   `feature_provenance.json`. This does not affect archive integrity; both
   features and 29 historical games were reproduced using fresh public GitHub
   commit metadata plus packaged raw inputs. The live package at `28c007a` was
   not modified to repair this.

No retrospective certification, backdating, new Week 16 lock, early grading,
paid service, force push, or production deployment was performed.

## 2. Actual evidence and reproduction

### 2.1 Live package verifier: 64/64
- Command: package verifier `verify_week16_live.py` at commit `28c007a`.
- Output: `all_passed=true`, `checks_total=64`, `checks_failed=0`.
- Evidence: `evidence/ats38_reproduce_64_checks.json`.
- Lock SHA: `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`
- Path shadow SHA: `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db`
- Locked at: `2026-12-23T08:56:10.000Z`; cutoff: `2026-12-23T16:00:00.000Z`.

### 2.2 Independent audit script: 211/211
`evidence/independent_audit.py` uses only Python stdlib, git and the OpenSSL
CLI; it imports no project module and recomputes every hash from source bytes.
Result: `all_passed=true`, `passed=211`, `failed=0` in
`evidence/independent_audit_result.json` (stdout in
`evidence/independent_audit_stdout.json`).

### 2.3 Independently downloaded TSA trust roots
The four roots were downloaded from official vendor URLs (not from the package)
and their DER SHA-256 values match the package's pinned anchors:

| Authority | Official source | DER SHA-256 |
|---|---|---|
| FreeTSA | `https://freetsa.org/files/cacert.pem` | `a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc` |
| DigiCert | `http://cacerts.digicert.com/DigiCertTrustedRootG4.crt` | `552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988` |
| Sectigo | `http://crt.sectigo.com/USERTrustRSACertificationAuthority.crt` | `e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2` |
| GlobalSign | `https://secure.globalsign.com/cacert/root-r6.crt` | `2cabeafe37d06ca22aba7391c0033d25982952c453647349763a3ab5ad6ccf69` |

Evidence: `evidence/roots_independent_manifest.json` and `evidence/roots/`.

### 2.4 Four raw receipts and exact canonical bindings
All four receipts were verified independently with OpenSSL (`ts -verify`,
`cms -verify` and signer chain/EKU check at genTime) against the downloaded
roots, plus query/reply message imprint, nonce, genTime, serial, signer
certificate hash and raw file hashes.

| Archive | Authority / operator | genTime UTC | Serial | Response SHA-256 |
|---|---|---|---|---|
| Secondary lock | FreeTSA / Free TSA | `2026-12-23T08:56:41.364Z` | `0B118C52` | `22eaaf1aa18f0b3425596c053327344a7dee478b48707979479287958a07ecd7` |
| Secondary lock | DigiCert / DigiCert, Inc. | `2026-12-23T08:56:41.000Z` | `EB218D4B1705207B6723F378D93CF4C6` | `c928c3fe534310d623ae539a5d53315d4865a971765344d4abb465f2b5920a7a` |
| Separate Path | FreeTSA / Free TSA | `2026-12-23T08:56:57.509Z` | `0B118C9B` | `b1519b4041b3fce3d6df14f1f0e5c8cb9866aa407d464b55d5c6a6a4783d56a4` |
| Separate Path | DigiCert / DigiCert, Inc. | `2026-12-23T08:56:57.000Z` | `A67E7FC0417690EF755BAFD1C0E5BD9B` | `2c31257f1ad290f1a717e9792cd2662dbbfdd2ed10de5250ad7462f97078541c` |

Recomputed canonical digests:
- Complete secondary binding SHA-256:
  `6f6b92d3c4fcba1b789371db113412eb21c7065b375df44ca70d3ccda9301cc3`
  (query/reply message imprint equals this value; both authorities).
- Secondary timestamps bundle SHA-256:
  `0c000fe59929c99e6b8370f8f02999ad28817a8d3d97985de7f8bcc1f275b064`
- Path archive SHA-256:
  `f1b40577f5d43482ff1181479da73ab1463c3a1f87624aef1402eba707c6abf5`
- Path archive binding SHA-256:
  `2a573ae1142047f231aebed4a292f55481fdf397cd7eea41ef7b74ad3cccf835`
- Path timestamps bundle SHA-256:
  `3d2672757ec1d5a9b89cfdaaaf2cf8d85027b46bac88938c1da74e597849dcd1`
- Evidence manifest digest:
  `68d29948861990b3062ee3d7d0ca1adadb0e48bda761482795d8c090fdd02de2`

Canonical binding components recomputed from raw inputs and dev-commit source
files:
- `lock_sha256`: `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`
- `path_shadow_sha256`: `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db`
- `feature_snapshot_sha256`: `84de56ca57d61be48e40939e7f867aef6c9d4c6af326f6174dda259670cdeb15`
- `game_ids_sha256`: `f6ea9274727e01642aea539e8cc1cdadc1e16a1fb16c33e872c5d4ed2ec2715a`
- `market_snapshot_sha256`: `4d705c9d72f80e8ea9da8d1b5d5e2209bcd8d995b243c542f010c368cb2bf758`
- `model_versions_sha256`: `91991e8a6a8d64a0bc9d9ec13441acd602f0699f78a260ac429ced5ae7edb0bc`
- `schedule_sha256`: `a4f7f981af603c04dc4eeb565f6f531cc35636c606eb294e7bf6899becfa04ee`

Archive manifest hash chain: one lock record at `2026/week-16/lock.json`,
`locked_at_utc=2026-12-23T08:56:10.000Z`, head record SHA-256
`00b6463dcc91ca437f989e0aaa94b55f4656210c69e936715670a3660be5a13e`.
Raw late nfldata capture (`nfldata_games_raw`, seq 10, retrieved
`2026-12-23T08:55:38.415Z`) snapshot SHA-256:
`1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8`;
capture record SHA-256:
`41345320e91cdf438039e0e5c158b07df7a08c081371b9990607bb94d700b2b5`.
All 16 lock market fields exactly match the raw late CSV.

### 2.5 Remote refs and reservation readback
`git ls-remote` and fresh fetch from
`https://github.com/williamsba7379/ForcastEdge-2.0.git` produced:

| Ref | Commit SHA |
|---|---|
| `refs/ats37-reservations/2026/week-16` | `fd1884e75276a830dfe93934c7ccd769dcff0f5d` |
| `refs/ats37-path-archive-reservations/2026/week-16` | `9733a6f9cf42d4b91471b1764e5d5d71ec5f2310` |
| `refs/heads/research/forecastedge-spreads-ats-3-7` | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| `refs/heads/research/forecastedge-spreads-ats-3-7-audit` | `779781895536046dd4216cc318888cae88144534` |
| `refs/heads/research/forecastedge-spreads-ats-3-7-week16-live` | `28c007ac5ae9c0fb5e901fb0074e9e961581b441` |

Fetched `reservation.json` from both reservation refs matches the bundle
reservation records and canonical `reservation_sha256`:
- Primary: `8b6ad1905e7fe56d6bb4904ef09d8b36bccfd5f1eb1f8fd0d1202ce7a5ace4c8`
- Path: `ff521f02e0659ab4ab5bf41048d71a5ee2ab3bc74b798939ab7d85f8d6336a0a`

Evidence: `evidence/remote_ref_verification.json`.

### 2.6 29 historical games reproduction
The packaged validator ran unchanged in an isolated working directory with
packaged raw stats. Result: `all_passed=true`, 29 games (14 Week 13 + 15 Week
14), all five checks true (`trenches`, `disruption`, `agreement`, `rest_diff`,
`qb_pass_epa_diff`), and output byte-identical to the package's
`locked_week14_reproduction.json` (SHA-256
`607aef94fd2d9fedc9f8605f1100d5565282a5c418d2b9de15ad87bd07d6475f`).
Evidence: `evidence/feature_reproduction/repro_29_games.log`,
`regenerated_locked_week14_reproduction.json`.

### 2.7 16 live feature rows reproduction
Ran an isolated copy of packaged `build_week16_features.py` with packaged
readiness, Monday/early CSVs, late snapshot, raw stats and store, plus fresh
GitHub commit API metadata (`1b080b44...` Monday `2026-12-21T15:45:19Z`;
`6f9ff65c...` early `2026-12-22T14:45:19Z`). The fresh remote `data/games.csv`
bytes match the packaged Monday and early snapshots. Result: 16 rows built and
byte-identical to package rows, SHA-256
`5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c`.
Provenance fields match for version, development commit, locked pipeline source
hashes, 10 raw stats, games, flags, market snapshot hashes/commit metadata and
late capture metadata. Evidence:
`evidence/feature_reproduction/repro_16_features.log`, summary and regenerated
rows.

### 2.8 Human-review conflict evidence
Exact excerpts are in `evidence/human_review_conflict_evidence.json`:
- `ats37/WEEK16_RUNBOOK.md:137`: "human review absent: stop. Do not extend
  deadlines, backdate or reconstruct a missed lock."
- `ats37/PROTOCOL.md:54`: "Human evidence review status is `NOT_PERFORMED`."
- `ats37/operational.py:183-184`: requires
  `independent_human_evidence_review is False` and
  `human_evidence_review_status == "NOT_PERFORMED"`.
- `ats37/operational.py:199-200`: rejects any other human-review claim.
- Live bundles consistently disclose `false`/`NOT_PERFORMED` while carrying
  `independent_timestamp_proof=true`.

### 2.9 Weeks 17-18 schedule coverage
- Production `forecastedge-ats37/data/nfl-schedule.json` SHA-256
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`
  is unchanged from live/dev commits and contains only Weeks 15-16.
- Package `schedule_coverage.json` has 48 games across Weeks 16-18 (each 16
  games, 32 teams, 16 unique game IDs/ESPN IDs); independently re-derived from
  the raw late snapshot:
  - Week 16: gamedays `2026-12-24..28`, kickoffs
    `2026-12-25T01:15Z` to `2026-12-29T01:15Z`; verified against production
    schedule (16/16 IDs match).
  - Week 17: gamedays `2026-12-31`, `2027-01-03`, `2027-01-04`, kickoffs
    `2027-01-01T01:15Z` to `2027-01-05T01:15Z`; all 16 raw rows populate
    market fields; source capture record matches.
  - Week 18: gameday `2027-01-10`, kickoffs `18:00Z` all 16 games; no market
    fields populated; source capture record matches.
- No 2027 `season` rows exist. January 2027 calendar games are still the 2026
  season, not 2027 outcomes. Production schedule was not modified; isolated
  coverage was prepared only. Evidence: `evidence/schedule_investigation.json`.

## 3. ATS 3.8 verification hardening

Isolated branch `research/forecastedge-spreads-ats-3-8` (worktree based on dev
commit `56172bc...`), commit `fc4982b591bc6367c92e7c4949e34b43c9540104`, files
under `research/spreads/ats38/`:
- `hardening.py`: canonical JSON/file checks, locked model hashes from dev git
  blobs, full binding recomputation, manifest chain, Path archive rebuild and
  binding, fail-closed human-review policy evaluator, raw receipt/OpenSSL
  verification, schedule coverage verification, reproduction artifact check.
- `verify_package.py`: CLI requiring `--policy`; roots must be independently
  downloaded; CLI subcommands `verify-package`, `human-review`,
  `schedule-coverage`.
- `test_ats38.py`: 8 regression tests (including live integration when env vars
  are set).
- `PROTOCOL_CLARIFICATION_DRAFT.md`: prospective options
  `HUMAN_REVIEW_REQUIRED` and `DISCLOSED_ABSENCE_ALLOWED`; DRAFT only, awaiting
  user approval; no retroactive application.
- `README.md`: usage and scope.

Test results (actual run, env vars pointed at the live package and isolated
reproduction):
- `8/8 tests OK` in `evidence/ats38_test_results.log`.
- Tests cover canonical/file tamper, human-review unset/unknown/contradictory
  policies, binding and model/hash tamper, Path archive tamper, receipt record
  tamper, schedule Weeks 17-18 raw/tamper checks, reproduction tamper, and
  live-package integration.
- ATS 3.8 CLI over live package:
  - `DISCLOSED_ABSENCE_ALLOWED`: exit 0, **31/31 checks passed**; evidence
    `evidence/ats38_hardening_live_disclosed.json`.
  - `HUMAN_REVIEW_REQUIRED`: exit 1, 26/31 passed; exactly the five human-review
    policy checks failed (`timestamps`, `path_timestamps`, `published`,
    `path_published`, `feature_provenance`); evidence
    `evidence/ats38_hardening_live_required.json`.
  - Schedule coverage CLI: exit 0; evidence
    `evidence/ats38_cli_schedule_coverage.json`.

## 4. Finding-by-finding GO/NO-GO certification

| # | Finding / requirement | Status | Basis |
|---|---|---|---|
| F-01 | Live commit `28c007a` package integrity and 64 checks | **GO** | 64/64 verifier pass; package SHA manifest complete. |
| F-02 | Independent TSA trust roots | **GO** | Four roots downloaded from vendor URLs; DER SHA-256 match pins. |
| F-03 | Four raw receipts, canonical binding and Path binding | **GO** | OpenSSL ts/CMS/chain/EKU pass; message imprint/nonce/genTime/serial/signer/response hashes match; exact canonical binding `6f6b...` and Path binding `2a57...`. |
| F-04 | Archive hashes, manifest chain, lock/Path bundles, raw market/feature/schedule inputs | **GO** | Recalculated all component digests, manifest chain, lock/Path bundle digests; all match (211 checks). |
| F-05 | Remote reservation refs and readback | **GO** | Remote ref SHAs match logs; fetched reservation records match canonical digests; live/dev/audit heads intact. |
| F-06 | 29 historical games reproduction | **GO** | `all_passed=true`, 29/29 games, byte-identical output. |
| F-07 | 16 live feature rows reproduction | **GO** | Byte-identical 16 rows; SHA `5d177de...`; provenance fields and commit metadata match fresh API. |
| F-08 | Weeks 17-18 schedule coverage investigation | **GO (isolated research coverage)** | 48 games independently parsed from raw late snapshot; production schedule unchanged Weeks 15-16; 2027 calendar games correctly treated as 2026 season. |
| F-09 | Human-review conflict / policy consistency | **NO-GO pending user approval** | Confirmed conflict between runbook and protocol/operational code; live status is disclosed `NOT_PERFORMED`. Policy choice must be approved prospectively; no retroactive certification. Under `HUMAN_REVIEW_REQUIRED` package fails policy; under `DISCLOSED_ABSENCE_ALLOWED` passes with explicit disclosure. |
| F-10 | Package reproducibility metadata completeness | **NO-GO as standalone package; mitigated** | Package omits two commit metadata files and uses absolute workspace paths in provenance. Archive integrity remains GO; independent reproduction succeeded using fresh API metadata and packaged raw inputs. Do not alter `28c007a`; fix in future packaging. |
| F-11 | ATS 3.8 hardening and regression tests | **GO** | Isolated branch commit `fc4982b...`; 8/8 tests pass; CLI 31/31 under disclosed-absence policy and fails closed under required-review policy; schedule CLI pass. |
| F-12 | Preservation constraints (Week 16 locks/archives, NO BET, 2027 protocol, all five schedules, existing projects, no grading/deployment/paid service/force push) | **GO** | `28c007a` and existing worktrees/branches/history unchanged; production schedule hash unchanged; no new lock; no grading before `2026-12-29T04:30Z`; only new isolated branches created. |

**Overall:** **GO for archive/data/binding/receipt/reproduction integrity;
NO-GO for certifying human-review policy consistency or standalone package
reproducibility until the user approves a prospective policy clarification and
future packages include required metadata.** No retrospective certification is
made.

## 5. Limitations and notes
- No grading was performed (current audit time is 2026-12-23, before earliest
  score capture `2026-12-29T04:30:00.000Z`).
- The first attempted raw GitHub URL for `games.csv` at the repo root returned
  404; the correct path `data/games.csv` was fetched and matched the packaged
  Monday/early snapshots byte-for-byte.
- `validate_locked_features.py` hardcodes `scratch/ats37_week16_provenance`
  paths; reproduction used an isolated cwd tree containing packaged raw stats
  and the unchanged script; output matched package copy byte-for-byte.
- Raw receipt verification uses the OpenSSL CLI and the independently downloaded
  roots; all four receipts passed. No paid service was used.
- ATS 3.8 is isolated research code only; it is not merged into production or
  applied to the existing Week 16 record.
