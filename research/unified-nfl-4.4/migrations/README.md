# bfo_research26 migrations (4.4 repaired)

Research only. **NO BET.** Apply only to the isolated staging Supabase project
that holds the restricted `bfo_research26` archive. Never apply to production.
No migration changes official Model B, KILLA B, A/B/C/C-QB, frozen picks, or
NO BET state.

## Apply order

1. `001_bfo_research26_schema.sql`
   - Enables `pgcrypto` if it is not already installed. If the project restricts
     `CREATE EXTENSION`, the migration still works when pgcrypto already exists
     in any schema.
   - Resolves the real `hmac(bytea, bytea, text)` schema (`extensions`, `public`,
     etc.) and creates `bfo_research26.hmac_sha256_hex(text, text)`.
   - Creates tables `jobs`, `evidence`, `archive_cards`, `archive_receipts`,
     `supplements`, `audit_events`, and the restricted `runtime_config` table.
   - Enables RLS on every table and revokes all direct table access from
     `public`, `anon`, `authenticated`, and `service_role`.
   - Adds append-only mutation triggers, unique duplicate constraints, SHA-256
     checks, and deadline window checks.
2. `002_bfo_research26_functions.sql`
   - Creates or replaces the security-definer RPCs with fixed `search_path`:
     `enqueue_research_job`, `claim_research_job`,
     `claim_research_job_by_id`, `record_research_evidence`,
     `record_research_supplement`, `archive_research_card`,
     `block_research_job`, `research_server_time`, `get_research_receipt`,
     `staging_selfcheck`.
   - Adds private helpers `receipt_key_value()` and `hmac_sha256_hex()` that are
     never granted to API roles.
   - `archive_research_card` locks the job row, reads `clock_timestamp()` inside
     the sealing transaction, rejects early/late/exact-deadline seals, returns
     the original receipt with `duplicate: true` on an identical retry, rejects
     conflicting retries, and signs with HMAC-SHA256.
3. `003_bfo_research26_smoke_test.sql`
   - Runs `staging_selfcheck()` plus read-only grant/RLS inspection queries.
   - Runs a rolled-back smoke test using `claim_research_job_by_id`, including
     an idempotent receipt replay. Run the whole file in one transaction block;
     do not split its `begin; ... rollback;` across separate API calls.

## Receipt key sources (checked in order)

1. Vault secret `bfo_research26_receipt_key` in `vault.decrypted_secrets`.
2. `bfo_research26.runtime_config` row `name = 'receipt_key'` in the staging
   SQL editor only.
3. Custom database setting `app.bfo_research26_receipt_key`.

Keys shorter than 32 characters are rejected. `RECEIPT_KEY_MISSING` is raised
if no source has a valid key. The preferred source is Vault.

## Required PostgREST setting

Add `bfo_research26` to the staging project exposed PostgREST schemas. Do not
expose it to a public client. All archive calls go through `service_role` RPCs.

## Compatibility fixes in 4.4

- No hardcoded `extensions.hmac(...)` call; uses schema-resolved wrapper.
- Vault optional fallback for staging projects without Vault.
- `block_research_job` null-worker authorization fix.
- Identical receipt retry returns `duplicate: true`.
- New targeted staging claim, stored receipt lookup, and read-only self-check.

## Local PostgreSQL-engine check

`tools/verify_migrations_pglite.mjs` runs the three migrations on PGlite
(PostgreSQL 19 WASM) with a local HMAC-SHA256 shim because PGlite has no
pgcrypto build. Result: 28/28 checks passed. This is local evidence, not a
live Supabase check. It uses `@electric-sql/pglite@0.6.3` in a scratch
directory, not in this repo.

## Rollback

Migrations are isolated to schema `bfo_research26`. Drop only that schema in
the isolated staging project after exporting any research records needed.
Never run a rollback against production.
