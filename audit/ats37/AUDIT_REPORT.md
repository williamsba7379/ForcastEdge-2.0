# ForecastEdge Spreads ATS 3.7 - Independent Operational Audit Report

Research only. **NO BET.** No paid services. No production merge, deployment or
scheduling change. No 2027 outcomes. ForecastEdge Pareto is separate and
untouched. The locked 2027 protocol, models, benchmarks, Model B, KILLA B and
frozen predictions are preserved.

## Result

**PASS - 987 independent checks** using Python stdlib, OpenSSL and git only.
`independent_audit.py` does not import any project module.

- Development commit: `56172bc365918d6ad22f077d93dd3721d8e86c8e`
  (`research/forecastedge-spreads-ats-3-7`)
- Development base: `36380d14387e9104093ba576120d86948936e578`
- Audit base: `bdffe259ae4423fc53dc9f1f5daa30de19ef2cab`
- Audit branch: `research/forecastedge-spreads-ats-3-7-audit`
- Independent audit results: `results/independent_audit_results.json`
- Base/dev verification: `results/base_commit_verification.json`

## Independently verified

1. **Isolation and locked files**
   - Remote dev branch SHA equals `56172bc365918d6ad22f077d93dd3721d8e86c8e`.
   - Dev parent is ATS 3.6 dev `36380d1...`; base ATS 3.6 audit `bdffe25...`
     is an ancestor of the audit branch; remote ATS 3.6 dev/audit branches are
     unchanged.
   - The dev commit changes exactly 23 files, all under
     `research/spreads/ats37/`; no lock or grade JSON and no 2027 path.
   - `source_manifest.json` covers 22 ATS 3.7 files; every dev-copy file hash
     and byte count matches both the manifest and the dev commit blob.
   - 26 locked baseline files match known hashes and the ATS 3.6 base commit;
     `ats31/protocol_2027.md` and `ats3/inputs.csv` are unchanged.

2. **Live remote server timestamps and RFC 3161 receipts**
   - `live_timestamp_audit.json`: 4 real receipts from 4 distinct pinned
     operators (FreeTSA, DigiCert, Sectigo, GlobalSign), independently replayed
     with OpenSSL (TSA token, certificate chain, timestamp verification,
     `timestampsign` EKU, signer subject/certificate hash).
   - Each receipt imprint matches the probe binding; nonce, serial, policy,
     genTime, query/response hashes, requested/retrieved order, genTime before
     cutoff, metadata and signer subject all match.
   - All 4 remote HTTP `Date` timestamps were compared with local request/
     response midpoints and signed TSA genTime; all are within the 300-second
     skew tolerance and inside the local request window with skew.
   - Purpose is `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`; no lock or human evidence
     review is claimed.
   - Transport limitation: FreeTSA and Sectigo were contacted over HTTPS;
     DigiCert and GlobalSign use pinned HTTP endpoints. Their genTime proof is
     the signed RFC 3161 token verified by OpenSSL; HTTP `Date` is corroboration
     only for those two endpoints.

3. **Separate live synthetic Path archive**
   - `synthetic_path_research_archive.json` and
     `live_path_archive_timestamps.json` verify as a separate 32-row Path
     research archive with its own binding, purpose
     `PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK`, and two real receipts
     from DigiCert and Sectigo replayed with OpenSSL.
   - Flags confirm: synthetic-only, not a real Week 16 lock or prediction,
     `included_in_grading=false`, `graded=false`,
     `included_in_locked_ats34_archive_rows=false`,
     `separate_from_locked_ats34_archive=true`, `no_2027=true`,
     `original_2027_protocol_preserved=true`.
   - Archive hash, binding hash, Path shadow canonical hash (with newline
     convention), 16 game IDs, 32 Path-only predictions, manifest hash and
     timestamp bundle hash all recompute independently. Path is not in the
     locked 4-model payload.

4. **Actual remote atomic Git reservation race**
   - `remote_reservation_audit.json`: PASS 17/17; 8 isolated worker processes,
     one created and seven conflicts, one synthetic ref
     `refs/ats37-synthetic-tests/20261220T152745Z-e64f03ad/2026/week-16`
     at SHA `8f39a2af1f077c488a8427a3f0bf4ba2d9e1e511`.
   - Online `git ls-remote` readback confirms that exact ref SHA, one ref under
     the run namespace, no real `refs/ats37-reservations/*`, and unchanged dev
     branch. No force was used.
   - Workers used separate Linux user/mount/PID/proc/UTS namespaces and separate
     cwd/HOME/TMPDIR/Git config but **ONE physical host**. This is not a
     physical two-host test.
   - Record hash, winner/record linkage, idempotent retry, conflict protections,
     replacement rejection, remote outage fail-closed, production branch checks
     and real-reservation prefix checks are all present and true.

