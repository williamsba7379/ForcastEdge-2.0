# ATS 3.6 Week 16 Executable Research Runbook

Research only. **NO BET.** No deadline extension, no retrospective lock, no
paid services, no production merge/deployment/scheduling change. ForecastEdge
Pareto is separate. Run commands from `research/spreads` with
`PY=../../../venv/bin/python`. Keep all real Week 16 artifacts outside the
repository, for example `../../../scratch/ats36_week16`.

## Fixed Times

| Event | Time (UTC) | Eastern |
| --- | --- | --- |
| Window opens | 2026-12-22T04:30:00.000Z | Dec 21 11:30 PM |
| Target completion | 2026-12-23T15:30:00.000Z | Dec 23 10:30 AM |
| Hard cutoff | 2026-12-23T16:00:00.000Z | Dec 23 11:00 AM |
| First kickoff | 2026-12-25T01:15:00.000Z | — |
| Last kickoff | 2026-12-29T01:15:00.000Z | — |
| Earliest scores | 2026-12-29T04:30:00.000Z | — |

Do not lock before the window opens. Do not lock at or after cutoff. If the
window is missed, stop and report; never extend, backdate or reconstruct.

## Stage 0 — Pre-window verification (already run 2026-12-20)

```bash
PY=../../../venv/bin/python
$PY -m unittest discover -v
$PY -m ats36.probe
$PY -m ats36.concurrency --out ats36/concurrency_audit.json
$PY -m ats36.rehearse --out ../../../scratch/ats36_rehearsal_verify
$PY -m ats36.week16 prepare --store ../../../scratch/ats36_store \
  --now 2026-12-20T11:00:00Z --refresh-dir ats36/isolated_inputs \
  --coverage-out ats36/schedule_coverage.json \
  --package-out ats36/week16_execution_package.json \
  --out ats36/week16_readiness.json
```

Expected pre-window: `status=NOT_READY_PRE_WINDOW`,
`ready_for_real_lock=false`, `window_state=NOT_OPEN`, 16 `2026_16_*` game IDs,
six evidence classes captured pre-window only, Week 15 3/16, isolation coverage
for Weeks 17–18 prepared without modifying production schedule.

## Stage 1 — Fresh evidence capture inside the real window

Only after 2026-12-22T04:30:00Z and before cutoff:

```bash
STORE=../../../scratch/ats36_week16_evidence
$PY -m ats34.collector capture-all --store "$STORE" \
  --cutoff 2026-12-23T16:00:00Z
$PY -m ats34.collector verify --store "$STORE"
$PY -m ats36.week16 prepare --store "$STORE" \
  --refresh-dir ../../../scratch/ats36_week16_isolated_inputs \
  --coverage-out ../../../scratch/ats36_week16_schedule_coverage.json \
  --package-out ../../../scratch/ats36_week16_execution_package.json \
  --out ../../../scratch/ats36_week16_readiness.json
```

**Gate 1:** require `window_state=OPEN`, `week15_complete=true`,
`ready_for_real_lock=true`, `evidence.missing_classes=[]`, 16 verified
`2026_16_*` game IDs, all entries strictly before lock/cutoff. Stop if any
fails. Lack of independent human review and lack of executable odds/CLV remain
disclosed limitations.

## Stage 2 — Build payload and separate Path shadow

Use only locked ATS 3.4 formats/models (`ats34/models.py`, `ats34/archive.py`)
and locked Path research code (`ats31/models.py`, `ats3/models.py`). Do not
change coefficients, thresholds, features, modes or the 2027 protocol.

Create in the isolated work directory:

- feature snapshot JSON and `payload.json` with `version`, `season=2026`,
  `week=16`, `cutoff_utc=2026-12-23T16:00:00.000Z`, actual `locked_at_utc`
  strictly inside the window, `status="NO BET"`, `research_only=true`,
  `primary_validation_untouched=true`, `no_2027=true`, `models` = the 4 locked
  secondary models, the manifest digest, feature/schedule digests, 16 verified
  games with market fields, and 128 secondary predictions. No Path rows in the
  locked archive payload; no 2027 rows.
- separate `path_shadow.json` (`ats36-path-shadow-1.0`) with 32 Path rows
  (2 modes × 16 games), `model="path"`, `status="NO BET"`,
  `research_only=true`, `primary_validation_untouched=true`,
  `original_2027_protocol_preserved=true`.

Save the approved schedule (or readiness file with `week16_slate`) for
verification. The manifest digest must be inserted after Stage 3.

## Stage 3 — Mandatory manifest and complete binding

Set `CUTOFF=2026-12-23T16:00:00.000Z` and `LOCKED_AT` to the actual UTC time
after all captures and before cutoff.

```bash
$PY -m ats36.lock manifest --store "$STORE" \
  --cutoff "$CUTOFF" --as-of "$LOCKED_AT" \
  --out ../../../scratch/ats36_week16_evidence_manifest.json
```

