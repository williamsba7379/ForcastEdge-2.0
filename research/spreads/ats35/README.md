# ForecastEdge Spreads ATS 3.5 — Independent Evidence Custody and Week 16 Readiness

Research only. **NO BET.** No paid services. No production merge, deployment or
scheduling change. ForecastEdge Pareto is untouched and separate.

This release adds independent RFC 3161 timestamp custody and an executable
Week 16 research/readiness workflow on top of the locked ATS 3.4 archive and
fixed secondary models. It creates **no real 2026 lock, receipt bundle, grade or
bet** because the Week 16 evidence window is not open at 2026-12-20.

## Base and branch isolation

- Development branch: `research/forecastedge-spreads-ats-3-5`
- Base development commit: `e4e6d711e2917a074866b6de9b110f0ef2a97b7e`
- Audit branch: `research/forecastedge-spreads-ats-3-5-audit`
- Base audit commit: `d1c8bca6e7273c74a7ea8ab9e506123e5f1d8aae`

All locked ATS 3.1, 3.2, 3.3 and 3.4 inputs, features, protocols, manifests,
benchmarks, Model B, KILLA B and the 2027 protocol are unchanged. The 2027
protocol is not accessed for outcomes and no 2027 rows exist.

## What was executed live (2026-12-20)

1. **Live timestamp probe** (`ats35/live_tsa_receipts.json`) at
   2026-12-20T10:33:43Z–10:33:45Z over a probe binding purpose
   `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`:
   - **4 real RFC 3161 receipts cryptographically verified** against pinned roots
     from **4 distinct operators**: FreeTSA, DigiCert, Sectigo, GlobalSign.
   - `independent_timestamp_proof=true`,
     `independent_human_evidence_review=false`,
     `human_evidence_review_status=NOT_PERFORMED`, `no_lock_created=true`.
2. **OpenTimestamps live probes** (`ats35/live_ots_proofs.json`): 4 calendar
   submissions returned HTTP 200 with pending proofs only. All are classified
   `PENDING_CALENDAR_RECEIPT_NOT_COMPLETED`. Pending OTS is **not** completed
   timestamp certification.
3. **Availability matrix** (`ats35/tsa_availability.json`): pinned receipts plus
   live probes of Certum, Apple, SSL.com, Entrust, Starfield, DigiCert HTTPS,
   Sectigo HTTP and FreeTSA GET. Entrust returns a Sectigo-signed token (same
   operator, not independent). Certum/Apple/SSL.com respond but are not pinned.
4. **Live isolated capture** (`scratch/ats35_store`, not committed): 8 sources,
   chain verified, retrieved 2026-12-20T10:11:50–52Z, cutoff request
   `2026-12-23T16:00:00Z`.
5. **Week 16 readiness** (`ats35/week16_readiness.json`): status
   `NOT_READY_PRE_WINDOW`, `ready_for_real_lock=false`. All 16 Week 16 game IDs
   and kickoffs verified against `data/nfl-schedule.json` and nfldata/ESPN.
   All six evidence classes captured **pre-window only**. Week 15 is 3/16 final.
6. **Isolated input refresh** (`ats35/isolated_inputs/`): only 3 completed
   Week 15 games appended to an isolated copy; locked inputs/features remain
   max Week 14 and byte-identical; 16 Week 16 market preview rows marked
   pre-window/not lock eligible.
7. **Synthetic end-to-end rehearsal** (`ats35/rehearsal_synthetic.json`):
   PASS with all 19 checks. Uses ephemeral test TSAs, synthetic games, synthetic
   evidence and synthetic final scores. Not real data, receipts or grades.

## Week 16 fixed gate (no extension, no retrospective lock)

| Item | Value (UTC) |
| --- | --- |
| Evidence window opens (Week 15 last kickoff + 195 min) | 2026-12-22T04:30:00Z |
| Freeze / lock cutoff (Wednesday 11:00 America/New_York) | 2026-12-23T16:00:00Z |
| First Week 16 kickoff | 2026-12-25T01:15:00Z |
| Last Week 16 kickoff | 2026-12-29T01:15:00Z |
| Earliest final-score capture (last kickoff + 195 min) | 2026-12-29T04:30:00Z |

All evidence retrievals, receipt requests/retrievals, TSA genTimes, manifest
`as_of_utc` and lock time must be strictly before cutoff. Evidence retrievals
and manifest `as_of_utc` must be strictly before the lock time. Evidence
retrieved during the pre-window period is not eligible for a real lock.

## Remaining blockers at 2026-12-20

- Window closed until 2026-12-22T04:30:00Z; Week 15 incomplete (3/16).
- All current captures are pre-window and ineligible for a real lock.
- Schedule snapshot lacks Weeks 17–18 (not needed for Week 16).
- No independent human evidence review exists. Independent TSA timestamps prove
  timestamp integrity only, not independent human verification of evidence.
- No verified executable multi-book odds and no true CLV; market evidence is a
  single consensus proxy.
- Pending OTS proofs are not completed certification.

## Layout

| Path | Purpose |
| --- | --- |
| `protocol.py` | ATS 3.5 constants, fixed models/modes |
| `anchors.json`, `anchors/*.pem` | Pinned trust anchors (4 distinct operators) |
| `tsa.py` | RFC 3161 query, submit, verify, receipt/custody checks |
| `ots.py` | OpenTimestamps calendar submit and strict proof classifier |
| `custodied_archive.py` | Mandatory manifest, first-lock and custody bundles |
| `synthetic_tsa.py` | Ephemeral OpenSSL test TSAs for rehearsals/tests |
| `week16.py` | Week 16 schedule, window, refresh and readiness |
| `lock.py` | Executable custody/grade CLI for the Week 16 runbook |
| `probe.py` | Live TSA and OTS probe |
| `availability.py` | Live free-TSA availability matrix |
| `rehearse.py` | Synthetic end-to-end rehearsal |
| `test_ats35.py` | ATS 3.5 tests |
| `live_tsa_receipts.json` | Live verified probe receipts (not a lock) |
| `live_ots_proofs.json` | Live pending OTS proofs |
| `tsa_availability.json` | Availability matrix |
| `week16_readiness.json` | Current Week 16 readiness (pre-window) |
| `isolated_inputs/` | Isolated refreshed inputs and preview |
| `rehearsal_synthetic.json` | Synthetic rehearsal summary |
| `PROTOCOL.md`, `CUSTODY.md`, `WEEK16_RUNBOOK.md` | Rules, custody evidence, runbook |

## Commands

Run from `research/spreads`:

```bash
../../../venv/bin/python -m unittest discover -v
../../../venv/bin/python -m ats35.rehearse
../../../venv/bin/python -m ats35.probe
../../../venv/bin/python -m ats35.availability
../../../venv/bin/python -m ats35.week16 prepare --store <store> --out <json>
```

See `WEEK16_RUNBOOK.md` for the gated live Week 16 procedure.

## Claims explicitly not made

- No real Week 16 lock, timestamp receipt bundle, grade or bet exists.
- No independent human evidence review.
- No verified executable multi-book odds and no true CLV.
- No 2027 outcomes.
- Collector hashes/timestamps and local hash chains are not independent proof;
  only pinned RFC 3161 receipts provide independent timestamp proof.
