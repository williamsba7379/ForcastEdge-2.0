# Research 4.8 live staging acceptance procedure

Research only. **NO BET.** Status: **live staging NO-GO.** Every live step
below requires Brian's explicit approval. Do not run production deployments,
production migrations, production writes, credential changes or paid services.
Preserve official ForecastEdge predictions, Model B, KILLA B and NO BET.

## Pre-approval checklist (local, already done)

- [x] 4.2/4.4/4.5/4.6/4.7 files and migrations unchanged.
- [x] Structural candidate applies over 001-007, re-applies safely, preserves
      all 8 existing scheduler rows and `net` snapshot exactly, adds no section
      8 scheduler/net change. Review candidate only; original baseline 008 is
      unsafe and not wired into `migrations/`.
- [x] Separate signer key custody enforced (`KEY_CUSTODY.md`): owner-only
      regular file or env fallback; independent from other secrets; publication
      rejects signer/intake/enqueuer configuration names.
- [x] Independent signer fetches allowlisted HTTPS, validates redirects,
      publication/retrieval timestamps, visible-HTML single-segment
      player/team/status/current-game attribution using actual distinct named
      player tokens (not the literal word `other` or proximity alone),
      rejecting another named player in the same sentence, previous-game,
      wrong-opponent, missing-game, mismatch, negated-status, hidden-script
      and unclosed-script cases. It validates the official 2026 season year in
      visible article content (not only game IDs/metadata) plus game-ID/slate/
      metadata, independently derives the full slate, matches canonical
      document file/text and signs canonical v2 bindings. No API accepts
      caller-supplied document/digest.
- [x] Published card game IDs must exactly equal signed slate IDs in both
      Python and SQL guards; same-count substituted, missing, duplicate and
      extra games fail closed.
- [x] Separate intake/publication claim windows enforced in `LocalArchive48`
      and both database claim RPCs, with wrong-role rejection, concurrent
      single-winner claims, freeze takeover, lease-expiry restart tests and
      lock-contention tests revalidating `clock_timestamp()` after row locks
      across freeze and deadline boundaries.
- [x] Local signer wake implementation and isolated Render blueprint exist:
      `signer_http48.py` (signed HMAC/freshness, persistent replay prevention,
      single-flight concurrency, window/hard-deadline guards, sanitized routes),
      `render-signer.yaml` plus `Dockerfile.signer` (one separate free
      `autoDeploy: false` service), and review-only
      `readiness/009_research48_signer_wake_candidate.sql` (one bounded wake
      job, Vault-only URL/HMAC, all existing schedulers and `net` ACLs
      preserved). Render bound includes idle spin-down: 3 x (1 + 15 + 15) = 93
      minutes (1.55 hours).
- [ ] Independent scheduler free of GitHub Actions delays: **LIVE BLOCKED** -
      local candidate implementation is tested, but no existing free scheduler
      is deployed and no signer service exists. See `SCHEDULER_BLOCKER.md`.
      Live staging remains **NO-GO**.
- [x] Executable signer entrypoint (`signer48.py --once`/poll loop), free
      GitHub Actions two-job schedule with separate intake/publication
      credentials and claims, freeze/deadline boundaries, lease-expiry restart
      recovery, and a test of the actual default nflverse acquisition, slate
      derivation and live snapshot builder path (not only fixture builders).
- [x] Publication-only worker/archive with no signer or enqueuer credential;
      local signed intake to fresh publication test passes using scripted
      transport (no live network).
- [x] Local lifecycle/restart/lease/duplicate/deadline/NO BET, forged matrix,
      split-role policy and PGlite candidate tests pass with synthetic keys.
- [x] Render failure diagnosed as `CONFIG: ARCHIVE_CONFIG`; direct names omit
      `RESEARCH45_WORKER_KEY`, `RESEARCH42_RECEIPT_KEY`,
      `RESEARCH42_WORKER_HMAC`; no new Render API key needed.

## Live staging steps (approval required; isolated staging project only)

1. **Structural candidate migration** (staging only, explicit approval):
   - Confirm current migrations 001-007 state and read-only baseline scheduler
     IDs, owners, schedules, commands and archive counts/hashes.
   - Apply `readiness/008_structural_candidate.sql` only after review/approval;
     re-apply once to confirm idempotence. Do not apply original baseline 008.
   - Run read-only `tools/pgnet_permissions_diagnose.sql` and
     `tools/pgnet_posture_check.sql`. Record output.
   - Pass criteria: no schema/table direct access or RPC grants for
     anon/authenticated/service_role; publisher/intake/enqueuer RPC sets exact;
     existing schedulers and `net` ownership/grants untouched.
   - Do NOT run broad `REVOKE` statements on `net` (see `PG_NET_REMEDIES.md`).
