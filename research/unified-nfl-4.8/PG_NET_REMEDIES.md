# Supported Supabase `pg_net` remedies (Research 4.8)

Research only. **NO BET.** Status: **live staging NO-GO** — this branch has not
applied or changed anything on the live staging project.

## Platform facts (Supabase official documentation, reviewed 2026-12-19)

Hosted Supabase installs `pg_net` as `supabase_admin`. The `postgres` role is
not a superuser and is not a member of `supabase_admin`. `net` and its
functions/tables carry broad `PUBLIC`/API-role grants whose grantor is
`supabase_admin`.

Supabase's documented position is that per-project revocation of those
grants is not supported:

- `postgres` cannot revoke privileges granted by `supabase_admin`.
- The SQL Editor runs as `postgres` and hides or does not apply privilege
  warnings.
- Revoking `PUBLIC` table grants on `net` breaks `pg_net` itself and
  `pg_cron` jobs that call `net.http_post`.
- There is no supported self-service path to change `net` ownership or those
  default grants.

Newer platform builds (upstream migration
`20261106000000_pg_net_grants_as_postgres.sql`, merged upstream 2026-12-15)
make `postgres` the grantor for API roles on new projects, but existing
projects must not be assumed converted.

## Supported remedy chosen for 4.8

A design that depends on revoking `supabase_admin` grants is unsupported and
unsafe. The review candidate `readiness/008_structural_candidate.sql`
therefore removes all section 8 scheduler and global `pg_net` changes:

1. **Leaves `net`, `pg_net`, its platform grants and every other pg_cron job
   untouched.** No `REVOKE` on schema `net`, no `ALTER DEFAULT PRIVILEGES` on
   `net`, no wrapper ownership transfer, no new wrapper and no
   `cron.schedule`/`cron.unschedule`.
2. Adds no scheduler wrapper or pg_net function. The existing
   `bfo_research26-worker-tick` job and all other schedulers remain exactly as
   they are.
3. Keeps the `net` schema unexposed through the Data API (the archive schema
   and role grants remain least privilege). API/research roles have no direct
   table access and no `net` grants from the archive migration.

The obsolete `owner_remedy_verified` readiness gate is replaced by the
supported `pgnet_isolation_verified` requirement: prove no `net` ACL change
rather than assume an unsupported owner remedy exists.

The separate review-only candidate
`readiness/009_research48_signer_wake_candidate.sql` later adds only one
isolated signer wake job and its locked wrapper for the bounded dry run after
separate approval. It also makes no `net` ACL change and does not modify the
existing research tick or the seven schedulers.

The original `migrations/008_research48_bindings_pgnet.sql` is retained as the
unsafe baseline only; it includes the global ACL and wrapper changes and must
not be applied. Both review candidates were not applied live. If
`pg_net` is genuinely unused on a project, dropping it is a platform
console/extension decision, not something this branch does. On staging it is
used by the scheduler.

## Read-only verification (safe for staging)

- `tools/pgnet_permissions_diagnose.sql`: lists the `net` owner/ACL/effective
  privileges, exact ACL grantors (`supabase_admin`), and every `cron.job`
  row. Read-only.
- `tools/pgnet_posture_check.sql`: checks the actual supported posture — the
  existing migration 005 wrapper `bfo_research26.scheduler_wake_worker()` is
  no-arg, `SECURITY DEFINER`, and has zero effective API/PUBLIC `EXECUTE`;
  `bfo_research26-worker-tick` routes to that exact wrapper while every other
  cron job keeps its id/schedule/command. The 4.8 review candidate adds no
  wrapper, so this script does not look for a 4.8 `scheduler48_*` function.
  Read-only; if anything differs, report NO-GO and do not re-apply migration
  008 or run broad `net` revokes.

The former `tools/pgnet_lockdown_admin.sql` is unsafe and not part of this
candidate: running broad `REVOKE`s on `net` as `postgres` is unsupported on
Supabase and breaks `pg_net`/`pg_cron`. Do not run it.

## What remains for live staging (needs Brian's approval)

1. Review and explicitly approve the structural candidate
   `readiness/008_structural_candidate.sql`; do not apply the original baseline
   `migrations/008_research48_bindings_pgnet.sql`.
2. After separate approval, apply the candidate as `postgres` in the isolated
   staging project; it leaves `supabase_admin` `net` grants untouched.
3. Run both read-only SQL files above and record the output. Confirm all
   existing scheduler rows (including the existing
   `bfo_research26-worker-tick` job id/command) are unchanged. Do not re-apply
   original migration 008 or a new scheduler from these checks.
4. LIVE_STAGING_ACCEPTANCE.md records the full approval-gated procedure.
