# Unified NFL Research 4.5 Certification - 2026-12-18

Research only. **NO BET.** Branch `research/unified-nfl-4.5`, based on 4.4
commit `1d93553109ea24bfe8a1349fcfacb66ff874d4e8`.

## Decision: local hardening proven; live checks NOT RUN (NO-GO for live use until they pass)

The 4.5 code and migrations are complete and pushed. Local PostgreSQL-engine,
unit, and regression checks pass. No live staging Supabase, Render, or pg_cron
call ran because the required staging credentials are not in the command
environment. Local PGlite evidence uses a local HMAC shim and local
pg_cron/pg_net stubs; it is not Supabase.

## What actually ran

| Check | Environment | Result | Log |
| --- | --- | --- | --- |
| 4.5 unit suite (restricted JWT + publishable key headers, preflight RPC auth, iPhone clipboard JWT helper, atomic migration apply, migration safety, scheduler contract, staging worker, blocked preflight) | Local Python | 34/34 passed | `logs/local_tests_45.log` |
| 4.5 migrations 001-005 + role enforcement + scheduler signature | Local PGlite 19 WASM + local HMAC + local pg_cron/pg_net stubs | 47/47 passed | `logs/verify_migrations_45.log` |
| Atomic 001-005 apply ordering, broad-role revocation, 003 smoke rollback, failure rollback | Local PGlite 19 WASM + local stubs | 14/14 passed | `logs/verify_atomic_apply_45.log` |
| Old 4.2 archive with historical rows -> 4.5 migrations -> rows unchanged | Local PGlite 19 WASM + local stubs | 21/21 passed | `logs/verify_migration_compat_42_to_45.log` |
| 4.4 regression suite | Local Python | 5/5 passed | `logs/regression_44_tests.log` |
| 4.2 regression suite | Local Python | 34/34 passed | `logs/regression_42_tests.log` |
| Live staging preflight | Command environment | BLOCKED (no staging secrets) | `logs/live_staging_last.json` |
| Live Supabase migrations, PostgREST JWT roles, contract tests, delivery | Real staging | Not run | - |
| Live pg_cron + pg_net wake to Render `/tick` | Real staging | Not run | - |
| Live Render `/health` and `/tick` | Real staging | Not run | - |

### Atomic live migration apply (2026-12-18 update)

Migration 001/002 grants `service_role` access and migration 004 revokes it.
`live_staging.apply_migrations` now builds one atomic `BEGIN; ... COMMIT;`
script for 001-005 (single Management API request or one psycopg direct
transaction), removes 003's standalone transaction control inside the wrapper,
and runs the 003 smoke block in a rolled-back savepoint. After commit it runs
a read-only check that requires `service_role`, `anon`, and `authenticated` to
have no schema usage/create, table/sequence privilege, or function execute
access. `staging_selfcheck()` 4.5 now also reports `anon_schema_usage` and
`authenticated_schema_usage`. Live staging credentials were still absent at
this step, so no live Supabase or Render call was made.

### Restricted-JWT request headers (2026-12-18 update)

Supabase's gateway accepts only a project public key in the `apikey` header,
not a minted restricted JWT. `SupabaseArchive` and `live_staging.preflight`
now send `apikey: <SUPABASE_PUBLISHABLE_KEY>` (an `sb_publishable_...` key or
a legacy anon JWT) and `Authorization: Bearer <restricted worker/enqueuer
JWT>`. The client rejects `sb_secret_...`, `service_role` and non-anon JWTs,
and restricted JWT values, as the publishable key. Preflight now authenticates
through `POST /rest/v1/rpc/research_server_time` with the worker JWT instead of
`GET /rest/v1/`, so one successful RPC proves both the public gateway key and
the restricted JWT. `SUPABASE_PUBLISHABLE_KEY` is public, not a secret, but
must be added to Freebuff Project Secrets and the Render staging service.
Local tests and logs were updated; no live call was made.

### Proven locally

- Dedicated `bfo_research_worker` and `bfo_research_enqueuer` roles exist with
  exact least-privilege EXECUTE grants. `SET ROLE` tests show the worker cannot
  enqueue or read tables/helpers, the enqueuer cannot claim, and `service_role`
  has no schema usage or RPC access.
- The Python client and worker reject `service_role`, `anon`, `authenticated`,
  and Supabase secret keys. They send only the restricted JWT per RPC path.
- Migrations 001-005 apply to an archive that already contains old 4.2 rows.
  Every historical row is byte-for-byte unchanged, row counts match, the old
  receipt still verifies, and append-only triggers still block update/delete.
- Migration 005 schedules a 5-minute pg_cron job. The SQL-built request body
  and HMAC-SHA256 signature match Node HMAC over the exact body bytes. Missing
  URL/HMAC fails closed. Worker role can read `scheduler_selfcheck` but cannot
  trigger `scheduler_wake_worker`.
- Preservation pins for Model B, Select 2.4, Injury Intelligence 1.1, and
  protected production files still verify. All 4.2 and 4.4 suites pass.

### Still needs a live check

- Applying 001-005 on the real staging Supabase PostgreSQL, including pg_cron
  and pg_net extension availability.
- PostgREST accepting the minted restricted JWTs and switching to
  `bfo_research_worker` / `bfo_research_enqueuer` (authenticator membership,
  exposed schema, JWT signing key mode).
