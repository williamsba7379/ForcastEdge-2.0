# Pareto 3.2 runner password reset audit report

Date: 2026-12-21

Research only. **NO BET.** ForecastEdge NFL Staging 3.1.

**Overall status: PASS — 224 / 224 checks with mock accounts only.** No live
Supabase request, real password reset, deployment, account change, project
auth setting change, reservation or production change occurred.

## Delivered

| Item | Path |
| --- | --- |
| Server-side reset service (official `auth.admin.updateUserById()`) | [`../runner_password_reset/server/reset_service.mjs`](../runner_password_reset/server/reset_service.mjs) |
| Loopback HTTP server | [`../runner_password_reset/server/server.mjs`](../runner_password_reset/server/server.mjs) |
| iPhone page (HTML, JS, CSS, integrity gate, robots) | [`../runner_password_reset/server/page/`](../runner_password_reset/server/page/) |
| Pinned SDK manifest and lockfile | [`../runner_password_reset/package.json`](../runner_password_reset/package.json), [`../runner_password_reset/package-lock.json`](../runner_password_reset/package-lock.json) |
| Operator and iPhone guide | [`../runner_password_reset/README.md`](../runner_password_reset/README.md) |
| Threat assessment | [`../runner_password_reset/THREAT_ASSESSMENT.md`](../runner_password_reset/THREAT_ASSESSMENT.md) |
| Mock Supabase server | [`../tools/mock_supabase_auth_server.mjs`](../tools/mock_supabase_auth_server.mjs) |
| Audit harness (static, config, API, subprocess, browser) | [`../tools/test_runner_password_reset.mjs`](../tools/test_runner_password_reset.mjs) |
| Evidence JSON (34,677 bytes) | [`reset_audit.json`](reset_audit.json) |
| Evidence log (18,394 bytes) | [`reset_audit.log`](reset_audit.log) |
| iPhone screenshot (WebKit, iPhone 13 profile) | [`iphone_preview.png`](iphone_preview.png) |

- Branch: `research/pareto32-final-pilot-integration`
- Base commit before this work: `2af0729dcc46c49d6a3ecb8daee62fac5b054c47`
- Final commit SHA for this work: in the handoff message (the commit that adds
  these files on this branch). Check with `git log -1 --format=%H`.

## Actual results

| Check area | Result | Evidence |
| --- | --- | --- |
| Full audit (mock Supabase + WebKit iPhone 13) | **224 / 224 PASS** | `reset_audit.json`, `reset_audit.log` |
| Non-browser audit (`--skip-browser`) | **198 / 198 PASS** | Same harness before the browser scene |
| Static source, page, key-policy and config guards | 50 checks PASS | `reset_audit.json` |
| API, HTTP hygiene, single-use, expiry, concurrency, post-checks | 145 checks PASS | `reset_audit.json` |
| Real server entry point subprocess end-to-end | 4 checks PASS | `reset_audit.json` |
| WebKit iPhone 13 browser flow, tamper and CSP scenes | 25 checks PASS | `reset_audit.json`, `iphone_preview.png` |
| Live Supabase request | **0** (none made) | Test mode requires loopback mock |
| Real password reset | **NONE** | Mock accounts only |
| Deployment | **NONE** | No site, tunnel or server started for live use |

- Checked at (UTC): `2026-12-21T19:42:53.472Z`
- Summary: `{"status":"PASS","total":224,"passed":224,"failed":0}`
- Target UID checked in mock: `fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5`
- Project ref in code: `lsedvcyicbsjtehtnqox`
- Official SDK: `@supabase/supabase-js@2.121.0`
  (`npm ci` installed 9 packages from the lockfile; Node.js v24.22.1)
- Mock password reset tests used a synthetic admin, synthetic runner and
  synthetic intruder. No real credential or key exists in this environment.

### Static and config checks (50 PASS)

- `reset_service.mjs` has one `admin.auth.admin.updateUserById(TARGET_UID, {
  password: newPassword })` call and imports `createClient` from
  `@supabase/supabase-js`.
- Project ref, Supabase URL and target UID are constants. The service does not
  read `SUPABASE_URL`, a target UID or a mock URL from env in real mode.
- Config rejects: missing or wrong-class service/publishable keys, legacy JWT
  without `role=service_role`, mock URL without test mode, bad test flag, empty
  or invalid admin allowlist, target UID in the admin allowlist, TTL below 60
  or above 1800 seconds, bad port and bad timeout.
