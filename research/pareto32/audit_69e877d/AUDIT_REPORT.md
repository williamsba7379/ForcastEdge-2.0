# Pareto 3.2 independent audit — commit `69e877d16117307c5755e40f15e6d7a90abe37a1`

- Audit date: 2026-12-20 (UTC)
- Audited commit: `69e877d16117307c5755e40f15e6d7a90abe37a1`
- Clock-repair commits: `f99d488ff67df3333611cd62da88a41aaee834ff`, `00a6ac3ac903bf8aeb9603eed194985bb650c1da`
- Audited branch: `research/pareto32-final-pilot-integration`
- Scope: independent local SQL/clock-contention test, full local regressions, restricted runner authentication research, live blockers.
- Boundary preserved: research only, NO BET; free resources only; no production changes; no ATS work; no paid services; independent review, Model B, KILLA B, frozen predictions and historical benchmarks unchanged.
- Live project touched by this audit: **No.** All reservation tests ran in local ephemeral PGlite databases. No live credential existed in the environment.

## 1. Result summary

| Area | Result | Evidence |
| --- | --- | --- |
| Actual wrapper server-clock repair under contention | **30/30 PASS** | `audit_clock_contention_69e877d.json`, `.log` |
| Existing SQL security/concurrency/isolation harness | **63/63 PASS** | `sql_security_concurrency.json`, `.log` |
| Pareto 3.2 Python suite | **34 tests OK** | `test_pareto32_full.log` |
| Pareto 3 pilot regression | **30 tests OK** | `regression_pareto3_test_pilot.log` |
| Pareto 3 readiness regression | **27 tests OK** | `regression_pareto3_readiness.log` |
| Pareto 3 rehearsal | **30/30 PASS** | `regression_pareto3_rehearse.log`, `rehearsal_synthetic.json` |
| Pareto 3.1 timestamp regression | **15 tests OK** | `regression_pareto31_timestamp.log` |
| Replay regression script | **OK** (groups of 20, 30 and 5 tests) | `regression_replay.log` |
| Live free TSA crypto test (synthetic fixture) | **PASS**, 9/9 checks; 3 authorities verified | `live_p32_crypto.log`, `live_p32_crypto/live_p32_crypto_report.json` |
| Readiness command | Ran OK; `live_ready=false`; research **GO**, live pilot **NO-GO**, production **NO-GO**, unattended **NO-GO** | `readiness.json`, `readiness.log`, `reviewer_alternatives_live.json` |
| Auth probe | Public JWKS has one ES256 key; local client accepts runner JWT with no `exp` (**finding F1**) | `auth_probe.json` |
| Live staging verification | **Not independently performed**; no Supabase credentials in env | Section 4; owner log at `69e877d` |

## 2. Server-clock repair audit

The repaired public wrapper `pareto32_custody.pareto32_reserve_first_lock` now:

1. Takes `pg_catalog.pg_advisory_xact_lock(320026, p_week)` before reading the reservation clock.
2. Calls `pareto32_reserve_first_lock_at(..., pg_catalog.clock_timestamp())` with a clock read after lock acquisition.
3. Rechecks `pg_catalog.clock_timestamp() >= p_cutoff_at` after the insert and raises `DEADLINE_CLOSED: cutoff crossed during reservation`.
4. Relies on the function exception to roll back the insert and release the transaction lock.

The new audit tool runs the **actual migration verbatim** and calls the **actual public wrapper** in PGlite 0.6.3. It controls the real SQL `clock_timestamp()` through Node `Date.now`.

Verified checks include:

- The controlled Node clock drives actual `pg_catalog.clock_timestamp()`.
- Wrapper rejects before-window calls; insertion just before cutoff succeeds; exact cutoff and after-cutoff calls fail with `DEADLINE_CLOSED` and leave zero rows.
- Wrapper takes advisory transaction lock `classid=320026`, `objid=week`; rollback leaves no row and no lock.
- Duplicate week fails with `RESERVATION_EXISTS` and keeps one original row.
- 20-connection race through the actual wrapper: exactly **1 winner**, **19** `RESERVATION_EXISTS`, one stored row, no advisory lock left.
- Contention crossing cutoff with first host **commit**: waiter gets `DEADLINE_CLOSED: server time is at or after the cutoff`; only the first host row exists and is reserved before cutoff.
- Contention crossing cutoff with first host **rollback**: waiter gets `DEADLINE_CLOSED`; zero rows remain (no stale insert).
- Cutoff crossing between the `_at` clock read and the final recheck, forced by an audit-only slow `BEFORE INSERT` trigger with `pg_sleep(0.20)` and a scaled clock: `DEADLINE_CLOSED: cutoff crossed during reservation`; zero rows; no lock left.

