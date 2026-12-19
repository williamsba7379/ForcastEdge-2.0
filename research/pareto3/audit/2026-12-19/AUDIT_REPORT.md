# ForecastEdge NFL Pareto 3.0 — Independent Audit and Pilot Readiness Package

**Audit date:** 19 December 2026  
**Repository:** `williamsba7379/ForcastEdge-2.0`  
**Research branch:** `research/nfl-pareto-3-20261219`  
**New upstream commit audited:** `294357f604455b4e1e9998dd5f6a604fc24960bc`  
**Previous baseline:** `15b7b2c9e7b0e0bbd102836ea2965928d870814a`  
**Prior reference:** `d10e5c0`  
**Buffy repair branch:** `buffy/pareto3-pilot-evidence-hardening` at `7665f37685d0bdbe3636c978644c5b204670d31a` (pushed to origin; remote SHA verified; not merged)  
**Publication:** audit directory `research/pareto3/audit/2026-12-19` on the same isolated branch  
**Scope:** isolated clone in `pareto3_audit2`; research files only; no production changes, deployments, paid services or ATS development.

## Certification summary

| Area | Verdict | Reason |
|---|---|---|
| **Historical research reproduction** | **GO** | Upstream `294357f` passes **50/50** tests (20 + 25 + 5); replay leaves tracked files byte-identical; four baseline hashes match; 894 games and 295 shared losses rebuild. Vendor ZIP checksums remain unavailable. |
| **Prospective pilot software on upstream `294357f`** | **NO-GO as-is** | OL `player_id` is not accepted, malformed hostless source URLs are accepted, and README still says 18 pilot tests instead of 25. The 24-hour capture-window and finite-QB repairs in `294357f` work. |
| **Prospective pilot software on repair branch `7665f37`** | **CONDITIONAL GO — research only** | Repair branch fixes OL IDs, malformed source URLs and malformed-timestamp error handling. A fresh clone at the exact remote commit passes **55/55** tests, pilot challenge **17/17** and focused fail-closed checks **10/10**. Real pilot remains conditional on live snapshots and independent reviewer attestation. |
| **Predictive (new upset algorithms)** | **NO-GO** | Zero verified pre-deadline QB-change or OL-availability evidence exists in the historical archive. No defensive-only or proxy rule is positive in all three evaluation seasons; the best adds only +2 wins on 654 (p = 0.79, 2024 net −3). No untouched historical holdout exists. |
| **Production** | **NO-GO** | No production files changed. Preserve Model B, KILLA B, frozen predictions, historical benchmarks, NO BET and all production scheduling. No production trigger is approved. |

**Base independent audit:** 72 checks, **68 pass / 4 fail**.  
**Base pilot challenge:** 17 checks, **15 pass / 2 fail**.  
**Repair pilot challenge:** 17 checks, **17 pass / 0 fail**.  
**Patch apply check:** `git apply --check` passes on `294357f`.

The four base-audit failures are:
1. Vendor verification ZIP / vendor `SHA256SUMS` absent (external blocker). The 50 reconstructed content files verify, but they do not replace the vendor package manifest.
2. OL evidence rejects valid `player_id` records and does not enforce five distinct IDs (fixed on repair branch).
3. Malformed hostless/whitespace source URLs are accepted: `https:///path`, `https://?`, `https://#`, `https://.`, `https://user@:80`, `https://exa mple.org/x`, and URLs with trailing newline (fixed on repair branch).
4. README says 18 synthetic pilot tests while `test_pilot.py` has 25 (fixed on repair branch).

---

## 1. Isolated clone and changes since the baseline

- Fresh clone of `research/nfl-pareto-3-20261219` at `294357f` in `pareto3_audit2/repo`.
- Replay copy at `pareto3_audit2/replay_work`; repair worktree at `pareto3_audit2/repair_work`.
- Since `15b7b2c`, four commits touch **only** `research/pareto3/trial.py` and `research/pareto3/test_pilot.py`: **+31 / -5** lines. No Pareto 2.0 or production file changed.

