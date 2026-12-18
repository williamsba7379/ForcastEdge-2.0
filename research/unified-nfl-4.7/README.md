# Unified NFL Research 4.7 - Closing 4.6 Verification Gaps

Research only. **NO BET.** Branch `research/unified-nfl-4.7` starts at 4.6
commit `12004ba6946149a2e3a7143e624b8e556f16e1df`. Existing 4.5 and 4.6 files
and migrations are unchanged, including migration 006. `main` is unchanged.
No production deployment, production write, paid service, live Supabase,
Render, or GitHub secret call was made. Official Model B, KILLA B,
A/B/C/C-QB, Select 2.4, Injury Intelligence 1.1, frozen predictions, archives,
and NO BET records are unchanged.

## Local results (not live staging)

- 4.7 unit and integration suite: **40/40 pass** - `logs/local_tests_47.log`
  - HTTP permission matrix: **12/12** - `logs/http_permission_matrix_47.log`
  - Source authentication: **11/11** - `logs/source_authentication_47.log`
  - Pre-freeze evidence: **6/6** - `logs/prefreeze_evidence_47.log`
- Existing regressions: 4.2 **34/34**, 4.4 **5/5**, 4.5 **34/34** -
  `logs/regression_42_tests.log`, `logs/regression_44_tests.log`,
  `logs/regression_45_tests.log`
- 4.6 guard and rollback compatibility: **6/6** - `logs/verify_46_compat_47.log`
- PGlite fresh 001-007: **36/36** - `logs/verify_migrations_47.log`
- PGlite upgrade 001-006 with historical rows to 007: **18/18** -
  `logs/verify_upgrade_006_to_007.log`

Engine checks use local PGlite PostgreSQL 19 WASM with a local HMAC shim and
local pg_cron/pg_net stubs. They are not live Supabase.

## GO / NO-GO (local evidence only)

| Area | Status | Notes |
| --- | --- | --- |
| HTTP permission isolation | GO (local) | Worker 11 RPCs, enqueuer 2 RPCs, broad roles 0; only `GET /health` and signed `POST /tick`; wrong role/method/path rejected; `/health` leak check passes. |
| Pre-freeze evidence integration | GO (local) | Separate intake commits only before `freeze_at`; late/missing/post-freeze/unauthenticated fail closed; card gate uses only pre-freeze verified authenticated rows; Week 15 staging envelope stays segregated. |
| Source authentication | GO (local) | Signed manifest, exact host + URL prefix allowlist, publisher identity, pinned digest/length, content signature chain, binary byte verification, official raw text required; `example.invalid` rejected in Python and SQL. |
| Worker compatibility | GO (local) | Same Render env names, `GET /health`, HMAC `POST /tick`, 5-minute pg_cron, receipt behavior; unchanged 4.5 worker runs on 4.7 archive adapter; 4.6 guards and rollback still pass. |
| Publishable-key header | GO (local) | `apikey` accepts only `sb_publishable_...`; restricted JWT only in `Authorization: Bearer`; secret, service_role, anon, authenticated and restricted JWTs rejected in `apikey`. |
| Overall live staging | **NO-GO** | Live JWT auth, migration 007 on staging, end-to-end publication, and pg_cron/Render wake were not run. They need Brian's separate approval for live checks. |

## 1. HTTP and RPC permission isolation (`http_policy.py`, `archive47.py`)

- Exact matrix: `bfo_research_worker` can execute only
  `claim_research_job`, `claim_research_job_by_id`, `record_research_evidence`,
  `record_research_supplement`, `archive_research_card`, `block_research_job`,
  `research_server_time`, `get_research_receipt`, `staging_selfcheck`,
  `scheduler_selfcheck`, `get_research_evidence`.
- `bfo_research_enqueuer` can execute only `enqueue_research_job` and
  `research_server_time`.
- `anon`, `authenticated`, `service_role`, `public`, and unknown roles have no
  RPC execute grant and no fallback path. A wrong role fails at the client
  policy boundary and at the gateway/HTTP boundary.
- `SupabaseArchive47` rejects bad roles and bad `apikey` values before any
  request. It sends `apikey: <SUPABASE_PUBLISHABLE_KEY>` and
  `Authorization: Bearer <restricted JWT>` only.
- Strict publishable key rule: only `sb_publishable_...` is accepted. A
  secret key, `service_role`, `anon`, `authenticated`, or minted restricted
  JWT in `apikey` is rejected. Note: 4.5 accepted a legacy anon JWT; 4.7 does
  not. Staging live checks will need the project `sb_publishable_...` key.
- Render worker exposes only `GET /health` and `POST /tick`. Wrong methods
  return 405 with `Allow`; unknown paths return 404. `/tick` requires a valid
  `X-Research42-Signature` HMAC-SHA256 over the exact body, a fresh `issued`
  timestamp (150 s), and a body length of 1-4096 bytes. `/health` contains no
  key, token, HMAC, receipt key, URL credential, or Authorization header.

## 2. Pre-freeze evidence integration (`prefreeze.py`, `worker47.py`)

- `commit_prospective_evidence()` runs as a separate intake step before
  `freeze_at`. It authenticates every source, checks `retrieved_at` and
  `published_at`, requires `pre_freeze=true`, and commits `VERIFIED` rows
  before the cutoff. Missing, late, future, post-freeze, or unauthenticated
  evidence raises a fail-closed error (`EVIDENCE_MISSING`, `EVIDENCE_LATE`,
  `EVIDENCE_POST_FREEZE`, `EVIDENCE_TIME_INVALID`, or a `SOURCE_*` code).
