# ForecastEdge Research 2.6 — calibrated Wednesday B-FO executable

**Research only. NO BET.** This package publishes the exact calibrated Wednesday
B-FO executable engine and all runtime dependencies as individual uncompressed
source files. It does not modify production data, production models, official
Model B, KILLA B, frozen picks, or any NO BET state. No paid services and no
API keys are used.

## What is published

- **Runnable entry point:** `research/bfo-select-2.6/run_wednesday_bfo.py`
  - verifies the pinned calibrated B-FO engine and calibration artifact;
  - runs the exact `research/bfo-engine-1.0/live_predict.py` Wednesday
    11:00 America/New_York interface on a snapshot document;
  - maps each engine result to the exact input row expected by the unchanged
    Research 2.4 selector; and
  - invokes `research/bfo-select-2.4/select.mjs` through the thin
    `select_bridge.mjs`, failing closed on any mismatch.
- **Exact preserved B-FO Select 2.4 rule:**
  `research/bfo-select-2.4/select.mjs` is included byte-for-byte unchanged
  (SHA-256 `618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394`;
  rule ref `fb9ba5a80242280933cf8d7d98628814fe1c0d20`). Its `SHADOW.md` and
  `validation.json` are also preserved unchanged.
- **Pinned calibration:**
  `research/bfo-select-2.6/calibration_pin.json` pins calibration
  `forecastedge-model-b-research2-prespecified-v1` with canonical hash
  `e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`,
  `fit_rows: 0`, and `outcome_data_used_for_calibration: false`. The original
  artifact is at `research/independent-audit/provenance/calibration.json`.
- **Authentic evidence acquisition:**
  `research/bfo-select-2.6/acquire_evidence.py` wraps the unchanged free
  public fetch and prepare scripts. It verifies raw bytes against published
  GitHub release digest metadata, records SHA-256 provenance, validates the
  Wednesday freeze, and can fetch archived Open-Meteo Previous Runs forecasts
  for an unplayed week. Free sources only: `nflverse-data` GitHub releases and
  the Open-Meteo Previous Runs API.
- **Dependency manifest:** `research/bfo-select-2.6/dependencies.json` lists
  every runtime source/dependency file with path, bytes, SHA-256, runtime, and
  role. `requirements.txt` (standard-library Python only) and `package.json`
  (Node.js >= 18, empty dependencies) record the runtime requirements.
- **Actual execution logs:** `research/bfo-select-2.6/logs/` contains the real
  stdout and results from authentic evidence acquisition, Week 15 2026 input
  construction, the runnable entry point, exact Select 2.4 replay, existing
  unit tests, and Research 2.6 unit tests.
- **No new compressed package:** all new files under
  `research/bfo-select-2.6/` are uncompressed source, configuration, or logs.
  No `.tar.xz`, `.zip`, `.b64`, or other compressed audit package was added.

## Requirements

- Python >= 3.11, standard library only (no third-party Python packages).
- Node.js >= 18, no npm packages (used only to execute the exact unchanged
  `research/bfo-select-2.4/select.mjs` rule).
- Free public data endpoints only; no API key and no paid service.

## Run the entry point

```bash
python3 research/bfo-select-2.6/run_wednesday_bfo.py \
  --snapshots path/to/week_snapshots.json \
  --out path/to/output.json
```

The input may be one snapshot, a list of snapshots, or an object with a
`games` list, matching `research/bfo-engine-1.0/live_predict.py`. The output
contains the complete calibrated engine records plus `select_2_4` decision,
`selected_status`, `selected_winner`, and `wager: "NO BET"`. A non-Wednesday
freeze, late evidence, forbidden outcome/market key, selector mismatch, or
missing Node runtime fails closed.

## Authentic evidence acquisition

```bash
python3 research/bfo-select-2.6/acquire_evidence.py \
  --cache-dir path/to/cache \
  --out-dir path/to/out \
  --weather-week 2026 15
```

Raw nflverse-data bytes are stored unchanged and verified against GitHub
release asset digest/size metadata. `--weather-week SEASON WEEK` fetches
archived Open-Meteo Previous Runs forecasts for unplayed games with an issue
time before the Wednesday 11:00 America/New_York freeze. No outcome fields are
used for prediction.

## Verify exact Select 2.4 preservation

```bash
python3 research/bfo-select-2.6/verify_select_2_4.py \
  --out research/bfo-select-2.6/logs/select_2_4_replay.json
```

This invokes the unchanged `select.mjs` over all 60 published disagreement rows
and checks the full 894-game baseline totals. Recorded result: 60 rows, 0
blocked, 40 overrides selected (25 beneficial / 15 harmful), baseline 568,
exact rule 578 (+10), matching `validation.json` per season.

## Verify the published package

```bash
python3 research/bfo-select-2.6/verify_publication_2_6.py
```

Recorded run checks: calibration pin verified, calibration code hashes match,
all three exact Select 2.4 files match, all dependency manifest hashes match,
required files and logs present, no compressed archive in this package, and
exact Select 2.4 replay passes.

## Recorded authentic execution results

- **Evidence acquisition:** fresh separate cache fetched from free public
  sources; all 17 raw nflverse files plus weather cache verified with zero
  manifest mismatches; 1,024 pregame records prepared with all evidence before
  cutoff; live Open-Meteo Week 15 2026 fetch returned 16/16 games with 16/16
  weather available before the Wednesday freeze and empty outcomes in source
  cache.
- **Week 15 2026 entry point:** Wednesday freeze `2026-12-16T16:00:00Z`,
  16 unplayed games, 0 timestamp errors, 0 forbidden keys, 16/16 games
  `RESEARCH_ONLY`, 0 blocked, 16/16 selected decisions agree with the engine's
  pinned preview, all wagers `NO BET`, and margins/picks match the existing
  calibrated rehearsal exactly.
- **Exact Select 2.4 replay:** 60 disagreements, 0 blocked, 40 overrides
  (25 beneficial / 15 harmful), 894 graded, baseline 568, rule 578 (+10).
- **Tests:** existing 42 unit tests pass; Research 2.6 unit tests pass.

## Files

| Path | Role |
| --- | --- |
| `run_wednesday_bfo.py` | Runnable entry point: engine + exact Select 2.4 bridge |
| `select_bridge.mjs` | Thin stdin/stdout bridge importing exact `../bfo-select-2.4/select.mjs` |
| `acquire_evidence.py` | Authentic free-source evidence acquisition wrapper |
| `verify_select_2_4.py` | Replay/check exact Select 2.4 over 60 disagreements + 894 baseline |
| `verify_publication_2_6.py` | Read-only package, pin, hash, and replay verification |
| `calibration_pin.json` | Pinned calibration reference and code hashes |
| `dependencies.json` | Full published dependency manifest with SHA-256 |
| `requirements.txt` | Python runtime note (stdlib only) |
| `package.json` | Node runtime note (>=18, no dependencies) |
| `tests/test_bfo_select_2_6.py` | Tests for pin, exact rule, entry point, replay |
| `logs/` | Actual execution logs and exit codes |
