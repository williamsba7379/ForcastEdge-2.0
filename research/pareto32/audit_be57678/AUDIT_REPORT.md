# Pareto 3.2 audit — runner JWT expiration repair and no-rotation runner authentication

- Audit date: 2026-12-20 (UTC)
- Audited commit: `be57678ced120b4e5d4f4150cbe6387436b4096a`
- Repair commit: `4309f3b62c29554b9e6df7cdb1a56f649024eda9` (`Require finite future runner JWT expiration`)
- Previous audit base: `0d5e58cae926c00eb4a9a45eece14d47d1d23842`; clock-repair base: `69e877d16117307c5755e40f15e6d7a90abe37a1`
- Branch: `research/pareto32-final-pilot-integration`
- Module tested: `research/pareto32/custody_store.py` (SHA-256 `d49e0a17ea37f6b3681bebd5f4bc5cf2e2749809e3b8bed9bfc72f0348ccd72f`)
- Boundary preserved: research only, NO BET; free resources only; no ATS work; no paid services; no production deployment; no real reservations; no signing-key rotation; independent evidence review, December 23 deadline, Model B, KILLA B, frozen predictions and historical benchmarks unchanged.

## 1. Result summary

| Area | Result | Evidence |
| --- | --- | --- |
| JWT expiration repair against actual repository module | **20/20 PASS** with **1 low-severity finding F2** | `jwt_expiration_audit.json`, `.log` |
| Full Pareto 3.2 suite | **34 tests OK** | `test_pareto32_full.log` |
| Full SQL security/concurrency/isolation harness | **63/63 PASS** | `sql_security_concurrency.json`, `.log` |
| Clock-contention audit rerun | **30/30 PASS** | `audit_clock_contention.json`, `.log` |
| Pareto 3 pilot regression | **30 tests OK** | `regression_pareto3_test_pilot.log` |
| Pareto 3 readiness regression | **27 tests OK** | `regression_pareto3_readiness.log` |
| Pareto 3 rehearsal | **30/30 PASS** | `regression_pareto3_rehearse.log`, `rehearsal_synthetic.json` |
| Pareto 3.1 timestamp regression | **15 tests OK** | `regression_pareto31_timestamp.log` |
| Replay regression script | **OK** (groups of 20, 30 and 5 tests) | `regression_replay.log` |
| Live free TSA crypto test (synthetic fixture) | **PASS**, 9/9 checks; `freetsa`, `open-tsa`, `sigstore` verified | `live_p32_crypto.log`, `live_p32_crypto/live_p32_crypto_report.json` |
| Local Custom Access Token Hook SQL test | **20/20 PASS** in PGlite | `hook_sql_audit.json`, `.log` |
| Auth alternatives investigation | **14/14 local checks PASS**; 9 alternatives assessed; live auth ready = `false` | `auth_alternatives_audit.json`, `.log` |
| Local Custom OIDC provider format test | **7/7 PASS** in Node; live integration not tested | `oidc_local_audit.json`, `.log` |
| Live `store-status` | Rejected `CONFIG_MISSING` (names only) | `store_status_missing_env.log` |
| Readiness command | Ran OK; `live_ready=false`; research **GO**, live pilot **NO-GO**, production **NO-GO**, unattended **NO-GO** | `readiness.json`, `readiness.log`, `reviewer_alternatives_live.json` |

## 2. JWT expiration repair verification

Commit `4309f3b` changed `custody_store._validate_jwt` from:

```python
if exp is not None:
    if type(exp) not in (int, float) or exp <= time.time():
        raise CustodyStoreError("CONFIG_INVALID", ...)
```

to:

```python
exp = payload.get("exp")
import math
if type(exp) not in (int, float) or not math.isfinite(exp) or exp <= time.time():
    raise CustodyStoreError("CONFIG_INVALID", "PARETO32_CUSTODY_JWT requires a finite future exp")
```

The independent audit imports the actual repository module and checks:

- Future integer and future float `exp` are accepted.
- Missing, null, boolean (`true`/`false`), string, list, object, `NaN`, `+Infinity`, `-Infinity`, zero, negative and past `exp` are rejected with `CustodyStoreError` code `CONFIG_INVALID`.
- Wrong role (`service_role`) is rejected.
- The actual `SupabaseCustodyStore` constructor and `from_env` reject a runner JWT with missing `exp`.
- Actual CLI `pareto32_cli.py store-status` exits `1` with `status=REJECTED`, `code=CONFIG_INVALID` before any network call when `PARETO32_CUSTODY_JWT` has no `exp`.

