# ATS 4.0 Recovery Deadline Repair Evidence Reproduction

Run from `forecastedge-ats40-recovery-repair/research/spreads` with
`PY=../../../venv/bin/python` and `PYTHONPATH=.`. Research only, NO BET. Never
edit the immutable Week 16 live package at `28c007a` worktree.

Set paths (replace with your workspace paths):

```bash
W=/workspace/chats/<chat-id>
export ATS39_LIVE_PACKAGE="$W/forecastedge-ats37-week16-live/audit/ats37_week16_live"
export ATS39_ROOTS_DIR="$W/scratch/ats38_audit/roots"
export ATS39_CODE_REPO="$W/forecastedge-ats37"
export ATS39_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e
export ATS39_LIVE_REPO="$W/forecastedge-ats37-week16-live"
export ATS39_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441
export ATS39_REPRO_DIR="$W/scratch/ats39_final_repro"
export ATS39_MONDAY_META="$W/scratch/ats38_repro_final/monday_meta.json"
export ATS39_EARLY_META="$W/scratch/ats38_repro_final/early_meta.json"
export ATS38_LIVE_PACKAGE="$ATS39_LIVE_PACKAGE"
export ATS38_ROOTS_DIR="$ATS39_ROOTS_DIR"
export ATS38_CODE_REPO="$ATS39_CODE_REPO"
export ATS38_DEV_COMMIT="$ATS39_DEV_COMMIT"
export ATS38_LIVE_REPO="$ATS39_LIVE_REPO"
export ATS38_LIVE_COMMIT="$ATS39_LIVE_COMMIT"
export ATS38_REPRO_DIR="$ATS39_REPRO_DIR"
export ATS40_LIVE_PACKAGE="$ATS39_LIVE_PACKAGE"
export ATS40_ROOTS_DIR="$ATS39_ROOTS_DIR"
export ATS40_CODE_REPO="$ATS39_CODE_REPO"
export ATS40_DEV_COMMIT="$ATS39_DEV_COMMIT"
export ATS40_LIVE_REPO="$ATS39_LIVE_REPO"
export ATS40_LIVE_COMMIT="$ATS39_LIVE_COMMIT"
export ATS40_REPRO_DIR="$ATS39_REPRO_DIR"
export ATS40_READINESS_ARCHIVE="$W/forecastedge-ats37-week16-live/audit/ats37_week16_live/artifacts/archive"
export ATS40_READINESS_STORE="$W/forecastedge-ats37-week16-live/audit/ats37_week16_live/artifacts/store"
```

## 1. Test suites and legacy regressions

```bash
$PY -m unittest ats40.test_ats40 -v \
  > ats40/evidence/test_results_ats40.log 2>&1
$PY -m unittest ats40.test_ats40_final_readiness -v \
  > ats40/evidence/test_results_ats40_final_readiness.log 2>&1
$PY -m unittest ats40.test_ats40_recovery_repair -v \
  > ats40/evidence/test_results_ats40_recovery_repair.log 2>&1
$PY -m unittest ats37.test_ats37 -v \
  > ats40/evidence/test_results_ats37_reproduced.log 2>&1
$PY -m unittest ats38.test_ats38 -v \
  > ats40/evidence/test_results_ats38_reproduced.log 2>&1
$PY -m unittest ats39.test_ats39 -v \
  > ats40/evidence/test_results_ats39_reproduced.log 2>&1
```

Expected: 12/12, 11/11, 6/6, 20/20, 8/8 and 7/7 OK.

**Legacy wall-clock note:** the ATS 3.6/3.7 rehearsal fixture uses a fixed
cutoff `2026-12-23T16:00:00Z`. The final ATS 37 regression rerun happened after
the real wall clock passed that fixed cutoff. Only `ats37.test_ats37` was run
with `CLOCK_REALTIME` fixed to `2026-12-23T14:00:00Z` through an `LD_PRELOAD`
test shim, giving 20/20 OK. All other checks ran with the normal wall clock.
Earlier on the same day before 16:00Z, ATS 37 also passed 20/20 with the normal
clock. See `legacy_ats37_clock_harness.json`.

## 2. Reproduce findings, original checks and audit

