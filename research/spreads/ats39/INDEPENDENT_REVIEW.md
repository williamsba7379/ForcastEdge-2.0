# Independent Review Guide — ATS 3.9 Prospective Football Readiness

Prepared for independent ChatGPT review before **Wednesday December 30, 2026 at 11:00 AM Eastern** (Week 17 fixed cutoff `2026-12-30T16:00:00.000Z`).

**Research only. NO BET.** Review should verify correctness, preservation and honesty of limitations, not promote a model or authorize real-money activity.

## 1. What to review

| Area | Files | Key question |
|---|---|---|
| Branch isolation and exact SHA | Git branch metadata and all new files under `research/spreads/ats39/` | Is all work on the new research branch, based on audited commit `dba4db9`, with only new ATS 3.9 files? |
| Five pinned models and separate Path | `pins.py`, `pinned/manifest.json`, `pinned/upstream/` | Are all five implementations pinned by exact hashes, with Path separate and never in locked predictions/metrics? Do hashes match the ATS 3.7 Week 16 provenance? |
| Four gap resolutions | `GAP_RESOLUTION.md` | Does each of the four ATS 3.8 audit gaps have a concrete implementation, artifact and test? |
| Capture and frozen-output schema | `capture.py`, `schema.py`, `schemas/*.json`, `FROZEN_OUTPUT_SCHEMA.md` | Is there an exact capture command, input/output schema, immutable bundle, fixed cutoff and fail-closed validation? |
| Pressure feature and missing handling | `pressure.py`, `PROTOCOL.md` sections 6-7 | Is the 16-game rolling formula exact vs the original? Are missing windows/weeks capped and never zero-filled or backfilled? |
| Historical grading | `historical.py`, `results/historical_grading.json`, `data/historical_week17_18_fixture.json` | Do all 640 archived rows reproduce sides/results/units? Is pressure exact against the audit CSV? Are pushes/incomplete/missing handled correctly? |
| Weeks 17-18 rehearsal | `rehearsal.py`, `rehearsal/inputs/`, `rehearsal/artifacts/` | Do both weeks capture before cutoffs and grade with 23/23 checks, synthetic flags true, three-role timing sequence validated, missing prediction and pressure recorded, no 2027, NO BET? |
| Timing and manual collection | `market.py`, `MANUAL_MARKET_COLLECTION.md`, `test_ats39_timing.py`, `results/market_timing_plan_week*.json` | Are Monday-to-early `<36h`, the original 40-hour early window and role cutoffs enforced and tested? Do the Dec 28/29/30 commands execute offline without creating real snapshots? |
| Tests and verification | `test_ats39.py`, `test_ats39_timing.py`, `results/test_ats39*_stdout.log`, `results/verification.json` | Do all 30 existing + 14 new tests pass from a clean checkout? Does 34/34 verification pass with raw logs? |
| Preservation | `data/preservation_manifest.json`, `verify.py` | Are Week 16 frozen records, 2027 period, production schedule, five schedules and all other ForecastEdge projects unchanged? |
| Limitations | `EVIDENCE.md`, `INDEPENDENT_REVIEW.md` | Are claims descriptive only, with no confirmatory/promotional/betting claim and clear disclosure that rehearsal is synthetic? |

## 2. How to verify from a clean checkout

Checkout the branch/SHA stated in the final report and run from `research/spreads`. Use Python 3.12 with NumPy pinned at `numpy==2.3.5` (`PYTHONPATH=/tmp/np:.` or install `requirements-ats39.txt`) only for locked-model execution/rehearsal; data-quality, market, collection, completeness, timing tests and certification use the standard library. No paid service or model training is needed:

```bash
cd research/spreads
export PYTHONPATH=/tmp/np:.
python3 -m unittest -v ats39.test_ats39
python3 -m unittest -v ats39.test_ats39_timing
python3 -m ats39.rehearsal
python3 -m ats39.historical \
  --fixture ats39/data/historical_week17_18_fixture.json \
  --raw-stats-dir ats39/data/raw_stats \
  --matched-csv ../../audit/ats38_independent_football_audit/results/matched_games.csv \
  --out ats39/results/historical_grading.json
python3 -m ats39.verify --out ats39/results/verification.json
python3 -m ats39.certify --out ats39/results/go_no_go_certification.json
```

Check branch isolation from repository root:

