# Research 4.8 readiness certification (local only)

Branch: `research/unified-nfl-4.8-readiness`. Base commit:
`2cb371fe102f7c365d2dd2243072487bac516d7b`. Implementation base commit:
`e0cb0967a39b1588fa524ae6e97188f9cdb898cc`. Preserved commits:
`be67262621473ce9088928931c458284cb2595c8` and
`dbe725c999bdeb8c377c8d676852ce859d092cb9`. Main and 4.2-4.7 unchanged.

No paid services, no production deployment, no production writes, no live
Supabase/Render calls, no live migration apply and no secrets printed.
Preserved 4.2/4.4/4.5/4.6/4.7 files and migrations are unchanged (checked by
`tests/test_unified_nfl_4_8.py` and git diff against the 4.7 parent commit).

## GO/NO-GO by requirement

| Area | Local result | Live staging |
| --- | --- | --- |
| Separate evidence acquisition and signer custody | **GO (local)** - `IndependentSigner48` owns   `SigningKeyCustody`; file custody rejects symlinks, non-regular files and loose permissions; key must differ from receipt/tick/worker/intake/enqueuer publishable/wake-HMAC secrets; publication forbids wake HMAC too; no arbitrary document/digest signing API. 16/16 readiness repair tests pass. | **NO-GO** - no live signer service or key provisioned. |
| Independent source retrieval and injury attribution | **GO (local)** - strict HTTPS fetcher validates every redirect hop, loops, limits, credentials, host/path allowlist, HTTP status, size, retrieval time and `Last-Modified` publication time. Official pages require hidden script/style/noscript/template/svg content (including unclosed elements and quoted-attribute tags) to be discarded, then one short clause to link the claimed player to the injury status while attributing team alias and current game (week plus both game teams from the game ID). Attribution compares actual distinct named-player tokens (for example `Jalen Hurts` versus another named player), not the literal word `other` or token proximity alone; a different capitalized proper name between the claimed player and status rejects the record. The official 2026 season year must appear in visible article content, not only game IDs/metadata; missing or conflicting 4-digit season years fail closed. Same-sentence named other-player, named/team-only follow-on, previous-game, wrong-opponent, missing-game, mismatch, negation and hidden/unclosed script cases are rejected and excluded. Integration test uses a scripted transport only (no network). | **NO-GO** - no live independent fetch run. |
| Canonical prediction-document binding and full-slate coverage | **GO (local)** - canonical `bfo_research48.document.v1` hash matches pretty and canonical document JSON, changes on any edit;   signer and candidate DB validate full unique slate against job schedule, week, wrong-season game/game-ID/slate/meta metadata, kickoffs, engine revision, source manifest, input coverage and document attestation. Card game IDs must exactly equal signed slate IDs in Python and SQL; same-count substituted, missing, duplicate and extra games fail closed. | **NO-GO** - candidate migration not applied live. |
| Executable signer, free schedule and default acquisition path | **GO (local)** - `signer48.py --once`/poll loop claims only intake before freeze, stops at freeze/deadline, recovers persisted bundle after lease-expiry restart, and prints sanitized config errors. Free GitHub Actions workflow has separate signer/publication jobs with separate credentials and claims. Default-path test exercises real nflverse download, slate derivation, live snapshot builder and weather parsing with no injected builders. | **NO-GO** - live credentials, default-branch schedule enablement and default runs require separate approval. |
| Independent scheduler free of GitHub Actions delays | **LOCAL IMPLEMENTATION TESTED / LIVE BLOCKED** - no existing free scheduler can run the separate intake signer. Local files now implement the chosen separate existing-account Supabase pg_cron wake design: `signer_http48.py`, isolated free `render-signer.yaml`/`Dockerfile.signer`, and review-only `readiness/009_research48_signer_wake_candidate.sql`. HTTP tests cover signed raw-body HMAC/freshness, persistent nonce replay across restart/cold start, in-process and cross-instance single-flight locking, cold start/window/hard deadline behavior, sanitized routes/CLI errors and corrected Render usage bound of 93 minutes (1.55 hours) including 15-minute idle spin-down per wake. PGlite 009 checks prove all seven existing schedulers plus existing research tick remain exact, only one new bounded wake job is added and no `net` ACL changes. No signer service, job or credential is live; deployment requires explicit approval. | **NO-GO** - new free signer runtime, bounded pg_cron signer wake job and separate credentials require explicit approval before any deployment. |
| Separate intake/publication claim windows | **GO (local)** - `LocalArchive48` and both candidate DB claim RPCs enforce intake only before `freeze_at` and publication only at/after `freeze_at` and before `deadline_at`; active publication leases serialize, pre-freeze intake claims can be superseded at freeze, and expired leases recover after restart. Concurrent Python claims yield one winner. Both DB claim RPCs re-read `clock_timestamp()` after row locks; local lock-contention tests hold a write lock across freeze and deadline boundaries and verify no claim/attempt and correct expiry. PGlite static check requires clock revalidation after locks. | **NO-GO** - candidate migration not applied live. |
| Publication-only permissions | **GO (local)** - publisher RPC set is exact (12), intake exact (12), enqueuer 2; publication worker/archive reject signing, intake and enqueuer keys and intake RPCs; legacy worker is publication-only; PGlite verifies role grants and cross-role denials. | **NO-GO** - live roles and JWT provisioning not approved. |
| Structural migration candidate | **GO (local PGlite review candidate)** - applies over 001-007, re-applies safely, preserves all 8 existing scheduler rows and `net` snapshot exactly, adds no scheduler wrapper or section 8 ACL change; 57/57 checks pass including wrong-season game/meta rejection, same-count substituted card game ID rejection, separate claim windows with post-lock clock revalidation and lease recovery. Review candidate only; not wired into `migrations/`. | **NO-GO** - review and approval still required; original baseline 008 is unsafe and not applied. |
| Restart, lease recovery, deadline, duplicate and NO BET | **GO (local)** - 7/7 lifecycle tests: fresh publication-only worker after freeze, expired-lease recovery, executable signer entrypoint restart recovery and freeze boundary, duplicate prevention, pre-freeze IDLE, post-deadline expiry with NO BET, forged source rejected before writes. | **NO-GO** - no live Week 16 run allowed. |
| Render diagnosis | **GO (diagnosed)** - failure is `CONFIG: ARCHIVE_CONFIG`; direct names omit worker JWT, receipt key and worker HMAC; no new Render API key needed; no live call made. | **NO-GO** - config provisioning/deploy requires separate approval. |
| HTTP signer wake, persistent replay/concurrency and isolated Render blueprint | **GO (local)** - `signer_http48.py` tests pass signed HMAC/freshness/fixed action, persistent replay across cold start/restart, in-process and cross-instance locking, window/deadline and sanitized failure; `render-signer.yaml` is one separate free `autoDeploy: false` service using `Dockerfile.signer`. Render bound is 93 minutes / 1.55 hours for three wakes including idle spin-down. | **NO-GO** - not deployed; no Render API call made. |
| Bounded signer wake pg_cron candidate | **GO (local PGlite review candidate)** - `readiness/009_research48_signer_wake_candidate.sql` applies over 008 and re-applies safely, preserves seven existing schedulers plus existing research tick exactly, adds exactly one bounded `bfo_research48-signer-wake` job, makes no `net` ACL change, uses Vault-only URL/HMAC and fixed signed body, and fails closed outside window/missing HMAC; 19/19 checks pass. | **NO-GO** - review candidate only; not applied, scheduler not activated, credentials not created. |
| Supported pg_net isolation gate | **GO (local)** - obsolete `owner_remedy_verified` is replaced by `pgnet_isolation_verified`; tests require literal true and documents require no `net` ACL change instead of unsupported owner remedy. | **NO-GO** - live verification not run. |
| Overall live staging | - | **NO-GO.** |