- Test mode rejects HTTPS, external host and path mock URLs, real service keys
  and real publishable keys. Test mode accepts short TTLs/windows for expiry
  tests.
- Password policy accepts valid passwords and rejects short, no-digit,
  no-letter, over-72-byte and control-character passwords.
- Page checks: 3 SRI values match bytes; `integrity.js` pins match; source ID
  matches `D958-98F2-667B`; meta CSP equals server CSP and allows only
  `'self'`; no Supabase host or key logic in the page; only
  `/api/admin/authorize` and `/api/reset` are called; all 7 controls start
  disabled; no form, inline script, inline style or inline handler; inputs are
  masked with `autocomplete="off"`; iPhone meta and CSS features are present;
  no console, storage, cookie, URL or HTML sinks in the page JS.
- Committed sources contain no real secret or JWT pattern. `.gitignore`
  excludes `node_modules/`, `.env` and logs. No `.env` file exists.
- Server source has no CORS, `Set-Cookie` or console logging. It binds
  `127.0.0.1` only and logs only fixed fields.

### API and HTTP checks (145 PASS)

Admin approval (37 checks):

- Success: `201 AUTHORIZATION_CREATED`, response has only
  `status`, `authorization_code`, `expires_at`, `expires_in_seconds`,
  `target_uid`. Upstream path sequence is exactly
  `POST /auth/v1/token` → `GET /auth/v1/user` →
  `GET /auth/v1/admin/users/fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5` →
  `POST /auth/v1/logout`.
- Publishable key class is used for Auth calls, service key class for Admin
  calls, session token for independent `/user` check and logout. The admin
  session is revoked.
- Wrong admin password: `401 ADMIN_AUTH_FAILED`; only the token endpoint is
  called. After 3 failures the limiter returns `429 AUTHORIZE_RATE_LIMITED`
  with no upstream call; after the window it allows a valid approval.
- Non-allowlisted authenticated user: `403 ADMIN_NOT_AUTHORIZED`; no target
  read; no code; session revoked. Independent check mismatch or `GET /user`
  failure: `401 ADMIN_AUTH_FAILED`; no target read. Upstream 429:
  `429 ADMIN_RATE_LIMITED`. Upstream timeout: `503 ADMIN_AUTH_UNAVAILABLE`.
- Target preflight blocks code issue: `TARGET_NOT_FOUND` (404),
  `TARGET_CHECK_FAILED` (500), `TARGET_ROLE_UNEXPECTED` (role/aud override),
  `TARGET_MISMATCH` (email empty, anonymous, UID override).
- Extra `target_uid` field, missing field or wrong type: `400 INVALID_INPUT`
  with no upstream call.
- Logs, responses and mock request records contain no admin password, code,
  token, key, email or canary string.

Reset (90 checks):

- Success: `200 RESET_CONFIRMED`, body is exactly
  `{"status":"RESET_CONFIRMED"}`. Upstream sequence after approval:
  `GET /admin/users/<target>` → `PUT /admin/users/<target>` →
  `GET /admin/users/<target>` → `POST /auth/v1/token` (runner sign-in) →
  `POST /rest/v1/rpc/pareto32_server_time` →
  `POST /rest/v1/rpc/pareto32_get_reservation` →
  `GET /rest/v1/reservations?select=season,week&limit=1` →
  `POST /auth/v1/logout`.
- The update PUT body has only `password`. Only the pinned UID path is used.
  The mock runner password changes to the new value. Both admin and runner
  verification sessions are revoked.
- Read-only verification shapes: empty `{}` body for server time,
  `{p_season, p_week}` for get reservation, GET with profile for the table.
- Replay of the same code: `409 AUTHORIZATION_USED`; no second update; mock
  password unchanged.
- Expiry with fake clock: `410 AUTHORIZATION_EXPIRED`; no update; stays
  expired on retry.
- Concurrency: two parallel resets with one code and a 150 ms mock update
  delay give exactly one `200 RESET_CONFIRMED` and one
  `409 AUTHORIZATION_USED`, with one update.
- Invalid or malformed code and rate limit: `400 AUTHORIZATION_INVALID` with
  no upstream call; after the configured failed attempts a valid code gets
  `429 RESET_RATE_LIMITED`; no update.
