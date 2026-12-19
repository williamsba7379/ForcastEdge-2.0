# Research 4.8 bounded independent signer scheduler plan

Research only. **NO BET.** Status: **local implementation complete; live staging NO-GO.**
No deployment is approved or made by this file. The existing scheduler plan
structure and bounds are preserved; the scheduler choice is updated from the
Cloudflare wake Worker to a separate existing-account Supabase pg_cron signer
wake job after the comparison below. Local implementation files are
`signer_http48.py`, `render-signer.yaml`, `Dockerfile.signer` and
`readiness/009_research48_signer_wake_candidate.sql`; nothing is live.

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
Render account. For its scheduler it prefers a **separate Supabase pg_cron
signer wake job using the existing staging Supabase account**, because that
uses fewer dependencies than the proposed Cloudflare wake Worker while keeping
the same security and reliability properties. It does not use a new vendor, a
paid plan, production main, or any existing publication or scheduler secret.

## Scheduler comparison and decision

| Criterion | Proposed Cloudflare wake Worker | Separate Supabase pg_cron signer wake |
| --- | --- | --- |
| New dependencies/accounts | New Cloudflare Worker, deploy credential and project secret `CLOUDFLARE_API_TOKEN`/`CLOUDFLARE_ACCOUNT_ID`; account ownership unverified because both are unset | Reuses the existing staging Supabase account, database, free pg_cron and pg_net; only one new job and one dedicated Vault wake HMAC |
| Trigger reliability | Three cron triggers; Cloudflare notes cron propagation can take up to 15 minutes; needs Cloudflare worker deployment/rollback | pg_cron runs in the database on UTC clock; schedule fires at 13:00, 14:00, 15:00 UTC; rollback is unschedule of only the new named job |
| Wake authentication | Dedicated wake HMAC in the Worker; signed fixed POST to signer | Dedicated `RESEARCH48_SIGNER_WAKE_HMAC` in Supabase Vault, read only by a locked `SECURITY DEFINER` SQL wrapper; signed fixed POST to signer |
| Sensitive credentials in pg_net | Not applicable; Worker holds wake HMAC and calls signer directly | Only a short-lived signed request body/headers are queued by pg_net; no signer key, intake JWT, service-role key or existing scheduler HMAC is in pg_net, SQL body, Vault lookup result, or logs |
| Shared-secret boundary | Worker has a separate wake HMAC; no signer/intake credentials | Same separate wake HMAC; existing publication tick HMAC/URL and existing `bfo_research26-worker-tick` job are not used or changed |
| Added attack surface | A public HTTP Worker endpoint plus another cloud account | One locked SQL wrapper and one cron job in the already-trusted staging database |
| Decision | Rejected: more moving parts and an extra vendor/account for the same signed-wake function | **Chosen: fewer dependencies with equal security and reliability** |

The pg_cron design never signs evidence and cannot fetch or build the model
document. It only wakes the separately hosted signer. The signer still
verifies the wake HMAC/freshness/replay, enforces single-flight and the
approved UTC window in code, independently fetches sources, claims through the
restricted intake role, and stops at the existing freeze/deadline. Deadline
enforcement stays in the signer and database claim windows, not only in the
scheduler.

## Hard bounds

- Work stays on `research/unified-nfl-4.8-readiness`. Do not merge to main.
- No production changes, production deployments, live migrations, credential
  changes, paid services or paid plan upgrades. No production changes are
  made by this plan.
- Do not change the seven existing schedulers, the publication worker, Model B,
  KILLA B, frozen predictions, historical archives or NO BET.
- One bounded dry-run window only: Wednesday **2026-12-23 13:00-15:45 UTC**.
  The researched fixture freezes at 16:00 UTC and closes at 16:30 UTC.
- At most three scheduled wakes: **13:00, 14:00 and 15:00 UTC**. The SQL wrapper
  also checks the approved UTC date and window in code, returns a no-op outside
  them, and the new job is unscheduled after the window. The existing
  `bfo_research26-worker-tick` job is never changed or reused.