**Finding F2 (low, non-blocking):** `_validate_jwt` raises an uncaught `OverflowError: int too large to convert to float` for a 400-digit integer `exp` (`10**400`), instead of `CustodyStoreError` code `CONFIG_INVALID`. The constructor still fails closed and creates no store and makes no network call, so this is not a bypass. It does make malformed configuration report a generic CLI error instead of a clean `CONFIG_INVALID`. A future hardening can check `isinstance(exp, float) and not math.isfinite(exp)` (or catch `OverflowError`) and reject integer values above a safe bound.

The owner-provided `research/pareto32/jwt_expiration_verification.log` at `be57678` used a focused extracted-function test. This audit replaces that evidence with tests against the actual imported module plus the full regression suite.

## 3. Full regression evidence

All local checks passed:

- `pareto32`: `test_first_lock`, `test_custody_store`, `test_integration`, `test_p32_crypto` — 34 tests OK.
- SQL harness `verify_p32_sql.mjs` — 63/63 PASS.
- Clock audit `audit_clock_contention.mjs` — 30/30 PASS (actual migration and wrapper; PGlite local single-backend limits remain as in the prior audit).
- `pareto3/test_pilot` — 30 tests OK.
- `pareto3/readiness/test_readiness` — 27 tests OK.
- `pareto3/readiness/rehearse.py` — 30/30 PASS.
- `pareto31/test_timestamp_custody` — 15 tests OK.
- `pareto3/replay.sh` — three OK groups (20, 30, 5 tests).
- `tools/live_p32_crypto.py` — PASS on synthetic rehearsal fixture; 9/9 checks; three live free TSA authorities verified. These are not real Week 16 receipts.
- SQL migration is unchanged between `69e877d` and `be57678`. Only `custody_store.py` and the verification log changed.

Readiness at `2026-12-20T11:24:59Z`: `live_ready=false`, window state `PRE_WINDOW`. Blockers: missing Supabase credentials, no independent evidence reviewer, missing original Model B Week 16 archive, and window not open until `2026-12-22T16:00:00Z`. Hard cutoff remains `2026-12-23T16:00:00Z` (11:00 America/New_York), with no extension.

## 4. Restricted runner authentication without rotating project signing keys

### 4.1 Current live evidence (read-only)

