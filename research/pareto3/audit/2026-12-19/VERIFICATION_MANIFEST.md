# Verification Manifest

**Package:** ForecastEdge NFL Pareto 3.0 independent audit and pilot-readiness package  
**Date:** 19 December 2026  
**Repository:** https://github.com/williamsba7379/ForcastEdge-2.0  
**Remote isolated branch:** `buffy/pareto3-pilot-evidence-hardening`  
**Branch URL:** https://github.com/williamsba7379/ForcastEdge-2.0/tree/buffy/pareto3-pilot-evidence-hardening  
**Audited upstream commit:** `294357f604455b4e1e9998dd5f6a604fc24960bc`  
**Previous baseline:** `15b7b2c9e7b0e0bbd102836ea2965928d870814a`  
**Repair commit:** `7665f37685d0bdbe3636c978644c5b204670d31a`  
**Audit directory commit:** the commit that adds `research/pareto3/audit/2026-12-19` on the same branch. It is a descendant of `7665f37`; see the branch HEAD. The repaired code commit itself remains `7665f37`.

## Verified results

| Check | Result | Log or result |
|---|---:|---|
| Upstream `294357f` replay | 50/50 (20 + 25 + 5) | `logs/replay_base.log` |
| Fresh clone at `7665f37` replay | 55/55 (20 + 30 + 5), exit 0 | `logs/replay_repair_7665f37.log` |
| Fresh clone tracked-file diff after replay | no tracked diff | `logs/replay_repair_7665f37.log` + local command |
| Pilot challenge, upstream base | 15/17 | `logs/pilot_challenge_base.log`, `results/pilot_challenge_base.json` |
| Pilot challenge, fresh `7665f37` | 17/17 | `logs/pilot_challenge_repair_7665f37.log`, `results/pilot_challenge_repair_7665f37.json` |
| Focused fail-closed matrix | 10/10 | `logs/fail_closed_matrix_7665f37.log`, `results/fail_closed_matrix_7665f37.json` |
| Independent base audit | 68/72 (4 failures) | `logs/independent_audit_base.log`, `results/independent_audit_base.json` |
| Reconstructed content hashes, upstream `294357f` | 50/50 OK | `logs/reconstructed_manifest_check.log`, `SHA256SUMS.reconstructed` |
| Reconstructed content hashes, repair `7665f37` | 50/50 OK | `logs/reconstructed_manifest_repair_check.log`, `SHA256SUMS.reconstructed.repair` |
| Remote repair commit equals local | `7665f37` = `7665f37` | `logs/remote_repair_commit_check.log` |
| Vendor archive search | 173 archives, 0 Pareto 3 vendor hits | `logs/vendor_archive_scan.log` |

## Fail-closed coverage

`logs/fail_closed_matrix_7665f37.log` verifies these controls:

- **Source URLs:** valid https host accepted; 18 malformed, non-https, hostless, whitespace, bad-port and non-string values rejected on both QB and OL records with `ValueError`.
- **OL player IDs:** five distinct nonblank IDs accepted; missing, null, integer, empty, blank, duplicate, trimmed-duplicate and duplicate-position records rejected.
- **Timestamps:** non-string, malformed and timezone-naive timestamps rejected; publication after capture, capture at cutoff and statistics after publication rejected; errors are `ValueError`.
- **Evidence freshness:** stale/future slate and feed, stale/future QB and OL capture, capture at lock time and capture before the window all rejected; capture at window start accepted.
- **Duplicate player protection:** duplicate OL names, duplicate OL IDs, trimmed duplicate IDs, duplicate QB starter/baseline, blank names and incomplete OL rejected.

## Artifact inventory

See `SHA256SUMS` for the exact SHA-256 hash of every file in this directory except `SHA256SUMS` itself. Main artifacts:

- `README.md`
- `AUDIT_REPORT.md`
- `VENDOR_CHECKSUM_INVESTIGATION.md`
- `WEEK16_PILOT_INPUT_AND_REVIEWER_PROCEDURE.md`
- `REPRODUCIBLE_TESTS.md`
- `VERIFICATION_MANIFEST.md`
- `COMMITS.txt`
- `logs/` — 11 logs covering replay, challenge, fail-closed checks, base audit, upset analysis, vendor scan, both content manifest checks and remote SHA check.
- `results/` — 5 machine-readable JSON results.
- `scripts/` — 4 standard-library check harnesses.
- `patches/01_ol_player_id_source_validation.patch`
- `SHA256SUMS.reconstructed` — upstream `294357f` content hashes.
- `SHA256SUMS.reconstructed.repair` — repair `7665f37` content hashes (same paths, three updated hashes).
- `week16/SOURCE_SNAPSHOT_MANIFEST_TEMPLATE.csv`
- `week16/REVIEWER_ATTESTATION_TEMPLATE.txt`

## Exclusions and safety

- No raw CSV or JSON inputs are committed. Only file paths and hashes appear in `SHA256SUMS.reconstructed`.
- No secrets, credentials, API keys, tokens, cookies or private keys are included.
- No live Week 16 data or reviewer attestation exists yet. The Week 16 procedure is a template and workflow, not a completed pilot.
- No candidate is promoted. The primary endpoint remains Select wins minus B wins across all eligible games excluding ties.
- No production merge, deployment, paid service or ATS development occurred. Model B, KILLA B, frozen predictions, historical benchmarks, NO BET and production scheduling are unchanged.
