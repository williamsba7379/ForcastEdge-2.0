# Offline testing and ZIP verification

Research only. **NO BET.** The ZIP is an offline research package. It does not
authorize production deployment, paid services, or production writes.

## Contents

- The full combined repository tree at the two-parent merge commit of
  Injury Intelligence 1.1 (`18a013a3eac0b1cf87f32ccdebf817a5504e716c`) and
  Unified Research 4.0 (`d2a3e400a928c6cb05db85c8e2668021c55c1d4c`).
- All 4.2 source, migrations, dependency locks, deployment configuration, and
  actual test logs.
- `ZIP_MANIFEST.json` with the combined merge commit SHA and SHA-256/byte
  hashes for every file in the ZIP except the manifest itself.

No Git metadata, Python cache, secrets, or production data are included.

## Requirements

- Python 3.12 (standard library only; no third-party packages)
- Node.js >= 18 (runs the exact unchanged Select 2.4 and Unified 4.0 guard)

## Offline verification steps

Extract the ZIP to a clean directory and run from the extracted root:

```bash
cd research/unified-nfl-4.2
python3 run_offline.py
python3 rehearsal.py
```

The offline suite includes loopback-only HTTP fixtures. It does not need
external network access. `rehearsal.py` uses the committed authentic Week 15
snapshots with a simulated rehearsal clock and a local SQLite archive. It does
not connect to Supabase or Render and does not write production state.

Check ZIP manifest hashes:

```bash
python3 - <<'PY'
import hashlib, json
from pathlib import Path
root = Path.cwd()
manifest = json.loads((root / "research/unified-nfl-4.2" / "ZIP_MANIFEST.json").read_text())
for entry in manifest["files"]:
    p = root / entry["zip_path"]
    assert p.exists(), entry["zip_path"]
    assert hashlib.sha256(p.read_bytes()).hexdigest() == entry["sha256"], entry["zip_path"]
print("ZIP manifest OK:", len(manifest["files"]), "files; merge commit", manifest["combined_merge_commit"])
PY
```

## Network self-test (optional)

`python3 selftest_evidence.py` fetches two public official NFL team pages and
checks committed staging evidence. It uses free public sources only. Pass
`--nflverse-cache /path/to/authentic/cache` to verify an existing authentic
nflverse cache manifest. The committed log `logs/01_authentic_evidence_selftest.log`
records the actual run from the build environment.

## Live Supabase staging (not executed during this build)

Apply `migrations/001_bfo_research26_schema.sql` then
`migrations/002_bfo_research26_functions.sql` to an isolated Supabase project,
add `bfo_research26` to exposed PostgREST schemas, set Vault secret
`bfo_research26_receipt_key`, then run the rolled-back
`migrations/003_bfo_research26_smoke_test.sql`. Set Render secrets as listed in
`migrations/README.md` and `README.md`.