- Each wake starts at most one signer run. The run has a 15-minute cap and a
  900-second claim lease. An overlapping wake returns a no-op; a failed run is
  retried only by a later scheduled wake before the freeze.
- Supabase usage is at most three fixed signed wake requests for the window.
  The signer service must sleep outside the window. Check the existing free
  Render instance-hour balance before deployment and stop if the added service
  would exceed the free allowance. Never upgrade to a paid plan.
- All deployment is staging-only and `autoDeploy: false`.

## Render free-plan, cold-start and deadline analysis

- Render's free web service allowance is **750 instance hours per workspace
  per month**. The existing publication service is effectively always awake
  (about 744 hours/month), leaving about 6 hours/month for this signer if the
  workspace has no other free services. Check the actual balance before
  deployment; stop if less than the bounded signer need remains.
- Render free web services spin down after 15 minutes without inbound traffic.
  The next wake has a **cold start** of about one minute. Three isolated wakes
  at 13:00, 14:00 and 15:00 UTC can therefore each incur a cold start.
- The signer service must poll/sleep only while serving an active wake and must
  not self-poll continuously outside the window. Each isolated wake can keep
  the free service allocated for **cold start (about 1 minute) + run cap
  (15 minutes) + idle spin-down period (15 minutes without inbound traffic)**.
  The conservative bound is three wakes x (1 + 15 + 15) = **93 minutes
  (1.55 hours)** for the window, still well below the roughly 6-hour remainder.
  `signer_http48.render_usage_bound()` returns this 93-minute bound. This is a
  design limit, not an observed live measurement; verify actual Render usage
  after the approved dry run.
- Cold starts eat into the window, not the deadline guard. The signer checks
  `clock_timestamp()`/UTC before claiming and before writes, and the database
  claim RPCs reject intake at/after `freeze_at` and all writes at/after the
  **deadline**. A late or missed wake cannot extend the deadline or cause a
  post-freeze write; publication still requires its own at/after-freeze claim
  window before 16:30 UTC. No paid always-on instance is used.

## Existing resource check

| Resource | Exists now | Can run the signer? | Can schedule the signer independently? | Decision |
| --- | --- | --- | --- | --- |
| GitHub Actions workflow | Yes, in this branch | Yes, with separate signer secrets | No, subject to GitHub delays; schedules only from default branch | Keep local/manual only; does not close Finding 3 |
| Supabase staging pg_cron | Yes, live and free | No, SQL cannot run `signer48.py` or fetch/derive the full model document | Existing job only wakes publication `/tick`; a separate bounded signer wake job is the chosen plan | Preserve existing job untouched; add only under approval |
| Cloudflare wake Worker blueprint | Code exists in 4.4; not deployed; `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` are unset | No, JS Worker cannot run the Python signer | Rejected as it adds an unverified account and more dependencies than pg_cron | Not chosen; no Cloudflare credential or Worker needed |
| Existing Render free service | Yes, 4.5 publication worker | No, it is publication-only and must not hold the signer key | No | Preserve untouched |
| Local workspace | Yes | Yes for local tests | No, not durable and has no public wake endpoint | Tests only |
| Free data sources (nflverse, official team pages, Open-Meteo) | Yes | Signer fetches them directly | Not a scheduler | Unchanged |

Conclusion: the scheduler is a small addition, but the **missing signer
runtime** is the real blocker. Reusing the publication Render service or
moving the signer key there would break separate custody. Triggering GitHub
Actions from another scheduler would still keep GitHub runner delays.

## Proposed topology after approval

```text
New separate Supabase pg_cron job bfo_research48-signer-wake (existing DB)
        |
        | locked SECURITY DEFINER wrapper scheduler_wake_signer()
        | reads Vault wake URL + RESEARCH48_SIGNER_WAKE_HMAC; fixed body only
        v
supabase pg_net queue (short-lived signed wake request only; no signing key/JWT)
        |
        | signed fixed POST /wake, no document/digest/job/source input
        v
New separate free Render Docker web service (signer runtime)
        |
        | signer key file + intake JWT + publishable key only
        v
Existing staging Supabase intake RPCs (before freeze only)

Existing publication Render worker, existing pg_cron job: unchanged, no shared secrets.
```

