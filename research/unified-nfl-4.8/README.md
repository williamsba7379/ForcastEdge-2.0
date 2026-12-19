# ForecastEdge Unified NFL Research 4.8

Research only. **NO BET.** Staging/research archive work only. No production
deployment, no production writes, no live Supabase/Render calls, and no paid
services are part of this change.

Branch: `research/unified-nfl-4.8` (created from 4.7 commit
`fa6d6b696db7cc113fd88aa83d412c6a4013cd1d`). Main stays unchanged at
`ab9a1ac6a290c6b44d64010fd1a248b733ad1153`.

## What 4.8 adds

All new code is under `research/unified-nfl-4.8/`. Unchanged 4.2, 4.4, 4.5,
4.6 and 4.7 code and migrations are reused through `sys.path` and were not
edited. Official models, Model B, A/B/C/C-QB, Select 2.4, Injury Intelligence
1.1, KILLA B, frozen predictions, historical archives, NO BET and existing
services keep their existing behavior.

- `attestation.py`: canonical attestation message, HMAC-SHA256 signing,
  verification, content digest checks, input-key/evidence-set/prediction-input
  hash helpers.
- `prefreeze48.py`: prospective pre-freeze intake. Persists every raw text or
  binary input, its signed attestation and the complete sealed bundle before
  `freeze_at`; verifies complete coverage and builds the card binding fields.
- `archive48.py`: `LocalArchive48`, `SupabaseArchive48` and
  `GuardedArchive48`. Replays evidence already committed before freeze
  idempotently at and after freeze, rejects new evidence at/after freeze,
  records the publication binding, and refuses cards without complete
  persisted coverage.
- `worker48.py`: 4.7-compatible worker with persisted-only publication after
  freeze. Works after a fresh worker restart and after an expired lease is
  reclaimed by another worker. It never acquires live evidence at/after freeze
  and blocks forged intake before any evidence/card row is written.
- `http_policy48.py`: 4.8 HTTP route and worker-only RPC policy. The worker
  RPC set is exactly 15 functions; the enqueuer retains exactly 2. The four
  new RPCs (`record_research_input`, `seal_research_bundle`,
  `get_research_bundle`, `get_research_binding`) are worker-only.
- `migrations/008_research48_bindings_pgnet.sql`: additive migration 008.
  Adds locked `research48_attestation_keys`, append-only `prefreeze_inputs`,
  `prefreeze_bundles`, `publication_bindings`, DB-side attestation/digest/
  coverage/card-binding guards, worker RPCs, pg_net grant revocation and the
  no-argument pinned `scheduler48_pgnet_post()` wrapper. It does not modify
  001-007 or historical rows.
- `tools/pgnet_permissions_diagnose.sql`: read-only query listing `net`
  schema, function and table owners, raw ACLs and effective privileges for
  broad and research roles.
- `tools/pgnet_lockdown_admin.sql`: administrator helper for the case where
  the `pg_net` extension is owned by another role such as `supabase_admin`.
- `tools/pglite_*`, `tools/verify_*`: local PGlite (PostgreSQL WASM) checks
  for fresh 001-008, upgrade 001-006 -> 007 -> 008 and 4.6 rollback
  compatibility.
- `tests/`: 24 local Python tests covering archive replay after freeze,
  forged evidence rejection, Week 16 lifecycle, restart, lease recovery,
  duplicate prevention, HTTP/RPC policy and unchanged-file checks.
- `Dockerfile`, `render.yaml`, `RENDER_DIAGNOSIS.md`: non-secret Render
  staging config and the Render diagnosis blocker. Nothing is deployed.

## Blocker closure evidence

1. **Archive replay after freeze**: `archive48.GuardedArchive48.record_evidence`
   returns `duplicate: true` for identical evidence already committed before
   freeze at/after freeze, and rejects any new or changed evidence with
   `EVIDENCE_POST_FREEZE`/`EVIDENCE_GATE_FAILED`. Covered by
   `tests/test_archive_replay_48.py` and the PGlite flow.