## Local test commands and counts

Run from `research/unified-nfl-4.8`:

| Command | Result | Log |
| --- | --- | --- |
| `python3 -m unittest tests.test_archive_replay_48 tests.test_attestations_48 tests.test_week16_lifecycle_48 tests.test_acquisition_integration_48 tests.test_readiness_repairs_48 tests.test_signer_http_48 tests.test_unified_nfl_4_8 readiness.readiness_check -v` | 72/72 OK | `logs/local_tests_48.log` |
| `python3 -m unittest tests.test_signer_http_48 -v` | 8/8 OK | `logs/signer_http_48.log` |
| `python3 -m unittest tests.test_week16_lifecycle_48 -v` | 7/7 OK | `logs/week16_lifecycle_48.log` |
| `python3 -m unittest tests.test_acquisition_integration_48 -v` | 2/2 OK | `logs/acquisition_integration_48.log` |
| `python3 -m unittest tests.test_readiness_repairs_48 -v` | 16/16 OK | `logs/readiness_repairs_48.log` |
| `python3 -m unittest tests.test_attestations_48 -v` | 9/9 OK | `logs/forged_evidence_matrix_48.log` |
| `python3 -m unittest tests.test_archive_replay_48 -v` | 7/7 OK | `logs/archive_replay_48.log` |
| `python3 -m unittest tests.test_unified_nfl_4_8 -v` | 12/12 OK | `logs/policy_tests_48.log` |
| `python3 -m unittest readiness.readiness_check -v` | 11/11 OK | `logs/readiness_metadata_48.log` |
| `(cd ../unified-nfl-4.2 && python3 -m unittest tests/test_unified_nfl_4_2.py -v)` | 34/34 OK | `logs/regression_42_tests.log` |
| `(cd ../unified-nfl-4.4 && python3 -m unittest tests/test_unified_nfl_4_4.py -v)` | 5/5 OK | `logs/regression_44_tests.log` |
| `(cd ../unified-nfl-4.5 && python3 -m unittest tests/test_unified_nfl_4_5.py -v)` | 34/34 OK | `logs/regression_45_tests.log` |
| `(cd ../unified-nfl-4.7 && python3 -m unittest tests/test_http_permissions_47.py tests/test_source_auth_47.py tests/test_prefreeze_47.py tests/test_unified_nfl_4_7.py -v)` | 40/40 OK | `logs/regression_47_tests.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_migrations_48.mjs` | 51/51 checks pass | `logs/verify_migrations_48.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_upgrade_006_to_008.mjs` | 22/22 checks pass | `logs/verify_upgrade_006_to_008.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_46_compat_48.mjs` | 9/9 checks pass | `logs/verify_46_compat_48.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_structural_candidate_48.mjs` | 57/57 checks pass | `logs/verify_structural_candidate_48.log` |
| `PGLITE_SCRATCH=/tmp/pglite-test node tools/verify_signer_wake_candidate_48.mjs` | 19/19 checks pass | `logs/verify_signer_wake_candidate_48.log` |

