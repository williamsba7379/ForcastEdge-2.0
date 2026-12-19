# Research 4.8 certification (local only)

Branch: `research/unified-nfl-4.8`. Parent 4.7 commit:
`fa6d6b696db7cc113fd88aa83d412c6a4013cd1d`. Main unchanged:
`ab9a1ac6a290c6b44d64010fd1a248b733ad1153`.

No paid services, no production deployment, no production writes, no live
Supabase/Render calls, no live migration apply, no secrets printed. Preserved
4.2/4.4/4.5/4.6/4.7 files and migrations are unchanged (checked by
`tests/test_unified_nfl_4_8.py` and git diff against the parent commit).

## GO/NO-GO by requirement

| Area | Local result | Live staging |
| --- | --- | --- |
| Archive replay after freeze | **GO (local)** — replay of pre-freeze evidence is idempotent at/after freeze; new evidence is rejected; 6/6 archive replay tests pass and PGlite flow passes. | **NO-GO** — not run against live staging archive. |
| Immutable pre-freeze inputs + restart + lease recovery + duplicate prevention | **GO (local)** — 3/3 Week 16 lifecycle tests pass with synthetic clock, fresh worker/archive restart, expired-lease recovery, persisted-only publication, zero duplicate card/evidence rows; PGlite append-only/coverage checks pass. | **NO-GO** — migration 008 not applied live and no live Week 16 run allowed. |
| Verifiable source attestations | **GO (local)** — 9/9 forged-test suite passes; PGlite verifies digest, HMAC, manifest, coverage, card and publication bindings; forged source_auth/binary_verified/digest/swap/missing item rejected. | **NO-GO** — verifier key not provisioned live; live key separation must be configured by admin. |
| pg_net permission isolation | **GO (local PGlite only)** — 008 revocation and no-arg SECURITY DEFINER pinned wrapper verified; fresh 51/51, upgrade 22/22, compatibility 9/9. | **NO-GO** — live `net` grants/owners not yet inspected. Run `tools/pgnet_permissions_diagnose.sql`; if `pg_net` is owned by `supabase_admin`, run migration 008 as owner/superuser or run `tools/pgnet_lockdown_admin.sql` as that owner. Until locked, wrapper fails closed (`BFO_RESEARCH48_PGNET_OWNER_REQUIRED`). |
| Render deployment diagnosis | **NO-GO (blocked)** — no `RENDER_API_KEY` in project secrets; no live Render API call; cause not determined beyond repository-visible config risks. | **NO-GO** — Brian must save `RENDER_API_KEY` in Settings -> Project settings -> Secrets (not in chat) or paste the non-secret deploy event text. |
| Overall live staging | — | **NO-GO.** Keep live staging NO-GO unless Brian separately approves live checks. |

## Local test commands and counts

Run from `research/unified-nfl-4.8` unless noted:

| Command | Result | Log |
| --- | --- | --- |
| `python3 -m unittest tests/test_archive_replay_48.py tests/test_attestations_48.py tests/test_week16_lifecycle_48.py tests/test_unified_nfl_4_8.py -v` | 24/24 OK | `logs/local_tests_48.log` |
| `python3 -m unittest tests/test_week16_lifecycle_48.py -v` | 3/3 OK | `logs/week16_lifecycle_48.log` |
| `python3 -m unittest tests/test_attestations_48.py -v` | 9/9 OK | `logs/forged_evidence_matrix_48.log` |
| `python3 -m unittest tests/test_archive_replay_48.py -v` | 6/6 OK | `logs/archive_replay_48.log` |
| `python3 -m unittest tests/test_unified_nfl_4_8.py -v` | 6/6 OK | `logs/policy_tests_48.log` |
| `(cd ../unified-nfl-4.2 && python3 -m unittest tests/test_unified_nfl_4_2.py -v)` | 34/34 OK | `logs/regression_42_tests.log` |
| `(cd ../unified-nfl-4.4 && python3 -m unittest tests/test_unified_nfl_4_4.py -v)` | 5/5 OK | `logs/regression_44_tests.log` |
| `(cd ../unified-nfl-4.5 && python3 -m unittest tests/test_unified_nfl_4_5.py -v)` | 34/34 OK | `logs/regression_45_tests.log` |
| `(cd ../unified-nfl-4.7 && python3 -m unittest tests/test_http_permissions_47.py tests/test_source_auth_47.py tests/test_prefreeze_47.py tests/test_unified_nfl_4_7.py -v)` | 40/40 OK | `logs/regression_47_tests.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_migrations_48.mjs` | 51/51 checks pass | `logs/verify_migrations_48.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_upgrade_006_to_008.mjs` | 22/22 checks pass | `logs/verify_upgrade_006_to_008.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_46_compat_48.mjs` | 9/9 checks pass | `logs/verify_46_compat_48.log` |

PGlite checks cover: fresh 001-008, 008 re-apply safety, upgrade
001-006 -> 007 -> 008, 4.6 rollback regression, least-privilege worker (15
RPCs) and enqueuer (2 RPCs) grants, zero anon/authenticated/service_role
archive execute grants, no direct table access, RLS on all 4.8 tables, no
schema exposure, guard46/47/48 preservation, pg_net schema/function/table
lockdown for broad/research roles, pinned no-arg wrapper, cron routing,
append-only triggers, historical archive rows byte-for-byte unchanged, forged
attestation rejection, valid attested Week 16 flow, publication binding, and
zero leftover test rows.

## Live limitations and administrator steps

- Migration 007 (not applied live) and migration 008 must be applied by Brian
  under a separate approved live change; this branch applied neither.
- Real Supabase `pg_net` may be owned by `supabase_admin`. A non-owner role
  cannot revoke `net` schema/table/sequence/function grants or alter default
  privileges owned by `supabase_admin`, and may not be able to transfer the
  wrapper owner. Migration 008 catches that, warns with
  `BFO_RESEARCH48_PGNET_OWNER_REQUIRED`, creates the structural objects, and
  fails closed in `scheduler48_pgnet_post()` while broad grants remain. Admin
  must run `tools/pgnet_permissions_diagnose.sql`, then
  `tools/pgnet_lockdown_admin.sql` as the extension owner/superuser.
- Attestation verifier key provisioning and key custody in live staging are
  not done. The signing key must remain only in the trusted server-side
  attestor/worker; it must not be exposed to API callers or the browser. The
  test key in this repo is synthetic and test-only.
- Render staging service `srv-dcikenqvcj2c7385cbe0` diagnosis is blocked on
  `RENDER_API_KEY`. See `RENDER_DIAGNOSIS.md`.