- Public JWKS `GET /auth/v1/.well-known/jwks.json` returns HTTP 200 with one `ES256` key, `kid=6c1ccfa7-8c9f-457d-9891-5f603491d119`. The project currently verifies asymmetric tokens signed by Supabase.
- Public OIDC discovery `GET /auth/v1/.well-known/openid-configuration` returns HTTP 200 for the Auth issuer.
- `/auth/v1/settings` and `/rest/v1/` return HTTP 401 `No API key found in request` without an API key.
- Environment has only `GH_PUSH_TOKEN`; `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `PARETO32_CUSTODY_JWT` are missing. `pareto32_cli.py store-status` therefore reports `CONFIG_MISSING`, naming only the three variables.
- No live credential, publishable key, legacy JWT secret, Auth user, hook or third-party auth integration is present.

### 4.2 Feasibility matrix

| Alternative | Rotates existing keys? | Free? | Feasible now with existing resources? | Local evidence / status |
| --- | --- | --- | --- | --- |
| **Supabase Auth Custom Access Token Hook for one dedicated user** | No | Yes, Auth Hooks are listed for Free plan | **No** — needs owner SQL/hook config, dedicated user and publishable key | **Recommended candidate.** Local PGlite hook SQL 20/20 PASS; hook output claims accepted by actual module. Live Supabase Auth acceptance not tested. |
| Legacy JWT secret HS256 owner-minted token | No | Yes | **Conditional / blocked** — no legacy secret in env; public JWKS cannot prove legacy acceptance | Synthetic HS256 token format and payload accepted by actual module; server signature acceptance unknown. Lower security. |
| Import new signing key without rotating | Would need rotation to be accepted | Yes | **No** | Rejected by documented Supabase behavior: standby key signatures are not accepted until Rotate keys. |
| Sign with existing hosted ES256 private key | No | Yes | **No** | Private key is held by Supabase and cannot be exported. |
| Custom OIDC provider in Third-Party Auth | No | Confirm free tier; no paid service bought | **No** — no ready public issuer using existing free resources; needs owner Supabase access | Local Node OIDC discovery/JWKS/ES256/tamper test **7/7 PASS**; live integration not tested and no public issuer was created. |
| Normal Supabase Auth token with `authenticated`/`anon` role | No | Yes | **No** | Actual module and migration reject these roles; runner RPC execute is revoked. |
| Secret key or legacy `service_role` token | No | Yes | **No** | Actual module rejects with `CONFIG_INVALID`; bypasses RLS and violates restricted-runner design. |
| Direct Postgres login for runner role | No | Yes | **No** | Migration creates runner as `NOLOGIN`; outside restricted RPC design and needs DB credentials. |
| Rotate/import new current signing key | **Yes** | Yes | **No** | Explicitly forbidden by this request; rejected. |

### 4.3 Recommended path: Custom Access Token Hook (no key rotation)

This path uses Supabase Auth's existing ES256 signing key. Supabase Auth signs the token; a Postgres hook changes only the `role` claim for one dedicated runner user. The migration already grants `pareto32_custody_runner` to `authenticator`, gives runner only schema `USAGE` and execute on four RPCs, and revokes table access.

**Exact owner configuration in staging project `lsedvcyicbsjtehtnqox`:**

1. **Create one dedicated Auth user.** In Dashboard -> Authentication -> Users, add one email/password user for the runner. Use a strong random password held only by the owner. Keep email confirmation enabled and do not enable public sign-up for this user. Record the user UUID. Do not use a real person's account and do not share the password in project runtime secrets.

2. **Create the hook function and grants (staging SQL only).** Replace the placeholder UUID with the dedicated user UUID:

   ```sql
   create or replace function public.pareto32_runner_access_token_hook(event jsonb)
   returns jsonb
   language plpgsql
   stable
   set search_path = ''
   as $$
   declare
     claims jsonb;
   begin
     claims := event->'claims';
     if event->>'user_id' = '<dedicated-runner-user-uuid>'
        and claims->>'sub' = '<dedicated-runner-user-uuid>'
        and claims->>'role' = 'authenticated'
        and claims->>'is_anonymous' = 'false'
     then
       claims := jsonb_set(
         claims,
         '{role}',
         to_jsonb('pareto32_custody_runner'::text),
         true
       );
     end if;
     return jsonb_build_object('claims', claims);
   end;
   $$;

   grant usage on schema public to supabase_auth_admin;
   grant execute on function public.pareto32_runner_access_token_hook(jsonb)
     to supabase_auth_admin;
   revoke execute on function public.pareto32_runner_access_token_hook(jsonb)
     from public, anon, authenticated, service_role, pareto32_custody_runner;
   ```

   Keep all required claims intact. Do not use `security definer`; Supabase recommends against it. The hook reads no table, so it needs no table grant or RLS policy. The function does not use the `?` operator, avoiding the SQL Editor caveat in Supabase docs.

3. **Enable the hook.** In Dashboard -> Authentication -> Hooks -> **Custom Access Token**, select Postgres function `public.pareto32_runner_access_token_hook` and save. Supabase Auth calls this hook for every token issuance in the project. The function leaves all other users unchanged; keep its condition exact so no other account gets the runner role. The function is available on the Free plan per Supabase hook documentation.

4. **Obtain a short-lived runner access token.** Sign in the dedicated user against the Auth token endpoint with the publishable key in `apikey`:

   ```sh
   # Owner-side command. Do not print or log the password or returned tokens.
   # POST https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token?grant_type=password
   # Headers: apikey: <SUPABASE_PUBLISHABLE_KEY>, Content-Type: application/json
   # Body: {"email":"<runner-user-email>","password":"<owner-held-password>"}
   ```

   Decode the returned `access_token` locally without printing it. Require header `alg=ES256` and `kid=6c1ccfa7-8c9f-457d-9891-5f603491d119` (or the current project key), and payload `role=pareto32_custody_runner`, numeric future finite `exp`, and the dedicated `sub`. The hook fires on password sign-in and token refresh.

5. **Set project secrets and smoke-test read-only.** Set in Freebuff Settings -> Project settings -> Secrets:
   - `SUPABASE_URL=https://lsedvcyicbsjtehtnqox.supabase.co`
   - `SUPABASE_PUBLISHABLE_KEY=<sb_publishable_... from Dashboard -> Settings -> API Keys>`
   - `PARETO32_CUSTODY_JWT=<access_token from step 4>`

   Run `cd research/pareto32 && python3 pareto32_cli.py store-status`. Require `status: STORE_OK`, project ref `lsedvcyicbsjtehtnqox`, valid `server_now`, expected `window_open`/`after_cutoff`, and `reservation_present: false`. This command calls only `pareto32_server_time` and `pareto32_get_reservation`; it never reserves. Do not call reserve before the real window.