- Real staging historical archive: confirm existing rows and receipts before
  and after migration (read-only checks).
- Live database deadline/duplicate/receipt contract tests and unattended live
  delivery with the restricted worker JWT.
- Live pg_cron wake every 5 minutes -> `net._http_response` HTTP 200 -> signed
  Render `/tick` accepted, including Render free-tier cold start behavior.
- Render `/health` and `/tick` with the new `RESEARCH45_WORKER_KEY`.

## Split of remaining live work

### A. Tasks ChatGPT can do with its connected Supabase and Render accounts

1. **Confirm the isolated staging Supabase project** and apply migrations
   001-005 in order (SQL editor or Management API). Needs: Supabase account
   access to the staging project (SQL editor or personal access token with
   project access). Never the production project.
2. **Enable free extensions** `pg_cron` and `pg_net` in the staging project
   (Database -> Extensions). Needs: staging Supabase project access.
3. **Set staging Vault secrets** `bfo_research26_receipt_key`,
   `bfo_research26_worker_tick_url`, `bfo_research26_worker_hmac` in the
   staging SQL editor. Needs: staging Supabase SQL editor access.
4. **Verify exposed PostgREST schema** includes `bfo_research26` (API
   settings). Needs: staging Supabase project settings access.
5. **Create/verify the free Render staging web service** from `render.yaml`
   on branch `research/unified-nfl-4.5` (free plan, autoDeploy false). Set
   `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `RESEARCH45_WORKER_KEY`,
   `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`. Get the https URL. Needs: Render account access
   to the staging workspace. No paid resource.
6. **Mint restricted JWTs** with the staging project JWT secret (Project
   Settings -> JWT Keys -> Legacy JWT Secret at `/settings/jwt/legacy`). On
   iPhone, use the offline, noninteractive file helper
   `tools/mint_research_jwt_iphone.py` in the free `a-Shell` app one role at a
   time. Three free Apple Shortcuts bridge the iOS clipboard to files without
   `pbpaste` or `pbcopy`: `Save Secret to a-Shell` writes the copied legacy
   secret to `secret.txt` in a-Shell, `Copy Token to Clipboard` reads
   `$SHORTCUTS/token.txt` with a-Shell `Get File` and copies its text, and
   `Clear Token Clipboard` copies a harmless word. In a-Shell run
   `python3 mint.py bfo_research_worker --secret-file secret.txt --token-file "$SHORTCUTS/token.txt"`
   or the same command with `bfo_research_enqueuer`. Each run mints one 30-day
   token, writes it with owner-only permissions, prints no secret or token,
   and uses no clipboard command, prompt, or network call. Remove `secret.txt`
   after minting and `$SHORTCUTS/token.txt` after saving the token. Test with
   dummy text first. `tools/mint_research_jwt.py` works on a computer. Needs:
   Supabase project settings access that can read the legacy JWT secret. Do
   not rotate signing keys. If the connected account cannot read it, this
   moves to list B.
7. **Set Vault `bfo_research26_worker_tick_url`** to `<render-url>/tick` after
   step 5, then run `python3 live_staging.py run-all` and inspect logs.
   Needs: command-environment secrets saved (list B item 1) plus staging
   Supabase and Render access.
8. **Run live checks:** `verify-schema` (4.5, least privilege, service_role
   revoked, scheduler job active), `contract-tests`, `delivery`, Render
   `/health` and signed `/tick`, and after 5-10 minutes check
   `net._http_response` status 200 and worker log for the cron wake. Needs:
   same access as step 7.
9. **Confirm no production change:** main unchanged, no production workflow
   run, no production deployment, and historical staging rows unchanged.
   Needs: repository read and account read access.

### B. Tasks that need Brian's personal action

1. **Save command-environment secrets** in Freebuff Settings -> Project
   settings -> Secrets: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`,
   `SUPABASE_ACCESS_TOKEN` + `SUPABASE_PROJECT_REF` (or `SUPABASE_DB_URL`),
   `RESEARCH45_WORKER_KEY`, `RESEARCH45_ENQUEUER_KEY`,
   `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`, `RENDER_STAGING_URL`,
   optional `RENDER_API_KEY`. `SUPABASE_PUBLISHABLE_KEY` is the public project
   key (`sb_publishable_...` or legacy anon JWT), not a secret; never put a
   restricted JWT or `sb_secret_...` key there.
   Only the Freebuff account owner can write these project secrets.
2. **Mint or release the restricted JWTs** if the connected Supabase account
   cannot read the staging project JWT secret. Brian must open the staging
   Supabase project -> Project Settings -> API/JWT keys, run the mint helper
   locally, and put the two tokens into Freebuff Secrets / Render env. Only
   the project owner should handle the JWT secret.
3. **Confirm the exact staging Supabase project id and Render service** if the
   connected accounts contain more than one project/service. This prevents an
   accidental production write.
4. **Approve Render account/owner prompts** (for example GitHub/Blueprint
   authorization or free-plan verification) if Render asks the account owner.
   Needs Brian's Render login/2FA.
5. **Give explicit GO for the staging deploy and live checks**, and choose
   whether to rotate the old staging `service_role` key. No deploy happens
   without this approval.