2. **Independent signer and key** (approved secret handling only):
   - Provision a new random independent signing key for the separate signer
     service (owner-only file preferred, otherwise env fallback), and store
     the verifier copy in locked `bfo_research26.research48_attestation_keys`.
   - Never paste it in chat, logs, SQL, repo or the publication worker.
   - Confirm it differs from receipt, tick, worker, intake, enqueuer, wake
     HMAC and publishable keys. Provision separate `bfo_research_intake` restricted JWT
     for the signer and `bfo_research_publisher` restricted JWT for publication.
   - For the free GitHub-hosted schedule, configure repository secrets
     `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `RESEARCH45_INTAKE_KEY`,
     `RESEARCH48_SIGNER_KEY` for the signer job, and separate publication
     secrets `RESEARCH45_WORKER_KEY`, `RESEARCH42_RECEIPT_KEY`,
     `RESEARCH42_WORKER_HMAC` for the publication job. Do not put signer or
     intake secrets on the publication job. Scheduled workflows only run from
     the default branch; keep live staging disabled until explicitly approved.
3. **Publication service config** (free staging service only, approval needed):
   - Use branch `research/unified-nfl-4.8-readiness` with
     `research/unified-nfl-4.8/Dockerfile` and `render.yaml` health check
     `/health`, `autoDeploy: false`.
   - Provision missing direct names `SUPABASE_URL`,
     `SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_*`),
     `RESEARCH45_WORKER_KEY` (publisher JWT), `RESEARCH42_RECEIPT_KEY`
     (>=32 chars), `RESEARCH42_WORKER_HMAC` (>=32 chars), plus non-secret
     `RESEARCH42_SCHEMA=bfo_research26`, `RESEARCH42_RECEIPT_KEY_ID`,
     `RESEARCH44_STAGING_MODE=0`, `RESEARCH48_PROSPECTIVE_MODE=1`.
   - Do not set `RESEARCH48_SIGNER_KEY*`, `RESEARCH48_ATTESTATION_KEY*`,
     `RESEARCH48_SIGNER_WAKE_HMAC`, `RESEARCH45_ENQUEUER_KEY` or
     `RESEARCH45_INTAKE_KEY` on the publication worker; startup fails closed if
     present.
   - Deploy once. If it exits, read the sanitized `CONFIG:` payload; names and
     stable codes only, no values. Pass criteria: `GET /health` returns 200,
     `publication_only: true`, `research_only: true`, `wager: NO BET`, pin
     digests match.
4. **Scheduler check**:
   - Confirm existing cron jobs keep their ids, schedules and commands
     (`bfo_research26-worker-tick` routes to `scheduler_wake_worker()`); do not
     change them.
   - Resolve live `SCHEDULER_BLOCKER.md` first. Local implementation exists
     at `signer_http48.py`, `render-signer.yaml`, `Dockerfile.signer` and
     `readiness/009_research48_signer_wake_candidate.sql` for the chosen
     existing-account Supabase pg_cron wake design: one new separate free
     Render signer service, one separate bounded pg_cron job/wrapper using
     Vault `bfo_research48_signer_wake_url` and
     `bfo_research48_signer_wake_hmac`, separate credentials, and only the
     2026-12-23 13:00-15:45 UTC window with at most three wakes. The local
     Render bound is 93 minutes (1.55 hours), including 1-minute cold start,
     15-minute run cap and 15-minute idle spin-down per wake. No Cloudflare
     credential is needed for the chosen design.
     Brian's explicit staging-only approval for those four items is required
     before any deployment; the structural candidate migration and 009 wake
     candidate are separate review/prerequisite approvals. Until then nothing
     is deployed or activated, the GitHub Actions schedule is local-only and
     live staging is **NO-GO**.
5. **Week 16 prospective run** (isolated staging only; never production):
   - Enqueue one Week 16 research job with `evidence.mode=live_free_sources`
     before `freeze_at` (2026-12-23T16:00:00Z for the researched fixture).
   - Before freeze the independent signer entrypoint fetches, validates and
     persists inputs, official content-verified evidence, canonical document
     and sealed bundle; late or content-mismatched official pages are rejected
     and excluded. Restarting after lease expiry reuses the persisted bundle.
   - At/after freeze new evidence is rejected; a fresh publication-only
     worker/restart or expired-lease recovery publishes only from persisted
     inputs (`published_from_persisted_inputs: true`,
     `acquisition_after_freeze: false`, `signing_key_present: false`), binding
     matches bundle/document/slate hashes, card carries complete counts,
     official predictions/Model B/KILLA B/NO BET unchanged.
   - Duplicate publish/evidence produces no second card/receipt/evidence row;
     post-deadline produces no archive.
6. **Go/no-go record**: update `CERTIFICATION.md`/`verification.json` with
   observed live output only after all checks pass. Until then live staging
   stays **NO-GO**.

## Rollback / stop

- No production touch. On staging failure, disable/stop the staging service
  and leave archive rows append-only; do not delete historical data. Use an
  approved admin procedure for any explicitly approved scheduler rollback.
