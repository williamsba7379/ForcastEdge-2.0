# Threat assessment: Pareto 3.2 single-account runner password reset

Research only. **NO BET.** ForecastEdge NFL Staging 3.1.

Date: 2026-12-21

Scope: the research code in `runner_password_reset/` and its mock-account test
harness. The code is not deployed. No live Supabase request, real password
reset, account change, project auth setting change, reservation or production
change was made.

## 1. Purpose and boundary

The mechanism resets the password of exactly one existing Supabase Auth user:
UID `fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5` in staging project
`lsedvcyicbsjtehtnqox`. It uses the official
`auth.admin.updateUserById(uid, { password })` method from
`@supabase/supabase-js@2.121.0`.

The design is deliberately narrow:

- One fixed target UID and one fixed project URL, compiled into the server.
- One server-side admin allowlist. The admin may not be the target UID.
- One mutation call with only `{ password }` in the body.
- One use per authorization code. Codes expire.
- Read-only checks after the update. No other writes.
- No account creation, no password reset email, no project settings, no
  database table access, no reservation RPC calls, no production path.

## 2. Assets

| Asset | Why it matters |
| --- | --- |
| Target account `fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5` and its runner permissions | A wrong change could give or remove access, or break the runner role `pareto32_custody_runner`. |
| Supabase service-role / secret key | Full project admin power. Must stay server-side. |
| Supabase publishable key | Public by design, but here it is also kept server-side because the browser never talks to Supabase. |
| Admin email, password and session tokens | Could be used to approve a reset or access the admin account. |
| One-time authorization code | Grants one reset while active. |
| New runner password | Becomes the runner sign-in secret. |
| Runner access token and refresh token from the verification sign-in | Short-lived session; must not be logged or stored. |
| Admin allowlist, project URL, target UID | Authorization policy. Must not be editable by a browser or request. |
| Custody permissions and reservations | Must stay unchanged; zero real reservations must remain. |

## 3. Actors and trust boundaries

Actors:

- **Administrator**: holds an account on the server-side allowlist. Trusted to
  authorize a reset after Supabase Auth verifies the login.
- **Runner / iCloud account owner**: enters the one-time code and new password
  on the iPhone page.
- **Anonymous internet user**: has no valid admin login and no code.
- **Network or browser attacker**: can read or change traffic only if TLS is
  broken, or can run script only through a browser flaw or extension.
- **Local server or host attacker**: can read process memory or environment.
  Out of scope for a web control, but limited by keeping keys in env only and
  by not writing secrets to disk.
- **Supabase**: trusted upstream at the pinned HTTPS origin. It validates
  admin logins, issues tokens that the server decodes for claims, and enforces
  token signatures on each RPC and table call.

Trust boundaries:

1. **iPhone browser ↔ loopback server.** Same-origin JSON only. No cookies,
   no CORS, strict CSP with `connect-src 'self'`, Origin/Host and
   `Sec-Fetch-Site` checks. In a real staging run the public side must be an
   approved HTTPS reverse proxy or tunnel that forwards to the loopback port.
2. **Loopback server ↔ Supabase.** Direct HTTPS requests to the compiled
   project URL only. `guardedFetch` rejects any other origin and rejects
   redirects. The admin key never crosses boundary 1.
3. **Mock tests ↔ real project.** Test mode is explicit. It requires
   `P32_RESET_TEST_MODE=1`, a loopback HTTP mock URL and test-only key
   prefixes. Real mode ignores any mock URL and rejects mock URLs when test
   mode is off. No test made a real network request.

## 4. Controls implemented

- **Fixed target:** `TARGET_UID`, `PROJECT_REF` and `SUPABASE_URL` are
  constants. No env or request field can replace them. Both request bodies use
  an exact-key schema, so an extra `target_uid` is rejected.
- **Official update method:** one `admin.auth.admin.updateUserById(TARGET_UID,
  { password })` call. The SDK validates the UID as a UUID. The mock server
  confirms the path is `/auth/v1/admin/users/<target>` and the body has only
  the `password` field.
