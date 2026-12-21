# Pareto 3.2 iPhone runner sign-in audit report

Date: 2026-12-21

Research only. NO BET. Temporary access check for ForecastEdge NFL Staging 3.1.

**Overall status: PASS for every check that can run without live credentials.** Live credential sign-in and live permission checks were **not run** because no publishable key, runner email, or runner password was available in this environment.

## Delivered

- Live preview URL: <https://pareto32-runner-login-iphone-th8197-preview.freebuff.site/>
- Freebuff Sites site ID: `853e2774-4469-4637-bc06-00f0989382a4`
- Environment: `preview` only. The `production` environment has `deployed_at: null`, `published: false`, and no operations. Production was not deployed or published.
- Source code ID: `580B-8837-E1BF`
- Approved base commit: `7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3`
- Branch: `research/pareto32-final-pilot-integration`
- iPhone guide: [`../runner_login_iphone/README.md`](../runner_login_iphone/README.md)
- Live screenshot: [`iphone_preview_live.png`](iphone_preview_live.png) (390x664 viewport, full page)
- Live-browser console/network report: [`live_chromium_report.json`](live_chromium_report.json) and [`live_chromium.log`](live_chromium.log)

## Actual results

| Check | Result | Evidence |
| --- | --- | --- |
| Local WebKit iPhone 13 Safari-engine audit | **96 / 96 PASS** | [`runner_login_audit.json`](runner_login_audit.json), [`runner_login_audit.log`](runner_login_audit.log) |
| Live HTTPS files, hashes, SRI, source ID, headers, route blocking | **20 / 20 PASS** | [`live_integrity_report.json`](live_integrity_report.json), [`live_integrity.log`](live_integrity.log) |
| Live deployed browser check, iPhone 13 profile, native HTTPS | **10 / 10 PASS** | [`live_chromium_report.json`](live_chromium_report.json) |
| Live credential sign-in and live permission check | **NOT RUN** | No publishable key, runner email, or runner password in this environment |
| Physical iPhone Safari | **NOT RUN** | No physical iPhone available |

### Local WebKit iPhone 13 audit: 96 / 96 PASS

- Browser: Playwright WebKit headless version 27.2, iPhone 13 device profile.
- Observed user agent: `Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1`
- Checked at: `2026-12-21T17:44:53.591Z`
- Summary: `{"status":"PASS","total":96,"passed":96,"failed":0,"live_credential_test":"NOT_RUN_NO_CREDENTIALS"}`
- The audit served the real `worker.js` on a loopback HTTP test harness with fixed test headers. Browser flows used synthetic mock responses for the pinned Supabase origin. No live Auth token was issued or tested. No live write occurred.

Coverage included:

- **Source integrity fail-closed:** tampered `app.js` gives `SOURCE_MISMATCH`; missing `app.js` gives `SOURCE_CHECK_FAILED`; tampered source ID gives `SOURCE_ID_MISMATCH`. In each case all four controls stay disabled and zero Supabase requests are made.
- **Input gate:** secret keys and legacy anonymous JWTs are rejected before any network request and cleared from the DOM. Empty password and invalid email make no network request. The password is cleared after a rejected key.
- **Auth contract:** one `POST /auth/v1/token?grant_type=password` request; public key only in `apikey`; body has only email and password; no referrer or cookie; status codes only; password, key, email, and token are not in storage, cookies, URL, DOM after use, or console.
- **Auth rejection:** invalid credentials, rate limit, normal authenticated user role, expired token, `HS256` token, malformed auth body, timeout, and network failure map to stable status codes. No raw server message, email, password, or token is shown.
- **Success path with mock data:** exact four-request sequence — Auth, `rpc/pareto32_server_time`, `rpc/pareto32_get_reservation`, then `GET /rest/v1/reservations?select=season,week&limit=1`. All requests go to the pinned origin. The RPC bodies are read-only. No write RPC or table mutation occurs. The results are `RUNNER_VERIFIED`, inputs cleared, no storage/cookie/global, no token output.
- **Restriction branches:** direct table read allowed gives `PERMISSION_NOT_RESTRICTED`; unexposed schema gives `SCHEMA_NOT_EXPOSED`; denied `pareto32_server_time` stops after 2 requests; denied `pareto32_get_reservation` stops before the table check.
- **CSP:** blocks an external host, blocks a non-whitelisted Supabase path, and blocks inline script injection. The probe makes no Supabase request.
- **Worker hygiene:** POST, PUT, PATCH, and DELETE return 405; HEAD returns 200 with no body; unknown paths, query strings, and private files return 404. The worker saw only the expected four write-hygiene requests.
- **Live read-only Supabase probes:** Auth, RPC, and table CORS preflights returned 200 with `access-control-allow-origin: *`; JWKS returned 200 with one `ES256` key. These probes sent no credentials and changed no data.

