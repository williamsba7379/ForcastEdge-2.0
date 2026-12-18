# Unified NFL Research 4.4 Certification - 2026-12-18

Research only. **NO BET.**

## Decision: NO-GO for December 23 live production use

Reason: the restricted staging Supabase, Render, and scheduler credentials are
not in the command environment. No live Supabase connection, live migration
application, live deadline/duplicate/receipt test, live Render `/tick` check,
or live unattended staging delivery ran. Local PostgreSQL-engine and LocalArchive
evidence cannot replace those checks.

## What actually ran

| Check | Environment | Result |
| --- | --- | --- |
| Migrations 001-003 on PostgreSQL engine | Local PGlite PostgreSQL 19 WASM, HMAC shim | 28/28 passed |
| Staging worker end to end with staging envelope | Local SQLite archive | Passed (unittest) |
| Production freeze rejection | Local | Passed (unittest) |
| Scheduler HMAC request signature | Local Node WebCrypto | Passed |
| Preflight env/auth probe | Command environment | Blocked: no Supabase/Render secrets |
| Live staging Supabase checks | Real staging | Not run - no credentials |
| Live Render deploy/health/tick | Real Render staging | Not run - no credentials |
| Cloudflare cron scheduler | Real Cloudflare | Not run - no credentials |

Evidence logs:
- `logs/verify_migrations_pglite.log`
- `logs/local_tests.log`
- `logs/scheduler_signature_test.log`
- `logs/live_staging_last.json`

## Go conditions

1. Save staging secrets in Freebuff Project Secrets: `SUPABASE_URL`,
   `SUPABASE_SERVICE_ROLE_KEY`, `RESEARCH42_RECEIPT_KEY`,
   `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF`, `RESEARCH42_WORKER_HMAC`,
   `RENDER_API_KEY`, `RENDER_STAGING_URL`, `CLOUDFLARE_API_TOKEN`,
   `CLOUDFLARE_ACCOUNT_ID`.
2. Set Vault secret `bfo_research26_receipt_key` (or restricted
   `runtime_config` fallback) and expose schema `bfo_research26` in PostgREST.
3. Run `python3 research/unified-nfl-4.4/live_staging.py run-all`; require
   `status: OK` with live Supabase, Render `/tick`, and delivery checks all true.
4. Deploy the free Render staging worker from `render.yaml` (auto-deploy off)
   and the free Cloudflare cron scheduler.
5. Confirm no production service or `main` was changed by these actions.

Until then, December 23 live use is **NO-GO**.
