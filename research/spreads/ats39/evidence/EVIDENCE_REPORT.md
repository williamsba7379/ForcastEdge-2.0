# ATS 3.9 Evidence Report

**Date:** 2026-12-23 (UTC)  
**Branch:** `research/forecastedge-spreads-ats-3-9`  
**Base commit:** `fc4982b591bc6367c92e7c4949e34b43c9540104` (ATS 3.8)  
**Immutable audited Week 16 package:** `28c007ac5ae9c0fb5e901fb0074e9e961581b441`  
**Locked dev commit (model/feature source):** `56172bc365918d6ad22f077d93dd3721d8e86c8e`  
**Research only, NO BET. Original 2027 blind validation protocol preserved. No 2027 outcomes. No grading performed before `2026-12-29T04:30:00.000Z`.**

## 1. Approval and policy implemented

User approved **Option B — `DISCLOSED_ABSENCE_ALLOWED`** on 2026-12-23 for
prospective ATS protocol versions only. ATS 3.9 implements this policy in:

- `POLICY_APPROVAL.md`, `PROTOCOL.md`, `RUNBOOK.md`, `README.md`;
- `policy.py` (single evaluator);
- `runtime.py` (publication, verification and grade gates);
- `verify_package.py` (five bound human-review subjects and standalone checks);
- `standalone.py` (standalone verification).

Accepted consistent pairs are `true`/`PERFORMED` and `false`/`NOT_PERFORMED`
(explicit disclosure). Independent RFC 3161 timestamp proof remains mandatory
and separate. Missing, contradictory, non-boolean, unknown-status, unknown-policy
or other-policy inputs fail closed. Disclosed absence is reported as
`human_evidence_review_performed=false`, never as human review. The approval is
not retroactive and does not relabel the Week 16 evidence.

## 2. Actual verification and reproduction results

| Check | Actual result | Evidence file |
|---|---|---|
| Original ATS 3.7 live verifier on immutable package | **64/64 passed** | `existing_64_checks_original.json` |
| Existing independent audit script on immutable package | **211/211 passed** | `independent_audit_211.json` |
| ATS 3.9 verifier on immutable package | **31/31 passed** | `ats39_live_verify.json` |
| Derived standalone bundle build | **BUILT**, 104 files | `standalone_build.json` |
| Portable 16-row + 29-game reproduction | **all_passed=true**, byte-identical | `standalone_reproduce.json` |
| Original verifier on derived standalone bundle | **64/64 passed** | `existing_64_checks_standalone.json` |
| ATS 3.9 standalone verifier | **35/35 passed** | `ats39_standalone_verify.json` |
| Weeks 17-18 isolated coverage CLI | passed; 48 games, no 2027 season rows | `schedule_weeks17_18_actual.json` |

Notes:
- `independent_audit_211.json` was rerun from the workspace copy of the
  independent audit script; the script resolves workspace-relative cached raw CSV
  from `Path(__file__).parents[2]`, so the identical committed evidence copy must
  be placed at that depth to find those cached inputs. Script SHA-256 is
  `a66396bf6063613e155e6b70a02b43f2a128e09e73966a5769cd52d7b8f09f43`.
- Original 64-check verifier and ATS 3.9 verifier use independent TSA roots in
  `scratch/ats38_audit/roots` matching the pinned DER hashes; OpenSSL receipt
  verification is enabled.

## 3. Standalone evidence packaging repair

Derived bundle output is separate from the immutable Week 16 package. Source
package manifest is unchanged:
- source manifest SHA-256:
  `e9d53cba454629a7c09ebfdf11b9dbf12e7dd037934518bb3a83c27360ccef2a`
  (99 files; source hash verified before and after build).
- derived bundle manifest SHA-256:
  `54dd95a2d9cf2b2c1ece7e729ff719d381b500804e2823e142e68aa9ebc11142`
  (104 files; recorded in `standalone_build.json`).