| Commit | Subject | Change |
|---|---|---|
| `48d1943` | Pareto 3 research: reject stale weekly slate and feature snapshots | Add 24-hour capture-window check for slate and feed rows (`trial.py`). |
| `fcc53e1` | Add stale slate and feature capture regression fixtures | Add 3 tests: stale slate, stale feed, future feed. |
| `9739716` | Require current weekly evidence capture and finite QB statistics in shadow pilot | Apply 24-hour window to QB/OL evidence; require finite QB AYA values. |
| `294357f` | Add four weekly evidence and QB numeric regression fixtures | Add 4 tests: stale QB capture, stale OL capture, non-finite QB, current evidence. |

**Seven new fixtures verified in `test_pilot.py` and in the 50-test replay:** `test_stale_slate`, `test_stale_feed`, `test_future_feed`, `test_stale_qb_capture`, `test_stale_ol_capture`, `test_nonfinite_qb`, `test_current_evidence`.

Cumulative changes since `d10e5c0` remain 15 files, all under `research/pareto2` or `research/pareto3`; no production script references `trial.py`.

---

## 2. Regression suite and historical benchmarks

### Test counts and outputs

| Tree | Test result | Evidence |
|---|---:|---|
| Previous baseline `15b7b2c` | 43 / 43 (20 + 18 + 5) | Prior audit log; unchanged baseline |
| Upstream `294357f` | **50 / 50** (20 legacy + 25 pilot + 5 independent ZIP) | `logs/replay_base.log` |
| Repair branch `7665f37` | **55 / 55** (20 + 30 + 5) | `logs/repair_replay.log` |

- Replay exit code 0. Four outputs in `baseline.sha256` match. Replay leaves every tracked file byte-identical (only untracked `raw/`).
- `294357f` did not change `research/pareto2/form.csv`, `run.py`, `output/*`, `research/pareto3/results.json`, `changes.csv` or `baseline.sha256`; all historical outputs remain identical.
- On upstream `294357f`, reconstructed 50-file manifest (`SHA256SUMS.reconstructed`) verifies 50/50; the repair-commit manifest (`SHA256SUMS.reconstructed.repair`) also verifies 50/50 with updated hashes for the three repaired files. No vendor ZIP, vendor `SHA256SUMS` or vendor `COMMITS.txt` is available. The earlier "52 checksum" wording was an inference from 50 reconstructed content files plus two metadata files; it was not a vendor-claimed count. See `VENDOR_CHECKSUM_INVESTIGATION.md`.

### Independent reconstruction (72 checks, 68 pass)

All historical checks from the previous audit pass on `294357f`:

- 1,024 completed games minus 128 Weeks 1–2 minus 2 ties = **894**; evaluation **654** (2024: 240, 2025: 239, 2026: 175); 2023 train: 240.
- **295 shared losses** (2023: 87, 2024: 73, 2025: 81, 2026: 54); matches `shared.csv`. Band pairs 19/47, 56/123, 83/233, 137/430; final margins 102 / 84 / 109. All 103 splits match `disagreements.csv`.
- 2026 evaluation stops at Week 14; no Week 15+ leakage. 2026 actual winners and archived B/FO/SO picks match.
- Paired results vs Select on 654: **B 424 wins, 19 gains / 11 losses, +8, p = 0.200488**; 2026 +4 (5/1), p = 0.21875. Weighted E 428 (3 gains / 7 losses, −4, p = 0.34375); Rest 430 (−2, p = 0.625).
- Challengers on 654: **Trend 417 (−15, p = 0.072177), Trench 424 (−8, p = 0.215327), TwoSignals 426 (−6, p = 0.179565)**. Season nets: Trend −3/−3/−9 (2024–26); Trench −7/+1/−2; TwoSignals −2/−1/−3. None positive in every evaluation season.
- Prior 114-rule grid: 0 rules positive in all three evaluation seasons; best eval net +2; walk-forward 2024 −2, 2025 +1, 2026 −3. No shipped alternative beats Select.
- Pareto 2.0 repairs still hold: all 1,024 kickoffs match raw `qb.csv` and nflverse converted schedule; exactly three kickoff corrections; all 2,048 team-game sack/dropback totals rebuild; `qb_delta` boundary/cap checks pass; zero C-QB adjustments cleared the gate (`CQB=C`, `qb_status=fallback` all 894).
- Chronology: all 894 freezes are Wednesday 11:00 America/New_York before kickoff; recorded history/weather/injury timestamps precede freeze; all 60 causal rows declare pre-freeze evidence; every game has at least 2 prior completed games; independent features use only prior games. No direct outcome leakage found.

