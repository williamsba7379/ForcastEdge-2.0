# Model B-FO 1.0 verification package

This directory splits the complete verification package into eight `.tar.xz` archives so each file can be committed through the GitHub API. Every archive preserves repository-relative paths (`scripts/`, `tests/`, `research/model-b-first-order-1/`).

## Extract

From the repository root:

```bash
for f in research/model-b-first-order-1/package/modelb-*.tar.xz; do tar -xJf "$f"; done
```

Or extract any single archive:

```bash
tar -xJf research/model-b-first-order-1/package/modelb-report.tar.xz
```

## Chunks

| Archive | Contents |
| --- | --- |
| `modelb-source-engine.tar.xz` | `scripts/model_b_fo.py` |
| `modelb-source-prepare.tar.xz` | `scripts/model_b_fo_prepare.py` |
| `modelb-source-fetch-tests.tar.xz` | `scripts/model_b_fo_fetch.py`, `tests/test_model_b_fo.py` |
| `modelb-report.tar.xz` | `research/model-b-first-order-1/results/REPORT.md`, `week15_review.md` |
| `modelb-summary-backtest.tar.xz` | `research/model-b-first-order-1/results/backtest_summary.json` |
| `modelb-summary-week15.tar.xz` | `research/model-b-first-order-1/results/week15_review.json` |
| `modelb-manifests.tar.xz` | `research/model-b-first-order-1/README.md`, `manifest.json`, `results/input_manifest.json` |
| `modelb-logs.tar.xz` | `research/model-b-first-order-1/logs/` (unit tests, prepare, backtest, exit codes) |

## Verify

1. Extract all chunks from the repository root.
2. Check every file listed in `research/model-b-first-order-1/manifest.json` against its `sha256` and `bytes`.
3. Run `python3 -m unittest tests.test_model_b_fo -v` (16 tests expected, exit 0).
4. Read `research/model-b-first-order-1/results/REPORT.md` first.
5. Raw data cache and the 5.2 MB `pregame_inputs.json` are not committed; hashes of the public raw inputs used are in `results/input_manifest.json` and can be fetched with `scripts/model_b_fo_fetch.py`.

## Scope

Research-only package on branch `research/model-b-first-order-1`. No production model, frozen pick, NO BET record, or deployment is changed. No paid service is used. Certification: NO-GO for production merge or official-pick use.
