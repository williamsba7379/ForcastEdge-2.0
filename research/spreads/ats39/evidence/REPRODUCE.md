# ATS 3.9 Reproduction Commands

Run from `forecastedge-ats39/research/spreads` with `PY=../../../venv/bin/python`
(or an absolute venv path). Research only, NO BET. Never edit the immutable
Week 16 package at `28c007a`.

## Unit tests (no live env)

```bash
$PY -m unittest ats39.test_ats39 -v
```

## Live integration tests

```bash
export ATS39_LIVE_PACKAGE=<immutable live package>
export ATS39_ROOTS_DIR=<independent roots directory>
export ATS39_CODE_REPO=<forecastedge-ats37 path>
export ATS39_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e
export ATS39_LIVE_REPO=<forecastedge-ats37-week16-live path>
export ATS39_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441
export ATS39_REPRO_DIR=<existing isolated reproduction dir>
export ATS39_MONDAY_META=<raw monday commit API JSON>
export ATS39_EARLY_META=<raw early commit API JSON>

$PY -m unittest ats39.test_ats39 -v
$PY -m unittest ats38.test_ats38 -v
$PY -m unittest ats37.test_ats37 -v
```

## Verify immutable package and reproduce existing checks

```bash
$PY "$ATS39_LIVE_PACKAGE/verify_week16_live.py" > existing_64_checks_original.json

$PY -m ats39.verify_package verify-package \
  --package "$ATS39_LIVE_PACKAGE" --roots-dir "$ATS39_ROOTS_DIR" \
  --code-repo "$ATS39_CODE_REPO" --dev-commit "$ATS39_DEV_COMMIT" \
  --live-repo "$ATS39_LIVE_REPO" --live-commit "$ATS39_LIVE_COMMIT" \
  --repro-dir "$ATS39_REPRO_DIR" --out ats39_live_verify.json

# Independent audit script must be run from the workspace copy:
$PY <workspace>/scratch/ats38_audit/independent_audit.py \
  --package "$ATS39_LIVE_PACKAGE" --roots "$ATS39_ROOTS_DIR" \
  --code-repo "$ATS39_CODE_REPO" --live-repo "$ATS39_LIVE_REPO" \
  --repro-dir "$ATS39_REPRO_DIR" --out independent_audit_211.json
```

## Build and verify derived standalone bundle

```bash
$PY -m ats39.verify_package build-standalone \
  --source-package "$ATS39_LIVE_PACKAGE" --bundle <new-bundle-dir> \
  --monday-meta "$ATS39_MONDAY_META" --early-meta "$ATS39_EARLY_META" \
  --out standalone_build.json

$PY -m ats39.verify_package reproduce-standalone \
  --package <new-bundle-dir> --code-repo "$ATS39_CODE_REPO" \
  --out-dir <new-repro-dir> --out standalone_reproduce.json

$PY -m ats39.verify_package verify-standalone \
  --package <new-bundle-dir> --roots-dir "$ATS39_ROOTS_DIR" \
  --code-repo "$ATS39_CODE_REPO" --dev-commit "$ATS39_DEV_COMMIT" \
  --live-repo "$ATS39_LIVE_REPO" --live-commit "$ATS39_LIVE_COMMIT" \
  --repro-dir <new-repro-dir> --out ats39_standalone_verify.json

$PY <new-bundle-dir>/verify_week16_live.py > existing_64_checks_standalone.json
```

## Weeks 17-18 coverage

```bash
$PY -m ats39.verify_package schedule-coverage \
  --coverage <bundle>/artifacts/work/schedule_coverage.json \
  --raw-snapshot "$ATS39_LIVE_PACKAGE/artifacts/store/snapshots/1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8.bin" \
  --captures "$ATS39_LIVE_PACKAGE/artifacts/store/captures.jsonl" \
  --production-schedule "$ATS39_LIVE_REPO/data/nfl-schedule.json" \
  --out schedule_weeks17_18_actual.json
```