- Weak passwords: five weak string cases give `400 NEW_PASSWORD_WEAK`, a
  non-string gives `400 INVALID_INPUT`, extra `target_uid` and missing field
  give `400 INVALID_INPUT`; none consume the code; a valid reset then succeeds.
- Update failure 500: `502 RESET_FAILED`; password unchanged; retry is
  `AUTHORIZATION_USED`. Update timeout: `502 RESET_FAILED` within 3 seconds.
  Pre-update target check failure: `409 TARGET_NOT_FOUND`, no update, code
  burned.
- Post-update identity checks (each has its own fresh mock): changed `role`,
  `aud`, `app_metadata`, `user_metadata`, `email`, `phone`, `id`,
  `is_anonymous` return `RESET_DONE_ROLE_CHANGED`,
  `RESET_DONE_ROLE_CHANGED`, `RESET_DONE_METADATA_CHANGED`,
  `RESET_DONE_METADATA_CHANGED`, `RESET_DONE_EMAIL_CHANGED`,
  `RESET_DONE_EMAIL_CHANGED`, `RESET_DONE_UID_CHANGED`,
  `RESET_DONE_IDENTITY_CHANGED`. No runner sign-in or RPC is attempted, the
  code is used, and sessions are revoked.
- Post-reset verification branches return the exact codes:
  `RESET_DONE_ROLE_NOT_VERIFIED` (hook inactive, role override, HS256 token),
  `RESET_DONE_UID_NOT_VERIFIED` (subject override, anonymous token),
  `RESET_DONE_TOKEN_NOT_VERIFIED` (expired token),
  `RESET_DONE_SIGNIN_FAILED`, `RESET_DONE_RPC_DENIED`,
  `RESET_DONE_STORE_UNAVAILABLE`, `RESET_DONE_SCHEMA_NOT_EXPOSED`,
  `RESET_DONE_RPC_RESPONSE_INVALID`, `RESET_DONE_PERMISSION_NOT_RESTRICTED`,
  `RESET_DONE_PERMISSION_CHECK_FAILED`, `RESET_DONE_VERIFY_UNAVAILABLE`.
  The verification session is revoked on each path.
- Logout cleanup failure still gives `RESET_CONFIRMED` (best-effort cleanup).
- Logs contain no password, code, token, key, email or canary string.

HTTP hygiene (17 checks):

- All security headers exact on `/`: CSP, `Cache-Control: no-store,
  no-transform, max-age=0`, `Pragma: no-cache`, `Referrer-Policy:
  no-referrer`, `X-Content-Type-Options: nosniff`, `Permissions-Policy:
  camera=(), microphone=(), geolocation=(), payment=(), usb=()`,
  `Cross-Origin-Resource-Policy: same-origin`,
  `X-Permitted-Cross-Domain-Policies: none`, `X-Frame-Options: DENY`,
  `Strict-Transport-Security: max-age=31536000`.
- No `Set-Cookie` and no CORS headers on any response.
- Static assets served with correct types and no keys. HEAD returns empty 200.
  POST/DELETE on static files return 405 with `Allow: GET, HEAD`.
- GET/PUT on API paths return 405 with `Allow: POST`. Wrong content type
  returns 415. Malformed or empty JSON returns 400.
- Cross-origin `Origin` and `Sec-Fetch-Site: cross-site` return
  `403 ORIGIN_REJECTED`. Same-origin Origin and `Sec-Fetch-Site: same-origin`
  are accepted. `Origin: null` is rejected unless `Sec-Fetch-Site:
  same-origin`.
- Query strings return 404. Server files, `.env`, `package.json`, missing
  paths and parent paths return 404. Oversized bodies return 413
  `REQUEST_TOO_LARGE`. Unknown paths are logged as `UNKNOWN`, not by path.
- Log entries have only `event,http,method,route,status,ts` with fixed route
  labels.

### Subprocess end-to-end (4 PASS)

- Spawned the real `server/server.mjs` with test env and a loopback mock. It
  printed `RESET_SERVER_PORT=<n>`, served the page, issued a code, confirmed a
  reset, rejected the replay, made one update, and had zero mock violations.
- Stdout holds only the port line and fixed JSON log lines; stderr was empty;
  exit code 0. Password, code, token, key, email and canary strings were absent
  from stdout and stderr.
- Without real config the server exits 1 with only
  `STARTUP_FAILED=CONFIG_SERVICE_KEY_INVALID_OR_MISSING` on stderr.

### WebKit iPhone 13 browser checks (25 PASS)

