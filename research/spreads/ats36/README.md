# ForecastEdge Spreads ATS 3.6 — Final Live Pilot Readiness

Research only. **NO BET.** No paid services. No production merge, deployment or
scheduling change. No 2027 outcomes. ForecastEdge Pareto is separate and
untouched. The original 2027 validation protocol, locked algorithms, historical
benchmarks, Model B, KILLA B and frozen predictions are preserved.

ATS 3.6 adds complete-archive timestamp binding, reliable multi-operator RFC
3161 fallback, atomic research-only first-lock reservations, separate Path
research-shadow publication, Week 16 execution readiness and isolated Weeks
17–18 schedule coverage. It creates **no real 2026 lock, receipt bundle, grade
or bet** because the Week 16 window opens 2026-12-22T04:30:00Z and Week 15 is
incomplete at 2026-12-20.

## Base and branch isolation

- Development branch: `research/forecastedge-spreads-ats-3-6`
- ATS 3.5 base development commit: `4a0808b7020fd41cbc5dfebf85883aa7e1b21957`
- Audit branch: `research/forecastedge-spreads-ats-3-6-audit`
- ATS 3.5 base audit commit: `0035e533b54fe391f706ac4d15c311550e6ca2f5`

All ATS 3.1–3.5 locked inputs, models, protocols, benchmarks, archive format,
TSA anchors and grading are unchanged. ATS 3.6 reuses `ats34` archive/evidence/
grade and `ats35.tsa`; it never modifies locked historical files.

## What was executed live (2026-12-20)

1. **Live four-TSA probe** (`live_tsa_receipts.json`): 4 real RFC 3161 receipts
   cryptographically verified against pinned roots from 4 distinct operators:
   FreeTSA, DigiCert, Sectigo and GlobalSign. Probe purpose is
   `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`. `status=PASS_FOUR_VERIFIED_AUTHORITIES`,
   `binding_sha256=9633774574477408bcd32ce9436663a5c154837ea0523e4803d35b07ccc0507f`.
   Not a prediction lock.
2. **Live fallback probe** (`live_fallback_probe.json`): FreeTSA was forced to
   an unreachable endpoint; real network fallback verified DigiCert and Sectigo
   (2 distinct operators). `status=PASS_FALLBACK_DISTINCT_OPERATORS`,
   failed `["freetsa"]`, verified `["digicert", "sectigo"]`. Not a lock.
3. **Fresh isolated capture** (`scratch/ats36_store`, not committed): 8 sources,
   hash chain verified, head
   `a4de4c12d460c98766ff2f604412ed84d9f94c8d5623b8d50ebf93e111af3cb5`,
   retrieved 2026-12-20T11:00Z. Week 15 is 3/16 final. All captures are
   pre-window and not lock eligible.
4. **Week 16 readiness** (`week16_readiness.json`): `status=NOT_READY_PRE_WINDOW`,
   `ready_for_real_lock=false`, 16 verified `2026_16_*` game IDs, all six
   evidence classes present pre-window only, target state `BEFORE_TARGET`.
5. **Schedule coverage** (`schedule_coverage.json`): Week 16 verified against
   the frozen production schedule and nfldata; Weeks 17–18 isolated coverage
   prepared from verified nfldata rows (16 games each, 32 teams, 48 unique game
   and ESPN IDs). The production schedule snapshot is not modified (it has
   weeks 15 and 16 only).
6. **Isolated Week 15 refresh** (`isolated_inputs/`): only 3 verified completed
   Week 15 games appended to isolated copies; locked inputs/features remain
   max Week 14 and byte-identical (`locked_files_unchanged=true`).
7. **Execution package** (`week16_execution_package.json`): Path, Movement,
   Disruption, Agreement Only and Trenches. 128 locked secondary archive rows
   plus 32 separate Path research-shadow rows = 160 total. Path is not added to
   the locked ATS 3.4 archive model set or grading.
8. **Synthetic end-to-end rehearsal** (`rehearsal_synthetic.json`): PASS,
   32/32 checks. Ephemeral test TSAs, synthetic evidence, games, scores and
   grades only. Not real data, receipts or grades.
9. **Concurrency and first-lock audit** (`concurrency_audit.json`): PASS,
   19/19 checks. Separate processes from two worktrees, local and Git-ref
   registries, concurrent submissions, conflicting digests, duplicate archives,
   replacement attempts, retries, transient failures and network outages.