### Tested new commit gaps on base

`294357f` correctly rejects stale slate/feed/evidence captures, future captures and non-finite QB AYA values. It does **not** enforce `player_id`, does not reject malformed source URLs, and leaves README's synthetic-test count stale. `regression.log` is also a stale sample: it still reports 43 tests (a documentation artifact; `replay.sh` does not use it).

---

## 3. Evidence, QB availability, OL availability, source authenticity and timestamps

### What the archive contains

| Evidence item | Verified result |
|---|---|
| Total evidence rows | 39,354 |
| Evidence types | 36,497 `NFLVERSE_DEPTH_CHART_SNAPSHOT`; 2,048 `ACTUAL_GAME_STARTER`; 809 `NFLVERSE_INJURY_REPORT` |
| `official_team_confirmation = 1` | **0 of 39,354 rows** |
| Injury rows by season | 197 / 201 / 237 / 174 (2023–2026) |
| Injury rows with timestamp | 398 total: all 197 in 2023 and all 201 in 2024; **0 in 2025; 0 in 2026** |
| Raw nflverse `date_modified` | Present for 2023–24; **blank for all 5,783 REG 2025 rows and all 4,789 REG 2026 rows** |
| Raw timestamps verifiable before freeze | Only **15 team-games in 2023** and **13 in 2024** (evidence rows before freeze: 3 and 2) |
| Same-week pre-freeze injury rows | **5** total (3 in 2023, 2 in 2024), all `official_team_confirmation=0` |
| OL position/status fields in evidence | **None** (no `position`, `ol_status`, `ol_lineup` or OL evidence type) |
| Starter baseline / reviewed fields | None in historical raw evidence |
| `signals.csv` | 833 rows: 828 `depth:QB1_LISTED` (2025–26 only) and 5 `report` flags (2023: 3, 2024: 2), all before freeze |
| Depth snapshots before some team freeze | 30,972 rows (still unverified, no official confirmation and no OL fields) |
| Non-finite QB AYA accepted | None (`inf`, `NaN`, `-inf`, overflow all rejected) |

The five same-week pre-freeze injury rows are: Jake Haener (Full Participation, 2023 Week 7), Justin Herbert (Did Not Participate, 2023 Week 15), Dorian Thompson-Robinson (Did Not Participate, 2023 Week 17), Patrick Mahomes (Full Participation, 2024 Week 17), Justin Fields (Questionable, 2024 Week 17). They are practice-status rows without official team confirmation, a reviewed baseline or a verified starter change. They are **not** historical injury-availability labels.

**Conclusion:** I found **zero** records that qualify as official/reviewed pre-deadline QB-change evidence or OL-availability evidence. I do not claim historical injury availability. A historical injury-aware composite model cannot be validated on this archive.

### Source authenticity and limitations

- `trial.py` only validates source URL syntax; it does not fetch or authenticate a source. Official review and external document review remain human controls.
- The archive has no live delivery receipts and no transformed source snapshots beyond the reconstructed local inputs. The vendor package was not supplied, so the vendor checksum list and `COMMITS.txt` cannot be checked. The reconstructed 50-file manifest verifies only current workspace consistency.
- Historical source authenticity and contemporaneous capture cannot be proven from this branch alone. The README discloses that 2024–2026 were examined, that no untouched historical holdout exists, and that no live locks or independent receipts are claimed.
- Repair branch adds URL host/whitespace validation (for example, rejects `https:///path`, userinfo-only hosts and embedded whitespace). This fixes malformed syntax acceptance, not authenticity of the document.