5. **Synthetic end-to-end operational rehearsal**
   - `rehearsal/`: 37/37 checks PASS; synthetic-only, no real lock, no real
     predictions.
   - Independently recomputed lock hash, Path shadow hash, complete binding
     hash, manifest hash, 16 game IDs, market snapshot, model versions, 128
     secondary-only locked rows, 32 separate Path rows, reservation record and
     timestamp bundle.
   - Secondary lock receipts (2 distinct ephemeral test operators B and C after
     simulated permanent A outage) replayed with OpenSSL; Path archive receipts
     likewise replayed with the Path purpose and separate reservation registry.
   - Lock SHA:
     `21a0252e3c8827b35fc1234d0086686af46bc7e9b5476b387159a872d3a40e7a`;
     Path binding SHA:
     `8cf04ac8593ab968e10e7dad4af70640bbf9d5b7859db79cfd6efef28a14d4b4`;
     grade SHA:
     `07b02dfede62b42c95703e0780e63f4c21b3a62978951481379835d33658d984`.
   - Grade contains 128 secondary-only results and 8 `NO BET` metrics,
     `clv=unavailable`, `executable_odds_verified=false`; Path is not graded.
   - Rehearsal summary records pass for missing evidence, pre-window evidence,
     cutoff evidence, incomplete scores, early scores, unavailable custody,
     reservation retention/retry, interrupted publication, orphan Path shadow,
     partial Path archive, duplicate lock/Path, replacement protection and
     Path tamper rejection.

6. **Week 16 inputs and runbook**
   - `week16_operational_audit.json`: 18/18 PASS,
     `PASS_PREWINDOW_GATES_VERIFIED`, `ready_for_real_lock=false`,
     `window_state=NOT_OPEN`.
   - 8 evidence sources and all 6 evidence classes present, pre-window only and
     not eligible for a real lock; store head matches readiness:
     `a4de4c12d460c98766ff2f604412ed84d9f94c8d5623b8d50ebf93e111af3cb5`.
   - Week 15 is 3/16 final (incomplete); 16 verified `2026_16_*` IDs; all 16
     market snapshots have valid spread line and American prices plus
     moneylines and total; Weeks 17-18 isolated 16+16, total 48, production
     schedule unmodified.
   - Execution package: 5 research models; 128 locked secondary + 32 separate
     Path = 160; Path not in locked archive rows.
   - `commands_week16.json`: 6 ordered stages, 29 exact executable lines; fixed
     cutoff; all required commands present; no `--force`, no paid/production
     commands, no placeholders; score/grade commands include season/week and
     expected lock digest; final grade verification included.

7. **Tests and logs**
   - `logs/ats37_unittest.log`: `Ran 133 tests ... OK` (113 existing regression
     tests + 20 ATS 3.7 tests), 133 `... ok` lines, no failures/errors.
   - Live timestamp, remote reservation, rehearsal, Week 16 and independent
     audit logs present and PASS.
   - Package and logs scanned for the GitHub token; no credential found.

## Findings and remaining blockers

- No real Week 16 lock, reservation, receipt bundle or grade exists. The
  official window opens 2026-12-22T04:30:00.000Z (Dec 21, 11:30 PM Eastern),
  target 2026-12-23T15:30:00.000Z, hard cutoff 2026-12-23T16:00:00.000Z.
- Week 15 is incomplete at 3/16 final; current evidence is pre-window and not
  eligible. A live lock remains NO-GO until the window opens and all gates pass
  with fresh in-window evidence and reviewed feature rows.
- No independent human evidence review was performed (`NOT_PERFORMED`);
  independent RFC 3161 receipt verification proves timestamp integrity only.
- No verified executable multi-book odds and no true CLV; grading reports
  `clv=unavailable` and NO BET.
- Only one physical host was available; Linux namespace/process isolation is
  not described as two physical hosts. Pending OTS is not completed proof.

## Verifier

Run from `audit/ats37/`:

```bash
python3 verify_package.py
```

This checks `results/package_sha256.txt` against every package file.
