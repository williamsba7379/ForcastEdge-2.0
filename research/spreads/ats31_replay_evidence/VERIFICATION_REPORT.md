# ATS 3.1 Historical Replay Verification Report

**Repository:** `williamsba7379/ForcastEdge-2.0`  
**Verified base commit:** `b2328c04c844a8baa187785776f3c573afba4dd1`  
**Research branch:** `research/forecastedge-ats31-historical-replay-20261223`  
**Verification date:** 2026-12-23 UTC  
**Result:** **PASS — 46/46 verification checks passed**  
**Mode:** Historical research replay only. **NO BET.** No model, threshold or frozen prediction changed. No paid service, advanced cybersecurity work or production deployment.

## 1. Replay execution

In a fresh isolated checkout at commit `b2328c04c844a8baa187785776f3c573afba4dd1`, I ran from `research/spreads`:

```text
../../../venv/bin/python -m ats31.report
```

The run used the original committed archived inputs:

- `research/spreads/ats3/inputs.csv`
- `research/spreads/ats3/scores.csv`
- `research/spreads/ats3/sources.csv`
- `research/spreads/ats31/manifest.csv`
- `research/spreads/ats31/monday.csv`
- `research/spreads/ats31/pregame.csv`

Environment: Python 3.12.3, NumPy 2.5.5, SciPy 1.18.1, assertions enabled.  
Run start: `2026-12-23T22:11:01.480Z`. Run finish: `2026-12-23T22:11:02.289Z`.  
Exit code: `0`. Standard output and standard error were empty.

Regenerated files:

- **18,048 historical decision records:** `research/spreads/ats31/decisions.csv`
- Refreshed `research/spreads/ats31/metrics.csv` — byte-identical to locked commit file.
- Refreshed `research/spreads/ats31/paired.csv` — byte-identical to locked commit file.

Decision layout: 752 games × 12 models × 2 modes = 18,048 unique records. All records have status `NO BET`. Seasons are 2024, 2025 and 2026; maximum week is `2026_14`. No 2027 record exists.

`decisions.csv` SHA-256: `87b760f3df9ccaab164b2c6bb8d18a9d2f6dda65782acc200026a9095c2f799e`.

## 2. Path verification, including simulated returns

Each selected decision was re-graded directly from final scores and frozen quotes. One unit is staked per pick. A win returns `price / 100` for positive American odds or `100 / abs(price)` for negative odds. A loss returns `-1`. A push returns `0`.

All selected decisions across all models and modes matched this independent regrade for result, units, offered price, handicap and confidence. For Path:

| Metric | Path full | Path select |
|---|---:|---:|
| Games | 752 | 752 |
| Picks | 748 | 169 |
| Passes | 4 | 583 |
| Wins–Losses–Pushes | **372–360–16** | **104–63–2** |
| Exact simulated units | `-21.89488186928435` | `+30.992772440971724` |
| Reported units (3 decimals) | **-21.895** | **+30.993** |
| ROI | **-2.93%** | **+18.34%** |
| Average price | -105.22 | -106.81 |
| Brier score | 0.248298 | 0.239482 |
| Coverage | 99.47% | 22.47% |

Both Path rows in regenerated `metrics.csv` match the independent summary exactly.

## 3. Input and reproduction integrity

The regenerated `metrics.csv` and `paired.csv` are byte-identical to the locked files at commit `b2328c04`.

| File | SHA-256 | Check |
|---|---|---|
| `research/spreads/ats3/inputs.csv` | `eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37` | Match |
| `research/spreads/ats3/scores.csv` | `1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f` | Match |
| `research/spreads/ats3/sources.csv` | `f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339` | Match |
| `research/spreads/ats31/manifest.csv` | `3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b` | Match |
| `research/spreads/ats31/monday.csv` | `3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499` | Match |
| `research/spreads/ats31/pregame.csv` | `9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39` | Match |
| `research/spreads/ats31/metrics.csv` | `aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d` | Match |
| `research/spreads/ats31/paired.csv` | `41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a` | Match |
| `research/spreads/ats31/protocol_2027.md` | `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26` | Match |
| `research/spreads/ats31/models.py` | `7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90` | Match |

## 4. Preservation checks

- **No existing tracked file changed.** All changes versus base commit `b2328c04` are new replay artifacts only.
- **2027 blind validation preserved.** `research/spreads/ats31/protocol_2027.md` hash matches `9cb2b239…dc26`; inputs, scores and decisions contain zero 2027 rows.
- **Five existing schedules preserved.** The five scheduled ForecastEdge workflows are unchanged:
  - `.github/workflows/forecastedge-prospective.yml` — `3aaeaa93e8363f80f27cb0a0de45af3d1ccf2229bdf84d5c6f49a83cd7f24bda`
  - `.github/workflows/forecastedge-health.yml` — `9c4335918613102d45b94b335f88798a5a9a9d0ff7cbe717c51b83ee6051b5ce`
  - `.github/workflows/forecastedge-schedule.yml` — `ceb3d4bc23fcdad7f6c7d1d649645c7e88eb9a77e84732d98f302c25016d3c92`
  - `.github/workflows/forecastedge-draft.yml` — `61b8f09c0659ab95fcaac72e9ce6ed26f7ada58738b47fff8bfde2e4bc4b8f13`
  - `.github/workflows/forecastedge-scoreboard.yml` — `2dab1f4906714b110d575b13c3209d596d680348896740cf1b2ad55c4c0e22b4`
- **Schedule data preserved.** `data/nfl-schedule.json` hash is `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- All other ForecastEdge projects, models, thresholds and frozen predictions are untouched.
- All 18,048 decisions retain status `NO BET`.

## 5. Verification artifacts

All paths are relative to the repository root on branch `research/forecastedge-ats31-historical-replay-20261223`.

- `research/spreads/ats31/decisions.csv` — regenerated 18,048 historical decisions.
- `research/spreads/ats31_replay_evidence/VERIFICATION_REPORT.md` — this report.
- `research/spreads/ats31_replay_evidence/verification_results.json` — machine-readable results for 46/46 checks.
- `research/spreads/ats31_replay_evidence/verify_replay.py` — independent verification script.
- `research/spreads/ats31_replay_evidence/logs/report.stdout.log`
- `research/spreads/ats31_replay_evidence/logs/report.stderr.log`
- `research/spreads/ats31_replay_evidence/logs/report.exit_code.txt`
- `research/spreads/ats31_replay_evidence/logs/report_started_utc.txt`
- `research/spreads/ats31_replay_evidence/logs/report_finished_utc.txt`
- `research/spreads/ats31_replay_evidence/logs/verify.stdout.log`
- `research/spreads/ats31_replay_evidence/logs/verify.stderr.log`
- `research/spreads/ats31_replay_evidence/logs/locked_metrics_paired_before.sha256`
- `research/spreads/ats31_replay_evidence/SHA256SUMS.txt` — artifact checksums; verify from repo root with `sha256sum -c research/spreads/ats31_replay_evidence/SHA256SUMS.txt`.

## 6. Scope and limits

- This replay verifies the original ATS 3.1 historical decisions from the archived inputs. It does not rebuild the raw nflverse cache, refit models independently or establish live advantage.
- The result remains historical research only. **NO BET remains in force.**
- No production deployment, paid service or advanced cybersecurity work was performed.
