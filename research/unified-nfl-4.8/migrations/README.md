# Research 4.8 migrations

No migration here was applied to live Supabase/staging. No live change is
authorized by this branch.

## Review candidate: `../readiness/008_structural_candidate.sql`

Use only this structural candidate for review. It removes all section 8
scheduler/global `pg_net` changes from the original baseline:

- No `cron.schedule`/`cron.unschedule`, no scheduler wrapper replacement and no
  global `net` schema/function revocations.
- Adds restricted roles `bfo_research_intake` and `bfo_research_publisher`;
  legacy `bfo_research_worker` keeps only publication RPCs.
- Adds canonical v2 document/slate/engine/manifest binding columns, canonical
  document hash recomputation, full-slate coverage against the job schedule,
  exact card game ID equality against the signed bundle slate, document
  attestation verification, complete evidence/input coverage, publication
  binding storage and split-role RPC grants.
- Apply over 001-007 only after review/approval. Re-applying is safe and
  preserves all existing scheduler rows exactly.

Local PGlite verification (43/43 checks pass, including card game ID versus signed slate exact equality and same-count substitution rejection):

```sh
cd research/unified-nfl-4.8
PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_structural_candidate_48.mjs
```

Log: `../logs/verify_structural_candidate_48.log`.

## Unsafe baseline retained for comparison: `008_research48_bindings_pgnet.sql`

This original 008 remains unchanged in `migrations/` as the unsafe baseline.
It contains the section 8 global `pg_net` ACL revokes and unconditional
research cron wrapper replacement, which are not approved. Do not apply it or
wire the candidate into `migrations/` without separate review/approval.

Original baseline local PGlite checks still pass against that retained file:

- `verify_migrations_48.mjs`: fresh 001-008, 51/51 pass.
- `verify_upgrade_006_to_008.mjs`: upgrade 006 -> 007 -> 008, 22/22 pass.
- `verify_46_compat_48.mjs`: 4.6 guard/rollback compatibility, 9/9 pass.

## Live limitation

Live Supabase staging has 007 and 008 objects absent and `net`/`pg_net` owned
by `supabase_admin`. Live staging remains **NO-GO**. See
`../LIVE_STAGING_ACCEPTANCE.md`, `../PG_NET_REMEDIES.md` and
`../KEY_CUSTODY.md`.