No blocking SQL defect was found in the new repair.

Disclosed limits and notes:

- PGlite is local PostgreSQL-compatible WASM, not live Supabase. It has one backend session, so an open host-A transaction serializes host-B until host-A ends. This tests the fresh clock read after waiting and advisory-lock metadata, not true multi-backend throughput. The 20-connection race also runs on this single-backend server.
- The post-insert recheck test adds an audit-only trigger. The migration file itself is unchanged.
- A waiter that loses a race and reaches cutoff receives `DEADLINE_CLOSED`, not `RESERVATION_EXISTS`, even when the winner committed. Both are safe rejections. Callers must use the read-only reservation lookup and must not treat `DEADLINE_CLOSED` as proof that no reservation exists.

## 3. Secure restricted runner authentication

### 3.1 Findings

- Public JWKS probe (`GET https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/.well-known/jwks.json`) returned HTTP 200 with one `ES256` key: `kid=6c1ccfa7-8c9f-457d-9891-5f603491d119`. The project already verifies asymmetric signatures. The hosted private key is not exportable.
- Without an API key, `/rest/v1/` and `/rest/v1/rpc/pareto32_server_time` return HTTP 401 `No API key found in request`. The API is reachable, but schema exposure and RPC permissions cannot be checked without credentials.
- Local client checks (`auth_probe.json`):
  - Runner JWT with role `pareto32_custody_runner` and future `exp`: accepted.
  - Runner JWT **without `exp`**: accepted. **Finding F1**: `custody_store._validate_jwt` validates `exp` only when present. Configuration must always include a short-lived `exp`. Recommend a future code hardening to reject a missing `exp`.
  - `service_role` JWT, `anon` JWT and expired runner JWT: rejected with `CONFIG_INVALID`.
- The client sends the publishable key in `apikey` and the runner JWT in `Authorization: Bearer`. It pins the URL host to `lsedvcyicbsjtehtnqox.supabase.co` and rejects `sb_secret_` keys and `service_role`/anonymous JWT roles.
- Migration grants are tight: runner has schema `USAGE` and execute on four public RPCs only; table and sequence privileges are revoked from all API roles including the runner; RLS is enabled; internal `_at` cores are revoked from API roles.

### 3.2 Exact configuration requirements

Owner action in project `lsedvcyicbsjtehtnqox` (ForecastEdge NFL Staging 3.1):

1. **Migration and grants.** The owner log at `69e877d` says migration commit `00a6ac3` is applied. Confirm read-only with SQL:
   ```sql
   select pg_has_role('authenticator', 'pareto32_custody_runner', 'MEMBER') as authenticator_member;
   select has_schema_privilege('pareto32_custody_runner', 'pareto32_custody', 'USAGE') as runner_usage;
   select count(*) as reservations from pareto32_custody.reservations;
   ```
   Require `authenticator_member=true`, `runner_usage=true`, and reservations count `0` before any live lock. Keep the migration's grants. Do **not** apply Supabase's generic custom-schema example grants for `anon`, `authenticated` or `service_role`.

2. **Expose the schema to the Data API.** In Supabase Dashboard -> **Project Settings -> Data API** (the settings page is `/settings/api`) -> **Exposed schemas**, add `pareto32_custody` and save. Keep the other required schemas. This lets PostgREST see the RPCs. Table grants stay revoked and RLS stays enabled.

