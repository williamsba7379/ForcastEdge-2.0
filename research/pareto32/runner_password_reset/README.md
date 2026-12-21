# Pareto 3.2 single-account runner password reset

Research only. **NO BET.** ForecastEdge NFL Staging 3.1.

This folder contains a research prototype that resets the password of **one**
existing Supabase Auth user. It uses the official
`auth.admin.updateUserById()` method from `@supabase/supabase-js`.

## Current status

- **Not deployed.** No live site, tunnel or server is running for this code.
- **No real password was reset.** All tests use mock accounts and a loopback
  mock Supabase server.
- **No live Supabase request was made.** No account, project setting,
  reservation or production resource was changed.
- No paid service was used. No ATS work was done.

## Fixed scope

| Item | Value |
| --- | --- |
| Staging project ref | `lsedvcyicbsjtehtnqox` |
| Supabase URL | `https://lsedvcyicbsjtehtnqox.supabase.co` |
| Target user UID | `fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5` |
| Expected Auth role / audience | `authenticated` |
| Expected runner role claim | `pareto32_custody_runner` |
| Custody schema | `pareto32_custody` |
| Official SDK | `@supabase/supabase-js@2.121.0` (pinned) |

The project URL and target UID are compile-time constants in
`server/reset_service.mjs`. No request field and no environment variable can
change them. The admin allowlist may not contain the target UID.

## How it works

1. The admin opens the page on the iPhone. The page checks its own script and
   style hashes. Controls stay off unless the check gives `SOURCE_VERIFIED`.
2. **Admin approval.** The admin types their own email and password. The
   server sends them to the pinned Supabase Auth password grant. Then the
   server calls `GET /auth/v1/user` with the new access token to verify the
   admin identity independently. The admin UID must be in the server-side
   `P32_ADMIN_USER_IDS` allowlist. The admin password and tokens stay in server
   memory only and are never logged. The server makes one 256-bit one-time
   code. Only its SHA-256 hash is stored, in memory. The code expires after
   `P32_AUTHORIZATION_TTL_SECONDS` (default 600 seconds).
3. **Runner password reset.** The runner (or admin) types the one-time code
   and the new password. The server checks the code, claims it atomically
   before any network call, then calls
   `admin.auth.admin.updateUserById(TARGET_UID, { password })`.
4. **Post-checks.** The server reads the user record again and compares UID,
   Auth role and audience, metadata, email, phone and anonymity with the
   snapshot from before the update. Then it signs in once with the new
   password, checks the token claim `role = pareto32_custody_runner` with the
   pinned UID, and runs the same read-only checks as the approved runner
   sign-in page:
   - `POST /rest/v1/rpc/pareto32_server_time` with `{}`.
   - `POST /rest/v1/rpc/pareto32_get_reservation` with
     `{ "p_season": 2026, "p_week": 16 }`.
   - `GET /rest/v1/reservations?select=season,week&limit=1` must be denied.
5. The verification session is revoked with a local sign-out. All secrets are
   dropped from memory. The page clears all inputs and shows the status code.

## Files

| Path | Purpose |
| --- | --- |
| `server/reset_service.mjs` | Core logic: config, constants, admin approval, one-time code store, single-use claim, official SDK update, readback checks, read-only permission checks. |
| `server/server.mjs` | Loopback HTTP server (`127.0.0.1` only). Fixed static files and two POST routes. Strict headers, strict JSON schema, body limit, origin checks, fixed-field logs. |
| `server/page/index.html` | iPhone page. No form, no inline script or style. Strict meta CSP. SRI pins and source ID. All controls start disabled. |
| `server/page/app.js` | Page logic. Uses `fetch` to the same origin only. Clears passwords and codes at once. No storage, cookies, console logs or HTML sinks. |
| `server/page/integrity.js` | Fetches `app.js` and `style.css`, checks SHA-256 pins, computes source ID, unlocks controls only on `SOURCE_VERIFIED`. |
| `server/page/style.css` | iPhone-first layout: 16 px inputs, 48 px fields, 52 px buttons, safe-area padding, no horizontal scroll. |
| `server/page/robots.txt` | `Disallow: /` |
| `package.json`, `package-lock.json` | Pin `@supabase/supabase-js@2.121.0`. Node.js >= 22. |
| `.gitignore` | Excludes `node_modules/`, `.env` and logs. |
| `THREAT_ASSESSMENT.md` | Threats, controls and residual risks. |
| `../audit_runner_password_reset/REPORT.md` | Actual test results and evidence. |
| `../tools/mock_supabase_auth_server.mjs` | Loopback mock Supabase Auth and PostgREST server for tests. |
| `../tools/test_runner_password_reset.mjs` | Full audit: static checks, config checks, API scenarios, subprocess end-to-end, WebKit iPhone browser flow. |

