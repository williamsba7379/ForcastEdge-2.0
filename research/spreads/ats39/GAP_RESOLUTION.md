# Resolution of the Four ATS 3.8 Protocol Gaps

Source: `audit/ats38_independent_football_audit/results/discrepancies.json` and `AUDIT_REPORT.md` section 6. Numeric discrepancies were zero; the four gaps were document/protocol/operational-readiness gaps. All four are resolved here with code, pins, schema, tests and evidence. **Research only. NO BET.** No model was trained and no algorithm or threshold was edited.

## Gap 1 — Five model names were not explicitly listed

**Audit gap:** "The document does not explicitly list the five model names; the set is inferred from the counts and archives."

**Resolution:**

- `PROTOCOL.md` section 2 and `README.md` explicitly list the five canonical names and implementation sources.
- `pins.py` `MODEL_SPECS` defines exact canonical names, aliases, required feature blocks, families and source paths.
- `pinned/manifest.json` `model_specs` stores the same mapping; `pinned.verify_pin_manifest()` reports `all_models = ["movement", "market_trenches", "market_disruption", "market_agreement_only", "path"]` and all 24 hashes match.
- Path is a separate research model. `predictions` contains only the four locked models (128 rows/week); `path_predictions` contains Path only (32 rows/week). `verify.py` and tests assert Path never enters locked predictions/metrics.
- Archived aliases (`ats32_market_trenches`, `ats33_market_disruption`, `ats33_market_agreement_only`) map to canonical names for Week 16 reference verification only.

**Evidence:** `ats39/pins.py`, `ats39/pinned/manifest.json`, `results/pin_verification.json`, tests `test_models_exact_and_path_separate`, `test_pin_manifest_and_provenance_hashes`, `test_rehearsal_bundles_schema_and_hashes`.

## Gap 2 — ATS 3.2/3.3 code/features and capture/collector/schema were absent at `de1c773`

**Audit gap:** "At de1c773 the ATS32/ATS33 model code and features are absent from the tree; no capture/collector script or frozen-model-output schema exists at this commit."

**Resolution:**

- Read-only pinned source snapshots were extracted at the ATS 3.7 source commit `56172bc365918d6ad22f077d93dd3721d8e86c8e` into `pinned/upstream/`: ATS 2 quotes; ATS 3, 3.1, 3.2, 3.3, 3.4 models; ATS 3.2/3.3 feature builders; ATS 3.7 Week 16 build; plus Week 16 component snapshots from `28c007a`.
- All seven locked pipeline file hashes match `data/week16_reference/week16_feature_provenance.json` at `28c007a` byte-for-byte (for example `ats3/models.py` `130bac04...`, `ats31/models.py` `7584c0f7...`, `ats32/build_features.py` `8e7a9a72...`, `ats33/build_features.py` `d3d62587...`, `ats33/models.py` `aabfa5ba...`, `ats34/models.py` `c326db81...`, `ats37/week16_build.py` `2092d16b...`).
- A full research-only capture CLI now exists: `ats39/capture.py`, command `python -m ats39.capture freeze`, with unit input schema (`schemas/frozen_model_outputs_input.schema.json`), output schema (`schemas/frozen_output.schema.json`), canonical validators (`schema.py`), immutable bundle copying, hash manifest, `SHA256SUMS.txt` and fail-closed verification (`verify_bundle`).
- ATS 3.9 does not import or train the upstream models. It verifies their pinned snapshot hashes and validates external frozen outputs against exact locked thresholds, so no algorithm or thresholds are changed.
- Synthetic rehearsal demonstrates the full capture path for both Weeks 17 and 18; historical fixture demonstrates grading against 640 archived rows.

**Evidence:** `pinned/manifest.json`, `results/pin_verification.json`, `ats39/capture.py`, `ats39/schema.py`, `schemas/*.json`, `rehearsal/artifacts/week17_capture/`, `rehearsal/artifacts/week18_capture/`, tests in `SchemaAndCaptureTests`.

## Gap 3 — No concrete capture command, file schema, or exact commit/hash pin for five Week 17/18 frozen files

**Audit gap:** "The observation plan does not lock a concrete capture command, file schema, or exact commit/hash for the five Week 17/18 frozen model output files."

**Resolution:**

- Exact capture commands for real Weeks 17 and 18 and exact executed synthetic rehearsal commands are documented in `README.md`, `FROZEN_OUTPUT_SCHEMA.md` and the recorded `capture.command` fields. Fixed cutoffs are hard-coded (`2026-12-30T16:00:00.000Z`, `2027-01-06T16:00:00.000Z`) and enforced before first kickoff.
- Input and output schemas are versioned, pinned by SHA-256 inside each capture manifest and checked by `verify.py` (`capture_manifest_and_schema_hashes_current`).
- Future external frozen output files do not yet exist (no model is trained here and no future prediction is fabricated). The gap is closed by **capture-time pinning**: the exact command requires `--source-commit` matching the frozen input's `source_commit`; capture validates exact model set, grid and side thresholds, then copies each input byte-for-byte into `sources/` and records exact SHA-256 + byte size in `capture_manifest.json` and `SHA256SUMS.txt`. Any later replacement is detectable by `verify_bundle`. Real runs cannot override the clock (`--captured-at`/`--now` require `--synthetic`).
- Historical grading provides a frozen-output fixture for 2024-2025 Weeks 17-18 with archived decisions/finals; synthetic rehearsal provides concrete Week 17/18 bundles and grading artifacts marked `synthetic_only=true`.

