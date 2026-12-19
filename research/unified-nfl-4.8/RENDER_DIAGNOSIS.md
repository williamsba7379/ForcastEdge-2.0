# Research 4.8 Render staging deployment diagnosis

Status: **NO-GO (not diagnosed live, no credential available).** No Render API
call was made and no secret value was read or printed.

## Service and credential blocker

- Service ID: `srv-dcikenqvcj2c7385cbe0`.
- Current deployment state reported by Brian: `update_failed`.
- I checked the available command environment secret **names only**. There is
  no `RENDER_API_KEY` (only `GH_PUSH_TOKEN` is available to this workspace).
  I therefore could not read the latest deploy status, timestamps, commit or
  error/event summary without making a live call.
- **The one thing Brian must provide:** save a Render API key with access to
  this staging service in Freebuff under Settings -> Project settings ->
  Secrets as `RENDER_API_KEY`. Do not paste the key in chat. Alternatively,
  copy the non-secret deploy event text and failing commit from the Render
  dashboard.

## Non-secret checks possible from the repository

- The unchanged 4.5 blueprint (`research/unified-nfl-4.5/render.yaml`) is a
  Docker web service on branch `research/unified-nfl-4.5`, Dockerfile path
  `./research/unified-nfl-4.5/Dockerfile`, health check `/health`, start
  command `python3 research/unified-nfl-4.5/worker.py`, and the service ID
  above was not configured by this repository.
- Research 4.7 added no `Dockerfile` and no `render.yaml` under
  `research/unified-nfl-4.7/`. If the service was pointed at the 4.7 branch
  with a Dockerfile path under `research/unified-nfl-4.7/`, or if a required
  env var was missing, the deploy would fail before `/health` could pass.
- Research 4.8 adds `research/unified-nfl-4.8/Dockerfile` and
  `research/unified-nfl-4.8/render.yaml` (not deployed). The build starts
  `python3 research/unified-nfl-4.8/worker48.py`, listens on `0.0.0.0:$PORT`,
  exposes `GET /health`, and needs Node.js (installed in the Dockerfile) for
  the unchanged scenario guard.
- Required non-secret env names for 4.8: `SUPABASE_URL`,
  `SUPABASE_PUBLISHABLE_KEY` (must be `sb_publishable_...` in 4.7/4.8; a
  legacy anon JWT is rejected by 4.7+), `RESEARCH45_WORKER_KEY`,
  `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`,
  `RESEARCH48_ATTESTATION_KEY`, `RESEARCH42_SCHEMA=bfo_research26`,
  `RESEARCH42_RECEIPT_KEY_ID`. `RESEARCH44_STAGING_MODE=1` keeps the
  segregated Week 15 staging envelope; `RESEARCH44_STAGING_MODE=0` plus
  `RESEARCH48_PROSPECTIVE_MODE=1` enables prospective Week 16 intake and
  publication.
- A missing or short `RESEARCH42_RECEIPT_KEY` or `RESEARCH42_WORKER_HMAC`,
  a wrong `SUPABASE_PUBLISHABLE_KEY` type, or a missing restricted worker JWT
  makes the worker exit at startup (`CONFIG` status) and health check fails.
- `RESEARCH42_LIVE_ACQUISITION=1` and writable `/tmp/research48/cache` are
  needed for real pre-freeze source acquisition. Without them intake fails
  closed before freeze and the job is blocked.

## What is needed for a live diagnosis

Either save `RENDER_API_KEY` as a project secret (so only non-secret deploy
fields can be read next turn), or paste the Render deploy event text here.
No live Render diagnosis is claimed as GO.