### Scheduler (chosen: existing Supabase pg_cron)

- Local implementation exists at
  `readiness/009_research48_signer_wake_candidate.sql` for review only (not
  applied live):
  - New cron job `bfo_research48-signer-wake`, schedule
    `0 13,14,15 23 12 *` (UTC), with SQL-side approved date `2026-12-23` and
    active hour window ending before 16:00 UTC. The job is unscheduled after
    the dry-run window.
  - New wrapper `bfo_research26.scheduler_wake_signer()` is no-argument,
    `SECURITY DEFINER`, fixed search path, revoked from PUBLIC/API/research
    roles; existing `scheduler_wake_worker()` and
    `bfo_research26-worker-tick` are not edited.
  - Wake settings live only in Vault under
    `bfo_research48_signer_wake_url` and `bfo_research48_signer_wake_hmac`
    (`RESEARCH48_SIGNER_WAKE_HMAC`, at least 32 random characters). The wrapper
    builds only `{issued, nonce, action:"signer_wake"}`, signs the exact body,
    and posts it to the signer `/wake` with a short timeout. It accepts no
    caller-supplied document, digest, job ID or source URL. It never returns
    or logs the HMAC, URL value or signature.
  - pg_net carries only that short-lived signed request, not the signer key,
    intake JWT or service-role key. Vault stores only the dedicated wake HMAC
    (and non-secret URL), never the signer key or intake JWT.
- Local SQL checks must prove the new wrapper rejects wrong/stale/malformed
  wakes and outside-window calls, leaves all seven existing schedulers
  unchanged, and adds no net ACL change. Nothing is deployed live.

### Separate signer runtime

- A small local 4.8 HTTP launcher, `signer_http48.py`, wraps the existing
  `IndependentSigner48.run_once` with persistent file-backed nonce replay
  prevention and single-flight locking. It exposes only:
  - `GET /health`: config presence, `research_only: true`, `wager: NO BET`;
    never secret values, job inputs or signing API details.
  - `POST /wake`: verifies the dedicated wake HMAC and `issued` freshness
    (at most 150 seconds), atomically stores the nonce persistently so cold
    start/restart replay is rejected, enforces the approved UTC date/window,
    hard deadline and one active run, then calls the existing `run_once` intake
    path. It accepts no caller-supplied document or digest.
- The local blueprint `render-signer.yaml` and `Dockerfile.signer` define one
  new Docker web service named `forecastedge-research-48-staging-signer`, free
  plan, oregon, `autoDeploy: false`, branch
  `research/unified-nfl-4.8-readiness`, health check `/health`. This service is
  new; it is not the publication service and the publication `render.yaml` is
  unchanged.
- Prefer `RESEARCH48_SIGNER_KEY_FILE` from an owner-only `0600` secret file.
  Use the `RESEARCH48_SIGNER_KEY` environment fallback only if the free plan
  cannot mount an owner-only file, and record that approval explicitly.
- The runtime runs under a non-root user, writes only to a temporary working
  directory, and stops at/after `freeze_at`. It returns the sanitized
  `IDLE`/`BLOCKED` result codes already implemented by `signer48.py`.

### Credential custody

| Holder | Allowed values | Forbidden values |
| --- | --- | --- |
| New pg_cron wrapper / Vault | `RESEARCH48_SIGNER_WAKE_HMAC`, non-secret wake URL | Signer key, intake JWT, publisher JWT, receipt key, worker tick HMAC, enqueuer key; existing tick URL/HMAC not reused |
| Signer service | Signer key file or approved fallback, `RESEARCH48_SIGNER_KEY_ID`, intake JWT, publishable key, Supabase URL/schema, wake HMAC for verification, signer ID/lease settings | Publication worker/publisher JWT, receipt key, worker tick HMAC, enqueuer key |
| Existing publication worker | Existing publication-only values | Signer key/file, intake JWT, signer-wake HMAC, enqueuer key |
| Locked DB verifier | `research48_attestation_keys` row for the new signer key ID | No API/worker table access; no signer key in publication settings |