- **Independent admin verification:** the server exchanges the admin email and
  password with the pinned Supabase Auth password grant. It then calls
  `GET /auth/v1/user` with the returned token and requires the same user ID,
  role `authenticated`, audience `authenticated`, not anonymous, and membership
  in `P32_ADMIN_USER_IDS`. The target UID is rejected from the allowlist at
  startup.
- **Server-side keys:** the service key and publishable key come from server
  env only. The browser code has no key, no bearer logic and no Supabase host.
  Keys are rejected if placed in the wrong slot (`sb_publishable_` as service
  key, `sb_secret_` or JWT as publishable key).
- **Single-use expiring code:** `p32r_` plus 32 random bytes (base64url). Only
  its SHA-256 hash is kept, in an in-memory `Map`. TTL is 60 to 1800 seconds
  (default 600). The reset handler claims the code synchronously, before any
  await or network call. A replay or concurrent request gets
  `AUTHORIZATION_USED`. Any failure after the claim burns the code. At most 16
  active codes are kept.
- **Rate limits:** failed admin approvals (default 5 per 900 seconds) and
  invalid reset codes (default 10 per 900 seconds) are limited in memory.
- **No secret logging:** the server logger writes only `ts`, `event`, `route`
  (a fixed label), `method`, `http` and `status`. It never receives request
  bodies, headers, query strings, emails, codes, passwords or tokens. Raw
  Supabase error messages are never returned or logged. The page has no
  `console` calls, no storage, no cookies, no URL data and no HTML sinks.
- **Browser hygiene:** no `<form>`, no inline script or style, all inputs
  masked, `autocomplete="off"`, CSP with `default-src 'none'` and
  `connect-src 'self'`, plus `no-store, no-transform`, `no-referrer`, `nosniff`,
  frame deny, HSTS, CORP and a strict Permissions Policy. SRI pins and a
  SHA-256 integrity gate keep controls disabled unless the source ID matches.
- **Password handling:** the admin password is cleared from the input before
  the request and from memory after use. The reset page clears the code and
  both password fields before the request; the server clears local references
  in `finally` blocks. Response bodies carry status codes only (the authorize
  response also carries the new one-time code, by design).
- **Unchanged identity checks:** before the update the server stores a
  snapshot of `id`, `aud`, `role`, `email`, `phone`, `app_metadata`,
  `user_metadata` and `is_anonymous`. It rejects a bad baseline before any
  update. After the update it reads the record again and fails closed with a
  specific `RESET_DONE_*` code if any field changed.
- **Role and permission verification:** after the update the server signs in
  once with the new password. It decodes the token header and payload and
  requires `alg = ES256`, `sub = target UID`, `role = pareto32_custody_runner`,
  `is_anonymous = false` and a future `exp`. It then calls only the two
  read-only custody RPCs and a direct table read that must be denied. The
  Supabase data API enforces the token signature on each call.
- **Session cleanup:** the mechanism revokes its own admin sign-in session and
  its own runner verification session with `admin.auth.admin.signOut(token,
  "local")`. Failure of this cleanup does not change the result code.
- **HTTP hardening:** loopback bind only, 8 KiB body limit, 8 KiB header limit,
  request and header timeouts, fixed asset routes loaded into memory (no path
  from the request reaches the filesystem), 404 for query strings and private
  paths, 405 on wrong methods, 415 on wrong content type, no CORS and no
  `Set-Cookie`.
- **CSRF:** JSON content type, no cookies, no CORS, Origin must match Host when
  present, and `Sec-Fetch-Site` must be `same-origin` or `none`. WebKit sends
  `Origin: null` on loopback HTTP same-origin POSTs; that case is accepted
  only when `Sec-Fetch-Site` is `same-origin`. Requests with `Origin: null`
  alone, or with `cross-site` fetch metadata, are rejected.
- **Supply chain:** one runtime dependency, `@supabase/supabase-js@2.121.0`,
  pinned with a lockfile. Node.js >= 22 is required.

