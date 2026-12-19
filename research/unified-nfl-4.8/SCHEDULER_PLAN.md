# Research 4.8 bounded independent signer scheduler plan

Research only. **NO BET.** Status: **planning only; live staging NO-GO.**
No deployment is approved or made by this file.

## Result first

Strictly using only currently deployed resources, no valid plan can close
Finding 3. The exact blocker is:

> There is no approved, separate free runtime that can execute
> `signer48.py` with its own signer-key custody, and no deployed independent
> scheduler can wake that runtime. Existing pg_cron and the undeployed
> Cloudflare blueprint can only wake the publication `/tick`; the one existing
> free Render service is publication-only; GitHub Actions is not independent
> of GitHub delays.

This plan is the smallest bounded path using existing free providers and
blueprints. It adds **one separate free signer web service** under the existing
Render account and **one new free wake Worker** in the Cloudflare account that
owns the saved project secrets. Cloudflare account ownership is not verified
because `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` are unset. It does
not use a new vendor, a paid plan, production main, or any existing publication
or scheduler secret.

## Hard bounds

- Work stays on `research/unified-nfl-4.8-readiness`. Do not merge to main.
- No production changes, production deployments, live migrations, credential
  changes, paid services or paid plan upgrades.
- Do not change the seven existing schedulers, the publication worker, Model B,
  KILLA B, frozen predictions, historical archives or NO BET.
- One bounded dry-run window only: Wednesday **2026-12-23 13:00-15:45 UTC**.
  The researched fixture freezes at 16:00 UTC and closes at 16:30 UTC.
- At most three scheduled wakes: **13:00, 14:00 and 15:00 UTC**. The Worker
  also checks the approved UTC date and window in code, returns a no-op outside
  them, and its trigger is removed after the window.
- Each wake starts at most one signer run. The run has a 15-minute cap and a
  900-second claim lease. An overlapping wake returns a no-op; a failed run is
  retried only by a later scheduled wake before the freeze.
- Cloudflare usage is at most three scheduled requests for the window.
  The signer service must sleep outside the window. Check the existing free
  Render instance-hour balance before deployment and stop if the added service
  would exceed the free allowance. Never upgrade to a paid plan.
- All deployment is staging-only and `autoDeploy: false`.

## Existing resource check

| Resource | Exists now | Can run the signer? | Can schedule the signer independently? | Decision |
| --- | --- | --- | --- | --- |
| GitHub Actions workflow | Yes, in this branch | Yes, with separate signer secrets | No, subject to GitHub delays; schedules only from default branch | Keep local/manual only; does not close Finding 3 |
| Supabase staging pg_cron | Yes, live and free | No, SQL cannot run `signer48.py` or fetch/derive the full model document | No existing job for signer; only wakes publication `/tick` | Preserve untouched |
| Cloudflare Worker blueprint | Code exists in 4.4; not deployed; `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` are unset | No, JS Worker cannot run the Python signer | It is a wake scheduler only and currently targets publication `/tick` | Copy the pattern into a new separate 4.8 wake Worker |
| Existing Render free service | Yes, 4.5 publication worker | No, it is publication-only and must not hold the signer key | No | Preserve untouched |
| Local workspace | Yes | Yes for local tests | No, not durable and has no public wake endpoint | Tests only |
| Free data sources (nflverse, official team pages, Open-Meteo) | Yes | Signer fetches them directly | Not a scheduler | Unchanged |

Conclusion: the scheduler is a small addition, but the **missing signer
runtime** is the real blocker. Reusing the publication Render service or
moving the signer key there would break separate custody. Triggering GitHub
Actions from another scheduler would still keep GitHub runner delays.

## Proposed topology after approval

```text
New Cloudflare Worker cron (free; signer wake HMAC only)
        |
        | signed POST /wake, fixed action, no document or digest input
        v
New separate free Render Docker web service (signer runtime)
        |
        | signer key file + intake JWT + publishable key only
        v
Existing staging Supabase intake RPCs (before freeze only)

Existing publication Render worker and pg_cron: unchanged, no shared secrets.
```