- `ResearchWorker47` performs live intake before freeze when prospective mode
  is on. During publication it uses `GuardedArchive47`, which refuses new
  evidence writes and accepts only a duplicate replay of rows already
  committed before freeze.
- `gate_card_evidence()` runs before `archive_card`. A card can seal only
  when it has pre-freeze verified authenticated evidence and no verified row
  is late/post-freeze. The DB trigger `guard47_card` enforces the same rule
  atomically.
- The Week 15 staging envelope (`week=15`, `staging_only=true`, slot prefix
  `u44stage-delivery-w15-`) keeps its explicit 4.6 segregation and cutoff
  `2026-12-16T16:00:00Z`. It is never usable by a production card.
- `migrations/007_research47_source_auth.sql` also adds worker-only
  `get_research_evidence(uuid)` so the worker gates cards on committed rows.

## 3. Source authentication (`source_auth.py`)

- Approved source manifest contains exact hosts and URL prefixes for
  nflverse-data GitHub releases, Open-Meteo Previous Runs, and official NFL
  team news hosts. `example.invalid` and any unlisted host or path is rejected.
- Publisher identity must match the manifest entry (`nflverse-data`,
  `Open-Meteo`, or `official NFL team site`).
- Manifest entries may pin `pinned_sha256` and `pinned_bytes`, require a
  content signature, and reference a pinned signing key. A custom manifest
  must be signed with a pinned key (`sign_manifest` /
  `verify_manifest_signature`); an unsigned or tampered manifest fails closed.
- Declared `sha256` and byte length must match the actual bytes. When
  `raw_text` is absent, actual `content_bytes` are required and verified, and
  the returned `source_auth` marks `binary_verified=true` /
  `raw_present=false`. Official team pages must keep `raw_text`.
- Migration 007 seeds the same manifest in the locked
  `bfo_research26.source_manifest` table and enforces these checks in
  `guard47_evidence()` / `guard47_card()`. The table is RLS-enabled with no
  API grants.

## 4. Worker and schema compatibility (`worker47.py`, `archive47.py`)

- Same environment names as 4.5: `RESEARCH45_WORKER_KEY`,
  `RESEARCH45_ENQUEUER_KEY`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_URL`,
  `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`,
  `RESEARCH44_STAGING_MODE`, `RESEARCH42_REHEARSAL_MODE`,
  `RESEARCH42_SCHEMA`, `RESEARCH42_RECEIPT_KEY_ID`, `RESEARCH42_LOCAL_DB`,
  and the poll/lease/job limits. `worker45.config_from_env()` is reused.
- `GET /health` fields and the HMAC `POST /tick` contract are compatible with
  4.5. The 5-minute pg_cron scheduler from unchanged migration 005 is not
  changed. Receipt signing and verification use the unchanged 4.5 code.
- Optional `RESEARCH47_PROSPECTIVE_MODE=1` forces prospective intake; default
  is on for non-staging production research and off for the segregated
  Week 15 staging service so the existing staging envelope keeps its 4.5/4.6
  behavior. Set it to `1` on staging only when you want prospective staging
  intake as well.
- `LocalArchive47` and `SupabaseArchive47` are additive adapters. The
  unchanged 4.5 worker runs on `LocalArchive47`, and `worker47` runs the
  unchanged 4.5 staging path and engine.

## 5. Migrations 007+ (additive only)

- Fresh `001-007`: all migrations apply; `006` is unchanged and applied once;
  `007` re-applies safely. Roles stay least privilege, no schema or table is
  exposed to an API role, append-only triggers block update/delete,
  `source_manifest` is locked and seeded, worker has 11 RPCs and enqueuer 2,
  broad roles have 0.
- Upgrade `001-006` with historical rows -> `007`: every historical row is
  byte-for-byte unchanged, receipts remain readable, append-only still holds,
  and new unauthenticated evidence is rejected. No new test rows remain after
  the rollback checks.
- Do not apply 007 to production. Apply only to the isolated staging archive
  project after separate approval.

## Run commands

```bash
cd research/unified-nfl-4.7
python3 -m unittest tests/test_http_permissions_47.py
python3 -m unittest tests/test_source_auth_47.py
python3 -m unittest tests/test_prefreeze_47.py
python3 -m unittest tests/test_http_permissions_47.py tests/test_source_auth_47.py \
  tests/test_prefreeze_47.py tests/test_unified_nfl_4_7.py
(cd ../unified-nfl-4.2 && python3 -m unittest tests/test_unified_nfl_4_2.py)
(cd ../unified-nfl-4.4 && python3 -m unittest tests/test_unified_nfl_4_4.py)
(cd ../unified-nfl-4.5 && python3 -m unittest tests/test_unified_nfl_4_5.py)
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_46_compat_47.mjs
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_migrations_47.mjs
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_upgrade_006_to_007.mjs
```

`@electric-sql/pglite@0.6.3` lives in a scratch directory, not this repo.

## Still needing Brian / unresolved

- Live staging is **NO-GO**. Do not deploy, apply migration 007 to staging,
  mint or use JWTs, or call Render/Supabase without Brian's separate approval.
- Live tests still needed later: restricted JWT acceptance through PostgREST
  for worker/enqueuer, migration 007 apply and idempotent re-apply on the
  staging archive, end-to-end publication with pre-freeze intake, and the
  5-minute pg_cron -> Render `/tick` wake with real `/health` and `/tick`.
- Confirm the staging project has an `sb_publishable_...` key for
  `SUPABASE_PUBLISHABLE_KEY`; 4.7 intentionally rejects a legacy anon JWT in
  `apikey`.