```bash
$PY ats40/evidence/reproduce_ats39_findings.py \
  > ats40/evidence/ats39_findings_reproduced.json
$PY "$ATS40_LIVE_PACKAGE/verify_week16_live.py" \
  > ats40/evidence/existing_64_checks_original.json
$PY -m ats39.verify_package verify-package \
  --package "$ATS40_LIVE_PACKAGE" --roots-dir "$ATS40_ROOTS_DIR" \
  --code-repo "$ATS40_CODE_REPO" --dev-commit "$ATS40_DEV_COMMIT" \
  --live-repo "$ATS40_LIVE_REPO" --live-commit "$ATS40_LIVE_COMMIT" \
  --repro-dir "$ATS40_REPRO_DIR" \
  --out ats40/evidence/ats39_live_verify_reproduced.json
$PY "$W/scratch/ats38_audit/independent_audit.py" \
  --package "$ATS40_LIVE_PACKAGE" --roots "$ATS40_ROOTS_DIR" \
  --code-repo "$ATS40_CODE_REPO" --live-repo "$ATS40_LIVE_REPO" \
  --repro-dir "$ATS40_REPRO_DIR" \
  --out ats40/evidence/independent_audit_211_reproduced.json
```

Expected: findings all six reproduced; original 64/64; ATS 3.9 live 31/31;
independent audit 211/211.

## 3. ATS 4.0 rehearsal, prior checks and new repair evidence

```bash
$PY ats40/evidence/build_evidence.py
$PY ats40/evidence/reproduce_ats40_repairs.py
$PY ats40/evidence/reproduce_ats40_recovery_repair.py
```

Expected: rehearsals 76/76 PASS; synthetic package verification 27/27 per
week; live Week 16 30/30; prior targeted checks 104/104 PASS; new targeted
recovery repair checks 52/52 PASS; Week 17 readiness
`WAITING_FOR_PUBLICATION_WINDOW` with `premature_lock_created: false`.

Counts:
- Prior 513 checks = 12 + 20 + 8 + 7 + 64 + 31 + 211 + 30 + 27 + 27 + 76.
- Existing 628 reported checks = 513 prior + 104 prior targeted + 11 prior
  readiness tests.
- New repair evidence = 52 targeted checks + 6 new tests.

## 4. Base-commit bypass reproduction

The saved `recovery_bypass_reproduced_before_fix.json` was produced on base
commit `fa099ff6753ba98cde0bc8553f4c72d6abd6c746` with:

```bash
$PY ats40/evidence/reproduce_recovery_bypass_before_fix.py
```

It reproduces primary and Path late lock creation from the saved post-network
journal time and journal/bundle timestamp mismatch (`all_defects_reproduced:
true`). On the fixed repair branch the same script reports the defects are no
longer reproduced.

## 5. Portable reproduction with networking disabled

```bash
cat > /tmp/ats40_nonet.c <<'EOF'
#define _GNU_SOURCE
#include <sys/socket.h>
#include <errno.h>
#include <netdb.h>
#include <stddef.h>
int socket(int d, int t, int p) { (void)d;(void)t;(void)p; errno = EACCES; return -1; }
int connect(int f, const struct sockaddr *a, socklen_t l) { (void)f;(void)a;(void)l; errno = ENETUNREACH; return -1; }
int getaddrinfo(const char *n, const char *s, const struct addrinfo *h, struct addrinfo **r) { (void)n;(void)s;(void)h;(void)r; return EAI_FAIL; }
EOF
gcc -shared -fPIC -O2 -o /tmp/libats40_nonet.so /tmp/ats40_nonet.c
LD_PRELOAD=/tmp/libats40_nonet.so $PY -c 'import socket; socket.socket()' 2>&1
LD_PRELOAD=/tmp/libats40_nonet.so $PY -m ats39.verify_package reproduce-standalone \
  --package "$W/scratch/ats39_standalone_bundle" \
  --code-repo "$ATS40_CODE_REPO" \
  --out-dir /tmp/ats40_portable_offline_repro \
  --out ats40/evidence/portable_reproduce_offline.json
```

Observed: network blocked (`Permission denied`); portable reproduction exit 0
with both feature and historical-game SHA-256 values byte-identical.

## 6. Verify evidence checksums

```bash
cd ats40/evidence && sha256sum -c EVIDENCE_SHA256SUMS.txt
```
