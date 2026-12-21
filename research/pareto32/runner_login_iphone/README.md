# Pareto 3.2 runner sign-in for iPhone

Research only. NO BET. Temporary access check for ForecastEdge NFL Staging 3.1.

This page checks one existing runner login and its read-only Supabase permissions. It does not reset passwords, change accounts, create reservations, or write data.

## Open the page on the iPhone

1. Open Safari on the iPhone.
2. Open this preview page: <https://pareto32-runner-login-iphone-th8197-preview.freebuff.site/>
3. Wait for the **Source check** box.
   - Good: **SOURCE_VERIFIED** and **Source code: 580B-8837-E1BF**. The input fields turn on.
   - Not good: any other status or source code. Close the tab. Do not type your password. Tell the reviewer.
4. Type the public key. It starts with `sb_publishable_`. Do not type a secret key or a `service_role` key.
5. Type the existing runner email and password.
6. Tap **Sign in and verify**.
7. Read the status code in the box at the bottom.
8. If Safari asks to save the password, tap **Not Now**.
9. Close the tab when you finish.

The page clears the password after each attempt. After `RUNNER_VERIFIED`, it also clears the key and email. It clears all inputs when the tab hides, closes, or reloads.

## Status codes

### Source check

| Status | Meaning | What to do |
| --- | --- | --- |
| `CHECKING_SOURCE` | The page is checking its files. | Wait up to 30 seconds. |
| `SOURCE_VERIFIED` with `580B-8837-E1BF` | The files match the pins. The controls are on. | Continue. |
| `SOURCE_MISMATCH`, `SOURCE_CHECK_FAILED`, `SOURCE_CHECK_TIMEOUT`, `SOURCE_CHECK_UNAVAILABLE`, or `SOURCE_ID_MISMATCH` | The file check failed. The controls stay off. | Close the tab. Do not type your password. Tell the reviewer. |

### Sign-in and read-only permission check

| Status | Meaning | What to do |
| --- | --- | --- |
| `AUTH_OK` | Auth accepted. The permission check is running. | Wait for the next code. |
| `RUNNER_VERIFIED` | Success. Auth accepted. Runner claims are okay. The two read-only RPC checks passed. The direct reservation table read was denied as expected. | Close the tab. No reservation was created. |
| `PERMISSION_NOT_RESTRICTED` | The runner token can read the reservations table directly. | Stop. Tell the reviewer. |
| `SCHEMA_NOT_EXPOSED` | The data schema is not exposed to the API. | Stop. Tell the reviewer. |
| `AUTH_INVALID_CREDENTIALS` | The email or password was not accepted. | Check the typing. Do not try many times. |
| `AUTH_RATE_LIMITED` | Too many attempts. | Wait, then try again. |
| `KEY_NOT_PUBLISHABLE` | The key is not a public `sb_publishable_` key. | Use only the public key. Never use a secret or `service_role` key. |
| `AUTH_INVALID_INPUT` | The email or password is empty or not valid. | Check the input. |
| Any other code | Sign-in or the permission check did not pass. | Stop. Tell the reviewer the exact code. |

Other possible codes include `AUTH_ROLE_REJECTED`, `AUTH_TOKEN_EXPIRED`, `AUTH_CLAIMS_REJECTED`, `AUTH_RESPONSE_INVALID`, `AUTH_TIMEOUT`, `AUTH_NETWORK_ERROR`, `AUTH_REJECTED`, `AUTH_FORBIDDEN`, `AUTH_UNAVAILABLE`, `AUTH_FAILED`, `AUTH_EMAIL_NOT_CONFIRMED`, `AUTH_USER_BANNED`, `AUTH_MFA_FAILED`, `AUTH_AAL_REQUIRED`, `AUTH_REAUTH_REQUIRED`, `AUTH_SIGNUP_DISABLED`, `AUTH_WEAK_PASSWORD`, `AUTH_NO_AUTHORIZATION`, `RPC_DENIED`, `RPC_MISSING`, `RPC_REJECTED`, `RPC_RESPONSE_INVALID`, `STORE_UNAVAILABLE`, `PERMISSION_CHECK_FAILED`, `PERMISSION_TIMEOUT`, and `PERMISSION_NETWORK_ERROR`.

The page shows status codes only. Do not share your password or key in a message. It is safe to share the status code.

## What the page does with your input

- It sends the email and password only to:
  `POST https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token?grant_type=password`
- The auth request has the public key in the `apikey` header, the email and password in the JSON body, no cookies, no referrer, and no redirects.
- It checks the token header and claims: `ES256`, role `pareto32_custody_runner`, not expired, and a non-anonymous subject. Supabase enforces the token signature on each server call.
- It then makes only read-only checks:
  - `POST /rest/v1/rpc/pareto32_server_time` with `{}`.
  - `POST /rest/v1/rpc/pareto32_get_reservation` with `{ "p_season": 2026, "p_week": 16 }`.
  - `GET /rest/v1/reservations?select=season,week&limit=1`.
- If the direct table read is denied with 401, 403, or PostgreSQL code `42501`, the status is `RUNNER_VERIFIED`. If the read is allowed, the status is `PERMISSION_NOT_RESTRICTED`.
- It makes no write call on the reservations table and does not call a write RPC.
- It does not use local storage, session storage, cookies, console logs, or URL values for the key, email, password, or token. The access token stays in memory only for the permission checks, then it is dropped.
- It has no HTML form and no inline script. The key and password fields are masked. Autocomplete is off. The controls stay disabled until the file check passes.

## Page integrity

The page pins these live files:

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `index.html` | 3631 | `8d68653a5c570199db5c0c7ff440273d11087cb32231e1fefdf6d148c17259b8` |
| `app.js` | 11580 | `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a` |
| `style.css` | 4745 | `ee04f82e491230e86c52984739c8e074cbd85eb2d6104b1ce52d3f44ac438f08` |
| `integrity.js` | 3750 | `a0a792ee93719fcace8a2add56f426461ec800018d75798d1a949fcede0ac911` |
| `robots.txt` | 26 | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |

- `app.js` is byte-for-byte the approved file from commit `7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3`.
- `integrity.js` fetches `app.js` and `style.css`, computes SHA-256 in the browser, and compares both with the pins above. The controls turn on only on `SOURCE_VERIFIED`.
- The source code is the first 12 hex characters of SHA-256 of `app.js_sha256 + "\n" + style.css_sha256 + "\n"`, in uppercase 4-character groups: `580B-8837-E1BF`.
- Subresource Integrity on `style.css`, `app.js`, and `integrity.js` also blocks modified bytes before the gate runs.
- A bad file, missing file, timeout, or wrong source code fails closed. The controls stay off and no Supabase request is made.
- The preview host returns strict headers: Content Security Policy, `Cache-Control: no-store, no-transform, max-age=0`, noreferrer, nosniff, frame deny, HSTS, and a strict Permissions Policy. The `no-transform` directive stops the edge host from adding an analytics script to the HTML.
- The host accepts only `GET` and `HEAD` on five fixed files. It returns 405 for writes and 404 for unknown paths, query strings, and private files.

## Scope and limits

- This is a **preview only**. Production is not published.
- Site ID: `853e2774-4469-4637-bc06-00f0989382a4`.
- The preview URL is public but serves only the static login page. It holds no credentials, secrets, or reservation data.
- The page was tested with iPhone 13 browser profiles. It was not tested on a physical iPhone.
- Actual live sign-in was not run in this environment because no publishable key or runner password was available here.
- Full actual results, evidence files, and limits: [`../audit_runner_login_iphone/REPORT.md`](../audit_runner_login_iphone/REPORT.md).