## Server environment variables

All values stay on the server. Never put a key in a committed file, a chat or
the browser page.

| Name | Required | Meaning |
| --- | --- | --- |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Server-only admin key. Legacy `service_role` JWT or `sb_secret_...`. Rejected if it is a publishable key. |
| `SUPABASE_PUBLISHABLE_KEY` | Yes | Server-only public key that starts with `sb_publishable_`. The browser never receives it. |
| `P32_ADMIN_USER_IDS` | Yes | Comma-separated admin UUID allowlist. Must not contain the target UID. |
| `P32_AUTHORIZATION_TTL_SECONDS` | No | Code lifetime. Default 600. Range 60 to 1800. |
| `P32_AUTHORIZE_MAX_FAILURES` | No | Failed admin approvals allowed in one window. Default 5. |
| `P32_RESET_MAX_FAILURES` | No | Invalid code attempts allowed in one window. Default 10. |
| `P32_FAILURE_WINDOW_SECONDS` | No | Failure window. Default 900. Range 60 to 86400. |
| `P32_UPSTREAM_TIMEOUT_MS` | No | Supabase request timeout. Default 15000. Range 1000 to 60000. |
| `P32_RESET_PORT` | No | Loopback port. Default 8787. `0` picks a free port. |

The server binds `127.0.0.1` only. It does not serve TLS. For a future approved
live staging run, put an approved HTTPS reverse proxy or tunnel in front of
this loopback port so the iPhone can reach it over HTTPS. Do not expose plain
HTTP to a network. The reverse proxy must not log request bodies.

## Run the tests

From the repository root:

```bash
cd research/pareto32/runner_password_reset
npm ci
cd ../../..
node research/pareto32/tools/test_runner_password_reset.mjs
```

- `npm ci` installs only the pinned SDK from the lockfile.
- The test writes `research/pareto32/audit_runner_password_reset/reset_audit.json`,
  `reset_audit.log` and `iphone_preview.png`.
- To skip the browser part: add `--skip-browser` (198 checks).
- The browser part uses Playwright WebKit with the iPhone 13 profile. Set
  `P32_PLAYWRIGHT_MODULE` if Playwright is installed in another folder. On
  this VM, WebKit also needs the temporary library environment from the
  previous iPhone audit. The full command is in the audit report.
- The test never contacts the real project. Test mode requires
  `P32_RESET_TEST_MODE=1`, a loopback mock URL
  (`P32_MOCK_SUPABASE_URL=http://127.0.0.1:<port>`), and test-only keys.

## Run the server for a future approved test

```bash
cd research/pareto32/runner_password_reset
npm ci
SUPABASE_SERVICE_ROLE_KEY='<server-only>' \
SUPABASE_PUBLISHABLE_KEY='sb_publishable_<public>' \
P32_ADMIN_USER_IDS='<admin-uuid>' \
P32_RESET_PORT=8787 \
npm start
```

Startup prints `RESET_SERVER_PORT=<port>`. A bad config prints
`STARTUP_FAILED=<code>` and exits 1. Do not start a live run without explicit
approval and the pre-live checklist in `THREAT_ASSESSMENT.md`.

## Page guide for the iPhone (future approved run only)

1. Open the approved HTTPS URL in Safari on the iPhone. This prototype is not
   deployed, so no URL exists yet.
2. Wait for **Source check** = `SOURCE_VERIFIED` and source code
   `D958-98F2-667B`. If it shows anything else, close the tab and tell the
   reviewer. Do not type a password.
3. **Step 1:** type the admin email and admin password. Tap
   **Create one-time code**. Read the status code.
4. When the status is `AUTHORIZATION_CREATED`, the one-time code is shown in
   the **One-time code** box. It works once and expires.
5. **Step 2:** type the one-time code. Type the new runner password twice.
   Tap **Reset runner password**.
6. Read the status code. `RESET_CONFIRMED` is the only full success code.
   Any `RESET_DONE_*` code means the password was updated but a post-check did
   not pass. Tell the reviewer that exact code at once.