```bash
git diff --name-status dba4db99c1c19fc6b2156dbd0914697096928c11
git status --short
```

Expected: only new paths under `research/spreads/ats39/`; no modified tracked files. Rerunning rehearsal regenerates deterministic synthetic artifacts with the same hashes recorded in `EVIDENCE.md`.

## 3. Specific claims to test

1. **Pinned hashes:** `pinned.verify_pin_manifest()` reports `all_ok=true`, `checked=24`, no failures. Every upstream hash matches `data/week16_reference/week16_feature_provenance.json`. Capture fails if any hash or size differs.
2. **Thresholds unchanged:** full uses strict `p>0.5` / `p<0.5`, tie PASS; select uses strict `p>0.55`/`p<0.45` plus locked breakeven candidate rule. Archived 640 fixture sides reproduce exactly; deliberately flipped input sides are rejected.
3. **Pressure exactness:** 732/732 historical matched games exact (max diff 0.0), 16/16 Week 16 rows exact (max diff 0.0), 62/62 historical fixture matched games exact against audit CSV. Prospective missing rules: short window, stale latest prior week and absent team all return `status="missing"` with null values; adding target-week huge value does not change result.
4. **Cutoff/clock:** at or after cutoff fails; captured_at after now fails; clock override without `--synthetic` fails; capture after first kickoff fails; output directory reuse fails; wrong week/source commit/side fails.
5. **Missing handling:** base `28c007a` stats have 2026 through Week 15 only, so a real Week 17 capture with that base flags all 16 pressures missing (`latest_prior_week_missing`). Rehearsal Week 18 flags two missing-pressure games and one game with two missing Market Disruption rows; the capture still has complete 128/32 row grids with `MISSING` markers; grading excludes the incomplete game from matched 31 games and reports missing pressure counts (2) without imputation.
6. **Grading:** pushes excluded from matched; wins/losses/push units math exact; early/incomplete/missing-game/2027 finals fail closed; Wilson interval for rates; empty groups undefined; per-week and combined reports; `NO BET` and no confirmatory claim.
7. **Historical fixture:** 64 games, 512 core rows + 128 Path rows = 640; 10 archived missing-`p` PASS rows with units 0; 62 matched games, 1 excluded incomplete full, 1 excluded push; all 640 archived results and units match; full historical fixture model metrics in `results/historical_grading.json` (descriptive only, 2024-2025 Weeks 17-18 subset, not the full 732-game ATS 3.8 sample).
8. **Preservation:** existing protected file hashes match `data/preservation_manifest.json` (production schedule `cb16f1dd...`, 2027 protocol `9cb2b239...`, ATS 3.1/3.0 models, all five workflows); production `data/nfl-schedule.json` still only Weeks 15-16; Week 16 reference copies unchanged (`week16_lock.json` `c8814771...`, `week16_path_shadow.json` `d9fb2632...`); no 2027 game IDs or season rows in any output.
9. **No model training:** AST scan finds no import of upstream model/feature packages and no `.fit`/`.fit_predict` call in ATS 3.9 source. Upstream files are read-only snapshots.
10. **Exact evidence:** capture bundles verify via `verify_bundle`; `SHA256SUMS.txt` covers every file; manifests tie schema hashes, implementation manifest hash and input hashes.
11. **Original timing:** Week 17 windows are Monday cutoff `2026-12-28T16:00:00.000Z`, early `2026-12-29T00:00:00.000Z..14:59:59.000Z`, late max `2026-12-30T14:59:59.000Z`, Monday-to-early strictly `<36h`; Week 18 analogous Jan 4/5/6. Exactly 36h is rejected and 35h59m59s passes; early before `freeze-40h` is rejected; early/late after cutoffs and late <= early are rejected; feature builder and capture reject invalid sequences; real capture requires `--monday` and `--early`; manual commands for Dec 28/29/30 execute offline in synthetic mode only.
12. **Prior completeness and alternatives:** nflverse 2026 stops at Week 15; 0/32 teams have required Week 16/17 team or QB rows; 78 invalid 2026 QB action rows are warnings only; only explicit missing/no-substitution is compatible; PBP stops at Week 15 and matches `def_qb_hits` 24/32; release-tag swap provides no Week 16/17; zero-fill is rejected.

## 4. Known limitations and honest boundaries