---

## 4. Pilot challenge and readiness for December 23, 2026 at 11 AM Eastern

### Captures and cutoffs verified

- Week 16 cutoff: **2026-12-23 16:00Z = Wednesday 11:00 America/New_York (EST)**. Window opens **2026-12-22 16:00Z**. Week 17: 2026-12-30 16:00Z; Week 18: 2027-01-06 16:00Z.
- At audit time (`2026-12-19T20:49Z`), the pilot is **not yet open**. `trial.py lock` run through the CLI exits 1 and creates no lock file.
- For each week, `now` must be in `[cut − 24h, cut)`. Slate, feed and evidence captures must be within `[window_start, now]`; evidence must be captured strictly before lock time (`captured < now`).
- Boundary checks pass: capture at window start is accepted; one second earlier is rejected; evidence captured at lock time is rejected; late lock at cut is rejected.

### Adversarial results

**Base `294357f`: 15/17 pass.** Failures:
1. OL evidence **rejects** a valid record containing `player_id`; it checks only distinct player names. This contradicts README and prevents recording player IDs.
2. Malformed hostless/whitespace source URLs are accepted:
   - `https:///path`, `https://?`, `https://#`, `https://.`, `https://user@:80`
   - `https://exa mple.org/x`, URL with trailing newline

**Repair branch `7665f37`: 17/17 pass.** The following categories were tested:

- **Malformed/incomplete:** extra/missing keys in slate, row, features, evidence, QB, OL; wrong types; non-finite/overflow numbers; invalid weeks, kickoff bounds, votes, positions, statuses, attempts, AYA values; wrong game/team IDs; wrong source scheme.
- **Stale/future:** stale and future slate, feed, QB capture and OL capture; late lock; early window; evidence at lock time.
- **QB/OL:** valid five-position OL with five distinct IDs; duplicate ID rejected; missing ID rejected; blank ID rejected; duplicate names rejected; valid QB delta 0.7 and clamp at ±3; 80-attempt boundary accepted.
- **Tampered:** edited lock pick (digest mismatch or build mismatch), wrong digest, receipt before lock or at cut, blank receipt source, bad final types/negative scores/extra keys/final before kickoff/final after now/missing or extra games all rejected.
- **Intentionally accepted/procedural:** old publication with a fresh capture (capture window is the enforced control); a self-consistent forged lock with recomputed digest and self-asserted receipt is accepted by code alone. Only independent reviewer attestation binds the first lock digest to the real snapshot. This is a control requirement, not a code guarantee.
- **IO:** no network calls; exclusive-create file writes reject overwrite.

Repair branch also normalizes non-string timestamp errors to `ValueError('invalid or incomplete trial record')` instead of leaking `TypeError`.

### December 23 readiness

- **Code:** ready on repair branch `7665f37` after the pilot hardening commit; **not ready as-is on upstream `294357f`** because OL IDs are unsupported and malformed URLs pass.
- **Operational:** not yet certifiable. No live Week 16 slate, feed, source snapshots or reviewer attestation exist yet. The lock window opens December 22, 2026 at 11:00 AM Eastern. No live locks, grades, or production trigger are installed.
- **Readiness verdict:** **CONDITIONAL GO for the research-only manual pilot on `7665f37`**, with an independent reviewer, full 16-game snapshot capture inside the window and pre-cutoff digest attestation.

---

## 5. Additional upset-detection algorithms

Independent prior-only features were rebuilt from `form.csv` and the ledger for 894 games; validation mismatches = 0. Eligible universe: unanimous B/FO/SO games with |B margin| < 7 = **403 games**. Baselines:

| Method | Wins / 894 | Wins / 654 | Wins / 2026 (175) |
|---|---:|---:|---:|
| Select | 578 | 432 | 119 |
| B | 568 | 424 | 115 |

### 5.1 Verified QB-change × OL-availability × disruption composites