7. If Safari offers to save a password, tap **Not Now**.
8. Close the tab. The page clears inputs when it hides or reloads.

The page shows status codes only. Never send a password, key, code or token in
a message. It is safe to send the status code.

## API

Both routes accept only `POST` with `Content-Type: application/json`, no query
string, and exact JSON keys. Maximum body size is 8192 bytes. Cross-origin
requests are rejected. No cookies or CORS headers are used.

### `POST /api/admin/authorize`

Request: `{ "admin_email": "...", "admin_password": "..." }`

Success (`201`):

```json
{
  "status": "AUTHORIZATION_CREATED",
  "authorization_code": "p32r_<43 base64url characters>",
  "expires_at": "2026-12-21T19:50:00.000Z",
  "expires_in_seconds": 600,
  "target_uid": "fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5"
}
```

### `POST /api/reset`

Request: `{ "authorization_code": "p32r_...", "new_password": "..." }`

Success (`200`): `{ "status": "RESET_CONFIRMED" }`

Password policy: 12 to 72 bytes, at least one letter and one digit, no control
characters.

## Status codes

### Authorize route

| Status | HTTP | Meaning |
| --- | ---: | --- |
| `AUTHORIZATION_CREATED` | 201 | One-time code issued. |
| `INVALID_INPUT` | 400 | Bad JSON or bad fields. |
| `ADMIN_AUTH_FAILED` | 401 | Admin sign-in or token check failed. |
| `ADMIN_NOT_AUTHORIZED` | 403 | Signed-in user is not on the admin allowlist or is not a normal authenticated user. |
| `ADMIN_RATE_LIMITED` | 429 | Supabase Auth rate limit. |
| `ADMIN_AUTH_UNAVAILABLE` | 503 | Supabase Auth timeout or outage. |
| `AUTHORIZE_RATE_LIMITED` | 429 | Too many failed approvals. Wait for the window. |
| `AUTHORIZATION_BUSY` | 429 | Too many active codes (16). |
| `TARGET_NOT_FOUND` | 409 | Target UID not found. |
| `TARGET_MISMATCH` | 409 | Target record does not match the pinned UID or email rules. |
| `TARGET_ROLE_UNEXPECTED` | 409 | Target Auth role or audience is not `authenticated`. |
| `TARGET_CHECK_FAILED` | 503 | Could not read the target record. |

### Reset route

| Status | HTTP | Meaning |
| --- | ---: | --- |
| `RESET_CONFIRMED` | 200 | Password updated, record unchanged, runner role claim and read-only permissions verified. |
| `INVALID_INPUT` | 400 | Bad JSON or bad fields. |
| `AUTHORIZATION_INVALID` | 400 | Code unknown or malformed. |
| `NEW_PASSWORD_WEAK` | 400 | New password fails the policy. Code stays active. |
| `AUTHORIZATION_USED` | 409 | Code was already used. |
| `AUTHORIZATION_EXPIRED` | 410 | Code expired. |
| `RESET_RATE_LIMITED` | 429 | Too many invalid code attempts. |
| `TARGET_NOT_FOUND`, `TARGET_MISMATCH`, `TARGET_ROLE_UNEXPECTED`, `TARGET_CHECK_FAILED` | 409 / 503 | Pre-update target check failed before the update. The code is burned. |
| `RESET_FAILED` | 502 | The update call failed or timed out. The code is burned. |
| `RESET_DONE_UID_CHANGED` | 502 | Password updated, but the UID read back is wrong. |
| `RESET_DONE_ROLE_CHANGED` | 502 | Password updated, but Auth role or audience changed. |
| `RESET_DONE_METADATA_CHANGED` | 502 | Password updated, but `app_metadata` or `user_metadata` changed. |
| `RESET_DONE_EMAIL_CHANGED` | 502 | Password updated, but email or phone changed. |
| `RESET_DONE_IDENTITY_CHANGED` | 502 | Password updated, but the anonymity flag changed. |
| `RESET_DONE_READBACK_FAILED` | 502 | Password updated, but the readback call failed. |
| `RESET_DONE_SIGNIN_FAILED` | 502 | Password updated, but the new password could not sign in. |
| `RESET_DONE_UID_NOT_VERIFIED` | 502 | Password updated, but the token subject or user ID is wrong. |
| `RESET_DONE_ROLE_NOT_VERIFIED` | 502 | Password updated, but the token is not an `ES256` token with role `pareto32_custody_runner`. |
| `RESET_DONE_TOKEN_NOT_VERIFIED` | 502 | Password updated, but the token is expired, anonymous or malformed. |
| `RESET_DONE_RPC_DENIED` | 502 | Password updated, but a read-only custody RPC was denied. |
| `RESET_DONE_RPC_MISSING` | 502 | Password updated, but a custody RPC is missing. |
| `RESET_DONE_SCHEMA_NOT_EXPOSED` | 502 | Password updated, but schema `pareto32_custody` is not exposed. |
| `RESET_DONE_RPC_RESPONSE_INVALID` | 502 | Password updated, but a custody RPC response was invalid. |
| `RESET_DONE_PERMISSION_NOT_RESTRICTED` | 502 | Password updated, but the runner token can read the reservations table directly. |
| `RESET_DONE_PERMISSION_CHECK_FAILED` | 502 | Password updated, but the permission check returned an unexpected status. |
| `RESET_DONE_STORE_UNAVAILABLE` | 502 | Password updated, but the data API returned a server error. |
| `RESET_DONE_VERIFY_UNAVAILABLE` | 502 | Password updated, but verification timed out or the network failed. |

