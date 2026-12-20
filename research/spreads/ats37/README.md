# ForecastEdge Spreads ATS 3.7 - Final Operational Certification

Research only. **NO BET.** No paid services. No production merge, deployment or
scheduling change. No 2027 outcomes. ForecastEdge Pareto is separate and
untouched. The original 2027 validation protocol, locked algorithms, historical
benchmarks, Model B, KILLA B and frozen predictions are preserved.

ATS 3.7 is built from the independently verified ATS 3.6 bases:

- Development base: `36380d14387e9104093ba576120d86948936e578`
  on `research/forecastedge-spreads-ats-3-6`
- Audit base: `bdffe259ae4423fc53dc9f1f5daa30de19ef2cab`
  on `research/forecastedge-spreads-ats-3-6-audit`
- Isolated development branch: `research/forecastedge-spreads-ats-3-7`
- Isolated audit branch: `research/forecastedge-spreads-ats-3-7-audit`

All new ATS 3.7 code is in `research/spreads/ats37/`. ATS 3.1-3.6 locked files,
models, benchmarks, anchors, archive format and grading are unchanged.

## Executed live on 2026-12-20

All live work was pre-window. No real Week 16 lock, reservation, receipt bundle
or grade exists. The official window is NOT OPEN until 2026-12-22T04:30:00.000Z.

1. **Remote server time and RFC 3161 receipt audit**
   (`live_timestamp_audit.json`): four remote TSA endpoints were contacted in
   one live run. Each HTTP `Date` header was checked against local request and
   response midpoints, and each RFC 3161 receipt was verified with OpenSSL
   against the pinned roots. All four distinct operators passed: FreeTSA,
   DigiCert, Sectigo and GlobalSign. Receipt genTime was consistent with the
   remote server time and inside the local request window with the declared
   clock skew tolerance. Purpose is `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`.
   Status: `PASS_FOUR_REMOTE_SERVER_TIMES_AND_RECEIPTS_VERIFIED`.
   This proves timestamp integrity only, not human evidence review.
2. **Separate synthetic Path research archive live timestamping**
   (`live_path_archive_audit.json`, `live_path_archive_timestamps.json`,
   `synthetic_path_research_archive.json`): a 32-row Path research shadow was
   archived in a separate synthetic-only archive and independently timestamped
   by two real distinct operators (DigiCert, Sectigo) with two real RFC 3161
   receipts. Purpose is
   `PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK`. This is **not** a real
   Week 16 prediction or lock, is **not** graded, is **not** in the locked ATS
   3.4 archive rows, and did **not** modify the 2027 protocol.
3. **Actual remote atomic Git reservation race**
   (`remote_reservation_audit.json`): eight isolated worker processes raced
   against the real GitHub repository using the unique synthetic ref
   `refs/ats37-synthetic-tests/20261220T152745Z-e64f03ad/2026/week-16`.
   Result: one created, seven conflicts; 17/17 checks PASS. Remote ref SHA:
   `8f39a2af1f077c488a8427a3f0bf4ba2d9e1e511`. Tested concurrent conflicting
   digests, same digest/different holder, same holder/different digest, first
   lock enforcement, replacement rejection, idempotent retry, remote outage
   fail-closed, remote readback, and unchanged production branch and real
   reservation refs. No force was used. No real reservation or lock was made.
4. **Week 16 operational inputs and runbook audit**
   (`week16_operational_audit.json`): 18/18 checks PASS
   (`PASS_PREWINDOW_GATES_VERIFIED`). Verified the fixed window, 8 required
   free evidence sources, all 6 evidence classes, Week 15 at 3/16 final (not
   complete), 16 verified `2026_16_*` game IDs, complete market snapshots on
   all 16 games, isolated Weeks 17-18 coverage, five-model package (128 locked
   secondary rows + 32 separate Path rows), and exact executable commands.
   `ready_for_real_lock=false`, `window_state=NOT_OPEN`. Pre-window captures
   are preserved but explicitly ineligible for a real lock.