- Engine: Playwright WebKit headless 27.2, iPhone 13 profile.
- User agent:
  `Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1`
- Viewport: 390 x 664; scroll width 390; panel 14..376; no horizontal scroll.
- Control heights: admin email 48, admin password 48, authorize 52, reset code
  48, new password 48, confirm password 48, reset 52 px. Inputs and buttons are
  16 px or larger. Touch, coarse pointer, `hover: none` and secure context are
  active.
- Gate: `SOURCE_VERIFIED` with source ID `D958-98F2-667B`; 7 controls enabled.
  Initial state has no storage, no cookie and the approval box hidden.
- Admin step: admin email/password → `AUTHORIZATION_CREATED`; one-time code
  shown in the approval box; admin password and email cleared; admin password
  absent from DOM and URL; 0 console messages and 0 page errors.
- Reset step: code and two matching passwords → `RESET_CONFIRMED`; all inputs
  cleared; approval box hidden and its code text reset to `PENDING`; no
  password or code in DOM, URL, storage, cookie or console.
- Browser requests: 8 total, all same origin (6 static plus
  `POST /api/admin/authorize` and `POST /api/reset`). No external request and
  no Supabase request.
- Mock state after success: one update with body field only `password`; mock
  runner password equals the new test password; admin and runner verification
  sessions revoked; zero violations. Server logs for the two API calls are
  clean and fixed-shape.
- Replay in the browser shows `AUTHORIZATION_USED`; no second update.
- Client-side validation shows `PASSWORD_MISMATCH`, `NEW_PASSWORD_WEAK` and
  `AUTHORIZATION_INVALID` with no extra API request.
- `pagehide` clears all fields and hides the approval box; `pageshow` resets
  statuses to `IDLE`.
- Tampered `app.js` (served with extra bytes): SRI blocks it and the gate shows
  `SOURCE_MISMATCH`; source code shows `BLOCKED`; all 7 controls stay disabled;
  zero API requests; zero page errors.
- Tampered source ID in HTML: `SOURCE_ID_MISMATCH`; all 7 controls stay
  disabled; zero API requests.
- CSP probe: external host blocked, pinned Supabase origin blocked, inline
  script blocked; zero external requests and zero page errors.
- Final console note: the one expected browser message is
  `Failed to load resource: the server responded with a status of 409 (Conflict)`
  from the deliberate replay. The app made no console messages.
- Screenshot: `iphone_preview.png` (584,819 bytes), full page at 390 px width,
  captured before any credential is typed. It shows Linux fallback fonts, not
  the iOS system font.

### WebKit findings handled during testing

1. **Loopback `Origin: null`.** WebKit sends `Origin: null` with
   `Sec-Fetch-Site: same-origin` for the same-origin loopback HTTP POST. The
   first browser run got `ORIGIN_REJECTED`. Fix: accept `Origin: null` only
   when `Sec-Fetch-Site` is `same-origin`; keep rejecting it otherwise. Both
   reject and accept paths have HTTP checks.
2. **Screenshot-only stylesheet.** Playwright's full-page screenshot injects a
   stylesheet in WebKit, which the strict CSP blocks and logs. That is a
   harness effect, not page behavior. Fix: take the screenshot on a separate
   page after the interactive flow. The interactive flow itself has 0 console
   messages up to the deliberate 409 replay.
3. **Expected 409 message.** The replay returns 409 by design. WebKit logs a
   resource-load error for it. The final console check accepts only that one
   message and confirms it has no secrets.

## Pinned files

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `index.html` | 5160 | `3476c9ff2d57258fa667a67f14061f2072aaaffc0899c40192aa38850006a1fe` |
| `app.js` | 8617 | `ca176b2164bf93f02e97c4d085137cea8ffce6edf2ac5a6f5ee3427b75c56a98` |
| `style.css` | 6205 | `bd1e1f7bd3d09392b7d3ddd4a4bfbb9767e332ba8c05d5c179cf000e580655f4` |
| `integrity.js` | 3837 | `7467645920905a992a9b97926ad1fd1588d9058cbc2bd778208f0645092cfb2a` |
| `robots.txt` | 26 | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |

- Source ID: `D958-98F2-667B` = first 12 hex characters of
  `SHA-256(app.js_sha256 + "\n" + style.css_sha256 + "\n")`, uppercase, in
  4-character groups.
