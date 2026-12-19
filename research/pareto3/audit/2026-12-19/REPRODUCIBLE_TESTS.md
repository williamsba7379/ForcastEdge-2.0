# Reproducible Test Instructions

These commands reproduce the exact repaired-commit checks. They use Python 3.11+ (the audit used Python 3.12.3), `git`, `sha256sum` and standard-library modules only. No network service, package install or paid service is needed after cloning.

## 1. Fetch the exact repaired commit

```sh
git clone --branch buffy/pareto3-pilot-evidence-hardening --single-branch \
  https://github.com/williamsba7379/ForcastEdge-2.0.git pareto3-verify
cd pareto3-verify
git checkout --detach 7665f37685d0bdbe3636c978644c5b204670d31a
git rev-parse HEAD
```

Expected: `7665f37685d0bdbe3636c978644c5b204670d31a`.

## 2. Supply the reconstructed raw inputs

The branch excludes `raw/` because the vendor README says raw extracts are ZIP-only. Place these seven reconstructed files in `./raw/`:

```text
raw/5.csv
raw/6.csv
raw/7.csv
raw/8.csv
raw/evidence.csv
raw/history.json
raw/qb.csv
```

Verify the repair-commit reconstructed content manifest from the repository root:

```sh
sha256sum -c research/pareto3/audit/2026-12-19/SHA256SUMS.reconstructed.repair
```

Expected: **50/50 OK**. Use `SHA256SUMS.reconstructed.repair` at `7665f37`. The base manifest `SHA256SUMS.reconstructed` belongs to upstream `294357f`; on the repair commit it correctly reports three by-design differences (`research/pareto3/README.md`, `test_pilot.py` and `trial.py`). This confirms reconstructed workspace content only. It does not prove vendor provenance; see `VENDOR_CHECKSUM_INVESTIGATION.md`.

## 3. Run the repaired 55-test replay

```sh
sh research/pareto3/replay.sh
git diff --exit-code
```

Expected: exit 0; test blocks of **20** (legacy), **30** (pilot) and **5** (ZIP regression), total **55/55**; `git diff --exit-code` exits 0. `replay.sh` regenerates tracked research outputs, which must remain byte-identical.

Saved audit log: `logs/replay_repair_7665f37.log`.

## 4. Run the 17-check pilot challenge

```sh
python3 research/pareto3/audit/2026-12-19/scripts/pilot_challenge.py \
  --repo . --out /tmp/pareto3-pilot-challenge
```

Expected final line: `SUMMARY checks=17 pass=17 fail=0`. Before 2026-12-22T16:00Z the challenge also confirms that the CLI refuses to lock before the 24-hour window and creates no lock file.

Saved audit log: `logs/pilot_challenge_repair_7665f37.log`.

## 5. Run the focused fail-closed matrix

```sh
python3 research/pareto3/audit/2026-12-19/scripts/fail_closed_matrix.py \
  --repo . --out /tmp/pareto3-fail-closed
```

Expected final line: `SUMMARY checks=10 pass=10 fail=0`. It covers source URLs, OL player IDs, timestamps, evidence freshness and duplicate player protection. Every invalid case must raise `ValueError`.

Saved audit log: `logs/fail_closed_matrix_7665f37.log`.

## 6. Verify the audit package manifest

```sh
cd research/pareto3/audit/2026-12-19
sha256sum -c SHA256SUMS
cd -
```

Expected: every listed audit file reports `OK`.

## 7. Optional: verify upstream base and patch

In a second fresh directory at upstream `294357f` with the same `raw/` inputs:

```sh
cp research/pareto3/audit/2026-12-19/patches/01_ol_player_id_source_validation.patch /tmp/01.patch
cp research/pareto3/audit/2026-12-19/SHA256SUMS.reconstructed /tmp/SHA256SUMS.reconstructed
git checkout --detach 294357f604455b4e1e9998dd5f6a604fc24960bc
sha256sum -c /tmp/SHA256SUMS.reconstructed
sh research/pareto3/replay.sh
git apply --check /tmp/01.patch
```

Expected: base manifest **50/50 OK**, base replay **50/50** (20 + 25 + 5), and the repair patch applies cleanly to the base tree. The patch and manifest are copied to `/tmp` first because the audit directory exists only on the repair branch, not on upstream `294357f`.

Saved base log: `logs/replay_base.log`.

## 8. Optional: verify independent base audit

The 72-check independent audit rebuilds history and expects the reconstructed workspace layout and cache used for the audit. The saved result is `results/independent_audit_base.json` and log `logs/independent_audit_base.log`: **68 pass / 4 fail**. The four failures are the missing vendor ZIP, rejected OL `player_id`, accepted malformed source URLs and stale README test count. The first is external; the other three are fixed on `7665f37`.

No command above pushes, merges, deploys or changes production scheduling.
