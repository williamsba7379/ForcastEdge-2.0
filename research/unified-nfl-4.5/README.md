# Unified NFL Research 4.5 - Security Hardening

Research only. **NO BET.** Branch `research/unified-nfl-4.5` is based on
Unified NFL Research 4.4 commit `1d93553109ea24bfe8a1349fcfacb66ff874d4e8`.
The 4.2 and 4.4 packages are unchanged. No production deployment, production
write, paid service, `main` change, force push, or production workflow change
was made. Official Model B, KILLA B, A/B/C/C-QB, Select 2.4, Injury
Intelligence 1.1, frozen predictions, and NO BET records are unchanged.

## Live vs local status

- **Ran locally on a real PostgreSQL engine (PGlite 19 WASM + local HMAC and
  pg_cron/pg_net stubs):** migrations 001-005 apply, restricted-role grants
  block the broad paths, the pg_cron wake call is signed correctly, and old
  4.2 archive rows are byte-for-byte unchanged. The atomic apply transaction
  (001-005 together) leaves service_role, anon, and authenticated with no
  access and rolls back completely on failure. Not live Supabase. Logs:
  `logs/verify_migrations_45.log` (47/47),
  `logs/verify_atomic_apply_45.log` (14/14),
  `logs/verify_migration_compat_42_to_45.log` (21/21).
- **Ran locally (Python unit tests):** 4.5 suite 34/34, 4.4 regression 5/5,
  4.2 regression 34/34. Logs: `logs/local_tests_45.log`,
  `logs/regression_44_tests.log`, `logs/regression_42_tests.log`.
- **Blocked live work:** staging Supabase connection, real migration apply,
  JWT role acceptance through PostgREST, historical archive check on staging,
  pg_cron/pg_net live wake, Render `/health` and `/tick`, and unattended live
  delivery. Preflight log: `logs/live_staging_last.json` (`status: BLOCKED`).

## 1. Restricted research-only authentication

4.4 used `service_role` for the worker. 4.5 removes that broad path:

- Migration `004_bfo_research26_restricted_roles.sql` creates two dedicated
  `NOLOGIN NOINHERIT` Postgres roles and lets PostgREST's `authenticator`
  switch to them:
  - `bfo_research_worker`: EXECUTE on claim, claim-by-id, evidence,
    supplement, archive card, block job, server time, get receipt,
    `staging_selfcheck`, `scheduler_selfcheck`. No enqueue. No direct table,
    sequence, or helper-function access.
  - `bfo_research_enqueuer`: EXECUTE on `enqueue_research_job` and
    `research_server_time` only. No claim or table access.
- 004 revokes every privilege on schema `bfo_research26`, its tables,
  sequences, and functions from `public`, `anon`, `authenticated`, and
  `service_role`. Existing 001/002 files are additive and re-runnable; 004
  finishes the least-privilege state.
- The worker uses a restricted JWT in `RESEARCH45_WORKER_KEY`. The client
  `supabase_archive.py` rejects `service_role`, `anon`, `authenticated`,
  `postgres`, Supabase `sb_secret_...` / `sb_publishable_...` keys, and any
  JWT whose `role` claim is not the expected restricted role.
- The enqueuer uses a separate JWT in `RESEARCH45_ENQUEUER_KEY`. The live
  harness needs both. The worker never holds the enqueuer token.
- Requests send `apikey: <SUPABASE_PUBLISHABLE_KEY>` and
  `Authorization: Bearer <restricted JWT>`. The PostgREST gateway accepts only
  the project public key (`sb_publishable_...` or a legacy anon JWT) in
  `apikey`; a minted restricted JWT there is rejected. The client rejects
  `sb_secret_...`, `service_role` and other non-anon JWTs, and any value equal
  to `RESEARCH45_WORKER_KEY` or `RESEARCH45_ENQUEUER_KEY` as the publishable
  key. Preflight validates authentication through
  `POST /rest/v1/rpc/research_server_time` with the worker JWT, not through
  `GET /rest/v1/`.

### Exact setup steps (staging Supabase only)

1. Apply migrations 001-005 to the isolated staging project. `live_staging.py
   apply-migrations` runs the whole set as one PostgreSQL transaction so
   `service_role`, `anon`, and `authenticated` are never left with an
   intermediate committed grant from 001/002. Migration 004 creates the two
   roles and removes broad-role access; the harness then runs a read-only
   check that proves all three broad roles have no schema, table, or function
   access.
2. Keep `bfo_research26` in the staging project exposed PostgREST schemas.
   Never expose it to a public client.
