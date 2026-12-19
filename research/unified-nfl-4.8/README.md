# ForecastEdge Unified NFL Research 4.8 readiness

Research only. **NO BET.** Staging/research archive work only. No production
deployment, no live migration, no credential change, no production writes, no
live Supabase/Render calls and no paid services are part of this change.
Model B, KILLA B, frozen predictions, historical archives and NO BET remain
unchanged.

Branch: `research/unified-nfl-4.8-readiness` (base commit
`2cb371fe102f7c365d2dd2243072487bac516d7b`). Main and 4.2-4.7 are untouched.

## Readiness repairs in this branch

- `attestation.py`: length-prefixed canonical v2 attestations
  (`bfo_research48.attestation.v2`), canonical prediction-document hash
  (`bfo_research48.document.v1` over the exact canonical JSON text), slate hash
  (`bfo_research48.slate.v1`), prediction input hash
  (`bfo_research48.prediction_input.v2`), document attestation v1, signing-key
  custody (`SigningKeyCustody`) and publication-environment guards.
- `signer48.py`: separate independent acquisition/signer service owning the
  key. `StrictHttpsFetcher` fetches only allowlisted HTTPS URLs, revalidates
  every redirect hop, rejects loops/limits/credentials/non-HTTPS, and validates
  `Last-Modified` publication timestamps and retrieval time. Official team
  pages are also checked independently against visible HTML: hidden
  script/style/noscript/template/svg content (including unclosed elements and
  quoted-attribute tags) is removed, and one short clause must link the claimed
  player to the injury status while attributing team alias and current game
  (week plus both game teams, derived from the game ID). Attribution compares
  actual distinct named-player tokens (for example `Jalen Hurts` versus another
  named player) rather than the literal word `other` or token proximity alone;
  a different capitalized proper name between the claimed player and the status
  rejects the record. The official 2026 season year must appear in visible
  article content (not only game IDs/metadata), and a missing or different
  four-digit season year fails closed. Previous-week/other-game text, missing
  game context, mismatches and negations are also rejected. Mismatched records become `REJECTED_UNVERIFIED` with
  `content_verified: false` and are excluded from events and stored inputs.
  `IndependentSigner48` independently fetches all 17 nflverse files, derives the
  expected full slate, validates it against the job schedule, runs the snapshot
  builder, checks the snapshot file matches the exact document consumed, signs
  v2 inputs and the document attestation, and persists through the intake
  role. It has no API that accepts a caller-supplied document or digest.
- Executable signer and free schedule: `signer48.py --once` (or poll loop)
  builds the intake archive from environment configuration, claims with the
  intake role only, stops before writing at/after the freeze or deadline
  boundary, recovers a persisted bundle after lease expiry/restart, and prints
  sanitized `CONFIG: <CODE>` errors. `.github/workflows/research48-free-schedule.yml`
  provides a free GitHub-hosted schedule with separate signer (intake JWT +
  signer key) and publication (publisher JWT) jobs; scheduled workflows run
  only from the default branch and remain disabled for live staging pending
  approval. No paid service, deploy or live credential is used here.
- `prefreeze48.py`: commits immutable inputs/evidence before freeze, filters
  official records to verified pre-freeze content-verified items, seals
  canonical bundle v2 with document/slate/engine/manifest bindings, rejects
  changed/non-canonical documents, wrong-season metadata, missing inputs,
  tampered digests, late timestamps and incomplete coverage, and loads persisted bundles read-only for
  publication. The card gate requires the published card's game ID set to
  exactly equal the signed slate game IDs (same-count substitutions, missing,
  duplicate or extra games raise `CARD_SLATE_MISMATCH`).
- `archive48.py`: local/Supabase/publication guards. `LocalArchive48` enforces
  role RPCs and separate claim windows: intake only before `freeze_at`,
  publication only at/after `freeze_at` and before `deadline_at`; active leases
  serialize and expired leases are reclaimable. `SupabaseArchive48` accepts only intake or publisher roles (a
  legacy worker JWT is publication-only) and rejects enqueuer keys;
  `GuardedArchive48(publication_only=True)` rejects signing keys and intake
  roles and is read-only for evidence/inputs/bundles. Publication bindings
  store bundle, document, slate, evidence-set and prediction hashes.
- `worker48.py`: publication-only worker. It has no signing key, intake key or
  enqueuer key, reads the sealed bundle and persisted evidence, runs the
  unchanged engine on the persisted canonical document, and blocks
  errors/deadlines with NO BET. Startup failures print `CONFIG: <CODE>` and
  config names only, never values.