6. **Refresh before expiry.** Default Supabase Auth access tokens expire after one hour. The current collector client accepts one static token and has no refresh loop. Before `verify` and `grade`, the owner must refresh with `POST /auth/v1/token?grant_type=refresh_token` (same publishable `apikey`; body `{"refresh_token":"<refresh_token>"}`), confirm the new token still has role runner and future finite `exp`, and update `PARETO32_CUSTODY_JWT`. Keep the refresh token and user password owner-side. This manual refresh keeps unattended execution NO-GO.

**Live smoke-test caveat:** Supabase's official Custom Access Token Hook page lists a JSON-schema example where `role` is `anon` or `authenticated`, but its HTTP example also rewrites `role`, and public reports show a custom `role` claim reaches PostgREST when the matching Postgres role exists. Our local PGlite test proves the hook logic, claim preservation, grants, authenticator membership and role switch, but it does not prove the live Supabase Auth service accepts the runner role claim. The owner must run the step 5 read-only smoke test before relying on this path. If Auth rejects the claim schema or PostgREST denies the role, stop and use the fallback below.

### 4.4 Conditional fallback: legacy HS256 secret

- Check Dashboard -> Project Settings -> JWT Keys (`/settings/jwt`). Use this only if the legacy JWT secret is still visible to the owner and **not revoked**. The public JWKS shows only ES256, so it cannot prove HS256 acceptance. Supabase docs say the old symmetric key remains accepted as previously used until revoked.
- Owner signs a short-lived HS256 JWT offline with header `{"alg":"HS256","typ":"JWT"}` and payload `{"role":"pareto32_custody_runner","exp":<finite future unix seconds>,"iat":<unix seconds>}`. Place only that short-lived token in `PARETO32_CUSTODY_JWT`; keep the legacy secret owner-side only.
- Run read-only `store-status`. A 401 means the legacy secret is revoked or not accepted.
- Security: the legacy shared secret can mint other roles if legacy keys remain enabled. This is weaker than asymmetric signing and is not recommended. Never use legacy `anon` or `service_role` keys as the runner token.

### 4.5 Alternative Custom OIDC provider

- Requirements: a public HTTPS OIDC issuer serving `/.well-known/openid-configuration` and a JWKS URI; asymmetric JWT signing with a `kid` header; JWTs with `role=pareto32_custody_runner`, finite future `exp`, `iat`, `iss` and `sub`.
- Owner adds it in Dashboard -> Authentication -> Sign In / Providers -> Third-Party Auth -> Add provider -> **Custom OIDC** (or Management API) on the staging project. No project signing-key rotation is needed.
- Local Node test confirms the format, ES256 signature verification from exported JWKS and tamper rejection (7/7 PASS). The ephemeral key was not saved and no public issuer was deployed.
- Existing free resources have no ready public issuer or provider account. A static HTTPS issuer (for example free GitHub Pages with `.nojekyll`) plus an owner-held key is technically possible, but it needs owner-side publication and Supabase owner configuration; it was not created or tested live. Managed providers (Auth0, Firebase, Clerk, Cognito, WorkOS) need new accounts/credentials and are not existing resources. Confirm free-plan eligibility before use.

### 4.6 Rejected alternatives

- **Import standby key without rotation:** Supabase docs state a new key is not used for signatures until Rotate keys; cannot use without rotation.
- **Existing hosted ES256 private key:** not exportable; only Supabase Auth can sign with it.
- **Normal `authenticated`/`anon` Auth token:** actual module rejects; RPC execute revoked from those roles.
- **Secret key / `service_role`:** actual module rejects with `CONFIG_INVALID`; bypasses RLS.
- **Direct Postgres runner login:** migration defines runner as `NOLOGIN`; requires changing the security model and database credentials.
- **Rotating project signing keys:** explicitly forbidden by this request; prior audit recommendation withdrawn for this constraint.

## 5. Live staging status, reservations and blockers

- This audit made **no live write calls** and created **zero real reservations**. `store-status` with missing environment variables made no network RPC call.
- The latest live database evidence is still the owner log at `69e877d`: migration `00a6ac3` applied, RLS on, reservations `0`, protocol `pareto32-custody-v1`, prewindow wrapper rejected. This audit could not independently query live staging because no Supabase credentials exist in env.
- Supabase staging custody remains `BLOCKED_CONFIG_MISSING` until the owner supplies credentials and configures an accepted runner JWT path.
- Independent reviewer remains unavailable: only collector account `williamsba7379`; no other collaborators, organizations, invitations or `GH_RECEIPT_TOKEN`; free timestamp/notary services do not review evidence.
- Original frozen Model B Week 16 archive remains missing on checked branches.
- Capture window remains closed until `2026-12-22T16:00:00Z`; hard cutoff is `2026-12-23T16:00:00Z` with equality rejected and no extension.