## 5. Threat table

| # | Threat | Control | Residual risk |
| --- | --- | --- | --- |
| 1 | Reset the wrong account | Compiled target UID and project URL; strict request keys; admin allowlist excludes target; mock asserts only `/admin/users/<target>` is called. | If the staging record is missing or changed, the flow fails closed (`TARGET_NOT_FOUND`, `TARGET_MISMATCH`, `TARGET_ROLE_UNEXPECTED`). A live run must still confirm the UID with the owner. |
| 2 | Approve without being an admin | Supabase Auth password grant, then independent `GET /auth/v1/user`; server-side UUID allowlist; normal `authenticated` role required. | Compromise of the admin account or device is not stopped. Rate limits slow guessing. The prototype has no TOTP/MFA entry step; an MFA-enrolled admin needs an MFA-capable flow before live use. |
| 3 | Guess, replay or double-use a code | 256-bit random code; only its hash stored; TTL; atomic claim before any await; concurrent replay test; failed-guess window; active-code cap. | In-memory store is single-process only. A restart drops all codes. The reset limiter is global to the process, so an attacker who can reach the server can trigger a temporary lockout; this is a low-impact availability risk. |
| 4 | Steal the service key or admin token | Service key only in server env; browser CSP `connect-src 'self'`; no key or bearer code in the page; `guardedFetch` pins origin and rejects redirects; keys never in responses or logs. | Host or process memory access, operator shell mistakes, or a reverse proxy that logs request bodies can expose secrets. Use a trusted host and a proxy that does not log bodies. |
| 5 | Leak password, code or token to logs or storage | Fixed-field server logs; no raw upstream error messages; no console calls in the page; no local/session storage or cookies; inputs cleared at once; `pagehide` clears; response bodies are status-only except the code returned once to the admin page. Mock canary strings check all logs, responses and page content. | Browser or OS password-save prompts still appear; the page tells the user to choose **Not Now**. Server memory, core dumps, and Supabase's own logs are outside this code's control. The one-time code is visible on the admin page by design until used or hidden. |
| 6 | Change UID, role or permissions during reset | Readback snapshot comparison for UID, Auth role/audience, metadata, email, phone, anonymity; token claim check for `pareto32_custody_runner`; read-only RPC and denied-table checks. | The password update and post-checks are not one transaction. If a post-check fails, the password stays changed and the result is `RESET_DONE_*`. The check depends on the staging custom access token hook being active. Direct Postgres grants are covered by the SQL audit, not by this mechanism. |
| 7 | Make other account or project changes | Only `updateUserById(TARGET_UID, { password })`; no email, metadata, app_metadata, ban, create, delete, invite or project settings calls. Mock rejects missing password or wrong UID. | Pre-existing runner sessions are **not** revoked by this mechanism; only its own verification session is signed out. If a live run must revoke older sessions, get explicit approval for a separate action. |
| 8 | Cross-site request or UI tampering | No CORS; no cookies; JSON-only POST; Origin/Sec-Fetch-Site checks; strict CSP; no form; SRI plus SHA-256 gate; tampered-source tests stay locked. | A compromised browser extension, local malware or a modified device can still observe typed secrets. Physical access to an unlocked iPhone is out of scope. |
| 9 | Server-side request forgery or credential exfiltration | Compiled Supabase URL; `guardedFetch` rejects other origins; HTTPS only in real mode; redirects rejected; test mode requires loopback HTTP and test keys. | DNS or certificate compromise for the pinned Supabase host, or a host with a broken trust store, is outside this code. |
| 10 | Resource exhaustion | 8 KiB body and header limits, timeout on upstream calls, active-code cap, failure windows, status-only errors. | The server has no TLS, auth gateway or distributed rate limit. A public deployment must sit behind an approved HTTPS proxy with its own limits and monitoring. |
| 11 | Dependency compromise | One pinned official SDK, lockfile, no transitive runtime additions beyond its existing dependencies, `npm ci` only. | npm registry or maintainer compromise is a supply-chain risk; review the lockfile before install. |
| 12 | Repudiation or weak audit trail | Fixed per-request log line plus Supabase Auth and Admin logs outside this code. | There is no persistent local audit store by design (no database writes). Forensics rely on Supabase logs and the host's stdout. |
| 13 | Reuse of code after a failed attempt | Code is claimed before network calls and stays burned on any later failure. | A failed attempt forces a new admin approval. This is deliberate fail-closed behavior. |