`RESET_DONE_*` means the password **was** changed and a required post-check
failed. The code is used. Review the record and issue a new authorization only
after the cause is clear.

### Page-only and HTTP codes

`IDLE`, `AUTHORIZING`, `RESETTING` (page work states), `PASSWORD_MISMATCH`,
`NETWORK_ERROR`, `REQUEST_TIMEOUT`, `UNEXPECTED_RESPONSE`, `ORIGIN_REJECTED`,
`METHOD_NOT_ALLOWED`, `NOT_FOUND`, `UNSUPPORTED_MEDIA_TYPE`,
`REQUEST_TOO_LARGE`, `INTERNAL_ERROR`, `SOURCE_MISMATCH`,
`SOURCE_CHECK_FAILED`, `SOURCE_CHECK_TIMEOUT`, `SOURCE_CHECK_UNAVAILABLE`,
`SOURCE_ID_MISMATCH`, `CHECKING_SOURCE`, `SOURCE_VERIFIED`.

## Page integrity

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `index.html` | see audit report | `3476c9ff2d57258fa667a67f14061f2072aaaffc0899c40192aa38850006a1fe` |
| `app.js` | 8617 | `ca176b2164bf93f02e97c4d085137cea8ffce6edf2ac5a6f5ee3427b75c56a98` |
| `style.css` | 6205 | `bd1e1f7bd3d09392b7d3ddd4a4bfbb9767e332ba8c05d5c179cf000e580655f4` |
| `integrity.js` | see audit report | `7467645920905a992a9b97926ad1fd1588d9058cbc2bd778208f0645092cfb2a` |
| `robots.txt` | 26 | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |

- Source ID: `D958-98F2-667B` = first 12 hex characters of SHA-256 of
  `app.js_sha256 + "\n" + style.css_sha256 + "\n"`, uppercase, in 4-character
  groups.
- SRI: `style.css` `sha256-vR4fe9PQk5K3093UpL+7l2fjMrqMBdXBec8ADlgGVfQ=`,
  `app.js` `sha256-yhdrIWS/k/Aul8TQhRN86o/85u3yrFpvXuNCe3XFapg=`,
  `integrity.js` `sha256-dGdkWSCQWpkqm5eSatH9FYjZBYy8K9d4II8GRQks+yo=`.
- File changes need new pins, new SRI values and a full test rerun.

## Limits

- Mock tests only. No live credential, admin API call or runner sign-in was
  run.
- Browser tests use the Playwright WebKit iPhone 13 profile, not a physical
  iPhone.
- The one-time code store is in process memory only. A restart invalidates all
  codes. Run one server process per approval flow.
- The admin sign-in supports a normal password grant. It has no TOTP/MFA entry
  step. Use an MFA-capable flow before live use if the admin account has MFA.
- An existing runner session is not revoked by this mechanism. Only the
  verification session made by this mechanism is signed out. Review the
  threat assessment before a live run.
- The prototype does not deploy anything and has no production path.

Full results: [`../audit_runner_password_reset/REPORT.md`](../audit_runner_password_reset/REPORT.md).
Threats and controls: [`THREAT_ASSESSMENT.md`](THREAT_ASSESSMENT.md).
