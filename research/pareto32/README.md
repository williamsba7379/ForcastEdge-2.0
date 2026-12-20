# ForecastEdge Pareto 3.2 — Final Pilot Integration

Research only. **NO BET.** No ATS development, paid services, production merges,
production deployments, production schedule changes or production data writes.
Model B, KILLA B, FO, SO, Select, historical benchmarks and frozen predictions
are unchanged.

- Repository: `williamsba7379/ForcastEdge-2.0`
- Branch: `research/pareto32-final-pilot-integration`
- Starting commit: `d68d5f818005d18a9650b4823cadf601d7c32891`
- Implementation commit: `fde75878063457369c85435789e04cfbfff4867d`
- Cutoff: **2026-12-23T16:00:00Z = 2026-12-23 11:00 America/New_York (EST)**
- Capture window: `2026-12-22T16:00:00Z` to strictly before cutoff

## What was implemented

| Path | Purpose |
| --- | --- |
| `migrations/001_pareto32_custody.sql` | Isolated `pareto32_custody` schema on staging Supabase project `lsedvcyicbsjtehtnqox`: `reservations` table with primary key `(season, week)`, immutable trigger, RLS, dedicated `pareto32_custody_runner` role (granted to `authenticator` only when present), and four restricted `security definer` RPCs: `pareto32_reserve_first_lock`, `pareto32_require_binding`, `pareto32_get_reservation`, `pareto32_server_time`. Public wrappers use `clock_timestamp()`; internal `_at` test cores are revoked from all API roles. |
| `custody_store.py` | Standard-library PostgREST RPC client. Pins staging host `lsedvcyicbsjtehtnqox.supabase.co`, requires `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `PARETO32_CUSTODY_JWT` (role `pareto32_custody_runner`, unexpired), rejects secret/service_role keys, never writes tables directly, never falls back to local files, and never prints credentials. |
| `first_lock.py` | Deterministic attempt ID and reservation fields derived from the exact binding SHA and execution commit. All previous local filesystem reservation functions (`reserve`, `require`, `reserve_binding`, `require_binding`) now raise `LEGACY_LOCAL_FIRST_LOCK_DISABLED`. |
| `integration.py` | `lock`: builds lock/handoff in memory, stages and verifies binding plus real source manifest/snapshot bundle, atomically reserves `(2026, week)` via Supabase RPC, then writes lock, handoff and binding exclusively. `verify` and `grade`: require the immutable DB reservation, exact binding match, server time, local bundle/source manifest, at least two distinct trusted RFC 3161 receipts with original requests, and an independent reviewer GitHub receipt/comment. Grading re-verifies binding, lock, Model B and source bundle immediately before `trial.grade` and creates the grade file exclusively. |
| `pareto32_cli.py` | Commands `store-status`, `lock`, `request-timestamps`, `verify`, `grade`. Fails closed with stable error codes; `store-status` with missing config reports `CONFIG_MISSING` and names only the missing variables. |
| `research/pareto3/readiness/pilot_procedure.py` | `build_pilot_lock` is an in-memory builder used only by `integration.lock`; legacy local `lock_pilot`, `grade_pilot` and `_legacy_grade_pilot` are disabled (`LEGACY_LOCAL_LOCK_DISABLED`, `LEGACY_GRADING_DISABLED`). |
| `research/pareto3/readiness/rehearse.py` | Local rehearsal-only `lock_pilot`/`grade_pilot` helpers keep the synthetic Pareto 3.0 rejection matrix working without any production bypass. |
| `research/pareto3/trial.py` | Lock timestamps serialize canonically in UTC `Z` form (`2026-12-23T15:00:00Z`) so Pareto 3.1 binding validation and Pareto 3.0 lock reconstruction agree. No strategy, pick or feature logic changed. |
| `reviewer_alternatives.py` | Read-only live investigation of free independent reviewer resources and alternatives. |
| `readiness.py` | Live readiness check (window/deadline, Supabase staging, reviewer, original Model B archive) and separate GO/NO-GO certifications. |
| `tools/verify_p32_sql.mjs` | Local PGlite PostgreSQL harness for migration apply/reapply, permissions, concurrency, deadlines and immutability. |
| `tools/live_p32_crypto.py` | Live free RFC 3161 cryptographic evidence run on a clearly marked synthetic current-time fixture (not a real lock). |

## Actual test evidence (all in `results/`)

| Evidence | Result |
| --- | --- |
| `sql_security_concurrency.json/.log` | **63/63 PASS** on PostgreSQL via PGlite 0.6.3. Includes 8 concurrent client race exactly one winner, all losers `RESERVATION_EXISTS`, single row, runner table/function/internal-core denials, anon/authenticated/service_role denials, RLS enabled with no table policy, apply/reapply idempotence, deadline boundaries (strictly before cutoff), immutable trigger blocks update/delete/truncate, server clock wrapper. |
| `test_pareto32_full.log` | **34/34 OK** — `test_first_lock` (4), `test_custody_store` (8), `test_integration` (15), `test_p32_crypto` (7). |
| `test_p32_crypto.log` | **7/7 OK** — real OpenSSL-generated roots/TSA certs and `ts -reply` / `ts -verify`; two distinct TSAs with original TSQ requests; source manifest + snapshot bundle; rejects rehearsal under official policy, single receipt, duplicate authority, request mismatch, untrusted cert, altered binding, tampered snapshot/manifest. |
| `live_p32_crypto_20261220/` and `.log` | **PASS.** Real free public TSAs `freetsa`, `open-tsa` and `sigstore` all returned and verified 3/3 real RFC 3161 tokens (gen times `2026-12-20T10:41:27Z`–`10:41:28Z`) for a synthetic current-time rehearsal binding. Dual policy bundle and source manifest verified; official policy rejected rehearsal; single receipt, missing request and tampered snapshot rejected. Artifacts include original `.tsq`/`.tsr` files. **This is not a real Week 16 lock**; real receipts cannot be issued at the future simulated lock time before the real window. |
| `regression_pareto3_test_pilot.log` | **30/30 OK** |
| `regression_pareto3_readiness.log` | **27/27 OK** |
| `regression_pareto3_rehearse.log` + `rehearsal_synthetic_20261220.json` | **30/30 PASS** |
| `regression_pareto31_timestamp.log` | **15/15 OK** |
| `regression_replay.log` | **55/55 OK** (20 + 30 + 5 historical benchmark/pilot replay) |
| `reviewer_alternatives_live.json/.log` | Live read-only check: only collector account `williamsba7379`, sole collaborator, no orgs, no invitations readable (403), no `PARETO32_REVIEWER`, no `GH_RECEIPT_TOKEN`. No genuine independent reviewer available. |
| `readiness.json/.log` | **checked 2026-12-20T10:48:49Z**, state `PRE_WINDOW`; live pilot **NO-GO** with exact blockers. |

## Exact access blockers (live pilot)

1. **Supabase staging credentials absent.** Environment has none of
   `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `PARETO32_CUSTODY_JWT`; no
   `SUPABASE_ACCESS_TOKEN` or database URL for applying SQL. Live host
   `lsedvcyicbsjtehtnqox.supabase.co` is reachable and returns HTTP 401
   `No API key found in request`. The SQL migration is written and locally
   verified but **has not been applied live**.
   Unblock: apply `migrations/001_pareto32_custody.sql` with the staging owner,
   add `pareto32_custody` to the project's **Exposed schemas** (PostgREST),
   create/obtain a `pareto32_custody_runner` JWT and set the three required
   env vars as project secrets. Never use a service_role or secret key in the
   collector client.
