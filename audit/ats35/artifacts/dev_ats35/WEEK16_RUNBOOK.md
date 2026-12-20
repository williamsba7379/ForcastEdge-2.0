# ATS 3.5 Week 16 Executable Research Runbook

Research only. **NO BET.** No extension of deadlines. No retrospective lock.
No production merge/deployment/scheduling. ForecastEdge Pareto is separate.

Run all commands from `research/spreads` with
`PY=../../../venv/bin/python`. Keep every real Week 16 artifact outside the
repository in an isolated work directory, for example `../../../scratch/ats35_week16`.
The committed readiness state at 2026-12-20 is `NOT_READY_PRE_WINDOW`; do not
create a real lock before the gate opens.

## Fixed times (UTC)

| Event | Time |
| --- | --- |
| Evidence window opens (Week 15 last kickoff + 195 min) | 2026-12-22T04:30:00Z |
| Freeze / lock cutoff (Wed 11:00 America/New_York) | 2026-12-23T16:00:00Z |
| First Week 16 kickoff | 2026-12-25T01:15:00Z |
| Last Week 16 kickoff | 2026-12-29T01:15:00Z |
| Earliest final-score capture | 2026-12-29T04:30:00Z |

Do not lock before 2026-12-22T04:30:00Z. Do not lock at or after
2026-12-23T16:00:00Z. If the gate is missed, stop and report the missed deadline;
do not extend, backdate or reconstruct a lock.

## Stage 0 — Pre-window verification (already run 2026-12-20)

```bash
cd forecastedge-ats35/research/spreads
PY=../../../venv/bin/python

# Existing regression tests + ATS 3.5 tests
$PY -m unittest discover -v

# Live timestamp/OTS probe (writes live_tsa_receipts.json, live_ots_proofs.json)
$PY -m ats35.probe

# Availability matrix
$PY -m ats35.availability

# Synthetic end-to-end rehearsal (ephemeral test TSAs; NOT real data)
$PY -m ats35.rehearse --out ../../../scratch/ats35_rehearsal_2026-12-20

# Existing live isolated capture store (already verified on 2026-12-20)
$PY -m ats35.week16 prepare --store ../../../scratch/ats35_store \
  --out ats35/week16_readiness.json
$PY -m ats35.week16 refresh --store ../../../scratch/ats35_store \
  --out-dir ats35/isolated_inputs
```

Expected pre-window result: `status=NOT_READY_PRE_WINDOW`,
`ready_for_real_lock=false`, `window_state=NOT_OPEN`, 16 verified Week 16 game
IDs, six evidence classes captured pre-window only, Week 15 3/16 final. Current
blockers are listed in `week16_readiness.json`.

## Stage 1 — Open a fresh isolated evidence store inside the real window

Only after **2026-12-22T04:30:00Z** and before **2026-12-23T16:00:00Z**:

```bash
STORE=../../../scratch/ats35_week16_evidence
$PY -m ats34.collector capture-all --store "$STORE" \
  --cutoff 2026-12-23T16:00:00Z
$PY -m ats34.collector verify --store "$STORE"
```

The collector rejects requests/retrievals at or after cutoff. Then verify the
window, Week 15 completion, Week 16 schedule and all six evidence classes:

```bash
$PY -m ats35.week16 prepare --store "$STORE" \
  --out ../../../scratch/ats35_week16_readiness.json
```

**Gate 1:** require `window_state=OPEN`, `week15_complete=true`,
`ready_for_real_lock=true`, `status=READY_TO_PREPARE_LOCK`, 16 unique
`2026_16_*` game IDs and `evidence.missing_classes=[]`. If any fails, stop.
Informational blockers about lack of independent human review and lack of
executable odds/CLV remain non-negotiable disclosures.

Refresh isolated inputs inside the window (never modifies locked files):

```bash
$PY -m ats35.week16 refresh --store "$STORE" \
  --out-dir ../../../scratch/ats35_week16_isolated_inputs
```

## Stage 2 — Build the Week 16 payload and feature snapshot

Use only the locked ATS 3.4 models and formats (`ats34/models.py`,
`ats34/archive.py`). Do not change coefficients, thresholds, calibrators,
feature definitions, modes or the 2027 protocol. The payload must retain
`version`, `season=2026`, `week=16`, `cutoff_utc=2026-12-23T16:00:00.000Z`,
`locked_at_utc` strictly before cutoff, `status="NO BET"`, `research_only=true`,
`primary_validation_untouched=true`, `no_2027=true`, `models` list, the
evidence manifest digest, feature snapshot digest, schedule digest, 16 games
with their verified game IDs/kickoff/market fields, and 64 predictions
(4 models × 2 modes × 16 games). Locked model specs:
`movement`, `ats33_market_disruption`, `ats33_market_agreement_only`,
`ats32_market_trenches`; modes `full`, `select`. Exclude 2027 and any
post-cutoff data.

Save the reviewed payload and feature snapshot under the isolated work directory.
`payload.evidence_manifest_sha256` must match the manifest built in Stage 3.
Do not write `lock.json` directly with shell/file tools; Stage 4 is the only
write path.

