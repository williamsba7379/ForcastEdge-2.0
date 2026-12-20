# ATS 3.7 Week 16 Executable Runbook

Research only. **NO BET.** No paid services. No production changes. No 2027
outcomes. Do not backdate, extend or reconstruct a missed lock.

Run from `forecastedge-ats37/research/spreads` in one Bash session. The exact
executable commands are in `commands_week16.json`. They use local research
registries under `scratch/`; they do not use `--force`.

## Before the window (pre-window verification only)

Do not run Stages 1-5 before 2026-12-22T04:30:00.000Z.

```bash
PY=../../../venv/bin/python
mkdir -p ../../../scratch/ats37_week16_work
$PY -m unittest discover -v
$PY -m ats37.week16_ops audit --store ../../../scratch/ats36_store --now 2026-12-20T17:00:00Z --out ../../../scratch/ats37_week16_work/prewindow_audit.json
```

Pre-window captures are not lock eligible. At 2026-12-20 the audit status is
`PASS_PREWINDOW_GATES_VERIFIED`, `ready_for_real_lock=false`, Week 15 3/16,
window closed.

## Fixed gate

| Item | UTC | Eastern |
| --- | --- | --- |
| Open | 2026-12-22T04:30:00.000Z | Dec 21, 11:30 PM |
| Target | 2026-12-23T15:30:00.000Z | Dec 23, 10:30 AM |
| Hard cutoff | 2026-12-23T16:00:00.000Z | Dec 23, 11:00 AM |

Every command below must run strictly inside open < time < cutoff, except
Stage 5 score capture, which runs at/after 2026-12-29T04:30:00.000Z.

## Setup

```bash
PY=../../../venv/bin/python
STORE=../../../scratch/ats37_week16_store
WORK=../../../scratch/ats37_week16_work
ARCHIVE=../../../scratch/ats37_week16_archive
PATH_ARCHIVE=../../../scratch/ats37_week16_path_archive
REGISTRY=../../../scratch/ats37_week16_local_registry
PATH_REGISTRY=../../../scratch/ats37_week16_path_local_registry
CUTOFF=2026-12-23T16:00:00.000Z
mkdir -p "$WORK"
```

If a Git-ref registry is required, replace `--local-registry "$REGISTRY"` in
Stage 3 with `--git-remote <isolated-research-registry-remote>`. Never use the
production repository branch as a registry and never use force.

## Stage 1 - In-window evidence

Gate 1: `window_state=OPEN`, `week15_complete=true`,
`ready_for_real_lock=true`, `missing_classes=[]`, 16 verified `2026_16_*` IDs,
all evidence retrieved inside the window before lock. Stop on any failure.

```bash
$PY -m ats34.collector capture-all --store "$STORE" --cutoff "$CUTOFF"
$PY -m ats34.collector verify --store "$STORE"
$PY -m ats36.week16 prepare --store "$STORE" --refresh-dir "$WORK/isolated_inputs" --coverage-out "$WORK/schedule_coverage.json" --package-out "$WORK/execution_package.json" --out "$WORK/readiness.json"
LOCKED_AT=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
$PY -m ats37.operational gate --readiness "$WORK/readiness.json" --store "$STORE" --now "$LOCKED_AT" --out "$WORK/gate1.json"
```

`capture-all` hits only the declared free sources. Do not substitute stale or
pre-window captures. Week 15 must be complete at 16/16 final before the gate
passes.

## Stage 2 - Manifest, payload, build and binding

Gate 2: mandatory manifest covers all 8 sources and 6 classes inside the
window; `reviewed_feature_rows.json` must exist with 16 game rows, each with
`game`, valid half-point `q` = `[spread_line, home_price, away_price]`, and
frozen finite feature blocks: `core` (4), `movement` (3), `path` (2),
`disruption` (4), `agreement` (5), `trenches` (11). Do not fabricate feature
values; derive them from the reviewed locked pipeline and preserve the file.

```bash
$PY -m ats36.lock manifest --store "$STORE" --cutoff "$CUTOFF" --as-of "$LOCKED_AT" --out "$WORK/evidence_manifest.json"
$PY -m ats37.week16_build build --readiness "$WORK/readiness.json" --features "$WORK/reviewed_feature_rows.json" --manifest "$WORK/evidence_manifest.json" --store "$STORE" --locked-at "$LOCKED_AT" --cutoff "$CUTOFF" --now "$LOCKED_AT" --out-payload "$WORK/payload.json" --out-path-shadow "$WORK/path_shadow.json" --out-feature-snapshot "$WORK/feature_snapshot.json" --out-schedule "$WORK/schedule.json" --out-summary "$WORK/build_summary.json"
$PY -m ats36.lock binding --payload "$WORK/payload.json" --manifest "$WORK/evidence_manifest.json" --path-shadow "$WORK/path_shadow.json" --store "$STORE" --out "$WORK/binding.json"
```