The archive has 0 verified pre-deadline QB-change game-teams and 0 OL-availability records (see Section 3). Under the strict gate, each candidate triggers **0** changes; it is identical to Select. It is blocked, not estimated.

| Candidate | Triggers | vs Select on 654 (gains / sacrificed / net / p) | vs B on 654 (gains / sacrificed / net / p) | Season net vs Select (2023–26) |
|---|---:|---|---|---|
| VerifiedCompositeQB_OL_Disruption | 0 | 0 / 0 / 0 / 1.0 | 19 / 11 / +8 / 0.200488 | 0 / 0 / 0 / 0 |
| VerifiedQB_Disruption | 0 | 0 / 0 / 0 / 1.0 | 19 / 11 / +8 / 0.200488 | 0 / 0 / 0 / 0 |
| VerifiedOL_Disruption | 0 | 0 / 0 / 0 / 1.0 | 19 / 11 / +8 / 0.200488 | 0 / 0 / 0 / 0 |

The vs B figures are Select's own baseline advantage over B (19/11, +8, p = 0.200488; all 894: 25/15, +10, p = 0.15386) because the candidate makes no changes; they are not evidence for a verified composite. Season net vs B is 2023 +2, 2024 +4, 2025 0, 2026 +4.

### 5.2 Defensive-disruption-only rules (no injury claim)

These use only prior sack/dropback history and are therefore verifiable, but they do not claim QB or OL availability. Grid: 21 rules (disruption thresholds, disruption + trend, disruption + schedule).

| Rule | Triggers (all seasons) | Eval wins / 654 | vs Select on 654 gains / sacrificed / net / p | Season net vs Select 2023–26 | vs B on 654 gains / sacrificed / net / p | Positive all 3 eval seasons? |
|---|---:|---:|---|---|---|---|
| DisruptionAndTrend >= 0.01 | 18 | 434 | 8 / 6 / **+2** / 0.790527 | −4 / −3 / +3 / +2 | 27 / 17 / +10 / 0.174171 | No (2024 −3) |
| DisruptionAndTrend >= 0.02 | 9 | 433 | 5 / 4 / **+1** / 1.0 | 0 / −2 / +1 / +2 | 24 / 15 / +9 / 0.199591 | No (2024 −2) |
| DisruptionOnly >= 0.04 | 9 | 432 | 4 / 4 / **0** / 1.0 | −1 / −1 / +2 / −1 | 23 / 15 / +8 / 0.255875 | No |
| DisruptionOnly >= 0.01 | 101 | 419 | 32 / 45 / **−13** / 0.171061 | −10 / −15 / +6 / −4 | 51 / 56 / −5 / 0.699175 | No |
| DisruptionOnly >= 0.005 | 145 | 407 | 42 / 67 / **−25** / 0.021086 | −12 / −18 / +3 / −10 | 61 / 78 / −17 / 0.174532 | No |

- **0 of 21** defensive-only rules are positive in all three evaluation seasons. The best evaluation net is only **+2** (18 triggers all seasons, 14 in evaluation: 8 gains, 6 sacrificed; 434 vs 432 wins; p = 0.790527; 2024 −3, 2025 +3, 2026 +2). It fails season stability and significance.
- All larger disruption-only flips lose: ≥0.005 is −25 on 654 (p = 0.021086, suggesting harm, not an edge); ≥0.01 is −13; ≥0.04 is 0; thresholds ≥0.08 trigger no games.
- Walk-forward selection among defensive rules: 2024 net 0, 2025 net 0, 2026 net −1 (selects `DisruptionOnly>=0.04` for 2026; 0 gains, 1 sacrificed).
- Two explicitly **unverified** QB-practice-report proxy rules (not injury availability) triggered 0 games because the 5 report flags do not align with eligible games and disruption thresholds.

### 5.3 Conclusion

