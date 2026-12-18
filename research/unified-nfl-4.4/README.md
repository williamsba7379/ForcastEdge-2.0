# Unified NFL Research 4.4 - Infrastructure Repair

Research only. **NO BET.** Branch `research/unified-nfl-4.4` is based on Unified
NFL Research 4.2 merge `337951f1e6d97a775442c48b29c9c4cb014c9811`.
No production deployment, production write, paid service, `main` change,
force push, or production workflow change was made. Official Model B, KILLA B,
A/B/C/C-QB, Select 2.4, Injury Intelligence 1.1, frozen predictions, and
NO BET records are unchanged.

## Live vs simulated status

- **Ran locally on a real PostgreSQL engine:** PGlite PostgreSQL 19 WASM ran
  migrations 001-003 with a local HMAC-SHA256 shim. This checked SQL syntax,
  triggers, RLS/grants, atomic deadline rejection, duplicate prevention, and
  receipt HMAC format. It is **not** Supabase and not a live staging check.
  Log: `logs/verify_migrations_pglite.log`.
- **Ran locally against the real staging harness:** `live_staging.py` preflight
  found the required secrets absent. It made no Supabase or Render call and
  wrote a blocked evidence log. Log: `logs/live_staging_last.json`.
- **Blocked live work:** Supabase connection/auth, real staging migration
  application, live database deadline/duplicate/receipt tests, live Render
  `/health` and `/tick`, and the unattended live staging delivery. The exact
  missing secrets are listed below and in the blocked evidence log.

## What 4.4 repairs

1. **pgcrypto schema dependency:** 4.2 called `extensions.hmac(...)` directly.
   A staging project that installs pgcrypto in another schema would fail.
   4.4 migration 001 resolves the real `hmac(bytea, bytea, text)` schema at
   migration time and creates `bfo_research26.hmac_sha256_hex(text, text)`.
2. **Receipt key source:** 4.2 required `vault.decrypted_secrets`. 4.4 uses
   Vault when present, then the restricted `bfo_research26.runtime_config`
   table (no API grants, RLS enabled), then the custom database setting
   `app.bfo_research26_receipt_key`. Secrets are never returned by RPCs.
3. **Targeted staging claim:** new `claim_research_job_by_id` RPC gives isolated
   staging checks their own job without depending on queue order. Production
   `claim_research_job` is unchanged.
4. **Staging verification RPCs:** `staging_selfcheck` reports table RLS,
   direct grants, RPC grants, key availability, pgcrypto schema, and DB time.
   `get_research_receipt` returns the stored receipt for verification.
5. **Idempotent replay parity:** `archive_research_card` returns the original
   receipt with `duplicate: true` for an identical retry.
6. **Block authorization fix:** `block_research_job` now uses `IS DISTINCT
   FROM`, closing a null-worker authorization hole.
7. **Staging delivery envelope:** the worker has an opt-in
   `RESEARCH44_STAGING_MODE=1` mode used only by staging. It runs the exact
   committed Week 15 evidence, exact calibrated engine, and exact Select 2.4,
   with a live database-clock archive envelope `[now-5s, now+30m)`. Production
   freeze windows and the production worker path are unchanged and still reject
   unapproved freezes.
8. **Independent wake scheduler:** `scheduler/cloudflare/` has a free Cloudflare
   Worker Cron Trigger (every 5 minutes) that signs `POST /tick` with
   `RESEARCH42_WORKER_HMAC`. It does not use the GitHub scheduler.
9. **Free Render staging blueprint:** `render.yaml` and `Dockerfile` define one
   free Docker web service on branch `research/unified-nfl-4.4`,
   `autoDeploy: false`, staging mode, secrets marked `sync: false`.
10. **Live staging harness:** `live_staging.py` checks env presence without
    printing values, probes Supabase auth, runs migrations through the Supabase
    Management API or optional psycopg, verifies schema/grant invariants, runs
    live deadline/duplicate/receipt tests, runs the unattended staging worker
    delivery, checks Render `/health` and signed `/tick`, and saves logs.

## Run commands

```bash
cd research/unified-nfl-4.4
python3 tests/test_unified_nfl_4_4.py
node scheduler/cloudflare/test_scheduler.mjs
python3 live_staging.py preflight
python3 live_staging.py apply-migrations
python3 live_staging.py verify-schema
python3 live_staging.py contract-tests
python3 live_staging.py delivery
python3 live_staging.py run-all
```

`live_staging.py` exits 2 with `BLOCKED` and writes `logs/live_staging_last.json`
when required secrets are absent. It never prints secret values.

## Required secrets and exact actions

All secrets must be saved in Freebuff **Settings -> Project settings -> Secrets**.

| Environment variable | Service | Why it is needed |
| --- | --- | --- |
| `SUPABASE_URL` | Restricted staging Supabase project | API URL for live RPC calls |
| `SUPABASE_SERVICE_ROLE_KEY` | Restricted staging Supabase project | service_role auth for `bfo_research26` RPCs |
| `RESEARCH42_RECEIPT_KEY` | Staging Supabase Vault or runtime config, and Render | >=32 char HMAC key; must equal Vault secret `bfo_research26_receipt_key` |
| `SUPABASE_ACCESS_TOKEN` and `SUPABASE_PROJECT_REF` | Supabase account | Apply migrations 001-003 through the Management API (or supply `SUPABASE_DB_URL` instead) |
| `RESEARCH42_WORKER_HMAC` | Render staging and Cloudflare scheduler | >=32 char key that signs `POST /tick` |
| `RENDER_API_KEY` | Render account | Deploy the free staging service if not created in the dashboard |
| `RENDER_STAGING_URL` | Render staging service | Live `/health` and `/tick` verification |
| `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` | Free Cloudflare account | Deploy the independent cron scheduler |

Do not use production Supabase, production Render services, or production
GitHub workflows. Apply migrations only to the isolated staging project.

## Supabase staging setup

1. Add `bfo_research26` to the staging project exposed PostgREST schemas.
2. Set Vault secret `bfo_research26_receipt_key` (>=32 random chars). If the
   project does not expose Vault, run in the staging SQL editor:
   `insert into bfo_research26.runtime_config(name, value) values ('receipt_key', '<secret>') on conflict (name) do update set value = excluded.value, updated_at = clock_timestamp();`
   Do not put the secret in Git or logs.
3. Apply `migrations/001`, then `002`, then `003`. See `migrations/README.md`.
4. Run `python3 live_staging.py run-all` with the secrets present.

## Render and scheduler setup

- Render: create a Blueprint from `render.yaml` on branch
  `research/unified-nfl-4.4` (free plan, auto-deploy off), or deploy via API
  only when `RENDER_API_KEY` is available. Set the four `sync: false` secrets.
- Scheduler: follow `scheduler/cloudflare/README.md`. It needs the same
  `RESEARCH42_WORKER_HMAC` and the live Render staging URL.

## Safety

- `RESEARCH44_STAGING_MODE=1` is only for the staging worker. Never set it on a
  production service.
- Live harness jobs use unique `u44stg-*` / `u44stage-delivery-*` slots and stay
  in the append-only staging archive.
- `main` is not touched by this package. It stays at the repository's current
  remote value; do not force update it.