### Scheduler

- Add a 4.8 Cloudflare Worker blueprint under this branch using the existing
  4.4 signed-wake pattern. Do not edit the 4.4 directory or its Worker.
- Name: `forecastedge-research-48-signer-wake`.
- Cron: `0 13,14,15 * * 3` (UTC), with a code-enforced active date of
  `2026-12-23` and an active window ending before 16:00 UTC.
- It sends only a signed fixed `POST /wake` with `{issued, nonce}` to the
  signer service. It has no route or input for a document, digest, job ID or
  source URL.
- It verifies an HTTPS wake URL, signs with a dedicated
  `RESEARCH48_SIGNER_WAKE_HMAC` of at least 32 random characters, and never
  logs the HMAC or full response.
- Free-plan limits are sufficient for three triggers; verify the account plan
  before deploy and stop if the token lacks Workers Scripts permission.

### Separate signer runtime

- Add a small 4.8 HTTP launcher, `signer_http48.py`, that wraps the existing
  `IndependentSigner48.run_once`. It exposes only:
  - `GET /health`: config presence, `research_only: true`, `wager: NO BET`;
    never secret values, job inputs or signing API details.
  - `POST /wake`: verifies the dedicated wake HMAC and `issued` freshness
    (at most 150 seconds), enforces one active run, then calls the existing
    `run_once` intake path. It accepts no caller-supplied document or digest.
- It starts on the existing free Render account as one new Docker web service
  named `forecastedge-research-48-staging-signer`, free plan, oregon,
  `autoDeploy: false`, branch `research/unified-nfl-4.8-readiness`, health
  check `/health`, using the existing repository Docker build pattern.
  This service is new; it is not the publication service.
- Prefer `RESEARCH48_SIGNER_KEY_FILE` from an owner-only `0600` secret file.
  Use the `RESEARCH48_SIGNER_KEY` environment fallback only if the free plan
  cannot mount an owner-only file, and record that approval explicitly.
- The runtime runs under a non-root user, writes only to a temporary working
  directory, and stops at/after `freeze_at`. It returns the sanitized
  `IDLE`/`BLOCKED` result codes already implemented by `signer48.py`.
- Publication remains separate and unchanged. No start command or env var is
  added to the publication service.

### Credential custody

| Holder | Allowed values | Forbidden values |
| --- | --- | --- |
| Wake Worker | `RESEARCH48_SIGNER_WAKE_HMAC`, non-secret wake URL | Signer key, intake JWT, publisher JWT, receipt key, worker tick HMAC, enqueuer key |
| Signer service | Signer key file or approved fallback, `RESEARCH48_SIGNER_KEY_ID`, intake JWT, publishable key, Supabase URL/schema, wake HMAC for verification, signer ID/lease settings | Publication worker/publisher JWT, receipt key, worker tick HMAC, enqueuer key |
| Existing publication worker | Existing publication-only values | Signer key/file, intake JWT, signer-wake HMAC, enqueuer key |
| Locked DB verifier | `research48_attestation_keys` row for the new signer key ID | No API/worker table access; no signer key in publication settings |

All new values must be generated with a CSPRNG and must be distinct from each
other and from every existing key. Never put a value in the repository, chat,
logs or SQL. Before deployment, add the new wake HMAC to the publication
worker's forbidden-name guard and test that publication startup rejects it.

## Exact blocker to clear and approval needed

### Blocker

No existing free runtime can run `signer48.py` independently with separate key
custody. No existing independent scheduler is deployed for the signer. This
cannot be cleared by code, documentation or local tests alone.

### Minimum approval gate before any deployment

Brian must give **explicit written approval for one staging-only bounded
deployment** that covers all four items below. If any item is not approved,
do not deploy; Finding 3 stays **BLOCKED** and live staging stays **NO-GO**.

