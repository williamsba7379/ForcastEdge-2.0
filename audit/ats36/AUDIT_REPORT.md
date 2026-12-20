# ForecastEdge Spreads ATS 3.6 — Independent Audit Report

Research only. **NO BET.** No paid services. No production merge, deployment,
or schedule change. No 2027 outcomes. ForecastEdge Pareto is separate. The
original 2027 validation protocol, locked algorithms/benchmarks, Model B,
KILLA B and frozen predictions are unchanged.

## Commit and package identity

- Development branch: `research/forecastedge-spreads-ats-3-6`
- Development commit: `36380d14387e9104093ba576120d86948936e578`
- ATS 3.5 base development commit: `4a0808b7020fd41cbc5dfebf85883aa7e1b21957`
- ATS 3.5 base audit commit: `0035e533b54fe391f706ac4d15c311550e6ca2f5`
- Audit branch: `research/forecastedge-spreads-ats-3-6-audit`
- Independent audit: **PASS**, **657 checks**, stdlib + OpenSSL only, no project
  module imports (`independent_audit.py`, `results/independent_audit_results.json`).

The dev commit changes only `research/spreads/ats36/` (34 files), with no real
lock, timestamp bundle, Path shadow archive, grade, or archive manifest file.
The audit package verifies its own contents with `verify_package.py`.

## Executive result

1. **Four pinned RFC 3161 authorities independently verified live**:
   FreeTSA, DigiCert, Sectigo, GlobalSign, 4 distinct operators, 4/4 receipts on
   probe binding digest
   `9633774574477408bcd32ce9436663a5c154837ea0523e4803d35b07ccc0507f`.
   Probe purpose `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`; not a lock.
2. **Live fallback verified**: forced FreeTSA outage, two failures, then real
   DigiCert + Sectigo receipts with 2 distinct operators. Probe only.
3. **Complete binding implemented and independently verified**: binding
   `ats36-tsa-binding-1.0` includes lock digest, mandatory manifest summary and
   digest, all 5 model versions/sources, 16 game IDs, full market snapshot,
   feature/schedule digests and separate Path shadow digest. Tampering any
   component rejects verification.
4. **First-lock and reservation audit PASS (19/19)** across separate OS
   processes from two worktrees: concurrent same/conflicting submissions,
   duplicate archive copy, replacement attempt, conflicting digest, retry after
   outage, transient failure, Git-ref outage, and one-winner local/Git-ref
   integration races. Honest limit: **no physical two-host test**; local file
   registry is one-host/shared-FS; cross-host design uses atomic create-only
   Git ref push to an existing free remote, tested against a local bare Git
   remote only. No production refs or paid service used.
5. **Synthetic end-to-end rehearsal PASS (32/32 checks)**: ephemeral test TSAs,
   synthetic evidence/games/scores/grade; fallback to 2 distinct test operators;
   complete binding; Path shadow separate (32 rows) + locked secondary archive
   (128 rows); forged/replaced/duplicate/missing/delayed receipts, invalid trust
   chain, clock manipulation, tampered binding/manifest, late lock, post-cutoff
   evidence/capture, partial publication, interrupted execution, total network
   outage, pending OTS, duplicate grade and no-human-review claims all rejected
   or correctly disclosed; locked ATS 3.4 grade verified and Path not graded.
6. **Week 16 execution package prepared** for Path, Movement, Disruption,
   Agreement Only, Trenches: 160 research rows = 128 locked secondary archive
   predictions + 32 separate Path research-shadow predictions. Path is not in
   the locked archive model set or grade.
7. **Schedule coverage**: all 16 Week 16 game IDs verified against frozen
   `data/nfl-schedule.json` and nfldata; Weeks 17–18 isolated coverage prepared
   from verified nfldata (16 games, 32 teams each; 48 unique game/ESPN IDs
   across weeks 16–18). Production schedule snapshot untouched (weeks 15–16
   only).
8. **Isolated Week 15 refresh**: only 3 verified completed games
   (`2026_15_CHI_BUF`, `2026_15_SEA_PHI`, `2026_15_SF_LAC`) appended to isolated
   copies; 13 pending; locked inputs/features max Week 14, byte-identical
   (`locked_files_unchanged=true`); no 2027 rows.
9. **Tests**: **113 total passed** = 92 existing regression tests + 21 new ATS
   3.6 tests, 54.585s (`logs/ats36_unittest.log`).
10. **Operational runbook** (`ats36/WEEK16_RUNBOOK.md`) and executable CLI
    `ats36.lock` cover capture, prediction/manifest/binding, reservation, real
    TSA fallback, immutable publication, verification, final scores and locked
    grading. `PROTOCOL.md`, `CUSTODY.md`, `README.md` document rules and limits.

## Independent verification performed (657 checks)

- Locked file hashes (18 files) match ATS 3.5 audit baseline; no 2027 rows in
  locked feature/input CSVs; locked 2027 protocol hash preserved.
- Dev copy and source manifest hashes match all 33 dev artifacts plus manifest;
  base parent and dev commit scope verified.
- Live 4 receipts and 2 fallback receipts independently replayed with OpenSSL:
  CMS token verify, signer timestampsigning chain, EKU, message imprint =
  recomputed binding digest, nonce, genTime, pinned root fingerprint, timing
  rules. Probe flags verified; no lock claim.
- Synthetic archive: canonical lock/bundle/binding/path-shadow/manifest/
  reservation/archive-manifest hashes recomputed; full binding components
  recomputed; synthetic receipts replayed with OpenSSL against copied ephemeral
  test roots; grade linked to lock, 128 NO BET rows, 8 metrics, no Path grading.
- Concurrency audit claims checked: 19/19 true; raw race winners/conflicts and
  two worktree cwds verified; no physical two-host test acknowledged.
- Readiness/package/coverage/refresh cross-checked; fixed UTC/Eastern window and
  target; blockers present; no real lock.

## Remaining blockers at 2026-12-20

- Official window is **NOT_OPEN** until 2026-12-22T04:30:00Z; Week 15 is
  incomplete (3/16 final). All captures are pre-window and ineligible.
- No independent human evidence review
  (`human_evidence_review_status=NOT_PERFORMED`). Independent TSA timestamps
  prove cryptographic time/content binding only.
- No verified executable multi-book odds and no true CLV; market evidence is a
  single consensus proxy.
- Production schedule snapshot lacks Weeks 17–18 (isolated coverage only).
- No physical two-host test was possible; cross-host design relies on atomic Git
  ref creation. Local file reservation is one-host only.
- Pending OTS is not completed certification; ATS 3.6 uses RFC 3161, not OTS.

## Final live-pilot certification

**NO-GO for a real live Week 16 lock or pilot on 2026-12-20.** The window gate
is closed and Week 15 is incomplete. The mechanism is ready for review: if the
fixed window opens and every gate passes using `WEEK16_RUNBOOK.md`, real capture,
bindings, reservations, receipts, lock and grade may proceed then. Never extend
the cutoff, backdate, or create a retrospective lock. See
`CERTIFICATION_WEEK16_LIVE_PILOT_NO_GO.md`.

No real Week 16 lock, receipt bundle, grade or bet exists. No production
changes and no paid infrastructure were used.