### Live HTTPS integrity check: 20 / 20 PASS

- Checked at: `2026-12-21T17:45:51.414Z`
- Method: Node HTTPS `fetch`, with default headers for asset checks and iPhone Safari navigation headers for `/` (`User-Agent`, `Accept: text/html`, `Sec-Fetch-*`).
- Summary: `{"status":"PASS","total":20,"passed":20,"failed":0,"source_id":"580B-8837-E1BF"}`

Live routes and bytes:

| Route | HTTP | Bytes | SHA-256 | Matches source |
| --- | ---: | ---: | --- | --- |
| `/` | 200 | 3631 | `8d68653a5c570199db5c0c7ff440273d11087cb32231e1fefdf6d148c17259b8` | Yes |
| `/index.html` | 200 | 3631 | `8d68653a5c570199db5c0c7ff440273d11087cb32231e1fefdf6d148c17259b8` | Yes |
| `/app.js` | 200 | 11580 | `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a` | Yes; approved commit hash |
| `/style.css` | 200 | 4745 | `ee04f82e491230e86c52984739c8e074cbd85eb2d6104b1ce52d3f44ac438f08` | Yes |
| `/integrity.js` | 200 | 3750 | `a0a792ee93719fcace8a2add56f426461ec800018d75798d1a949fcede0ac911` | Yes |
| `/robots.txt` | 200 | 26 | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` | Yes |

Integrity values checked against the live response:

- Source ID: `580B-8837-E1BF` = first 12 hex characters of `SHA-256(app.js_sha256 + "\n" + style.css_sha256 + "\n")`, uppercase, in 4-character groups.
- `index.html` source ID attribute matches the two live asset hashes.
- SRI for `style.css`: `sha256-7gT4LkkSMOhsUphHOcjgdMvYXrLWEEsc5S0/RKxDjwg=`
- SRI for `app.js`: `sha256-tHpXYd0hXxt3pwJzZFcwa0il7bhiflulWvNrrAPfIZo=`
- SRI for `integrity.js`: `sha256-oKeS7pNxn8rOiirdVvQmRh7IAAGNdXmNGpSfzt4KyRE=`
- All three SRI values match the live bytes.
- `integrity.js` pins match the live `app.js` and `style.css` hashes.
- All four controls are `disabled` in the live HTML.
- `robots.txt` contains `Disallow: /`.

Live headers observed on `/`:

- `content-type: text/html; charset=utf-8`
- `content-security-policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/rpc/ https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/reservations; img-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'; object-src 'none'; manifest-src 'none'; media-src 'none'; worker-src 'none'`
- Meta CSP in the HTML is identical to the header.
- `cache-control: no-store, no-transform, max-age=0`
- `pragma: no-cache`
- `referrer-policy: no-referrer`
- `x-content-type-options: nosniff`
- `permissions-policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`
- `x-frame-options: DENY`
- `strict-transport-security: max-age=31536000`
- `cross-origin-resource-policy: same-origin`
- `x-permitted-cross-domain-policies: none`

Blocked requests:

- `POST`, `PUT`, `PATCH`, `DELETE` on `/`: all 405, with `Allow: GET, HEAD` and no `Set-Cookie`.
- `HEAD /`: 200 with an empty body.
- `/README.md`, `/deploy.json`, `/worker.js`, `/integrity.json`, `/missing`, `/?x=1`: all 404.

### Live deployed browser check: 10 / 10 PASS

- Checked at: `2026-12-21T17:46:49.021Z`
- Browser: Playwright Chromium headless version 161.0.8219.4, iPhone 13 profile (390x664, iPhone Safari user agent, touch, mobile).
- Summary: `{"status":"PASS","total":10,"passed":10,"failed":0}`
- The page loaded over native HTTPS at the preview URL.
- The gate reached `SOURCE_VERIFIED` with source ID `580B-8837-E1BF`.
- All four controls were enabled after the gate.
- Layout fit: viewport 390x664, scroll width 390, panel 14..376, no horizontal scroll.
- Control heights: key 48 px, email 48 px, password 48 px, button 52 px. All text is 16 px or larger.
- Touch start, coarse pointer, and secure context were active.
- Before sign-in: local storage keys 0, session storage keys 0, cookie empty, status `IDLE`.
- Requests before sign-in: 6, all same-origin (`/`, `style.css`, `app.js`, `integrity.js`, then `app.js` and `style.css` again for the integrity check). External requests: 0. Supabase requests: 0.
- Console messages: 0. Page errors: 0.