1. Create **one new separate free Render web service** for the signer under the
   existing Render account. Do not reuse or change the publication service.
2. Deploy **one new free Cloudflare Worker** from the new 4.8 wake blueprint
   under the Cloudflare account that owns the project secrets. Account
   existence and plan are not verified because the credentials are unset. Save
   `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` as project secrets for
   deployment; do not paste them in chat or commit them. No existing Cloudflare
   Worker is deployed. If no suitable free Cloudflare account exists, stop; do
   not add a paid plan or another vendor.
3. Provision the **separate credentials** for only these new resources: fresh
   signer key and locked verifier row, restricted intake JWT, dedicated
   signer-wake HMAC, and Render signer settings. Keep publication and existing
   scheduler credentials unchanged.
4. Approve **only the 2026-12-23 13:00-15:45 UTC** dry-run window, with at most
   three wakes and the trigger removed afterward. Do not enable a recurring
   schedule, default branch, production run or publication deployment.

This gate does not authorize production, paid services, changes to existing
schedulers or credentials, or a merge to main.

### Separate prerequisite approval: staging database

The signer cannot make a live intake claim until the staging-only structural
candidate migration and verifier key row are approved and applied. That is a
separate approval already listed in `LIVE_STAGING_ACCEPTANCE.md`. If it is not
approved, deployment may only provide a no-write health check, which does not
clear Finding 3. Publication deployment and enabling publication remain under
their own separate approval and are not part of this plan.

## Execution sequence after approval

1. **Local prep first, no deploy:** add and test the 4.8 wake Worker blueprint,
   `signer_http48.py` wrapper, single-flight/timeout behavior, replay/freshness
   denial, fixed-action-only routes, config/secret guards, and publication
   forbidden-name guard. Keep all local test outputs free of secret values.
2. **Staging setup:** provision only the approved free signer service, wake
   Worker and separate credentials. Apply the staging database prerequisite
   only under its own approval. Confirm the seven existing schedulers and
   publication service are unchanged.
3. **Deploy disabled:** deploy the signer service first with no trigger or
   active window. Verify `/health`, worker/concurrency behavior, key-custody
   separation and sanitized config failures. Deploy the wake Worker with its
   trigger disabled until the dry-run window is approved as active.
4. **One-window dry run:** enable the trigger only for the approved UTC date and
   window. At most three wakes occur at 13:00, 14:00 and 15:00 UTC. Verify one
   active run at a time, the existing intake claim windows, no post-freeze
   writes, and no publication credentials in either new resource. The signer
   must independently fetch, verify, bind and sign; the scheduler never
   supplies a document or digest.
5. **Stop and record:** remove the Worker trigger at 15:45 UTC, let the signer
   service sleep, and record only observed sanitized output. If any check
   fails, report BLOCKED and NO BET; do not claim readiness. Update readiness
   documents only from actual observed results.

## Pass criteria for the scheduler plan

- Signed wake accepted; wrong, stale, replayed or malformed wake rejected;
  wrong method/path returns 405/404; no secret appears in response or logs.
- Concurrent wakes cause one active signer run; overlapping wakes return a
  no-op; claim rules remain single-winner.
- Wake after 16:00 UTC freeze or outside the approved date/window does no work.
- `/health` and startup failures expose names/status only, never values.
- Signer and wake Worker hold disjoint credentials; publication rejects signer,
  intake and wake names; existing seven schedulers remain unchanged.
- Free quota stays within existing limits; if the free Render allowance cannot
  cover the added service, stop without upgrading.

## Rollback and stop

On any failure, disable the new wake trigger first, then stop the new signer
service. Do not touch the seven existing schedulers, publication service,
production main or append-only archive rows. Delete or suspend only the new
staging resources under explicit owner approval. Do not fall back to GitHub
Actions as an independent scheduler or move the signer key onto publication.
Live staging remains **NO-GO** until approved deployment and a successful
staging dry run are observed and recorded.