3. **Create a runner JWT that Supabase will accept.**
   - **Recommended path:** generate an owner-held ES256 key pair with Supabase CLI, for example `supabase gen signing-key --algorithm ES256`. Store the private JWK owner-side only, never in the repo, chat, logs or project runtime secrets. In Dashboard -> **JWT Signing Keys**, import the key as a new standby signing key. A newly created/imported standby key is not used for new signed tokens until keys are rotated; click **Rotate** to make it current (Supabase documents that the old key stays accepted during rotation, then can be revoked). Record the imported key's `kid`.
   - **Mint the runner JWT** with the imported private key using Supabase CLI or any ES256 JWT library. Required JWT header:
     ```json
     {"alg":"ES256","kid":"<imported signing key kid>","typ":"JWT"}
     ```
     Required payload claims:
     ```json
     {"role":"pareto32_custody_runner","exp":<future unix seconds>,"iat":<unix seconds>}
     ```
     Use a short lifetime (for example 30 minutes). Always include `exp`; never omit it (finding F1). Do not use `anon`, `authenticated` or `service_role`; do not add user impersonation claims. `sub` may be omitted or a non-user service label; it must not be a real user UUID.
   - **Alternative:** an existing legacy HS256 JWT secret, only if the owner confirms it is still enabled and accepts the weaker shared-secret model. This is not recommended because the project already uses an asymmetric JWKS. A third-party OIDC provider with a custom role claim also works, but adds an external dependency. Free timestamp authorities are not an authentication provider.

4. **Set Freebuff project secrets** (Settings -> Project settings -> Secrets):
   - `SUPABASE_URL=https://lsedvcyicbsjtehtnqox.supabase.co`
   - `SUPABASE_PUBLISHABLE_KEY=<sb_publishable_... from Dashboard -> Settings -> API Keys>`
   - `PARETO32_CUSTODY_JWT=<minted short-lived runner JWT>`
   - Optional: `PARETO32_PROJECT_REF=lsedvcyicbsjtehtnqox` (if set, it must match), `PARETO32_CUSTODY_TIMEOUT=30` (seconds, 1..120).
   - Never set `sb_secret_...`, legacy `service_role`, or `SUPABASE_ACCESS_TOKEN` for collector use. The publishable key is safe to expose, but still keep it in project secrets. Do not put the publishable key in `Authorization`; that header carries only the runner JWT. `GH_RECEIPT_TOKEN` is optional and only for a private reviewer repository.

5. **Verify read-only; create no reservations:**
   ```sh
   cd research/pareto32
   python3 pareto32_cli.py store-status
   ```
   This calls only `pareto32_server_time` and `pareto32_get_reservation`; it never calls reserve. Require `status: STORE_OK`, project ref `lsedvcyicbsjtehtnqox`, valid `server_now`, expected `window_open`/`after_cutoff`, and `reservation_present: false`. A pre-window reserve test is forbidden by the wrapper and should not be used as a credential test.
   - `STORE_AUTH_DENIED` (401/403): check JWT signature, `alg`/`kid`, `role`, future `exp`, key rotation state, `apikey` header, and authenticator membership.
   - `STORE_RPC_MISSING` (404): check that `pareto32_custody` is in Exposed schemas and schema cache reloaded.
   - Note: the Data API OpenAPI root `GET /rest/v1/` rejects publishable keys with 401 by design. The client uses RPC routes, so this does not block it.

6. **Operational rules.** Keep the private signing key owner-side and offline. Issue short-lived runner JWTs and rotate them. Revoke old signing keys only after rotation is stable. Never print keys or tokens in logs. Do not create any real reservation before the window or to test authentication.

### 3.3 Auth checks not performed

No publishable key or runner JWT was available. The audit did not mint a live token, call a live RPC, verify live schema exposure, or verify live runner role membership. Those checks need the three project secrets and the owner-side signing-key setup above. The public JWKS and unauthenticated HTTP probes are the only live network checks in `auth_probe.json`.

## 4. Live staging status and blockers

`research/pareto32/live_staging_verification.log` at `69e877d` records:

- Migration at `00a6ac3` applied successfully after the dollar-quoting fix.
- Live SQL: reservations `0`; RLS `true`; anon schema usage `false`; runner table insert `false`; server protocol `pareto32-custody-v1`; server time `2026-12-20T10:55:01.609776+00:00`.
- Live wrapper synthetic prewindow call rejected with `BEFORE_WINDOW`; reservations `0`.
- The owner log also states that no live contention test, full regression rerun, REST credential provisioning or independent reviewer verification was done.