2. **No genuine independent evidence reviewer.** Free alternatives were
   investigated live. A second GitHub account or key controlled by the collector
   is invalid; free RFC 3161/OpenTimestamps services prove time only and cannot
   review evidence. Unblock: an independent person with their own GitHub
   account and reviewer-owned repository commits `week16/receipt.json` and posts
   the exact receipt comment between lock and cutoff. Public verification needs
   no reviewer token; `GH_RECEIPT_TOKEN` is optional for a private repo.
3. **No eligible original frozen Week 16 Model B archive.** Live checks on
   `main` and this branch for `data/four-model-head-to-head/2026-week-16.json`
   and `data/prospective-head-to-head/2026-12-24.json` all return `MISSING`.
   Production workflows were deliberately not triggered or modified, and
   backfilling/substituting a new card is forbidden.
4. **Window is not open yet.** At the check time the state is `PRE_WINDOW`
   (opens `2026-12-22T16:00:00Z`). Real lock, receipts and grade must occur
   inside the window and strictly before `2026-12-23T16:00:00Z`.

## Certifications

| Area | Verdict | Basis |
| --- | --- | --- |
| Research | **GO** | Implemented gates, SQL migration, legacy bypass closure, real crypto and regression tests pass; production untouched. |
| Live pilot | **NO-GO** | Blockers 1–4 above. GO only when staging custody is configured/applied, a real independent reviewer is ready, an eligible original Model B archive exists, the window is open, and the full gate is executed. |
| Unattended execution | **NO-GO** | No provisioned unattended credentials, no reviewer automation/monitoring, no real in-window dry run. Do not enable scheduling. |
| Production | **NO-GO** | Out of scope: no production merges/deployments, no production credentials or pilot result, production schedules preserved. |

See `AUDIT_REPORT.md` for the independent audit of the starting branch, detailed
findings, commands and residual risks.