**Evidence:** `README.md` exact commands; `FROZEN_OUTPUT_SCHEMA.md`; `rehearsal/artifacts/week*_capture/capture_manifest.json`; `rehearsal/artifacts/week*_capture/SHA256SUMS.txt`; tests `test_capture_cutoff_immutability_and_validation`, `test_schema_negative_cases`, `test_frozen_input_schema_negative_cases`.

## Gap 4 — Pressure feature 16-game rolling window implementation was external

**Audit gap:** "The pressure feature formula is summarized in the document, while its 16-game rolling window implementation is external in ATS32 build_features.py at ed7519c."

**Resolution:**

- `pressure.py` contains an independent, exact implementation of the original formula from pinned `ats32/build_features.py`: `def_pressure = (def_sacks + def_qb_hits) / (opponent attempts + opponent sacks_suffered)`, team prior mean over the last 16 valid prior team games, signed for home-away × 10, absolute value.
- Exact reproduction is verified on all **732** rows of `audit/ats38_independent_football_audit/results/matched_games.csv` (732/732 exact, max abs diff 0.0) and all **16** Week 16 rows of `data/week16_reference/week16_reviewed_feature_rows.json` (16/16 exact, max abs diff 0.0), plus 62/62 matched historical fixture games against the audit CSV.
- Prospective mode adds fail-closed missing handling: requires both teams to have a full 16-game prior window and a latest prior week at least `week - 1` in the target season; otherwise `status="missing"` with reason and null values, never zero or backfill. The target week is excluded. Base `28c007a` raw stats stop at Week 15, so real Week 17 with that base marks all pressures missing until actual Week 16 stats are supplied. Synthetic rehearsal intentionally omits ARI Week 17 to produce two Week 18 missing-pressure games (`2026_18_LV_KC`, `2026_18_SF_ARI`) without backfill, while Week 17 is complete.

**Evidence:** `ats39/pressure.py`, `results/pressure_historical_verification.json`, `results/pressure_week16_verification.json`, `results/historical_grading.json`, `rehearsal/artifacts/week18_capture/frozen_output.json` (`missing.games_missing_pressure`), `PROTOCOL.md` section 6, tests `PressureTests`.

## Preservation and non-goals

- No existing tracked file at `dba4db9` is modified; all implementation files are new under `research/spreads/ats39/` on the new isolated branch.
- Week 16 frozen predictions at `28c007a`, 2027 blind-validation period, production schedule and all five scheduled workflows are preserved (see `data/preservation_manifest.json` and `verify.py`).
- No model training, algorithm/threshold changes, paid services, advanced cybersecurity work, autonomous activation or production deployment. All outputs remain **NO BET**.


## ATS 3.9.1 gap resolutions

| Gap | Resolution |
|---|---|
| Missing defensive-pressure stats silently zero-filled | Strict `required_num` + checked rate loader; invalid rows recorded; prospective pressure and affected feature blocks marked missing with explicit reasons and null values; tests cover corrupted prior row. |
| Market timestamps optional/undocumented | Document-level and per-game `captured_at_utc` required by `market.py`, `capture.py`, `schema.py`, `features.py`; pre-cutoff/capture/kickoff ordering enforced; negative tests cover missing/post-cutoff timestamps. |
| Frozen models not connected to capture | `features.py` rebuilds original six blocks; `model_runner.py` runs pinned implementations unchanged in isolated subprocess on frozen rows through 2026 Week 14; Week 16 reproduces 96/96 feature values and 128+32 predictions with max diff 0.0. |
| No free team-stats collection/compatibility proof | `nflverse.py` collects 10 public release assets with pinned hash verification; compatibility proves 732/732 historical pressure, 16/16 Week 16 pressure and 96/96 Week 16 feature blocks exact. |
| Week 17/18 availability/rehearsal incomplete | `availability.py` live probe documents NO-GO blockers; `rehearsal.py` runs synthetic features -> model runner -> capture -> grading with 23/23 checks and explicit missing handling. |
| Pressure reversal risk of being used | `observations.py` records it as research observation only with all use flags false; verified by test and `verify.py`. |
| Original Monday/early/late timing relationships not enforced | `market.py` enforces role windows and full sequence: Monday <= Monday 11:00 ET cutoff, early inside original 40-hour pre-freeze window and <= Tuesday 14:59:59Z, late after early and <= Wednesday 14:59:59Z, Monday-to-early strictly `<36h`; `features.py`, `capture.py` and collection CLI use it. Real capture now requires `--monday` and `--early`. 14 new tests include exact 36h rejection, 40h boundary, cutoff negatives and offline execution of Dec 28/29/30 commands. |
| Manual Dec 28/29/30 market commands untested | `MANUAL_MARKET_COLLECTION.md` gives exact real commands and UTC windows for Dec 28, 29, 30 (Week 17) and Jan 4, 5, 6 (Week 18); `results/market_timing_plan_week17.json` / `week18.json` are generated by `market plan`; timing tests execute the exact CLI syntax offline with `--synthetic --offline-csv` in a temp directory and confirm wrong-day fail-closed. No real snapshot generated. |
| Free nflverse prior-week completeness/alternatives unverified | `nflverse.py completeness` reports per-team/per-QB completeness: 0/32 teams have required Week 16/17 rows; 78 invalid 2026 QB action rows are warnings, never zero-filled. `nflverse.py alternatives` live-verifies release metadata and PBP: only explicit missing/no substitution is compatible; release-tag swap and PBP (`def_qb_hits` 24/32 exact, stops Week 15) rejected. |
| GO/NO-GO certification not reproducible | `certify.py` builds `results/go_no_go_certification.json` from timing, plans, collection, completeness, alternatives, live probe, tests, rehearsal and 34-check verification; decision is NO-GO with explicit blockers and forbidden premature actions. |