- **Synthetic rehearsal is not real evidence.** It uses actual 2026 Week 17/18 schedule teams/kickoffs from the `28c007a` snapshot, but synthetic market lines/prices, synthetic frozen outputs, synthetic raw-stat extension rows (including synthetic Week 16) and synthetic finals. It proves the operational path only. Every synthetic artifact has `synthetic_only=true` and a synthetic source label (`6ef94b60...`), not a Git commit.
- **Real Week 17/18 frozen outputs are external and not yet created.** ATS 3.9 cannot train or generate them. The real capture command has placeholders for those verified external files; hashes are pinned at capture time into the immutable bundle/manifest. If those inputs do not exist before the cutoff, no real capture is possible and that must be reported honestly.
- **Real Week 17 pressure needs actual Week 16 raw team stats.** Base raw stats in this package stop at Week 15. With the base directory alone, Week 17 pressure is marked missing 16/16 by design; a real run must provide actual audited Week 16 stats (and Week 17 for Week 18) in a supplied raw-stats directory. The code never backfills.
- **Historical fixture is a subset.** `data/historical_week17_18_fixture.json` covers archived 2024-2025 Week 17-18 games (64 games, 62 matched) and is used to validate grading/missing handling. The ATS 3.8 audit's full 732-game matched sample reproduction remains in the audit artifacts, not here; ATS 3.9 checks pressure on all 732 rows of the audit CSV.
- **No confirmatory inference.** At most 32 prospective games and this synthetic/historical exercise cannot establish significance or promotion. All observations are descriptive; no p-values, betting advice or activation.
- **No 2027 outcome data.** January 2027 kickoffs belong to 2026 Week 18; the 2027 blind-validation period is not touched.
- **No production deployment or autonomous activation.** No workflow or production schedule was modified. No paid service, advanced cybersecurity work or external data pull is used.
- **Environment:** Python 3.12 standard library only; no third-party packages required. The repository's previous `venv` is absent in this workspace; `python3` was used for logs and exit codes.
- **Historical fixture archived missing `p`:** 10 rows in `2024_18_HOU_TEN` have missing archived `p` recorded as `PASS`, `result="pass"`, `units=0`; ATS 3.9 reproduces that archive behavior for the fixture while prospective capture schema uses `MISSING` markers for absent predictions.

## 5. Review outcome requested

Please state clearly whether:

1. all four ATS 3.8 protocol gaps are resolved,
2. the pinned five implementations and separate Path satisfy the protocol,
3. the capture/schema/command/immutability contract is sufficient for a real pre-cutoff run,
4. the pressure feature and missing-data handling are exact and fail-closed,
5. historical and synthetic rehearsal evidence is reproducible and honestly labeled,
6. preservation requirements hold,
7. any blocking issue remains before the Week 17 cutoff.

**Maintain NO BET. Do not activate, promote, train models or modify algorithms/thresholds.**


## ATS 3.9.1 review notes

- `model_runner.py` intentionally contains the only bridge to pinned upstream football implementations. It executes the unmodified pinned `ats34.models.fit_predict`, `ats31.models.build` and `ats3.models.fit` in an isolated temporary package, and verifies all 36 pinned hashes before execution. This is deterministic reproduction on frozen historical rows through 2026 Week 14, not retraining, new-outcome use, or an algorithm/threshold change. `verify._check_training_calls()` still confirms that no ATS 3.9 observation-layer module imports upstream code or calls `.fit`/`.fit_predict` directly.
- NumPy is required only for this locked-model execution and rehearsal (`requirements-ats39.txt`, pinned `numpy==2.3.5`). Data-quality, market, collection and availability modules use the standard library.
- Independent human review of raw evidence is NOT_PERFORMED in this research branch; evidence is deterministic and machine-verifiable.
- Live availability is time-sensitive. The saved `results/availability_probe.json` is evidence for the recorded probe time `2026-12-24T09:02:52.032Z` only; future capture requires re-probing, re-certifying and lifting all blockers in `GO_NO_GO.md`.
- No real market snapshots or predictions were created in this work. `MANUAL_MARKET_COLLECTION.md` contains exact ready-to-run commands for Dec 28/29/30 and Jan 4/5/6; timing tests execute them only offline in synthetic test mode. `results/go_no_go_certification.json` is **NO-GO**.
- No confirmatory or betting claim is made; NO BET is maintained throughout.
