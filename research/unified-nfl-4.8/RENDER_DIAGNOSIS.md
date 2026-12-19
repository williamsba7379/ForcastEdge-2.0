# Research 4.8 Render staging deployment diagnosis

Status: **NO-GO (diagnosed, publication config not provisioned).** No live
Render API call was made and no secret value was read or printed. No paid
service or deployment was used.

## Diagnosed failure

Service `srv-dcikenqvcj2c7385cbe0` is on the 4.5 branch, free plan, auto
deploy off. The failed deployment built successfully and exited with:

`CONFIG: ARCHIVE_CONFIG`

The direct configuration names omit the worker JWT, receipt key and worker
HMAC:

- `RESEARCH45_WORKER_KEY` (restricted publication JWT; or
  `RESEARCH45_PUBLISHER_KEY` if the publisher role name is used)
- `RESEARCH42_RECEIPT_KEY` (at least 32 characters)
- `RESEARCH42_WORKER_HMAC` (at least 32 characters)

Linked groups are not included in the connector listing. Confirm linked group
metadata before provisioning any missing names. No new Render API key is
needed for this diagnosis.

## Current 4.8 publication-only service shape

- `research/unified-nfl-4.8/render.yaml` is a free Docker web service on
  branch `research/unified-nfl-4.8-readiness`, Dockerfile
  `./research/unified-nfl-4.8/Dockerfile`, health check `/health`,
  `autoDeploy: false`, not deployed.
- Start command: `python3 research/unified-nfl-4.8/worker48.py`; it listens on
  `0.0.0.0:$PORT`, exposes `GET /health` and the signed `POST /tick` route.
- Required publication-only names: `SUPABASE_URL`,
  `SUPABASE_PUBLISHABLE_KEY` (must be `sb_publishable_...`),
  `RESEARCH45_WORKER_KEY` (restricted publication JWT),
  `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`, plus non-secret
  `RESEARCH42_SCHEMA=bfo_research26`, `RESEARCH42_RECEIPT_KEY_ID`,
  `RESEARCH44_STAGING_MODE=0`, `RESEARCH48_PROSPECTIVE_MODE=1`.
- The publication worker is publication-only. It must not receive
  `RESEARCH48_ATTESTATION_KEY`, `RESEARCH48_SIGNER_KEY`,
  `RESEARCH48_SIGNER_KEY_FILE`, `RESEARCH45_ENQUEUER_KEY` or
  `RESEARCH45_INTAKE_KEY`; presence of any of those names fails startup with
  `CONFIG: PUBLICATION_SECRET_FORBIDDEN` and lists only the forbidden config
  names.
- A missing or short receipt key or worker HMAC, a wrong publishable key type,
  or a missing restricted publication JWT exits at startup with
  `CONFIG: ARCHIVE_CONFIG`; missing direct names are reported without values.
- Source acquisition, redirect/slate/timestamp validation and signing belong
  to the separate independent signer/intake process. The publication service
  does not acquire live evidence and needs no live-acquisition env setting.

## Remaining live blocker

Provisioning the missing publication names (or confirming the linked group
metadata) and deploying any 4.8 service require separate explicit approval.
Live staging remains **NO-GO**.