All new values must be generated with a CSPRNG and must be distinct from each
other and from every existing key. Never put a value in the repository, chat,
logs or SQL. Before deployment, the publication worker's forbidden-name guard
and test reject `RESEARCH48_SIGNER_WAKE_HMAC` as well as the signer/intake
names.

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
2. After separate staging DB approval, add **one new separate Supabase pg_cron
   signer wake job and locked wrapper** using the existing staging Supabase
   account. Do not change the existing publication job or existing
   `bfo_research26-worker-tick`. No Cloudflare account, Worker, API token or
   project secret is needed for this chosen design.
3. Provision the **separate credentials** for only these new resources: fresh
   signer key and locked verifier row, restricted intake JWT, dedicated
   `RESEARCH48_SIGNER_WAKE_HMAC` (and non-secret wake URL) in Vault, and Render
   signer settings. Keep publication and existing scheduler credentials
   unchanged.
4. Approve **only the 2026-12-23 13:00-15:45 UTC** dry-run window, with at most
   three wakes and the new cron job removed afterward. Do not enable a
   recurring schedule, default branch, production run or publication
   deployment.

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

1. **Local prep first, no deploy (done locally):** the pg_cron signer wake
   candidate SQL, `signer_http48.py` wrapper, `render-signer.yaml`,
   `Dockerfile.signer`, single-flight/timeout behavior, persistent replay and
   freshness denial, fixed-action-only routes, config/secret guards and
   publication forbidden-name guard are implemented and locally tested. Keep
   all local test outputs free of secret values.
2. **Staging setup:** provision only the approved free signer service, pg_cron
   job/wrapper and separate credentials. Apply the staging database prerequisite
   only under its own approval. Confirm the seven existing schedulers and
   publication service are unchanged.
3. **Deploy disabled:** deploy the signer service first with no trigger or
   active window. Verify `/health`, worker/concurrency behavior, key-custody
   separation and sanitized config failures. Do not schedule the pg_cron job
   until the dry-run window is approved as active.
4. **One-window dry run:** enable the new job only for the approved UTC date and
   window. At most three wakes occur at 13:00, 14:00 and 15:00 UTC. Verify one
   active run at a time, the existing intake claim windows, no post-freeze
   writes, and no publication credentials in either new resource. The signer
   must independently fetch, verify, bind and sign; the scheduler never
   supplies a document or digest.
5. **Stop and record:** unschedule only the new job at 15:45 UTC, let the
   signer service sleep, and record only observed sanitized output. If any
   check fails, report BLOCKED and NO BET; do not claim readiness. Update
   readiness documents only from actual observed results.

## Pass criteria for the scheduler plan

- Signed wake accepted; wrong, stale, replayed or malformed wake rejected;
  wrong method/path returns 405/404; no secret appears in response or logs.
- Concurrent wakes cause one active signer run; overlapping wakes return a
  no-op; claim rules remain single-winner.
- Wake after 16:00 UTC freeze or outside the approved date/window does no work.
- `/health` and startup failures expose names/status only, never values.
- Signer and wake wrapper hold disjoint credentials; publication rejects
  signer, intake and wake names; existing seven schedulers remain unchanged.
- pg_net queue contains only the short-lived signed wake request, never the
  signer key or intake JWT.
- Free quota stays within existing limits; if the free Render allowance cannot
  cover the added service, stop without upgrading.

## Rollback and stop

On any failure, unschedule only the new pg_cron signer wake job first, then
stop the new signer service. Do not touch the seven existing schedulers,
publication service, production main or append-only archive rows. Delete or
suspend only the new staging resources under explicit owner approval. Do not
fall back to GitHub Actions as an independent scheduler or move the signer key
onto publication. Live staging remains **NO-GO** until approved deployment and
a successful staging dry run are observed and recorded.
