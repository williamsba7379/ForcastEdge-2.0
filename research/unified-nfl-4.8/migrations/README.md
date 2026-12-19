# Research 4.8 migrations

## 008_research48_bindings_pgnet.sql

Additive only. Apply after 007 in local/staging. Does not alter 001-007,
historical archive rows or existing columns. Re-applying 008 is safe
(`create table if not exists`, `create or replace`, trigger replace,
idempotent RPCs).

Objects added in `bfo_research26`:

- `research48_attestation_keys` — verifier HMAC keys, RLS locked, no API or
  worker direct table grants.
- `prefreeze_inputs` — immutable raw text or binary bytes, content SHA-256,
  source/publisher, prediction-input binding, signed attestation and metadata.
  Append-only triggers block update/delete. Trigger verifies timestamp before
  cutoff, content digest/byte length, URL/publisher against locked
  `source_manifest`, HMAC signature in DB, and rejects forged
  `source_auth.binary_verified` / `raw_present` flags.
- `prefreeze_bundles` — sealed full bundle; trigger checks bundle hash,
  complete coverage of persisted inputs, recomputed input-key/evidence-set/
  prediction-input hashes and append-only guard.
- `publication_bindings` — one row per archived card with card/bundle/
  evidence-set/input-key/prediction-input hashes. Created by an after-insert
  trigger on `archive_cards`; append-only.
- `guard48_*` functions/triggers — evidence/card/bundle/binding guards and
  append-only guards. No API execute grants.
- Worker-only RPCs: `record_research_input`, `seal_research_bundle`,
  `get_research_bundle`, `get_research_binding`. Total worker RPC grants: 15.
  Enqueuer remains at 2. anon/authenticated/service_role have zero archive
  RPC execute grants and zero table access.
- `scheduler48_pgnet_post()` — no-argument SECURITY DEFINER wrapper owned by
  the `pg_net` extension owner when possible, with pinned URL/HMAC and fixed
  headers. Callers cannot pass a URL or headers. Cron
  `bfo_research26-worker-tick` is rescheduled to
  `select bfo_research26.scheduler48_pgnet_post()`.
- `net` schema lockdown: revokes schema/table/sequence/function/default
  privileges from `public`, `anon`, `authenticated`, `service_role`,
  `bfo_research_worker`, `bfo_research_enqueuer`, `authenticator`.

## pg_net owner caveat (live staging must verify)

In PGlite the local stub owner is `postgres`, so the revokes and wrapper
ownership transfer succeed and are tested. In real Supabase, `pg_net` may be
owned by `supabase_admin`. If migration 008 runs as a role that is not the
extension owner/superuser:

- It cannot revoke `net` schema/table/sequence/function grants or
  `ALTER DEFAULT PRIVILEGES` owned by `supabase_admin`, and may not be able to
  transfer the wrapper owner.
- Migration 008 raises a `BFO_RESEARCH48_PGNET_OWNER_REQUIRED` warning naming
  the owner and still creates the structural 4.8 objects.
- `scheduler48_pgnet_post()` fails closed with
  `BFO_RESEARCH48_PGNET_OWNER_REQUIRED` while broad `net` EXECUTE grants
  remain, so no HTTP call is made with open grants.

Administrator steps:

1. Run `../tools/pgnet_permissions_diagnose.sql` read-only to list the actual
   `net` owners/ACLs/effective grants.
2. Run `../tools/pgnet_lockdown_admin.sql` as the `pg_net` extension owner
   (for example `supabase_admin`) or as a superuser. It revokes the grants,
   transfers `scheduler48_pgnet_post()` to the extension owner, grants execute
   back only to `postgres`/current admin, revokes all API/research roles and
   reschedules cron.
3. Re-run the diagnostic query and verify zero `USAGE`/`CREATE`/`EXECUTE` on
   `net` for `anon`, `authenticated`, `service_role`, `bfo_research_worker`,
   `bfo_research_enqueuer` and `authenticator`.

Live pg_net permissions are not claimed fixed by this branch.

## Local PGlite verification

```sh
cd research/unified-nfl-4.8
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_migrations_48.mjs
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_upgrade_006_to_008.mjs
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_46_compat_48.mjs
```

Local results: fresh 001-008 51/51 pass, upgrade 006->007->008 22/22 pass,
4.6 rollback compatibility 9/9 pass. Logs are in `../logs/`.