**Gate 2:** command validates all six classes and store match. Insert
`manifest_sha256` into payload, then verify complete binding:

```bash
$PY -m ats36.lock binding \
  --payload ../../../scratch/ats36_week16_payload.json \
  --manifest ../../../scratch/ats36_week16_evidence_manifest.json \
  --path-shadow ../../../scratch/ats36_week16_path_shadow.json \
  --store "$STORE" \
  --out ../../../scratch/ats36_week16_binding.json
```

Binding includes lock digest, manifest summary/digest, all 5 model versions
and source hashes, 16 game IDs, complete market snapshot, feature/schedule/
Path digests. Binding must pass before any timestamp request or reservation.

## Stage 4 — Reservations, TSA fallback and immutable first-lock write

Use a fresh archive directory. Choose a reservation registry:

- **Single host/shared filesystem:** `--local-registry <fresh_dir>`.
- **Cross-host design (free existing Git remote/bare repo):**
  `--git-remote <url_or_bare_path>`. Use only a separate research registry
  repository with `refs/ats36-reservations/...`; never modify production refs
  or branches.

The preferred path performs reservation first, then real RFC 3161 submission
with retries and fallback to distinct operators, then immutable write and
verification:

```bash
ARCHIVE=../../../scratch/ats36_week16_archive
$PY -m ats36.lock publish \
  --archive "$ARCHIVE" \
  --payload ../../../scratch/ats36_week16_payload.json \
  --manifest ../../../scratch/ats36_week16_evidence_manifest.json \
  --path-shadow ../../../scratch/ats36_week16_path_shadow.json \
  --schedule ../../../scratch/ats36_week16_schedule.json \
  --store "$STORE" \
  --git-remote <EXISTING_FREE_RESEARCH_REMOTE> \
  --holder ats36-week16-primary \
  --preferred freetsa,digicert,sectigo,globalsign \
  --out ../../../scratch/ats36_week16_published.json
```

Alternative separated stamp/write flow (still use registry before writing;
`stamp` refuses to overwrite an existing receipts file and `write` refuses
duplicates or late writes):

```bash
$PY -m ats36.lock stamp \
  --payload ../../../scratch/ats36_week16_payload.json \
  --manifest ../../../scratch/ats36_week16_evidence_manifest.json \
  --path-shadow ../../../scratch/ats36_week16_path_shadow.json \
  --store "$STORE" \
  --receipts-out ../../../scratch/ats36_week16_receipts.json
```

**Gate 3:** at least 2 verified receipts from 2 distinct operators, all strictly
before cutoff, valid against pinned roots, binding digest matched. Partial
authority failures are allowed only if those minimums remain. No pending OTS
substitution.

**Gate 4:** `publish`/`write` verifies complete binding, manifest, reservation
digest, Path shadow, receipts, cutoff/clock and duplicate state before writing.
It writes one exclusive Path shadow, one immutable lock and one exclusive
receipt bundle. Record `lock_sha256`, `bundle_sha256` and reservation.

Verify later (post-cutoff verification of an existing lock is allowed):

```bash
$PY -m ats36.lock verify --archive "$ARCHIVE" --store "$STORE" \
  --out ../../../scratch/ats36_week16_verified.json
```

## Stage 5 — Final scores and grading

Do not capture scores before 2026-12-29T04:30:00Z. Capture final scores and
grade using locked ATS 3.4 code:

```bash
$PY -m ats36.lock capture-scores --store "$STORE" \
  --url "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates=20261225-20261229&limit=100" \
  --cutoff 2026-12-29T06:00:00Z
# Use returned source_id/record_sha256 as --scores-record
$PY -m ats36.lock grade --archive "$ARCHIVE" --store "$STORE" \
  --season 2026 --week 16 --scores-record <SCORES_RECORD> \
  --expected-lock-sha <LOCK_SHA256> \
  --out ../../../scratch/ats36_week16_grade.json
$PY -m ats36.lock verify-grade --archive "$ARCHIVE" --store "$STORE" \
  --season 2026 --week 16 --scores-record <SCORES_RECORD>
```

Grade is 8 rows (4 locked models × 2 modes), all NO BET,
`executable_odds_verified=false`, `clv=unavailable`; Path shadow is not graded.
Duplicate lock, shadow, receipt bundle and grade are rejected.

## Stop Conditions

Stop and report NO-GO if:

- before 2026-12-22T04:30:00Z or at/after 2026-12-23T16:00:00Z;
- Week 15 not complete, schedule/game IDs not verified, or evidence missing,
  pre-window or store mismatch;
- reservation conflict, duplicate lock/bundle/shadow or replacement attempted;
- fewer than 2 distinct verified TSA operators, invalid chain, forged/duplicate/
  missing/replaced/delayed receipt, clock manipulation or network outage with
  no fallback;
- partial/interrupted publication detected or grade mismatch;
- any claim of independent human evidence review, executable odds or true CLV.

At 2026-12-20 the gate is closed and no real Week 16 lock exists.