PGlite is PostgreSQL WASM with local HMAC/pg_cron/pg_net stubs; no live
Supabase call is made. The structural candidate check proves existing
schedulers and net objects are unchanged and tests forged digest, changed
document, missing/extra slate, same-count substituted card game IDs (one and
two games), unverified/late official record, partial intake, duplicate
publication, duplicate seal, append-only inputs, publisher/intake role denials,
  wrong-season game/bundle metadata, separate claim windows, lease-expiry
  recovery and zero leftover rows.

## Live limitations and administrator steps

- Live staging remains **NO-GO**. Migration 007/008 and candidate application
  need separate approval; no live changes were made.
- Original baseline migration 008 includes global `pg_net` changes and a
  research cron wrapper replacement. Do not apply it. Use
  `readiness/008_structural_candidate.sql` only after review/approval; it does
  not replace existing schedulers or change `net`.
- Live signer key provisioning and independent signer service setup are not
  done. See `KEY_CUSTODY.md`.
- Render failure is `CONFIG: ARCHIVE_CONFIG` with direct names omitting
  `RESEARCH45_WORKER_KEY`, `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`;
  see `RENDER_DIAGNOSIS.md`. No new Render API key is needed.
- Independent scheduler live blocker: local implementation and tests exist
  (`signer_http48.py`, `render-signer.yaml`, `Dockerfile.signer`,
  `readiness/009_research48_signer_wake_candidate.sql`) for the chosen
  existing-account Supabase pg_cron wake design, but no existing free scheduler
  is deployed for the separate intake signer; see `SCHEDULER_BLOCKER.md`.
  `SCHEDULER_PLAN.md` records the exact approval gate (one new separate free
  Render signer service, one separate bounded Supabase pg_cron signer wake
  job/wrapper using the existing staging account and Vault
  `bfo_research48_signer_wake_url` / `bfo_research48_signer_wake_hmac`,
  separate credentials, and one 2026-12-23 UTC window). Nothing is deployed,
  no scheduler is activated, no credential is changed and live staging stays
  **NO-GO**.