2. **Immutable pre-freeze inputs and restart**: raw text, binary bytes,
   attestation and all input hashes are stored in `prefreeze_inputs` plus the
   sealed `prefreeze_bundles` row before cutoff. Post-freeze publication loads
   only that bundle. `tests/test_week16_lifecycle_48.py` covers before cutoff
   intake, at-cutoff rejection, after-freeze publication from a fresh worker
   and archive object, expired-lease recovery, and duplicate publish/evidence
   prevention.
3. **Verifiable attestations**: flags supplied by a caller in
   `metadata.source_auth`/`binary_verified` are not trusted. Migration 008
   recomputes the content SHA-256/byte length, checks URL host/prefix and
   publisher against `source_manifest`, recomputes the canonical message and
   HMAC-SHA256 using a key in locked `research48_attestation_keys` (no API
   grants), checks complete input/evidence coverage, and rejects mismatched
   card/bundle/publication bindings. `tests/test_attestations_48.py` and the
   PGlite forged-evidence matrix cover forged `source_auth`, forged
   `binary_verified`, tampered digest, swapped evidence, missing coverage and
   mismatched prediction/card binding. The production signing key must stay
   server-side in the trusted worker/attestor service; API callers, browser
   clients and the archive RPC roles must never receive it. Local tests inject
   a synthetic test-only key.
4. **pg_net isolation**: migration 008 revokes schema/table/sequence/function/
   default privileges on `net` from `public`, `anon`, `authenticated`,
   `service_role`, `bfo_research_worker`, `bfo_research_enqueuer` and
   `authenticator`, and routes cron through no-argument SECURITY DEFINER
   `scheduler48_pgnet_post()` with a pinned URL/HMAC and fixed headers. The
   PGlite checks prove the SQL behavior locally. **Live staging is not
   verified and must be checked separately.** If the real `pg_net` extension
   is owned by `supabase_admin` and migration 008 runs as a non-owner such as
   `postgres`, PostgreSQL will not allow that role to revoke `net` schema,
   table, sequence or function grants or `ALTER DEFAULT PRIVILEGES` owned by
   `supabase_admin`, nor transfer the wrapper owner. Migration 008 emits
   `BFO_RESEARCH48_PGNET_OWNER_REQUIRED` naming the owner, creates the
   structural objects, and the wrapper raises fail-closed while broad grants
   remain. The administrator must run `tools/pgnet_permissions_diagnose.sql`
   for the exact live inventory and `tools/pgnet_lockdown_admin.sql` as the
   `pg_net` owner/superuser to revoke the grants, transfer wrapper ownership
   and reschedule cron.
5. **Render diagnosis**: no `RENDER_API_KEY` is present in this environment
   (only `GH_PUSH_TOKEN` is set), so no live Render API call was made and no
   deployment event was read. `RENDER_DIAGNOSIS.md` records the exact blocker,
   the one thing Brian must provide, and repository-visible failure causes
   (missing 4.7 Dockerfile/blueprint if the service was repointed, health
   check `/health`, required non-secret env names, public `sb_publishable_*`
   key requirement, short/missing receipt or HMAC keys, live acquisition and
   cache directory requirements).

## Local verification logs

All logs are under `logs/`:

- `local_tests_48.log` — full 4.8 suite, 24 tests OK.
- `week16_lifecycle_48.log` — full Week 16 lifecycle, 3 tests OK.
- `forged_evidence_matrix_48.log` — forged rejection matrix, 9 tests OK.
- `archive_replay_48.log` — replay after freeze, 6 tests OK.
- `policy_tests_48.log` — HTTP/RPC/Render/preservation checks, 6 tests OK.
- `regression_42_tests.log` — 4.2 suite, 34 tests OK.
- `regression_44_tests.log` — 4.4 suite, 5 tests OK.
- `regression_45_tests.log` — 4.5 suite, 34 tests OK.
- `regression_47_tests.log` — 4.7 suite, 40 tests OK.
- `verify_migrations_48.log` — PGlite fresh 001-008, 51/51 checks pass.
- `verify_upgrade_006_to_008.log` — PGlite upgrade 006->007->008, 22/22 pass.
- `verify_46_compat_48.log` — PGlite 4.6 guard/rollback compatibility, 9/9 pass.

See `CERTIFICATION.md` and `verification.json` for GO/NO-GO status.