This audit did not independently query the live database or call live RPCs, because `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `PARETO32_CUSTODY_JWT` are not present in the environment. Therefore:

- **Zero real reservations** is preserved by this audit (no live calls that write were made) and is reported by the owner log. Independent confirmation requires `python3 pareto32_cli.py store-status` after credentials exist.
- `readiness.py` still reports `supabase_staging_custody: BLOCKED_CONFIG_MISSING` because those secrets are absent. Its blocker text says the migration cannot be applied without an owner token; read that as missing audit access, not as evidence that the migration is absent. The owner log says it is applied.
- Remaining live pilot blockers (from `readiness.json`, checked `2026-12-20T11:05:12Z`):
  - Missing REST credentials for independent `store-status` verification.
  - No independent human reviewer identity or reviewer-owned receipt repository; only `williamsba7379` is available.
  - Original frozen Model B Week 16 archive is missing on checked branches.
  - Capture window is closed until `2026-12-22T16:00:00Z`; hard cutoff is `2026-12-23T16:00:00Z` (11:00 America/New_York).

## 5. Certifications

| Area | Verdict | Basis |
| --- | --- | --- |
| Research/SQL repair (local evidence) | **GO** | 63/63 existing SQL checks and 30/30 new clock/contention checks pass; full local regressions pass. |
| Live pilot | **NO-GO** | Live REST credentials absent; auth setup not live-tested; no independent reviewer; missing Model B archive; window closed. |
| Production | **NO-GO** | Out of scope; no production changes permitted. |
| Unattended execution | **NO-GO** | No provisioned unattended credentials or independent reviewer automation; manual dual-control remains required. |
| Preserved boundaries | **YES** | Research only; NO BET; Model B, KILLA B, frozen predictions, historical benchmarks, independent review and zero-real-reservation rule untouched. No paid services, ATS work or production changes. |

## 6. Log index and reproduction

All files are under `research/pareto32/audit_69e877d/` unless noted.

- Clock/contention tool: `research/pareto32/tools/audit_clock_contention.mjs`
  - Run: `cd research/pareto32 && P32_NODE_MODULES=/tmp/pglite-p32/node_modules node tools/audit_clock_contention.mjs --out audit_69e877d/audit_clock_contention_69e877d.json`
- `audit_clock_contention_69e877d.json`, `audit_clock_contention_69e877d.log` — 30/30 PASS.
- `sql_security_concurrency.json`, `sql_security_concurrency.log` — 63/63 PASS from `tools/verify_p32_sql.mjs`.
- `test_pareto32_full.log` — 34 tests OK (`test_first_lock`, `test_custody_store`, `test_integration`, `test_p32_crypto`).
- `regression_pareto3_test_pilot.log` — 30 tests OK.
- `regression_pareto3_readiness.log` — 27 tests OK.
- `regression_pareto3_rehearse.log`, `rehearsal_synthetic.json` — rehearsal 30/30 PASS.
- `regression_pareto31_timestamp.log` — 15 tests OK.
- `regression_replay.log` — `pareto3/replay.sh`, three OK groups (20, 30, 5 tests).
- `readiness.log`, `readiness.json`, `reviewer_alternatives_live.json` — readiness and reviewer alternatives; live pilot NO-GO.
- `live_p32_crypto.log`, `live_p32_crypto/live_p32_crypto_report.json` — live free TSA test PASS on synthetic rehearsal fixture; verified `freetsa`, `open-tsa`, `sigstore`; 9/9 checks; not real Week 16 receipts.
- `auth_probe.json` — public JWKS and unauthenticated REST probes plus local client JWT validation probes; no secrets stored.

Official references checked 2026-12-20:

- https://supabase.com/docs/guides/api/api-keys
- https://supabase.com/docs/guides/api/using-custom-schemas
- https://supabase.com/docs/guides/auth/signing-keys (JWT signing keys and rotation)
- https://supabase.com/docs/reference/cli/supabase-gen-signing-key
- https://supabase.com/docs/reference/cli/supabase-gen-bearer-jwt

Research only. NO BET.