## Stage 3 — Mandatory evidence manifest

Set `LOCKED_AT` to the actual lock creation time strictly before cutoff and
after all evidence captures. Build, validate and store-verify the mandatory
manifest:

```bash
CUTOFF=2026-12-23T16:00:00.000Z
LOCKED_AT=<ACTUAL_UTC_LOCK_TIME_BEFORE_CUTOFF>
$PY -m ats35.lock manifest --store "$STORE" \
  --cutoff "$CUTOFF" --as-of "$LOCKED_AT" \
  --required market,injury,qb,offensive_line,defensive_disruption,weather \
  --require-all \
  --out ../../../scratch/ats35_week16_evidence_manifest.json
```

**Gate 2:** manifest succeeds only if all six classes are present and every
entry is strictly before cutoff and lock time and matches the collector store.
Insert the resulting `manifest_sha256` into the payload, re-canonicalize and
recompute the payload digests. Then compute the lock digest and binding:

```bash
$PY -m ats35.lock binding \
  --payload ../../../scratch/ats35_week16_payload.json \
  --manifest ../../../scratch/ats35_week16_evidence_manifest.json \
  --out ../../../scratch/ats35_week16_binding.json
```

## Stage 4 — Real independent TSA stamping and first-lock write

Must run inside the window with `now < 2026-12-23T16:00:00Z`. `stamp` submits
real RFC 3161 queries to every pinned authority, verifies CMS/signature/time
against pinned roots, requires at least two distinct verified operators and
refuses to overwrite an existing receipt file:

```bash
$PY -m ats35.lock stamp \
  --payload ../../../scratch/ats35_week16_payload.json \
  --manifest ../../../scratch/ats35_week16_evidence_manifest.json \
  --receipts-out ../../../scratch/ats35_week16_receipts.json
```

**Gate 3:** require at least two verified receipts from distinct operators (the
four pinned authorities are attempted; partial failures are allowed only if ≥2
distinct verified operators remain) and `human_evidence_review_status` is
`NOT_PERFORMED`. Pending OTS proofs are not accepted here.

Write the immutable lock and custody bundle to a fresh archive directory:

```bash
ARCHIVE=../../../scratch/ats35_week16_archive
$PY -m ats35.lock write \
  --archive "$ARCHIVE" \
  --payload ../../../scratch/ats35_week16_payload.json \
  --manifest ../../../scratch/ats35_week16_evidence_manifest.json \
  --receipts ../../../scratch/ats35_week16_receipts.json \
  --readiness ../../../scratch/ats35_week16_readiness.json \
  --store "$STORE" \
  --out ../../../scratch/ats35_week16_written.json
```

**Gate 4:** `write` fails closed on duplicate lock/bundle, manifest mismatch,
late/future receipts, fewer than two operators, schedule mismatch or cutoff
passage. It writes the first lock only. Record `lock_sha256` and
`bundle_sha256`.

Verify independently at any later time (the write-time clock is checked inside
receipt verification; verification after cutoff is allowed for an existing
lock):

```bash
$PY -m ats35.lock verify --archive "$ARCHIVE" --store "$STORE" \
  --out ../../../scratch/ats35_week16_verified.json
```

## Stage 5 — Final scores and grading

Do not capture final scores before **2026-12-29T04:30:00Z** (last Week 16
kickoff + 195 minutes). Capture verified final scores and grade:

```bash
$PY -m ats35.lock capture-scores --store "$STORE" \
  --url "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates=20261225-20261229&limit=100" \
  --cutoff 2026-12-29T06:00:00Z
```

Use the returned `source_id`/`record_sha256` for `--scores-record`. Then:

```bash
$PY -m ats35.lock grade --archive "$ARCHIVE" --store "$STORE" \
  --season 2026 --week 16 \
  --scores-record <SCORES_RECORD_SHA256> \
  --expected-lock-sha <LOCK_SHA256> \
  --out ../../../scratch/ats35_week16_grade.json

$PY -m ats35.lock verify-grade --archive "$ARCHIVE" --store "$STORE" \
  --season 2026 --week 16 --scores-record <SCORES_RECORD_SHA256>
```

Grading is locked ATS 3.4 code: 8 rows (4 models × 2 modes), all `NO BET`,
`executable_odds_verified=false`, `clv=unavailable`. Duplicate grades and
duplicate locks are rejected. Never edit or replace an existing lock, receipt
bundle or grade.

## Stop conditions

Stop and report NO-GO if any of these occurs:

- time is before 2026-12-22T04:30:00Z or at/after 2026-12-23T16:00:00Z;
- Week 15 not complete or Week 16 schedule/game IDs do not verify;
- any evidence class missing, pre-window, or not store-verified;
- fewer than two independently operated verified TSA receipts;
- forged/tampered/replaced/duplicate/missing/late receipt or manifest;
- pending OTS only; no Bitcoin verification exists;
- duplicate lock or archive/bundle mismatch;
- any claim of independent human evidence review, executable odds or true CLV.

At 2026-12-20 the gate is closed and no real Week 16 lock exists. All real
production of receipts, lock and grade must wait for the fixed window.