- The requested verified QB-change + OL-availability + defensive-disruption composite **cannot be tested** because the archive contains no verifiable pre-deadline QB-change or OL evidence. Do not fabricate injury availability or claim such a model is validated.
- No defensive-only candidate is stable across seasons or statistically significant.
- **Recommendation:** add no new algorithm to production or to the primary shadow endpoint. Keep Select as the research comparator. If the research hypothesis is retained, first collect official pre-deadline QB/OL evidence in the manual pilot, keep it strictly out of production, and test only after enough independent weeks/seasons exist.

---

## 6. Repair branch and patch

**Branch:** `buffy/pareto3-pilot-evidence-hardening` (remote; based on `294357f`)  
**Branch URL:** https://github.com/williamsba7379/ForcastEdge-2.0/tree/buffy/pareto3-pilot-evidence-hardening  
**Repair commit:** `7665f37685d0bdbe3636c978644c5b204670d31a`  
**Remote repair commit check:** remote and local SHAs matched after push (`logs/remote_repair_commit_check.log`)  
**Patch:** `patches/01_ol_player_id_source_validation.patch` (applies cleanly to `294357f`; `git apply --check` passes)

Changes (3 files, +39 / -8):
- `research/pareto3/trial.py`: require `player_id` in each OL record; require five distinct nonblank IDs; add URL host/whitespace validation via `urllib.parse.urlsplit`; normalize malformed timestamp errors to `ValueError`.
- `research/pareto3/test_pilot.py`: add `player_id` to synthetic fixture; add 5 tests (missing ID, duplicate ID, blank ID, malformed source URLs, malformed timestamp type).
- `research/pareto3/README.md`: update synthetic test count from 18 to 30; state nonblank `player_id` requirement; state valid https host requirement; state capture-window rule and that publication/statistics may be earlier.

**Verification on branch:** a fresh clone at `7665f37` runs replay with exit 0; **55/55 tests pass** (20 legacy + 30 pilot + 5 audit); four baseline outputs unchanged; pilot challenge **17/17**; focused fail-closed matrix **10/10**. The base branch and production were not modified. The repair branch is pushed to origin, not merged.

---

## 7. Outstanding blockers and what could not be checked

1. **Vendor ZIP missing:** no Pareto 3 vendor ZIP, vendor `SHA256SUMS`, or vendor `COMMITS.txt` exists in the workspace or tracked history. The 50 reconstructed content files were hashed and verified. The earlier "52 vendor checksums" wording was inferred, not a vendor claim. Original package bytes, entry list, metadata and vendor manifest cannot be recovered; see `VENDOR_CHECKSUM_INVESTIGATION.md`.
2. **No live pilot evidence:** no live Week 16 slate/feed/source snapshots, no independent reviewer attestation, no live lock or grade receipts. The pilot window opens 2026-12-22T16:00Z; real operational readiness cannot be certified on December 19.
3. **Historical QB/OL availability absent:** 0 official confirmations, missing 2025–26 injury timestamps, only 15/13 raw team-game timestamps usable in 2023/24, no OL position/status evidence. Injury-aware historical models cannot be validated.
4. **Procedural trust limits:** source URL syntax validation cannot authenticate a document; a self-consistent forged lock with recomputed digest and forged receipt is accepted by code. External reviewer custody and digest attestation are essential.
5. **No untouched holdout:** 2024–2026 were examined previously; p-values remain exploratory and unadjusted; no predictive GO is justified.
6. **Minor artifact drift:** shipped `research/pareto3/regression.log` still contains a 43-test sample; regenerate it or treat as historical. README test count is fixed on the repair branch.
7. **No production changes:** Model B, KILLA B, frozen predictions, historical benchmarks, NO BET and all production scheduling remain untouched.

---

## 8. Reproduction commands and files

