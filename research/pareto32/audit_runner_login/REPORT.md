# Temporary runner sign-in page audit

- Date: 2026-12-21 UTC
- Page: `research/pareto32/runner_login/` (standalone static HTML/CSS/JS)
- Target: ForecastEdge NFL Staging 3.1, project `lsedvcyicbsjtehtnqox`
- Test: `tools/test_runner_login.mjs` in headless Chromium (Playwright)
- Result: **71/71 PASS**
- Live credential sign-in: **NOT RUN** — no `SUPABASE_PUBLISHABLE_KEY` and no runner email/password exist in this environment.
- Live read-only probes: Auth, RPC and table CORS preflights returned HTTP 200 with `access-control-allow-origin: *`; public JWKS returned one `ES256` key.
- Live mutation: **none**. Zero real reservations, zero account changes, zero password resets, zero writes, zero production changes, no paid services.

## What the page does

- Accepts only a public key that starts with `sb_publishable_`. Secret keys, service_role keys and legacy anon JWTs are rejected before any network request.
- Sends the email and password only to the pinned endpoint:
  `POST https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token?grant_type=password`
  with the publishable key in `apikey` only.
- Requires an `ES256` token with `role=pareto32_custody_runner`, a finite future `exp`, a subject and `is_anonymous=false`.
- After Auth success, makes only read-only checks:
  1. `POST /rest/v1/rpc/pareto32_server_time`
  2. `POST /rest/v1/rpc/pareto32_get_reservation` for `season=2026, week=16`
  3. `GET /rest/v1/reservations?select=season,week&limit=1` to confirm direct table access is denied.
- Returns `RUNNER_VERIFIED` only when both read-only RPCs succeed and the table read is denied with HTTP 401/403 or PostgreSQL `42501`.
- Never calls a write RPC and never creates a reservation.

## Security test coverage (all PASS)

- Exact pinned endpoints, methods, query strings, headers and request bodies.
- Password only in the Auth request body; no credentials or tokens in URLs, DOM, console logs, cookies or browser storage.
- Password, email and key cleared after success; password cleared after every attempt.
- Status area shows stable codes only; raw server messages, emails, tokens and reservation data are not displayed.
- No `<form>`, no inline scripts/styles/handlers, no external assets or analytics.
- CSP blocks external hosts, non-whitelisted Supabase paths and inline script injection.
- Static server rejects POST with HTTP 405, sets strict headers and logs only method/path/status.
- Error mappings for invalid credentials, rate limit, wrong role, expired token, HS256, malformed response and network failure.
- Permission failure mappings for denied RPC, missing RPC, unexposed schema and over-broad table SELECT.
- All test credentials and tokens are synthetic dummy values; the harness intercepts the Supabase origin and makes no live credential call.

## Run and use

```sh
cd research/pareto32/runner_login
python3 serve.py --host 0.0.0.0 --port 3000
```

Use the chat Browser panel or open `http://localhost:3000/`. Enter the public
`sb_publishable_...` key, the existing runner email and password, then select
**Sign in and verify**.

## Evidence

- `runner_login_audit.json` / `runner_login_audit.log` — 71/71 PASS details.
- `runner_login_preview.png` — rendered page screenshot.
- `../runner_login/README.md` — usage and code list.

Research only. **NO BET.** No ATS work, paid services, account changes, password
resets, Week 16 reservations or production changes.
