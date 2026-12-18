# Independent wake scheduler (free Cloudflare Worker)

Research only. NO BET. This scheduler is independent of GitHub Actions and the
GitHub scheduler. It calls the Render staging worker signed `POST /tick` every
5 minutes using a Cron Trigger on the free Cloudflare Workers plan.

## Required values

- `WORKER_TICK_URL`: the https URL of the free Render staging web service.
- `RESEARCH42_WORKER_HMAC`: at least 32 characters. Must equal the Render
  staging worker secret. Set it with `wrangler secret put RESEARCH42_WORKER_HMAC`
  or the Cloudflare dashboard. Never put it in `wrangler.toml` or Git.

## Deploy (not executed here)

```bash
cd research/unified-nfl-4.4/scheduler/cloudflare
npx wrangler@4 deploy --var WORKER_TICK_URL:https://<staging-service>.onrender.com
npx wrangler@4 secret put RESEARCH42_WORKER_HMAC
```

The deploy needs `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` in the
environment. Neither is present in this sandbox, so the scheduler was **not**
deployed. If Brian saves those two project secrets, run the commands above.

## Control behavior

- Cron: `*/5 * * * *` (every 5 minutes).
- The worker sleeps 15 minutes after idle; a wake request resets the free
  Render web service. Keep within the free 750 instance-hours per month.
- It signs the raw request body with HMAC-SHA256 and sends
  `X-Research42-Signature`. The worker checks the signature and rejects requests
  whose `issued` time is more than 150 seconds from the database clock.
- It rejects any response that is not `research_only: true` and `wager: NO BET`.

## Local check

```bash
node research/unified-nfl-4.4/scheduler/cloudflare/test_scheduler.mjs
```

This test compares the WebCrypto signature with Node HMAC-SHA256. It uses no
network and no real secret.
