# Reproduction Commands (Independent Audit Evidence)

Run from the workspace root (`/workspace/chats/7ea56122bc2648ad4a96f3a9` at
audit time) or adjust paths. Research only, NO BET. Do not modify existing
Week 16 archives or create a new lock.

## Independent audit package script

The script at `evidence/independent_audit.py` expects an independently
downloaded TSA roots directory and a live-package worktree at `28c007a`.

```bash
./venv/bin/python evidence/independent_audit.py \
  --package forecastedge-ats37-week16-live/audit/ats37_week16_live \
  --roots scratch/ats38_audit/roots \
  --code-repo forecastedge-ats37 \
  --live-repo forecastedge-ats37-week16-live \
  --repro-dir scratch/ats38_repro_final \
  --out scratch/ats38_audit/independent_audit_result.json
```

TSA roots used in this audit were fetched directly from the official vendor
URLs listed in `INDEPENDENT_AUDIT_REPORT.md` and in
`evidence/roots_independent_manifest.json`. Public certificate copies are in
`evidence/roots/`.

## ATS 3.8 hardening tests and CLI

From `forecastedge-ats38/research/spreads`:

```bash
../../../venv/bin/python -m unittest ats38.test_ats38 -v
```

Optional live integration environment variables:

```text
ATS38_LIVE_PACKAGE=<live audit package path>
ATS38_ROOTS_DIR=<independent roots dir>
ATS38_CODE_REPO=<forecastedge-ats37 path>
ATS38_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e
ATS38_LIVE_REPO=<forecastedge-ats37-week16-live path>
ATS38_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441
ATS38_REPRO_DIR=<isolated reproduction dir>
```

CLI package verification under either policy:

```bash
../../../venv/bin/python -m ats38.verify_package verify-package \
  --package <live audit package path> \
  --roots-dir <independent roots dir> \
  --code-repo <forecastedge-ats37 path> \
  --dev-commit 56172bc365918d6ad22f077d93dd3721d8e86c8e \
  --live-repo <forecastedge-ats37-week16-live path> \
  --live-commit 28c007ac5ae9c0fb5e901fb0074e9e961581b441 \
  --repro-dir <isolated reproduction dir> \
  --policy DISCLOSED_ABSENCE_ALLOWED
```

Use `--policy HUMAN_REVIEW_REQUIRED` to observe the fail-closed policy result.

## Feature and historical reproduction

See `forecastedge-ats38/research/spreads/ats38/README.md` for isolated
reproduction notes. Fresh commit metadata was obtained from the public GitHub
commit API for `1b080b44d5725665756d4207b87be7b4c2340f90` and
`6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2`, and raw `data/games.csv` at each
commit matched the packaged Monday/early CSVs byte-for-byte.

## Integrity of evidence files

`evidence/EVIDENCE_SHA256SUMS.txt` lists SHA-256 hashes for all committed audit
report and evidence files except itself. Verify with:

```bash
(cd forecastedge-ats38-audit/audit/ats37_week16_independent_audit && sha256sum -c evidence/EVIDENCE_SHA256SUMS.txt)
```