3. Mint the two tokens with the staging project JWT secret (Project Settings
   -> API / JWT keys). The helper prints only the token, never the secret:

   ```bash
   export SUPABASE_JWT_SECRET='<staging project JWT secret>'
   python3 tools/mint_research_jwt.py bfo_research_worker
   python3 tools/mint_research_jwt.py bfo_research_enqueuer
   unset SUPABASE_JWT_SECRET
   ```

   If the project uses asymmetric JWT signing keys instead of the legacy JWT
   secret, sign an equivalent JWT with the private key and the same `role`
   claim. The database grants do not change.

   **iPhone method (free, offline, file-based, no secret shown):** install the
   free `a-Shell` app from the App Store. Download the helper once:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/williamsba7379/ForcastEdge-2.0/research/unified-nfl-4.5/research/unified-nfl-4.5/tools/mint_research_jwt_iphone.py -o mint.py
   ```

   The helper is noninteractive and uses files only. It does not use
   `pbpaste`, `pbcopy`, Python `subprocess`, prompts, or the network. It reads
   the secret from `--secret-file` and writes that role's 30-day token to
   `--token-file` with owner-only permissions. It prints no secret or token.

   Create three shortcuts in the free Apple Shortcuts app on iPhone:

   - `Save Secret to a-Shell`: `Get Clipboard` then `Save File`. Use the
     clipboard as the file, turn off `Ask Where to Save`, choose
     `On My iPhone > a-Shell`, set Subpath to `secret.txt`, and turn on
     `Overwrite If File Exists`.
   - `Copy Token to Clipboard`: a-Shell `Get File` with file name `token.txt`,
     then `Get Text from Input`, then `Copy to Clipboard`. Turn on `Local Only`.
   - `Clear Token Clipboard`: `Text` with the word `cleared`, then
     `Copy to Clipboard`.

   Test with dummy text before the real secret. In a-Shell:

   ```bash
   echo unit-test-only-dummy-secret-000000000000 > secret.txt
   python3 mint.py bfo_research_worker --secret-file secret.txt --token-file "$SHORTCUTS/token.txt"
   wc -c "$SHORTCUTS/token.txt"
   rm -f secret.txt "$SHORTCUTS/token.txt"
   ```

   The helper must print no secret and no token. `wc -c` must print a
   token-sized number, not `0`. To test the shortcuts too, copy the dummy text
   from a note, run `Save Secret to a-Shell`, check `wc -c secret.txt`, run the
   helper, run `Copy Token to Clipboard`, paste into a harmless note, then run
   `Clear Token Clipboard`.

   For each role, copy the legacy JWT secret with the Copy button on the
   Supabase dashboard JWT Keys > Legacy JWT Secret page
   (`/settings/jwt/legacy`). Run `Save Secret to a-Shell`, then
   `Clear Token Clipboard`. In a-Shell run:

   ```bash
   chmod 600 secret.txt
   python3 mint.py bfo_research_worker --secret-file secret.txt --token-file "$SHORTCUTS/token.txt" && rm -f secret.txt
   ```

   If the helper fails, run `rm -f secret.txt` before retrying. Run
   `Copy Token to Clipboard` and paste the token only into Freebuff Secrets
   (`RESEARCH45_WORKER_KEY`) and Render staging, or only into Freebuff Secrets
   (`RESEARCH45_ENQUEUER_KEY`) for the enqueuer. Then run
   `Clear Token Clipboard` and `rm -f "$SHORTCUTS/token.txt"`. Repeat with
   `bfo_research_enqueuer`. Confirm `secret.txt` and `token.txt` are gone after
   each role. Do not rotate or revoke signing keys.
4. Save the tokens in Freebuff Settings -> Project settings -> Secrets as
   `RESEARCH45_WORKER_KEY` and `RESEARCH45_ENQUEUER_KEY`. Also set
   `SUPABASE_PUBLISHABLE_KEY` to the staging project public key
   (`sb_publishable_...` or the legacy anon JWT from Project Settings -> API
   keys). It is public, not a secret, but must be set in the command
   environment and on Render. Put `SUPABASE_PUBLISHABLE_KEY` and only
   `RESEARCH45_WORKER_KEY` in the Render staging service. Never put the
   restricted JWTs in Git, logs, or chat.
5. Run `python3 live_staging.py verify-schema`. It proves the roles are
   least-privilege and `service_role` has no schema usage.

## 2. Migration compatibility with an existing archive

- 001 and 002 use `create schema/table if not exists`, `create or replace
  function`, and trigger/RLS/grant statements only. 004 and 005 add roles,
  grants, one new table (`scheduler_config`), new functions, and one cron
  job. No migration drops, truncates, deletes, or updates archive rows.
- 003 still runs inside a rolled-back transaction.
- `tools/verify_migration_compat_42_to_45.mjs` builds the old 4.2 schema,
  inserts a historical job, evidence, supplement, archive card, receipt, and
  audit rows through the old 4.2 RPCs, snapshots all rows, applies 4.5
  migrations 001-005, re-applies 001/004/005, and proves every historical row
  is byte-for-byte unchanged. It also proves the old receipt is still valid
  and readable and append-only triggers still block update/delete.

## 3. Independent scheduling with existing free infrastructure

Chosen option: **Supabase pg_cron + pg_net** in the existing staging Supabase
project. No new Cloudflare account, no paid service, and no GitHub scheduler.
The 4.4 Cloudflare scheduler files are not copied into 4.5.

- Migration `005_bfo_research26_scheduler_pg_cron.sql` creates the restricted
  `bfo_research26.scheduler_config` table, `scheduler_value()`,
  `scheduler_wake_worker()`, `scheduler_selfcheck()`, and a pg_cron job
  `bfo_research26-worker-tick` with schedule `*/5 * * * *`.
- Every 5 minutes pg_cron runs `scheduler_wake_worker()`. It builds the exact
  JSON body `{"issued": <db epoch>, "nonce": "<uuid>"}`, signs the body bytes
  with HMAC-SHA256 using the same `RESEARCH42_WORKER_HMAC` key as the worker,
  and calls `net.http_post` on the worker `/tick` URL with header
  `X-Research42-Signature`.
- Settings resolve from Vault first (`bfo_research26_worker_tick_url`,
  `bfo_research26_worker_hmac`), then `scheduler_config`, then custom database
  settings. Missing settings fail closed with no HTTP request. No RPC returns
  a secret value.
- Note: a free Render web service spins down when idle. The first wake after
  spin-down can hit a Render cold start; pg_cron retries every 5 minutes and
  the worker polls in-process once awake. Confirm this live before relying on
  it.

### Exact scheduler setup steps (staging Supabase only)

1. In the staging Supabase dashboard open Database -> Extensions and enable
   `pg_cron` and `pg_net` (both free).
2. Apply migration 005. It schedules the 5-minute job and fails closed if the
   extensions are missing.
3. In the staging SQL editor set the Vault secrets (never put values in Git):

   ```sql
   select vault.create_secret('<https-render-staging-url>/tick',
                              'bfo_research26_worker_tick_url');
   select vault.create_secret('<same >=32 char value as RESEARCH42_WORKER_HMAC>',
                              'bfo_research26_worker_hmac');
   ```

   Without Vault, insert the same two names into
   `bfo_research26.scheduler_config` from the SQL editor only.
4. Run `verify-schema` or `select bfo_research26.scheduler_selfcheck();` as the
   worker role. After 5 minutes check `net._http_response` for HTTP 200 and
   the worker log for a `/tick` run.

## Required environment variables

| Variable | Service | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Staging Supabase | API URL |
| `SUPABASE_PUBLISHABLE_KEY` | Staging Supabase + Render | Public project key (`sb_publishable_...` or legacy anon JWT) for the `apikey` header. Not a secret. Never set `sb_secret_...` or a restricted JWT here. |
| `RESEARCH45_WORKER_KEY` | Staging Supabase + Render | Restricted worker JWT (`bfo_research_worker`), sent only in `Authorization: Bearer` |
| `RESEARCH45_ENQUEUER_KEY` | Command environment only | Restricted enqueuer JWT (`bfo_research_enqueuer`), sent only in `Authorization: Bearer` |
| `RESEARCH42_RECEIPT_KEY` | Render + staging Vault | >=32 char receipt HMAC key |
| `RESEARCH42_WORKER_HMAC` | Render + staging Vault scheduler secret | >=32 char `/tick` HMAC key |
| `SUPABASE_ACCESS_TOKEN` + `SUPABASE_PROJECT_REF` (or `SUPABASE_DB_URL`) | Command environment | Apply migrations via Management API or direct PostgreSQL |
| `RENDER_STAGING_URL` | Command environment | Live `/health` and `/tick` check |
| `RENDER_API_KEY` | Command environment (optional) | Deploy Render staging service by API instead of dashboard |

`SUPABASE_SERVICE_ROLE_KEY` is no longer used by 4.5.

## Run commands

```bash
cd research/unified-nfl-4.5
python3 run_offline.py
python3 live_staging.py preflight
python3 live_staging.py apply-migrations  # one transaction for 001-005
python3 live_staging.py verify-schema
python3 live_staging.py contract-tests
python3 live_staging.py delivery
python3 live_staging.py run-all
```

Local PostgreSQL-engine checks need `@electric-sql/pglite@0.6.3` in a scratch
directory, not in this repo:

```bash
PGLITE_SCRATCH=/tmp/pglite-test MIGRATIONS_DIR=$PWD/migrations node tools/verify_migrations_45.mjs
PGLITE_SCRATCH=/tmp/pglite-test OLD_MIGRATIONS_DIR=$PWD/../unified-nfl-4.2/migrations \
  MIGRATIONS_DIR=$PWD/migrations node tools/verify_migration_compat_42_to_45.mjs
```

## Safety

- `RESEARCH44_STAGING_MODE=1` is only for the staging worker. Never set it on a
  production service.
- Live harness jobs use unique `u44stg-*` / `u44stage-delivery-*` slots and
  stay in the append-only staging archive.
- Migrations are isolated to schema `bfo_research26`. Never apply them to
  production.
- `main` is not touched by this package.
