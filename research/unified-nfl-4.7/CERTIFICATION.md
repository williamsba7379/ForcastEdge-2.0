# Unified NFL Research 4.7 - Certification Status

Status: **LOCAL GO, LIVE STAGING NO-GO.**

Research only. **NO BET.** No live Supabase, Render, or GitHub secret was used.
No production deployment, production write, paid service, `main` change, force
push, or production workflow change was made. Existing 4.5 and 4.6 files and
migrations (including 006) are unchanged. Official predictions, frozen
predictions, archives, NO BET, Select 2.4, Injury Intelligence 1.1, Model B,
A/B/C/C-QB, and KILLA B are unchanged.

## Local evidence

| Check | Command | Result | Log |
| --- | --- | --- | --- |
| 4.7 unit + integration | `python3 -m unittest tests/test_http_permissions_47.py tests/test_source_auth_47.py tests/test_prefreeze_47.py tests/test_unified_nfl_4_7.py` | 40/40 OK | `logs/local_tests_47.log` |
| HTTP permission matrix | `python3 -m unittest tests/test_http_permissions_47.py` | 12/12 OK | `logs/http_permission_matrix_47.log` |
| Source authentication | `python3 -m unittest tests/test_source_auth_47.py` | 11/11 OK | `logs/source_authentication_47.log` |
| Pre-freeze evidence | `python3 -m unittest tests/test_prefreeze_47.py` | 6/6 OK | `logs/prefreeze_evidence_47.log` |
| 4.2 regression | `(cd ../unified-nfl-4.2 && python3 -m unittest tests/test_unified_nfl_4_2.py)` | 34/34 OK | `logs/regression_42_tests.log` |
| 4.4 regression | `(cd ../unified-nfl-4.4 && python3 -m unittest tests/test_unified_nfl_4_4.py)` | 5/5 OK | `logs/regression_44_tests.log` |
| 4.5 regression | `(cd ../unified-nfl-4.5 && python3 -m unittest tests/test_unified_nfl_4_5.py)` | 34/34 OK | `logs/regression_45_tests.log` |
| 4.6 guards + rollback | `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_46_compat_47.mjs` | 6/6 OK | `logs/verify_46_compat_47.log` |
| Fresh PGlite 001-007 | `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_migrations_47.mjs` | 36/36 OK | `logs/verify_migrations_47.log` |
| PGlite upgrade 001-006 -> 007 | `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_upgrade_006_to_007.mjs` | 18/18 OK | `logs/verify_upgrade_006_to_007.log` |

These are local PGlite and unit/integration checks only. They do not prove
live staging behavior.

## Gate status

- **HTTP permission isolation: GO (local).** Exact worker/enqueuer RPC
  matrices, wrong-role rejection, no broad-role fallback, only `GET /health`
  and signed `POST /tick`, `/health` leak check, wrong-method/path rejection.
- **Pre-freeze evidence integration: GO (local).** Separate intake before
  `freeze_at`; before-cutoff accept, after-cutoff reject, late evidence
  reject, missing evidence reject, card gate reject; Week 15 staging envelope
  segregated.
- **Source authentication: GO (local).** Approved host + URL prefix manifest,
  publisher identity, signed manifest and content signature chain, pinned
  digest/length, binary byte verification, official raw text required,
  `example.invalid` rejected in Python and SQL.
- **Worker compatibility: GO (local).** Same Render env names, `GET /health`,
  HMAC `POST /tick`, 5-minute pg_cron, receipt behavior; unchanged 4.5 worker
  and staging path pass on 4.7 adapters; 4.6 guards and rollback pass;
  historical archive unchanged after 007.
- **Publishable-key header: GO (local).** `apikey` is only
  `SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_...`); restricted JWT only in
  `Authorization: Bearer`; secret, service_role, anon, authenticated, and
  restricted JWT values rejected in `apikey`.
- **Overall live staging: NO-GO.** Live JWT auth through PostgREST,
  migration 007 on staging, end-to-end publication, and pg_cron/Render wake
  still need live tests after separate approval.

## Open items for live staging (do not run without approval)

1. Confirm `SUPABASE_PUBLISHABLE_KEY` is the staging `sb_publishable_...` key.
   4.7 rejects a legacy anon JWT in `apikey` by design.
2. Apply migration 007 additively to staging and confirm idempotent re-apply.
3. Verify restricted worker/enqueuer JWT acceptance and wrong-role rejection
   against live PostgREST.
4. Run pre-freeze intake and end-to-end publication in the isolated staging
   archive; check no production state changed.
5. Confirm pg_cron every 5 minutes wakes Render `/tick`, `/health` leaks no
   secrets, and a valid HMAC tick processes the job.

No live check has been run. Live staging remains **NO-GO**.