- `http_policy48.py`: split role/RPC matrices. Publisher has 12
  publication-only RPCs; intake has 12 intake/signing RPCs; enqueuer keeps 2;
  legacy `bfo_research_worker` is publication-only.
- `readiness/008_structural_candidate.sql`: review-only structural migration
  candidate over 001-007. It removes all section 8 scheduler/global `pg_net`
  ACL changes and adds split roles, canonical v2 guards with wrong-season
  game/game-ID/bundle-metadata rejection, full-slate and document-binding
  verification, exact card game ID versus signed bundle slate equality
  (`G48_CARD_SLATE_MISMATCH`), official content-verified markers,
  separate intake/publication claim windows in both database claim RPCs
  (`claim_research_job` and `claim_research_job_by_id`) with clock revalidation
  after row locks, and restricted RPC grants. It does not replace any existing scheduler. The
  original `migrations/008_research48_bindings_pgnet.sql` remains as the unsafe
  baseline and was not applied or approved.
- `SCHEDULER_BLOCKER.md`: finding 3 blocker. GitHub Actions is not independent of
  GitHub delays; the existing free pg_cron job and Cloudflare blueprint only
  wake the publication `/tick`; the single free Render service is
  publication-only. No available existing free scheduler can run the separate
  intake signer. Live staging remains **NO-GO**; no service, account,
  credential or production main change was made.
- `SCHEDULER_PLAN.md`: bounded, approval-gated plan for a one-window free
  independent signer wake scheduler using the existing Supabase pg_cron account
  and a new separate free Render signer service under the existing Render
  account. It compares the proposed Cloudflare wake Worker with a separate
  existing-account Supabase pg_cron signer wake job and chooses pg_cron because
  it has fewer dependencies with equal security and reliability. The comparison
  covers secure Vault `RESEARCH48_SIGNER_WAKE_HMAC` authentication with no
  signing key/intake JWT in pg_net, Render free 750 instance hours per month,
  about one-minute cold starts, 15-minute idle spin-down (93 minutes / 1.55
  hours conservative bound for three wakes) and deadline enforcement. Strictly using only
  currently deployed resources, no valid plan exists. The plan identifies the
  exact missing signer runtime and the explicit staging-only approval needed
  before any deployment, with separate credentials, no paid service, no
  production main change and no change to existing schedulers or publication.
  Nothing is deployed.
- `tools/pgnet_posture_check.sql`: read-only check of the actual existing
  migration 005 wrapper `scheduler_wake_worker()` and unchanged
  `bfo_research26-worker-tick` routing; it does not inspect the unsafe baseline
  008 `scheduler48_pgnet_post` and does not recommend re-applying 008.
- `signer_http48.py`, `render-signer.yaml`, `Dockerfile.signer`: local HTTP
  wake service and isolated free Render signer blueprint (not deployed). The
  service exposes sanitized `GET /health` and fixed-action-only `POST /wake`,
  verifies raw-body HMAC-SHA256 with freshness, uses atomic persistent
  file-backed nonce replay prevention across restarts/cold starts, enforces
  single-flight locking, approved UTC window and hard deadline, and reports a
  corrected Render bound of 93 minutes (1.55 hours) per dry-run window
  including 1-minute cold start, 15-minute run cap and 15-minute idle
  spin-down per wake. The blueprint is one new free service with
  `autoDeploy: false`, non-root Docker user and no publication/signing config
  sharing.
- `readiness/009_research48_signer_wake_candidate.sql`: review-only local
  pg_cron candidate (not applied live) adding only the bounded
  `bfo_research48-signer-wake` job and locked no-arg
  `scheduler_wake_signer()` wrapper. Vault values are
  `bfo_research48_signer_wake_url` and `bfo_research48_signer_wake_hmac`; the
  fixed signed body has only `action`, `issued` and `nonce`, with no signer
  key, intake JWT, service-role key or existing tick secret in pg_net. All
  seven existing schedulers, the existing research tick, publication service
  and `net` ACLs are preserved unchanged.
- `readiness/readiness_check.py`: adds fail-closed gates for supported pg_net
  isolation (`pgnet_isolation_verified`, replacing the obsolete
  `owner_remedy_verified`), independent scheduler, separate claim windows,
  card-slate equality, official attribution, season scope, hidden-script
  rejection and pg_net posture, and forbids `RESEARCH48_SIGNER_WAKE_HMAC` on
  the publication worker.