```sh
cd /workspace/chats/f08de51b29bcc5f0a44bc618/pareto3_audit2
# Fresh clone was made from:
# git clone --branch research/nfl-pareto-3-20261219 --single-branch \
#   https://github.com/williamsba7379/ForcastEdge-2.0.git repo
# git -C repo checkout 294357f604455b4e1e9998dd5f6a604fc24960bc

# Base replay (raw supplied from reconstructed inputs at ./raw):
cd replay_work && sh research/pareto3/replay.sh > ../logs/replay_base.log 2>&1; cd ..

# Independent base audit (72 checks):
python3 independent_audit.py --repo repo --raw raw --replay-log logs/replay_base.log \
  --replay-work replay_work --cache ../modelb_work/cache_r2 --workspace .. --out .
# saved copy: results/independent_audit_base.json (plus root results.json)

# Pilot challenge on base and repair:
python3 pilot_challenge.py --repo repo --out . > logs/pilot_challenge_base.log 2>&1
python3 pilot_challenge.py --repo repair_work --out . > logs/pilot_challenge_repair.log 2>&1

# Upset/evidence analysis:
python3 upset_analysis.py --repo repo --raw raw --out . > logs/upset_analysis_base.log 2>&1

# Repair replay (55 tests) and patch apply check:
cd repair_work && sh research/pareto3/replay.sh > ../logs/repair_replay.log 2>&1; cd ..
git -C repo apply --check patches/01_ol_player_id_source_validation.patch
```

**Key files in this package:**
- `AUDIT_REPORT.md` — this report
- `logs/replay_base.log` — upstream 50-test replay
- `logs/repair_replay.log` — repair branch 55-test replay
- `logs/independent_audit_base.log` — 72 independent checks (68 pass / 4 fail)
- `logs/pilot_challenge_base.log`, `logs/pilot_challenge_repair.log` — adversarial pilot checks
- `logs/upset_analysis_base.log` — evidence coverage and upset candidate results
- `results/independent_audit_base.json`, `results/pilot_challenge_base.json`, `results/pilot_challenge_repair.json`, `results/upset_results.json`
- `independent_audit.py`, `pilot_challenge.py`, `upset_analysis.py`
- `patches/01_ol_player_id_source_validation.patch`
- `SHA256SUMS.reconstructed` — 50 reconstructed content files verified
- Repair branch commit: `7665f37685d0bdbe3636c978644c5b204670d31a`

## 9. Remote publication, fresh re-execution and Week 16 preparation

- **Remote branch:** https://github.com/williamsba7379/ForcastEdge-2.0/tree/buffy/pareto3-pilot-evidence-hardening
- **Remote repair commit:** `7665f37685d0bdbe3636c978644c5b204670d31a`. The remote branch matched the local repaired commit after push. The audit files in this directory are committed later on the same branch; the repaired code commit remains `7665f37`.
- **Exact-commit re-execution:** fresh clone at `7665f37` with only untracked `raw/` supplied. Replay exit 0, **55/55 tests** (20 + 30 + 5), and replay left no tracked-file diff. Log: `logs/replay_repair_7665f37.log`. Pilot challenge **17/17**. Log: `logs/pilot_challenge_repair_7665f37.log`.
- **Fail-closed verification:** focused matrix **10/10**. It covers 18 malformed/non-https source URLs on both QB and OL records, valid and invalid OL player IDs, timestamp parse/order/cutoff failures, stale/future/at-lock/pre-window freshness, inclusive window start, and duplicate player names/IDs plus duplicate QB starter/baseline. All invalid cases raise `ValueError`. Log: `logs/fail_closed_matrix_7665f37.log`.
- **Missing vendor checksums:** investigated in `VENDOR_CHECKSUM_INVESTIGATION.md` with `logs/vendor_archive_scan.log`; unrecoverable evidence is listed there.
- **Week 16 procedure:** `WEEK16_PILOT_INPUT_AND_REVIEWER_PROCEDURE.md` gives the December 22–23 input collection steps, reviewer attestation steps, fail-closed controls and missing-week handling.
- **No promotion:** no defensive-only candidate is promoted. The primary prospective endpoint remains Select wins minus B wins across all eligible games excluding ties. `research/pareto3/study.py` is byte-unchanged from `294357f`; Model B, KILLA B, frozen predictions, historical benchmarks, NO BET and production scheduling are untouched.

No production deployment, production merge, paid service or ATS development was performed. All research-only changes are on the remote Buffy branch and are not merged.
