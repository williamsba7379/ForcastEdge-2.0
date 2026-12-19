# Research 4.8 independent scheduler blocker

Research only. **NO BET.** Status: **live staging NO-GO.**

Finding 3 asks for a scheduling mechanism that is independent of GitHub Actions
delays and uses only existing free resources. No suitable existing free scheduler is available
for the full 4.8 signer plus publication run. This file records that blocker
instead of claiming readiness.

## Existing free scheduling options reviewed

1. **GitHub Actions** -
   `.github/workflows/research48-free-schedule.yml` runs the separate signer
   and publication jobs. It is free, but it is not independent of GitHub
   Actions delays.
2. **Supabase pg_cron** - migration 005 adds the free `bfo_research26-worker-tick`
   job. It runs inside the staging database every 5 minutes and is independent
   of GitHub Actions. It only signs and sends `POST /tick` to the publication
   Render service. It cannot run the `signer48.py` process, fetch official
   pages, hold the signer key or create intake inputs. It is therefore not a
   scheduler for the independent signer. Changing its target or adding a new
   job requires an approved staging database change, which was not made.
3. **Render free web service** - `render.yaml` defines one free,
   publication-only web service. It has no signer key and must not receive the
   intake key or signer key. Its process can poll for publication work, but it
   cannot also host the separate intake signer without breaking key custody and
   the publication-only boundary. It also cannot serve as a second free signer
   service in this isolated branch without a deployment and credentials.
4. **Cloudflare Worker Cron Trigger** - `research/unified-nfl-4.4/scheduler/cloudflare`
   contains an existing free scheduler blueprint independent of GitHub Actions.
   Its local HMAC signature test passes. It is not deployed, and this sandbox
   has no `CLOUDFLARE_API_TOKEN` or `CLOUDFLARE_ACCOUNT_ID`. Its wake call also
   only targets the publication worker `POST /tick`, not the intake signer. It
   is not an available independent signer scheduler.

## Blocker statement

No existing free runtime or scheduler in this workspace can independently run
the pre-freeze intake signer without GitHub Actions. The publication worker can
be woken later by the existing pg_cron job or a Render self-poll, but the full
Week 16 flow still needs a separately hosted free signer process and a free
scheduler for that process. Provisioning a new service, account, credential or
staging database change is outside the approved scope and would require
separate explicit approval. No paid service, credential change, deployment,
live migration, production merge or production main change was made.

Live staging remains **NO-GO** until an approved free signer runtime and
independent scheduler exist and a staging dry run succeeds.