- Source lock SHA remains
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`;
  source and derived archive manifests and locks are identical. Original
  source and lock/archive hashes are in `evidence_summary.json`.
- Missing commit metadata added and bound:
  - Monday: `artifacts/provenance/nfldata_monday_commit.json`,
    commit `1b080b44d5725665756d4207b87be7b4c2340f90`,
    time `2026-12-21T15:45:19Z`, file SHA-256
    `bb36993e4f55cabe1e808c8b3d9456e12864cba78d719f4710aa06d352b25696`.
  - Early: `artifacts/provenance/nfldata_early_commit.json`,
    commit `6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2`,
    time `2026-12-22T14:45:19Z`, file SHA-256
    `16797c671fe8c263264ddf96950dd8f96a667d074b2de441de8c28017eb39129`.
- `feature_provenance.json` market paths are now package-relative; the derived
  provenance contains no `/workspace/` marker:
  `standalone_feature_provenance.json`.
- `schedule_coverage.json` has logical path
  `code_repo:data/nfl-schedule.json`; no absolute workspace path.
- Portable scripts added to bundle and verified path-free:
  - `build_week16_features_portable.py` SHA-256
    `896a2e698feea50003ecfca6c6b4a19e44c8e35e5b802ca77361f698c4952fb8`
  - `validate_locked_features_portable.py` SHA-256
    `489be717993b62ff55d94abe5423921e7bcea88aa87602fc4c3820d171c338ba`
- Historical bound Path receipt bundles retain their original `ca_path` fields
  as immutable bound receipt data; ATS 3.9 verification uses independently
  supplied roots and package anchors, not those paths. No bound receipt file was
  edited.

Reproduction results:
- 16 live feature rows regenerated from package-relative inputs and locked
  `--spreads-dir`; byte-identical to package rows, SHA-256
  `5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c`.
- 29 historical games (14 Week 13 + 15 Week 14) regenerated; all five checks
  true; byte-identical to package output, SHA-256
  `607aef94fd2d9fedc9f8605f1100d5565282a5c418d2b9de15ad87bd07d6475f`.

## 4. Weeks 17-18 schedule coverage (actual)

Verified from raw late snapshot SHA-256
`1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8`
and capture record SHA-256
`41345320e91cdf438039e0e5c158b07df7a08c081371b9990607bb94d700b2b5`.
Production schedule remains unchanged (Weeks 15-16 only) with SHA-256
`cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- Week 16: 16 games, 32 teams, kickoffs
  `2026-12-25T01:15Z` to `2026-12-29T01:15Z`.
- Week 17: 16 games, 32 teams, gamedays
  `2026-12-31`, `2027-01-03`, `2027-01-04`, kickoffs
  `2027-01-01T01:15Z` to `2027-01-05T01:15Z`.
- Week 18: 16 games, 32 teams, gameday `2027-01-10`, all kickoffs
  `2027-01-10T18:00Z`.
- No 2027 season rows; January 2027 calendar events are 2026-season games.

## 5. Tests and failure scenarios (actual)

- `ats39.test_ats39`: **7/7 tests OK** (`test_results_ats39.log`), including
  live integration. Test methods cover:
  - `test_01`: approval/prospective constants, docs consistency, ATS 3.8 draft
    remains DRAFT, no lock in ATS 3.9 folder.
  - `test_02`: both accepted policy pairs; rejected unknown/other policy;
    rejected contradictory/missing/non-boolean/unknown-status claims; ATS 3.8
    historical Option A evaluator still rejects absence.
  - `test_03`: runtime gate accepts disclosed absence and performed review;
    rejects missing timestamp proof, contradictions, wrong NO BET/research/no-2027,
    retrospective policy claim, deadline extension, before-window/at-cutoff
    publication, future lock, 2027 grading and early grading before
    `2026-12-29T04:30:00.000Z`.
  - `test_04`: standalone build adds metadata, rewrites relative paths, sanitizes
    schedule path, preserves source/lock/archive manifest, manifest covers
    repaired entries.
  - `test_05`: failure scenarios for tampered source, missing/wrong metadata,
    non-empty destination, absolute provenance path, tampered raw CSV, missing
    metadata, tampered metadata SHA, absolute marker in portable script,
    unmanifested/tampered repair file.
  - `test_06`: actual Weeks 17-18 coverage plus rejection of 2027 season rows,
    kickoff tamper, snapshot SHA mismatch, production schedule added week,
    production-modified claim, wrong Week 16 production ID and capture tamper.
  - `test_07`: live integration builds standalone bundle, reproduces all 16
    rows and 29 games, verifies 35/35 standalone and 31/31 live, verifies source
    package unchanged, and confirms tampered derived provenance path is rejected.
- Existing `ats38.test_ats38`: **8/8 OK** with live integration
  (`test_results_ats38.log`).
- Existing `ats37.test_ats37`: **20/20 OK** (`test_results_ats37.log`).

## 6. Preservation and certification

- Immutable Week 16 live package at `28c007a` worktree clean and package
  manifest still valid; all prior evidence files unchanged.
- Existing branches/worktrees unchanged; only new branch
  `research/forecastedge-spreads-ats-3-9` created from `fc4982b`.
- Production schedule unchanged (`cb16f1dd...`); all five schedules preserved.
- NO BET and original 2027 blind validation preserved; no 2027 outcomes; no
  early grading; no paid services; no production deployment; no force push.
- **GO** for ATS 3.9 prospective Option B implementation, runtime gates,
  verification, standalone packaging repair, reproduction and failure tests.
- **GO** for archive/binding/receipt/schedule integrity of the immutable Week 16
  package under ATS 3.9 verification, with human-review absence disclosed and
  never labeled as human review.
- **Limitation:** ATS 3.9 is an isolated research branch, not merged or deployed;
  historical bound Path `ca_path` fields remain in immutable receipt bundles;
  no Week 16 grading was performed.