Expected: 128 locked secondary rows for four models; 32 separate Path shadow
rows; Path not in locked payload. `LOCKED_AT` must be strictly before cutoff.
If `LOCKED_AT` changes, rebuild and re-bind; never edit digests manually.

## Stage 3 - Atomic reservation, RFC 3161 fallback and immutable publication

Gate 3/4: reservation is atomic and first; real RFC 3161 fallback verifies at
least two distinct operators strictly before cutoff; immutable secondary archive
and separate immutable Path archive are written once. No replacement, duplicate,
pre-window or late write is allowed.

```bash
$PY -m ats37.operational publish --archive "$ARCHIVE" --payload "$WORK/payload.json" --manifest "$WORK/evidence_manifest.json" --path-shadow "$WORK/path_shadow.json" --readiness "$WORK/readiness.json" --store "$STORE" --local-registry "$REGISTRY" --holder ats37-week16-primary --preferred freetsa,digicert,sectigo,globalsign --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" --out "$WORK/published.json"
$PY -m ats37.path_archive publish --archive "$PATH_ARCHIVE" --payload "$WORK/payload.json" --path-shadow "$WORK/path_shadow.json" --manifest "$WORK/evidence_manifest.json" --store "$STORE" --local-registry "$PATH_REGISTRY" --holder ats37-path-week16 --preferred freetsa,digicert,sectigo,globalsign --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" --out "$WORK/path_published.json"
```

Capture the printed lock SHA-256 from `published.json` (`written.lock_sha256`).
Do not retry with a different digest or holder after a conflict.

## Stage 4 - Independent verification

Gate 4: verify the locked secondary archive and separate Path archive. Path
remains ungraded and outside the locked ATS 3.4 archive model set.

```bash
$PY -m ats37.operational verify --archive "$ARCHIVE" --store "$STORE" --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" --out "$WORK/verified.json"
$PY -m ats37.path_archive verify --archive "$PATH_ARCHIVE" --store "$STORE" --now "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" --out "$WORK/path_verified.json"
```

## Stage 5 - Final scores and grading (only after eligible time)

Gate 5: do not capture scores before 2026-12-29T04:30:00.000Z. Require all 16
final scores, no fabricated/backdated data, no duplicate grade, 8 `NO BET`
metric rows for 4 locked secondary models only, Path not graded.

```bash
$PY -m ats37.operational capture-scores --store "$STORE" --url "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates=20261225-20261229&limit=100" --cutoff 2026-12-29T06:00:00Z > "$WORK/scores_capture.json"
SCORES_RECORD=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["record_sha256"])' "$WORK/scores_capture.json")
LOCK_SHA=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["written"]["lock_sha256"])' "$WORK/published.json")
GRADE_AT=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
$PY -m ats37.operational grade --archive "$ARCHIVE" --store "$STORE" --season 2026 --week 16 --scores-record "$SCORES_RECORD" --expected-lock-sha "$LOCK_SHA" --graded-at "$GRADE_AT" --out "$WORK/grade.json"
$PY -m ats36.lock verify-grade --archive "$ARCHIVE" --store "$STORE" --season 2026 --week 16 --scores-record "$SCORES_RECORD" --out "$WORK/grade_verified.json"
```

`clv` is `unavailable`; grading is research-only `NO BET`. No executable
multi-book odds are claimed. Path is not graded.

## Failure handling

- Window closed, cutoff reached, Week 15 incomplete, missing evidence class,
  pre-window evidence, stale/future timestamps or human review absent: stop. Do
  not extend deadlines, backdate or reconstruct a missed lock.
- Reservation conflict or duplicate lock/path archive: stop. First record is
  immutable. Never force push or overwrite.
- Total TSA outage: fail closed. Reservation remains; only an idempotent
  same-holder same-digest retry is allowed before cutoff.
- Incomplete or early scores: fail closed; wait for all final scores and the
  fixed earliest capture time.
- For a pre-window audit update, run `ats37.week16_ops audit` as shown above.
