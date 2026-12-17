# Independent Audit Package Transport

This directory transports the validated independent audit payload to branch
`research/model-b-first-order-1` in small chunks because the GitHub connector
has a per-commit payload limit. The archive contains **35 files** totaling
`research/independent-audit/` (source, calibration, results, logs, README,
REPORT) and two regression test files under `tests/`.

## Extract (from repository root)

```bash
python3 research/independent-audit-package/extract_independent_audit.py
```

The extractor concatenates the 6 base64 parts, verifies both manifest SHA-256
values, verifies safe archive paths, and writes the files to the repository
root. Archive SHA-256:
`09edf154cea1c8bd5cfbc84a61f439228e0c868306ae078829442ed4dd6aa3fe`.

## Verify after extraction

```bash
python3 -m unittest tests.test_model_b_independent_audit \
  tests.test_model_b_independent_predictor -v
python3 research/bfo/test_model_b_fo.py -v
```

Expected: 16 independent-audit tests pass, 10 cited prototype tests pass. The
full audit command and result summary are in `research/independent-audit/README.md`
and `research/independent-audit/REPORT.md` after extraction.

## Status

Research-only. **NO-GO for production merge, deployment, or official-pick
use; NO BET unchanged.** No production files, frozen predictions, A/B/C/C-QB,
KILLA B, or NO BET were changed. No paid services were used.