## 6. What the tests prove and what they do not

Proven with mock accounts (224/224 checks, WebKit iPhone 13 profile):

- The code uses the official SDK admin update method once, with the pinned UID
  and a password-only body.
- Config guards reject missing or wrong-class keys, target-in-allowlist, bad
  TTLs, non-loopback mock URLs and test mode without test keys.
- Admin sign-in, independent `/auth/v1/user` verification, allowlist rejection
  and rate limiting behave as designed.
- Codes are single-use, expire, burn on later failure, and survive weak
  password attempts without being consumed.
- Concurrent replay has exactly one winner and one update.
- Post-update identity and permission failures map to exact stable codes and
  the code stays used.
- Logs, responses, DOM, console, URL, cookies and storage contain no test
  password, code, token, key or canary value.
- HTTP headers, CSP, routing, method and body rejection, origin checks and
  fixed-shape logs behave as designed.
- The real server entry point starts in test mode, runs the full flow, and
  refuses to start without valid config.
- The iPhone page works end to end in WebKit with touch profile, 16 px inputs,
  48 px fields, 52 px buttons and no horizontal overflow. Tampered `app.js`,
  tampered source ID, external hosts, Supabase origin and inline scripts are
  blocked. Controls stay locked on tamper.

Not proven here:

- No live Supabase request, admin login, admin API call or runner sign-in.
- The real target user record was not read. Its metadata and email are
  unknown to this test.
- The custom access token hook is assumed active for a live run. If it is not
  active, a live run would update the password and then report
  `RESET_DONE_ROLE_NOT_VERIFIED`.
- No physical iPhone. No real HTTPS reverse proxy. No MFA/TOTP admin flow.
- No live concurrency beyond the loopback mock.
- No cryptographic check of the runner token signature in the reset server
  itself; it trusts Supabase Auth over pinned HTTPS and then uses the token
  against Supabase PostgREST, which verifies signatures. The token header
  algorithm and claims are checked locally.

## 7. Pre-live checklist (requires explicit written approval)

1. Confirm the target UID and staging project with the owner out of band.
2. Confirm the custom access token hook is active and returns
   `pareto32_custody_runner` only for the target UID; confirm the four custody
   RPC permissions and denied table access from the SQL audit.
3. Pick an admin account on the allowlist that is not the target. If it has
   MFA, use an MFA-capable flow first. Do not disable MFA for this.
4. Put an approved HTTPS reverse proxy or tunnel in front of `127.0.0.1`.
   Confirm it does not log request bodies and does not cache or transform
   responses. Disable public access after the run.
5. Set `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_PUBLISHABLE_KEY`,
   `P32_ADMIN_USER_IDS` and optional limits in the server environment only.
   Keep them out of chat, shell history, files and logs.
6. Confirm the baseline: target exists, UID matches, role is
   `authenticated`, reservations count is 0. Record only status codes and
   booleans.
7. Run the page on the iPhone. Expect `SOURCE_VERIFIED` with source ID
   `D958-98F2-667B`. Expect `AUTHORIZATION_CREATED`, then `RESET_CONFIRMED`.
8. Record only status codes. Never record the new password, admin password,
   code or tokens.
9. Re-check UID, role, permissions and zero reservations. If the result is
   `RESET_DONE_*`, stop and review. Existing runner sessions are not revoked
   by this mechanism; ask before any separate revocation.
10. Stop the server, remove temporary env values, close the tunnel, and keep
    evidence free of secrets. No production path is part of this work.