## Week 16 fixed gate (no extension, no retrospective lock)

| Item | Value |
| --- | --- |
| Official window opens (Dec 21 11:30 PM Eastern) | 2026-12-22T04:30:00.000Z |
| Target completion (Dec 23 10:30 AM Eastern) | 2026-12-23T15:30:00.000Z |
| Hard cutoff (Dec 23 11:00 AM Eastern) | 2026-12-23T16:00:00.000Z |
| First Week 16 kickoff | 2026-12-25T01:15:00.000Z |
| Last Week 16 kickoff | 2026-12-29T01:15:00.000Z |
| Earliest final-score capture | 2026-12-29T04:30:00.000Z |

Every evidence retrieval, manifest `as_of_utc`, receipt request/retrieval, TSA
genTime and lock write must be strictly before cutoff. Evidence retrieval and
manifest `as_of_utc` must be strictly before lock time. Pre-window evidence is
never eligible. Do not backdate, extend or reconstruct a missed lock.

## Remaining blockers at 2026-12-20

- Window closed until 2026-12-22T04:30:00Z; Week 15 incomplete (3/16 final).
- All current captures are pre-window and ineligible for a real lock.
- Production schedule snapshot lacks Weeks 17–18; isolated coverage only.
- No independent human evidence review exists. Independent TSA receipts prove
  timestamp integrity only, not human verification of evidence quality.
- No verified executable multi-book odds and no true CLV; market evidence is a
  single consensus proxy.
- Local file reservation works on one host/shared filesystem. Cross-host design
  uses atomic Git ref creation on an existing free remote; no physical two-host
  run was possible in this environment. Pending OTS is not completed proof.

## Layout

| Path | Purpose |
| --- | --- |
| `protocol.py` | Fixed ATS 3.6 constants, models, windows |
| `anchors.json`, `anchors/*.pem` | Pinned roots (4 distinct operators) |
| `binding.py` | Complete-archive binding v2 (`ats36-tsa-binding-1.0`) |
| `fallback.py` | Retries, fallback, distinct-operator requirements |
| `reservation.py` | `LocalFileRegistry`, `GitRefReservationRegistry` |
| `custody.py` | Complete binding, first-lock write, archive verify, Path shadow |
| `publish.py` | Reserve, stamp with fallback, write immutable lock |
| `probe.py` | Live four-TSA and fallback probes |
| `schedule.py` | Week 16 verification, isolated Weeks 17–18 coverage |
| `week16.py` | Readiness, five-model execution package, isolated refresh |
| `concurrency.py` | Multi-process/worktree first-lock audit |
| `rehearse.py` | Synthetic end-to-end rehearsal |
| `lock.py` | Executable custody/grade CLI |
| `test_ats36.py` | ATS 3.6 tests |
| `live_tsa_receipts.json`, `live_fallback_probe.json` | Live probe evidence (not locks) |
| `schedule_coverage.json`, `week16_readiness.json`, `week16_execution_package.json` | Week 16 state |
| `isolated_inputs/` | Isolated Week 15 refresh |
| `rehearsal_synthetic.json`, `concurrency_audit.json` | Synthetic audit summaries |
| `PROTOCOL.md`, `CUSTODY.md`, `WEEK16_RUNBOOK.md` | Rules, custody, runbook |

## Commands

Run from `research/spreads` with `PY=../../../venv/bin/python`:

```bash
$PY -m unittest discover -v
$PY -m ats36.probe
$PY -m ats36.rehearse
$PY -m ats36.concurrency --out ats36/concurrency_audit.json
$PY -m ats36.week16 prepare --store ../../../scratch/ats36_store \
  --refresh-dir ats36/isolated_inputs --coverage-out ats36/schedule_coverage.json \
  --package-out ats36/week16_execution_package.json --out ats36/week16_readiness.json
$PY -m ats36.lock --help
```

See `WEEK16_RUNBOOK.md` for the gated real Week 16 procedure.

## Claims explicitly not made

- No real Week 16 lock, timestamp receipt bundle, grade or bet exists.
- No independent human evidence review.
- No verified executable multi-book odds, no true CLV.
- No 2027 outcomes and no change to the original 2027 validation protocol.
- Collector hashes and local hash chains are not independent proof; only pinned
  RFC 3161 receipts provide independent cryptographic timestamp proof.
