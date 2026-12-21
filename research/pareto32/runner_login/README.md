# Temporary Pareto 3.2 runner sign-in page

Research only. **NO BET.** This is a standalone static page for ForecastEdge NFL
Staging 3.1 (`lsedvcyicbsjtehtnqox`). It does not change accounts, reset
passwords, create reservations or touch production.

## Run locally

```sh
cd research/pareto32/runner_login
python3 serve.py --host 0.0.0.0 --port 3000
```

Open `http://localhost:3000/` from the same machine, or use the chat Browser
preview. The page is a static HTML/CSS/JS bundle and can also be served by any
static HTTPS host that sends the security headers from `serve.py`.

## Use

1. Enter the project public key (`sb_publishable_...`). The field is masked so
   an accidentally pasted secret is not shown.
2. Enter the existing runner email and password.
3. Select **Sign in and verify**.

The browser sends the email and password only to:

```text
POST https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token?grant_type=password
apikey: <publishable key>
Content-Type: application/json
{"email":"...","password":"..."}
```

After Auth success, the page checks the token claims, then makes only these
read-only requests to the same pinned Supabase project:

- `POST /rest/v1/rpc/pareto32_server_time` with the runner access token.
- `POST /rest/v1/rpc/pareto32_get_reservation` for `season=2026, week=16`.
- `GET /rest/v1/reservations?select=season,week&limit=1` to confirm the runner
  role cannot read the table directly.

It does not call `pareto32_reserve_first_lock`, `pareto32_require_binding` or
any write RPC.

## Security properties

- Only `sb_publishable_...` keys are accepted. Secret keys, service_role keys
  and legacy anon JWTs are rejected before any network request.
- The form has no `<form>` element, so a script failure cannot submit a
  password to the page server. The static server rejects POST with HTTP 405 and
  never logs headers, bodies, cookies or query strings.
- The content security policy allows connections only to the three exact
  Supabase paths shown above. There are no third-party scripts, fonts, images
  or analytics.
- Password, publishable key and email are cleared after success; the password is
  cleared after every attempt. No `localStorage`, `sessionStorage` or cookie is
  used. The access token and refresh token stay in local variables only and are
  discarded after the check.
- The status line displays only a stable code. It never displays raw server
  messages, emails, passwords, access tokens or reservation data.
- The page requires `alg=ES256`, `role=pareto32_custody_runner`, a finite future
  `exp`, a subject and `is_anonymous=false`.
- Verification succeeds only when both read-only RPCs work and a direct table
  read returns HTTP 401/403 (or PostgreSQL permission error `42501`).

Known result codes include `IDLE`, `KEY_NOT_PUBLISHABLE`, `AUTH_INVALID_INPUT`,
`AUTH_OK`, `RUNNER_VERIFIED`, `AUTH_INVALID_CREDENTIALS`, `AUTH_RATE_LIMITED`,
`AUTH_ROLE_REJECTED`, `AUTH_TOKEN_EXPIRED`, `AUTH_CLAIMS_REJECTED`,
`AUTH_RESPONSE_INVALID`, `AUTH_TIMEOUT`, `AUTH_NETWORK_ERROR`, `RPC_DENIED`,
`RPC_MISSING`, `SCHEMA_NOT_EXPOSED`, `STORE_UNAVAILABLE`, `RPC_REJECTED`,
`RPC_RESPONSE_INVALID`, `PERMISSION_NOT_RESTRICTED`, `PERMISSION_CHECK_FAILED`,
`PERMISSION_TIMEOUT` and `PERMISSION_NETWORK_ERROR`.

## Test

`tools/test_runner_login.mjs` serves the real page and drives it in headless
Chromium with mocked responses for the pinned Supabase origin. It checks request
paths, headers, bodies, read-only behavior, status-only display, storage,
logging, CSP and error mappings. It also runs read-only live CORS and JWKS
probes without any API key.

```sh
cd research/pareto32
PLAYWRIGHT_BROWSERS_PATH=/tmp/p32-login-test/browsers \
  P32_PLAYWRIGHT_MODULE=/tmp/p32-login-test/node_modules/playwright \
  node tools/test_runner_login.mjs
```

No live credential sign-in is possible here because the environment has no
`SUPABASE_PUBLISHABLE_KEY` and no runner email/password. The page is ready for
Brian to use privately once served over HTTPS or the chat preview.