- `render.yaml`, `RENDER_DIAGNOSIS.md`: publication-only staging blueprint
  (no signer key, no live acquisition). Render failure is already diagnosed as
  `CONFIG: ARCHIVE_CONFIG`; the direct configuration names omit
  `RESEARCH45_WORKER_KEY`, `RESEARCH42_RECEIPT_KEY` and
  `RESEARCH42_WORKER_HMAC`. No Render API key is requested or needed for that
  diagnosis. Nothing is deployed.

## Local verification and logs

All logs are under `logs/`:

- `local_tests_48.log` - full 4.8 Python suite plus signer HTTP and readiness
  metadata tests, 72 tests OK.
- `signer_http_48.log` - signed wake authentication/freshness, persistent
  nonce replay across restart/cold start, in-process and cross-instance
  single-flight concurrency, approved window/hard deadlines, actual HTTP
  routes, sanitized responses/CLI failure, isolated Render blueprint and
  93-minute Render usage bound including idle spin-down, 8 tests OK.
- `week16_lifecycle_48.log` - lifecycle, restart, lease recovery, duplicate,
  deadline, forged-source, role and executable signer entrypoint tests,
  7 tests OK.
- `acquisition_integration_48.log` - independent signer intake to fresh
  publication-only worker plus actual default nflverse download, slate
  derivation and live snapshot builder path without injected builders, 2 tests
  OK (19 inputs, pretty snapshot file equals canonical document hash, late
  official excluded, no live network).
- `readiness_repairs_48.log` - key custody, publication env, strict redirects,
  canonical pretty/canonical hashing, full-slate, wrong-season game/ID/meta AND
  official article content season validation, late input, changed-file,
  official content distinct named-player and game attribution (same-sentence
  named other player, named/team-only follow-on, previous week, wrong opponent,
  missing game, hidden and unclosed scripts) and claim-window/concurrent/
  restart/lock-contention clock revalidation tests across freeze and deadline,
  16 tests OK.
- `forged_evidence_matrix_48.log` - forged evidence/binding matrix plus
  same-count substituted card slate rejection, 9 tests OK.
- `archive_replay_48.log` - pre-freeze evidence replay plus same-count
  substituted card game ID rejection, 7 tests OK.
- `policy_tests_48.log` - split-role HTTP/RPC, Supabase client, Render config,
  signer CLI sanitization, free schedule credential/claim separation,
  preservation, candidate and scheduler-blocker checks, 12 tests OK.
- `readiness_metadata_48.log` - offline readiness metadata tests including
  `pgnet_isolation_verified` replacing `owner_remedy_verified`, 11 tests OK.
- `regression_42_tests.log` - 34 tests OK.
- `regression_44_tests.log` - 5 tests OK.
- `regression_45_tests.log` - 34 tests OK.
- `regression_47_tests.log` - 40 tests OK.
- `verify_migrations_48.log` - original baseline 001-008 PGlite, 51/51 pass.
- `verify_upgrade_006_to_008.log` - original baseline upgrade PGlite, 22/22 pass.
- `verify_46_compat_48.log` - original baseline 4.6 compatibility PGlite, 9/9 pass.
- `verify_structural_candidate_48.log` - structural candidate over 001-007:
  schedulers preserved exactly (8 jobs), net snapshot unchanged, exact split
  role RPCs, no direct table grants, forged/changed/slate/unverified/partial
  rejection, same-count substituted card game ID rejection (one-game and
  two-game slates), wrong-season game and bundle metadata rejection, canonical
  v2 bundle flow, separate intake/publication claim windows with static
  clock revalidation after row locks, lease recovery and zero leftover rows,
  57/57 pass.
- `verify_signer_wake_candidate_48.log` - PGlite 009 candidate over 008:
  applies and re-applies safely, preserves all seven existing schedulers plus
  the existing research tick exactly, adds exactly one bounded signer wake
  job, makes no `net` ACL change, locks helper/wrapper from API/research roles,
  no-op outside window/boundaries/deadline, fixed signed body and HMAC with no
  sensitive headers, missing Vault HMAC fails closed, 19/19 pass.

Live staging remains **NO-GO**. See `CERTIFICATION.md`, `verification.json`,
`LIVE_STAGING_ACCEPTANCE.md`, `KEY_CUSTODY.md`, `SCHEDULER_BLOCKER.md`,
`RENDER_DIAGNOSIS.md` and `PG_NET_REMEDIES.md`.
