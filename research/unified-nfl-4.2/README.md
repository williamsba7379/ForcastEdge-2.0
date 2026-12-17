# Unified NFL Research Integration 4.2

Research only. **NO BET.** This package combines Injury Intelligence 1.1
(`18a013a3eac0b1cf87f32ccdebf817a5504e716c`) and Unified Research 4.0
(`d2a3e400a928c6cb05db85c8e2668021c55c1d4c`) into one restricted research
execution path. It does not deploy to production and uses no paid service.

## What it does

- Runs the exact calibrated engine (`research/bfo-engine-1.0`) and exact Select
  2.4 rule (`research/bfo-select-2.4/select.mjs`) unchanged.
- Uses the unchanged Unified 4.0 scenario guard (`research/unified-nfl-4.0/scenario.mjs`)
  through a small Node bridge, only for separate hypothetical QB scenarios.
- Uses the unchanged Injury Intelligence 1.1 triage as separate metadata; it
  adds zero points to the engine and never changes a card.
- Acquires free-source evidence:
  - official NFL team pages restricted to the official team domain catalog,
    with raw HTML SHA-256, byte count, embedded publication time, HTTPS and
    same-host redirect checks;
  - nflverse-data GitHub release files with SHA-256, size, and published
    digest verification;
  - Open-Meteo Previous Runs weather through the existing Wednesday feature
    builder;
  - committed authentic Week 15 staging evidence for the offline rehearsal.
- Publishes a deterministic research card through a gate that checks the
  freeze, evidence, completeness, archive receipt, and NO BET invariants.
- Runs one free Render Docker web service compatible with the existing free
  Render pattern: `0.0.0.0:$PORT`, `GET /health`, HMAC-signed `POST /tick`, plus
  an in-process polling loop while awake.
- Calls only security-definer RPCs in the restricted Supabase schema
  `bfo_research26`. It never reads or writes tables directly.
- Enforces the deadline with the database clock inside the sealing
  transaction (`clock_timestamp()`), rejects the exact deadline, protects
  duplicate jobs/cards/evidence, and returns HMAC-SHA256 authenticated receipts.

## Files

| File | Purpose |
| --- | --- |
| `worker.py` | Persistent worker, HTTP health/tick, job validation, gate and archive flow |
| `gate.py` | Research publication gate mirroring the preserved Select 3.0 checks |
| `evidence.py` | Official-page, nflverse manifest, weather, and committed evidence acquisition |
| `pins.py` | Runtime preservation pins for exact engine, Select 2.4, Unified 4.0, Injury 1.1, protected files |
| `archive_base.py` | Shared canonical JSON, receipt HMAC, card validation, errors |
| `local_archive.py` | SQLite transactional rehearsal archive (not production) |
| `supabase_archive.py` | Stdlib PostgREST RPC client for `bfo_research26` only |
| `scenario_bridge.mjs` | JSON stdin/stdout bridge to unchanged Unified 4.0 scenario guard |
| `rehearsal.py` | Unattended local staging rehearsal with injected rehearsal clock |
| `selftest_evidence.py` | Live free-source evidence self-test plus committed hash checks |
| `run_offline.py` | Runs the offline test suite |
| `tests/test_unified_nfl_4_2.py` | 34 offline tests covering pins, evidence, archive, gate, worker, migrations, locks |
| `migrations/001_bfo_research26_schema.sql` | Restricted schema, RLS, append-only triggers, uniqueness and checks |
| `migrations/002_bfo_research26_functions.sql` | Atomic enqueue/claim/evidence/supplement/archive/block RPCs and server time |
| `migrations/003_bfo_research26_smoke_test.sql` | Read-only access inspection and rolled-back smoke test |
| `migrations/README.md` | Migration order, Supabase/Render configuration, receipt format |
| `requirements.txt`, `requirements.lock` | Python 3.12 standard library only, no third-party packages |
| `package.json`, `package-lock.json` | Node.js >= 18 runtime pin, no third-party npm packages |
| `dependencies.json` | SHA-256 and byte manifest for source, preserved engine/selector, and locks |
| `Dockerfile` | Python 3.12 + Debian Node.js, non-root user, worker entry point |
| `render.yaml` | One free Render Docker web service, auto-deploy disabled, secrets as `sync: false` |
| `logs/` | Actual self-test, unit-test, rehearsal outputs and exit codes |

## Quick local checks

```bash
cd research/unified-nfl-4.2
python3 run_offline.py
python3 rehearsal.py
python3 selftest_evidence.py --nflverse-cache /path/to/authentic/cache
```

`rehearsal.py` uses committed Week 15 snapshots and a local SQLite archive with
a simulated `2026-12-16T16:10:00Z` clock. It is clearly labeled rehearsal only.
It performs no external network call and writes no production state. Its HTTP
checks use a loopback listener only.

## Supabase and Render setup (not executed here)

1. In the isolated Supabase project, apply `migrations/001` then `002` in the
   SQL editor (or migration runner). Add `bfo_research26` to the exposed
   PostgREST schemas. Do not use a production database.
2. Set the Vault secret `bfo_research26_receipt_key` to a random value with at
   least 32 characters. This signs receipts inside PostgreSQL.
3. Set Render secrets `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`,
   `RESEARCH42_RECEIPT_KEY` (same value as Vault), and `RESEARCH42_WORKER_HMAC`
   (at least 32 characters). Keep `RESEARCH42_SCHEMA=bfo_research26`.
4. Create a free Render Blueprint from `render.yaml` or configure one Docker
   web service from `Dockerfile` at the repository root. Auto-deploy is off.
   No paid worker, cron job, disk, or plan is requested.
5. Optionally run `migrations/003_bfo_research26_smoke_test.sql` in staging.
   Its mutation block rolls back.
6. Wake or trigger work with a signed `POST /tick`:
   body `{"issued": <unix seconds>, "nonce": "<unique>"}`, header
   `X-Research42-Signature: <hex HMAC-SHA256 of raw body using RESEARCH42_WORKER_HMAC>`.
   Requests more than 150 seconds from the server/database clock are rejected.

Free Render web services spin down after 15 idle minutes. The worker polls
while awake and the authenticated `/tick` endpoint can wake it. This package
does not create an external wake scheduler.

## Safety and limits

- No production deployment, no paid service, no production Supabase write.
- Migration SQL is statically checked offline. A live Postgres/Supabase server
  was not available here. The atomic behavior is exercised on local SQLite.
  A live Supabase staging run remains required before relying on receipt
  issuance in production.
- The Docker image was not built or deployed here.
- Official Model B, KILLA B, A/B/C/C-QB, frozen predictions, and NO BET remain
  unchanged.
