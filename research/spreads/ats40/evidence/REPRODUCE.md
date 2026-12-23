# ATS 4.0 Evidence Reproduction

Run from `forecastedge-ats40/research/spreads` with
`PY=../../../venv/bin/python` and `PYTHONPATH=.`. Research only, NO BET. Never
edit the immutable Week 16 live package at `28c007a` worktree.

Set paths (replace with your workspace paths):

```bash
W=/workspace/chats/<chat-id>
export ATS40_LIVE_PACKAGE="$W/forecastedge-ats37-week16-live/audit/ats37_week16_live"
export ATS40_ROOTS_DIR="$W/scratch/ats38_audit/roots"
export ATS40_CODE_REPO="$W/forecastedge-ats37"
export ATS40_DEV_COMMIT=56172bc365918d6ad22f077d93dd3721d8e86c8e
export ATS40_LIVE_REPO="$W/forecastedge-ats37-week16-live"
export ATS40_LIVE_COMMIT=28c007ac5ae9c0fb5e901fb0074e9e961581b441
export ATS40_REPRO_DIR="$W/scratch/ats39_final_repro"
```

Also set `ATS39_*` live variables as in `../ats39/evidence/REPRODUCE.md` and
`ATS38_*` equivalents for the legacy suites.

## 1. Reproduce ATS39 findings

```bash
$PY ats40/evidence/reproduce_ats39_findings.py \
  > ats40/evidence/ats39_findings_reproduced.json
```

Expected: `all_six_reproduced: true`.

## 2. ATS 4.0 tests, legacy regressions and live checks

```bash
$PY -m unittest ats40.test_ats40 -v
$PY -m unittest ats37.test_ats37 -v
$PY -m unittest ats38.test_ats38 -v
$PY -m unittest ats39.test_ats39 -v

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

## 3. ATS 4.0 rehearsal and package verifier evidence

```bash
$PY ats40/evidence/build_evidence.py
```

This writes `ats40_rehearsals_week17_week18.json`,
`ats40_synthetic_package_verify_week17.json`,
`ats40_synthetic_package_verify_week18.json` and (when `ATS40_LIVE_*` is set)
`ats40_live_week16_verify.json`. Expected results: rehearsals 76/76 PASS;
synthetic package verification 27/27 for each week; live Week 16 30/30.

## 4. Portable reproduction with networking disabled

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

LD_PRELOAD=/tmp/libats40_nonet.so $PY -c \
  'import socket; socket.socket()' 2>&1 | tee ats40/evidence/network_probe.txt

LD_PRELOAD=/tmp/libats40_nonet.so $PY -m ats39.verify_package reproduce-standalone \
  --package "$W/scratch/ats39_standalone_bundle" \
  --code-repo "$ATS40_CODE_REPO" \
  --out-dir /tmp/ats40_portable_offline_repro \
  --out ats40/evidence/portable_reproduce_offline.json
```

Observed probe: `Permission denied` (network blocked). Portable reproduction
exit 0 with both 16 rows and 29 games byte-identical to the package.

## 5. Verify evidence checksums

```bash
cd ats40/evidence && sha256sum -c EVIDENCE_SHA256SUMS.txt
```
