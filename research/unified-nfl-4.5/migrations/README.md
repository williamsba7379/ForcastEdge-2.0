# bfo_research26 migrations (4.5 security hardening)

Research only. **NO BET.** Apply only to the isolated staging Supabase project
that holds the restricted `bfo_research26` archive. Never apply to production.
No migration changes official Model B, KILLA B, A/B/C/C-QB, Select 2.4,
Injury Intelligence 1.1, frozen picks, or NO BET state.

All migrations are additive and re-runnable. They never drop, truncate,
rewrite, or delete historical archive rows.

## Apply order

**Atomic apply required:** files 001-005 must be applied in one transaction.
`live_staging.py apply-migrations` builds one `BEGIN; ... COMMIT;` script for
the whole set (via `build_atomic_migration_sql()`), so the `service_role`
grant in 001/002 is revoked by 004 before any state is committed. Any error
rolls back all five files. Do not apply them as separate transactions: that
leaves a window where `service_role` has access. Inside the atomic script,
migration 003's standalone `BEGIN;`/`ROLLBACK;` is removed and its smoke block
runs in a savepoint that is rolled back immediately. After commit, the harness
runs a read-only query and requires `service_role`, `anon`, and
`authenticated` to have no schema, table, or function access to
`bfo_research26`.

1. `001_bfo_research26_schema.sql` (from 4.4, unchanged)
   - Ensures pgcrypto and creates `bfo_research26.hmac_sha256_hex`.
   - Creates tables `jobs`, `evidence`, `archive_cards`, `archive_receipts`,
     `supplements`, `audit_events`, `runtime_config` with
     `if not exists`.
   - Adds append-only triggers, unique constraints, hash checks, and RLS.
2. `002_bfo_research26_functions.sql` (from 4.4, unchanged)
   - Creates or replaces the security-definer RPCs with fixed `search_path`.
   - `003` and `004` adjust the final grant state.
3. `003_bfo_research26_smoke_test.sql` (from 4.4, unchanged)
   - Read-only self-check plus a rolled-back smoke test. Run the whole file in
     one transaction block.
4. `004_bfo_research26_restricted_roles.sql` (new in 4.5)
   - Creates `bfo_research_worker` and `bfo_research_enqueuer`
     (`NOLOGIN NOINHERIT`) and grants role membership to `authenticator` when
     it exists (PostgREST role switching).
   - Revokes all schema, table, sequence, and function privileges from
     `public`, `anon`, `authenticated`, and `service_role`.
   - Grants the worker only: `claim_research_job`,
     `claim_research_job_by_id`, `record_research_evidence`,
     `record_research_supplement`, `archive_research_card`,
     `block_research_job`, `research_server_time`, `get_research_receipt`,
     `staging_selfcheck` (plus `scheduler_selfcheck` from 005).
   - Grants the enqueuer only: `enqueue_research_job` and
     `research_server_time`.
   - Replaces `staging_selfcheck()` with version `4.5`, which reports the new
     role privileges and proves `service_role` has no schema usage.
5. `005_bfo_research26_scheduler_pg_cron.sql` (new in 4.5)
   - Requires the free Supabase `pg_cron` and `pg_net` extensions.
   - Creates `scheduler_config` (RLS enabled, no API grants) and private
     helpers `scheduler_value`, `scheduler_wake_worker`.
   - Schedules `bfo_research26-worker-tick` every 5 minutes (`*/5 * * * *`).
   - `scheduler_wake_worker` builds `{"issued": <epoch>, "nonce": "<uuid>"}`,
     signs the exact body text with HMAC-SHA256 using the worker HMAC key, and
     calls `net.http_post` on the worker `/tick` URL with
     `X-Research42-Signature`.
   - Adds read-only `scheduler_selfcheck()` granted only to the worker role.

## Receipt key sources (checked in order)

1. Vault secret `bfo_research26_receipt_key`.
2. `bfo_research26.runtime_config` row `name = 'receipt_key'` (staging SQL
   editor only).
3. Custom database setting `app.bfo_research26_receipt_key`.

Keys shorter than 32 characters are rejected. `RECEIPT_KEY_MISSING` is raised
if no source has a valid key.

## Scheduler settings (checked in order)

1. Vault secrets `bfo_research26_worker_tick_url` and
   `bfo_research26_worker_hmac`.
2. `bfo_research26.scheduler_config` rows `worker_tick_url` and
   `worker_hmac` (staging SQL editor only).
3. Custom database settings `app.bfo_research26_worker_tick_url` and
   `app.bfo_research26_worker_hmac`.

The URL must be `https://`. The HMAC key must be at least 32 characters and
must equal `RESEARCH42_WORKER_HMAC` on the worker. Missing or invalid values
fail closed and make no HTTP request.

## Required PostgREST setting

Add `bfo_research26` to the staging project exposed PostgREST schemas. Do not
expose it to a public client. All archive calls go through the restricted
roles above. The worker uses a JWT with role `bfo_research_worker`; the
enqueuer uses a JWT with role `bfo_research_enqueuer`. Send that restricted
JWT only in `Authorization: Bearer`. Put the project public key
(`SUPABASE_PUBLISHABLE_KEY`, `sb_publishable_...` or legacy anon JWT) in
`apikey`; never put a restricted JWT or `sb_secret_...` key there. See
`../README.md`.

## Compatibility proof

- `tools/verify_migrations_45.mjs`: fresh PostgreSQL engine (PGlite 19 WASM
  with local HMAC and pg_cron/pg_net stubs), all 001-005 checks.
- `tools/verify_atomic_apply_45.mjs`: proves naive file-by-file apply leaves a
  `service_role` window, the atomic 001-005 transaction commits with all three
  broad roles revoked and 003 smoke rows rolled back, and an injected failure
  before 004 leaves no schema or roles.
- `tools/verify_migration_compat_42_to_45.mjs`: builds the old 4.2 archive,
  inserts historical rows through old 4.2 RPCs, applies 4.5 migrations
  001-005, re-applies 001/004/005, and proves every historical row is
  byte-for-byte unchanged. Both are local evidence, not live Supabase.

## Rollback

Migrations are isolated to schema `bfo_research26` and roles
`bfo_research_worker` / `bfo_research_enqueuer`. Drop only that schema and
roles in the isolated staging project after exporting any research records
needed. Never run a rollback against production.