### Edge finding and fix during live testing

The first live browser run, before the final preview deploy, showed that Cloudflare automatically added its Web Analytics beacon script (`static.cloudflareinsights.com/beacon.min.js`) to the HTML response for browser navigation requests. The strict CSP blocked the script, so it did not run, but it caused one external request event and two CSP console errors. The source file was not changed by this injection in the raw server response, but browser-delivered HTML was modified by the edge.

Fix:

- Added `no-transform` to the Worker `Cache-Control` header: `no-store, no-transform, max-age=0`.
- Removed the obsolete `interest-cohort=()` item from `Permissions-Policy`, which caused an unrecognized-feature warning in Chromium. The policy is now `camera=(), microphone=(), geolocation=(), payment=(), usb=()`.
- Redeployed only the `preview` environment.

Recheck after the fix:

- An iPhone Safari user-agent request returned HTML with SHA-256 `8d68653a5c570199db5c0c7ff440273d11087cb32231e1fefdf6d148c17259b8`, byte-identical to the committed `index.html`. Beacon count: 0.
- The live integrity check passed `live_browser_html_not_modified_by_edge`.
- The live browser check passed with 0 external requests, 0 console messages, and 0 page errors.
- The local WebKit audit was rerun after the Worker change and passed 96 / 96.

## Safety confirmations

- No live credential sign-in occurred during this work.
- No password reset, account change, email change, real reservation, or database write occurred.
- Live requests to Supabase were limited to read-only CORS `OPTIONS` preflights and a JWKS `GET` during the local audit. The live preview checks made zero Supabase requests.
- Zero real reservations were created or changed.
- No production deployment or production change occurred. Production shows `deployed_at: null`, `published: false`, and no operations.
- No paid service was used. The page uses a Freebuff Sites preview and the already pinned Supabase project.
- No ATS work was done.
- No password, access token, publishable key, or secret key is in any committed file. The live page accepts the public key at run time only.
- The approved `app.js` is unchanged: `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a`.

## Pinned files

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `index.html` | 3631 | `8d68653a5c570199db5c0c7ff440273d11087cb32231e1fefdf6d148c17259b8` |
| `app.js` | 11580 | `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a` |
| `style.css` | 4745 | `ee04f82e491230e86c52984739c8e074cbd85eb2d6104b1ce52d3f44ac438f08` |
| `integrity.js` | 3750 | `a0a792ee93719fcace8a2add56f426461ec800018d75798d1a949fcede0ac911` |
| `robots.txt` | 26 | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |
| `worker.js` | see commit | Controlled Worker; not served as a public file |

## Limitations and not-run items

- **No live credentials:** no publishable key, runner email, or runner password was available here. The live Auth sign-in and live read-only permission checks against the real runner account were not run. The page will accept the public key at run time on the iPhone.
- **Mock Supabase responses:** browser auth and permission flows in the local audit used synthetic responses for the pinned Supabase origin. No live Auth token was issued or tested.
- **Not a physical iPhone:** the iPhone tests use browser device profiles. Playwright WebKit is close to iOS Safari, but it is not real iPhone hardware. Tested viewport: 390x664.
- **WebKit HTTPS limit in this VM:** the local Playwright WebKit build in this VM has no TLS module, so it cannot open HTTPS directly. The Safari-engine test used a loopback HTTP harness serving the real Worker and real bytes. The live HTTPS browser check used Chromium with the iPhone 13 profile. The live files are byte-identical to the WebKit-tested files, and the live headers were checked directly.
- **Screenshot fonts:** `iphone_preview_live.png` was captured with Linux fallback fonts. The layout, colors, and tap sizes are from the live page. On a real iPhone, `-apple-system` uses the iOS system font, so letter shapes differ slightly from this screenshot.
- **Safari password prompt:** iOS may still offer to save the password even with `autocomplete="off"`. The page tells the user to choose **Not Now**.
- **Network visibility:** the page itself does not log, store, or display the password, key, email, or token. The browser, the preview host, and Supabase can see normal HTTPS request data needed to deliver and authenticate the request.

## Reproduce the live check

From the repository root:

```bash
node research/pareto32/tools/verify_runner_login_iphone_live.mjs
```

This script fetches the live preview, checks all five public files against the committed source, checks SRI and the source ID, checks headers and blocked routes, and writes `live_integrity_report.json` and `live_integrity.log`. It uses no credentials and makes no Supabase request.

Local WebKit audit source: `research/pareto32/tools/test_runner_login_iphone.mjs` (needs Playwright WebKit and the temporary `/tmp` libraries used in this audit). Live browser check source: `research/pareto32/tools/test_runner_login_iphone_live.mjs`.