- SRI `style.css`: `sha256-vR4fe9PQk5K3093UpL+7l2fjMrqMBdXBec8ADlgGVfQ=`
- SRI `app.js`: `sha256-yhdrIWS/k/Aul8TQhRN86o/85u3yrFpvXuNCe3XFapg=`
- SRI `integrity.js`: `sha256-dGdkWSCQWpkqm5eSatH9FYjZBYy8K9d4II8GRQks+yo=`

## Reproduce

From the repository root:

```bash
cd research/pareto32/runner_password_reset
npm ci
cd ../../..
node research/pareto32/tools/test_runner_password_reset.mjs --skip-browser
```

Full WebKit run on this VM (same temporary libraries as the prior iPhone
login audit):

```bash
LD_LIBRARY_PATH=/tmp/p32-login-test/browsers/webkit-2413/minibrowser-wpe/sys/lib:/tmp/p32-login-test/browsers/webkit-2413/minibrowser-wpe/lib:/tmp/apt/sysroot/usr/lib/x86_64-linux-gnu:/tmp/apt/sysroot/lib/x86_64-linux-gnu \
__EGL_VENDOR_LIBRARY_FILENAMES=/tmp/apt/sysroot/usr/share/glvnd/egl_vendor.d/50_mesa.json \
EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=true \
LIBGL_DRIVERS_PATH=/tmp/apt/sysroot/usr/lib/x86_64-linux-gnu/dri \
FONTCONFIG_PATH=/tmp/apt/sysroot/etc/fonts \
FONTCONFIG_FILE=/tmp/apt/sysroot/etc/fonts/fonts.conf \
XDG_DATA_DIRS=/tmp/apt/sysroot/usr/share:/usr/share \
PLAYWRIGHT_BROWSERS_PATH=/tmp/p32-login-test/browsers \
PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1 \
P32_PLAYWRIGHT_MODULE=/tmp/p32-login-test/node_modules/playwright \
P32_BROWSER=webkit \
node research/pareto32/tools/test_runner_password_reset.mjs
```

On a host with Playwright and its WebKit system libraries installed, only
`npm ci` and the last `node` command are needed. The harness writes
`audit_runner_password_reset/reset_audit.json`, `reset_audit.log` and
`iphone_preview.png`.

## Safety confirmations

- All 224 checks ran in test mode against a loopback mock Supabase server with
  mock accounts. Zero live Supabase requests were made.
- No real password was reset. No real account, email, role or session was
  changed.
- No deployment, preview site, tunnel or public URL was created for this work.
- No project-wide authentication setting, email template, signup rule, hook or
  key was changed. No account was created.
- No reservation was created or changed. No write RPC was called. Zero real
  reservations remain untouched.
- No paid service was used. No ATS work was done. No production file or
  production deployment was touched.
- No secret, real key, password, code or token is in any committed file. Test
  placeholders only: `sb_publishable_test_only_public_key_0000000000000000`
  and `test-only-service-key-not-real-0000000000000000` in the mock and test
  harness.
- `git diff --check` and a secret-pattern scan were run before commit.

## Limitations

- **Mock only.** No live Supabase Auth, Admin API, target record, hook or
  custody RPC was exercised. The real target user metadata, email and
  hook status are not verified here. A live run needs the pre-live checklist
  in `THREAT_ASSESSMENT.md`.
- **No physical iPhone.** Tests use the Playwright WebKit iPhone 13 profile
  over loopback HTTP. The screenshot uses Linux fonts. A real run needs an
  approved HTTPS reverse proxy in front of the loopback server.
- **Post-update failures are not rolled back.** `RESET_DONE_*` means the
  password changed and a required check failed. The code is burned. Review and
  reissue approval as needed.
- **Existing runner sessions are not revoked.** Only the mechanism's own
  verification session is signed out. Revoking older sessions would be a
  separate approved action.
- **In-memory only.** One-time codes and limit windows live in one process.
  A restart invalidates codes. No persistent local audit store exists.
- **No admin MFA entry step.** The admin sign-in is a normal password grant.
  Use an MFA-capable flow before live use if the admin has MFA.
- **Token signature.** The reset server decodes token header and payload over
  pinned TLS and relies on Supabase PostgREST to enforce the signature on the
  read-only permission calls. It does not verify the JWKS signature itself.
- **JavaScript memory.** Password, code and token strings cannot be zeroed.
  They are cleared from references and never logged, stored or returned, but
  process memory or core dumps are outside this code's control.