5. **Synthetic end-to-end operational rehearsal**
   (`rehearsal_synthetic.json`): 37/37 checks PASS. Ephemeral test TSAs,
   synthetic evidence, synthetic games, synthetic scores and synthetic grades
   only. Covers strict gates, real fallback logic (using ephemeral TSAs),
   reservation before write, complete binding, separate Path archive and
   registry, interrupted publication, unavailable custody, retries, incomplete
   and early scores, missing evidence, duplicate lock/Path rejection, and
   replacement rejection.
6. **Regression and ATS 3.7 tests**: 113 existing tests plus 20 new ATS 3.7
   tests. See `logs/ats37_unittest.log` and the audit package.

## Execution environments

Remote reservation workers ran as separate OS processes in separate Linux
user/mount/PID/proc/UTS namespaces with separate temporary cwd, HOME, TMPDIR
and Git config. They shared **ONE physical host**. This is not a physical
two-host test and is not described as one. Atomicity comes from GitHub
receive-pack create-only ref creation, verified by remote `ls-remote` readback.

## Week 16 fixed gate (no extension, no retrospective lock)

| Item | Value |
| --- | --- |
| Official window opens (Dec 21, 11:30 PM Eastern) | 2026-12-22T04:30:00.000Z |
| Target completion (Dec 23, 10:30 AM Eastern) | 2026-12-23T15:30:00.000Z |
| Hard cutoff (Dec 23, 11:00 AM Eastern) | 2026-12-23T16:00:00.000Z |
| First Week 16 kickoff | 2026-12-25T01:15:00.000Z |
| Last Week 16 kickoff | 2026-12-29T01:15:00.000Z |
| Earliest final-score capture | 2026-12-29T04:30:00.000Z |

## Remaining blockers

- The official window is closed until 2026-12-22T04:30:00Z. Week 15 is 3/16
  final, so current evidence is pre-window and ineligible.
- A real Week 16 lock requires fresh in-window captures, a complete in-window
  manifest, reviewed locked feature rows for all 16 games, real pinned-anchor
  receipts before cutoff, and a separate Path archive. See `WEEK16_RUNBOOK.md`.
- No independent human evidence review exists (`NOT_PERFORMED`).
- No verified executable multi-book odds or true CLV; market evidence is a
  single consensus proxy. Grading reports `clv: unavailable` and `NO BET`.
- No physical second host was available. Pending OTS is not completed proof.

## Layout

| Path | Purpose |
| --- | --- |
| `protocol.py`, `operational.py` | Fixed constants, strict window/evidence/grade gates, CLIs |
| `path_archive.py` | Separate immutable Path research archive and RFC 3161 custody |
| `timestamp_audit.py` | Live remote server-time audit and live synthetic Path timestamping |
| `week16_build.py` | Week 16 locked secondary payload + separate 32-row Path shadow |
| `week16_ops.py`, `commands_week16.json` | Pre-window Week 16 input/runbook audit and exact live commands |
| `remote_reservation.py` | Actual GitHub remote reservation race with synthetic test refs |
| `rehearse.py`, `test_ats37.py` | Synthetic rehearsal and ATS 3.7 tests |
| `live_timestamp_audit.json`, `live_path_archive_audit.json` | Live server/receipt audit |
| `live_path_archive_timestamps.json`, `synthetic_path_research_archive.json` | Live synthetic Path archive timestamp proof |
| `remote_reservation_audit.json` | Remote atomic reservation audit |
| `week16_operational_audit.json`, `rehearsal_synthetic.json` | Pre-window and synthetic audit summaries |
| `PROTOCOL.md`, `CUSTODY.md`, `WEEK16_RUNBOOK.md` | Rules, custody model, executable runbook |
| `source_manifest.json` | SHA-256 manifest of ATS 3.7 files |

## Commands

Run from `forecastedge-ats37/research/spreads`:

```bash
../../../venv/bin/python -m unittest discover -v
../../../venv/bin/python -m ats37.rehearse
../../../venv/bin/python -m ats37.week16_ops audit --store ../../../scratch/ats36_store --now 2026-12-20T15:35:00Z --out ../../../scratch/ats37_week16_audit.json
```

Do not run real lock or reservation commands before the window opens.