## 6. GO/NO-GO certification

| Area | Verdict | Basis |
| --- | --- | --- |
| Research/JWT expiration repair (local) | **GO** | 20/20 actual-module checks; full local regression suite passes. Finding F2 is low-severity and fail-closed. |
| Custom Access Token Hook configuration | **GO for owner-side staging smoke test only** | 20/20 local PGlite SQL checks and actual-module claims check pass. Live Auth/PostgREST acceptance not tested; requires the exact owner steps and read-only `store-status`. |
| Live pilot | **NO-GO** | No live Supabase REST credentials or owner hook setup; no live auth smoke test; no independent reviewer; missing original Model B archive; window closed until `2026-12-22T16:00:00Z`; deadline `2026-12-23T16:00:00Z`. |
| Production | **NO-GO** | Out of scope; no production deployment or changes permitted. |
| Unattended execution | **NO-GO** | Auth access tokens expire and need manual refresh; no automated credential or reviewer flow; manual dual control required. |
| Preserved boundaries | **YES** | Research only; NO BET; independent evidence review, December 23 deadline, Model B, KILLA B, frozen predictions, historical benchmarks and zero-real-reservation rule intact. No ATS work, paid services, key rotation or production changes. |

## 7. Logs, commits and reproduction

Audit logs are under `research/pareto32/audit_be57678/`. Tools are under `research/pareto32/tools/`.

- `jwt_expiration_audit.json`, `.log` — `tools/audit_jwt_expiration.py`, actual repository module, 20/20 PASS, finding F2.
- `hook_sql_audit.json`, `.log` — `tools/audit_hook_sql.mjs`, local PGlite hook SQL + actual migration, 20/20 PASS.
- `auth_alternatives_audit.json`, `.log` — `tools/audit_auth_alternatives.py`, 14/14 local checks and 9 alternatives.
- `oidc_local_audit.json`, `.log` — `tools/audit_oidc_local.mjs`, local Custom OIDC format test, 7/7 PASS; no key saved, no public issuer.
- `test_pareto32_full.log` — 34 tests OK.
- `sql_security_concurrency.json`, `.log` — 63/63 PASS.
- `audit_clock_contention.json`, `.log` — 30/30 PASS.
- `regression_pareto3_test_pilot.log` — 30 tests OK.
- `regression_pareto3_readiness.log` — 27 tests OK.
- `regression_pareto3_rehearse.log`, `rehearsal_synthetic.json` — 30/30 PASS.
- `regression_pareto31_timestamp.log` — 15 tests OK.
- `regression_replay.log` — `pareto3/replay.sh`, three OK groups.
- `readiness.log`, `readiness.json`, `reviewer_alternatives_live.json`.
- `live_p32_crypto.log`, `live_p32_crypto/live_p32_crypto_report.json` — synthetic fixture, PASS.
- `store_status_missing_env.log` — `CONFIG_MISSING`, no network RPC.

Reproduction:

```sh
cd research/pareto32
python3 tools/audit_jwt_expiration.py --out audit_be57678/jwt_expiration_audit.json
P32_NODE_MODULES=/tmp/pglite-p32/node_modules node tools/audit_hook_sql.mjs --out audit_be57678/hook_sql_audit.json
python3 tools/audit_auth_alternatives.py --out audit_be57678/auth_alternatives_audit.json --hook-output audit_be57678/hook_sql_audit.json
node tools/audit_oidc_local.mjs --out audit_be57678/oidc_local_audit.json
```

Official references checked 2026-12-20:

- https://supabase.com/docs/guides/auth/auth-hooks
- https://supabase.com/docs/guides/auth/auth-hooks/custom-access-token-hook
- https://supabase.com/docs/guides/auth/signing-keys
- https://supabase.com/docs/guides/auth/third-party/custom-oidc
- https://supabase.com/docs/guides/auth/third-party/overview
- https://supabase.com/docs/guides/auth/jwts
- https://supabase.com/docs/guides/api/api-keys
- https://supabase.com/docs/guides/api/using-custom-schemas

Research only. NO BET.
