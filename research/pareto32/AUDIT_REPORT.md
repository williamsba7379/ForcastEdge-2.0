# Pareto 3.2 Final Pilot Integration — Audit Report

Research only. **NO BET.** No ATS, no paid services, no production merges or
deployments, no production scheduling changes. Model B, KILLA B, FO, SO,
Select, benchmarks and frozen predictions are preserved.

- Starting commit: `d68d5f818005d18a9650b4823cadf601d7c32891`
- Implementation commit: `fde75878063457369c85435789e04cfbfff4867d`
- Branch: `research/pareto32-final-pilot-integration`
- Audit/test time: 2026-12-20 (UTC), before the Week 16 window opens on 2026-12-22T16:00:00Z
- Hard cutoff: 2026-12-23T16:00:00Z = 2026-12-23 11:00 America/New_York (EST, UTC-5)

## 1. Audit of existing work at the starting commit

The starting branch was not usable and had false/stale test claims:

- `research/pareto32/first_lock.py` was a local filesystem lock only. There was no Supabase schema, RPC, restricted role or cross-host atomic reservation.
- `research/pareto32/integration.py` was mocked: local `.pareto32-reservations`, attempt derived from a path, lock written before binding/reservation, no dual RFC 3161 verification, no source manifest binding, no reviewer requirement, and a grade TOCTOU gap.
- `research/pareto32/test_integration.py` had 7 errors (`AttributeError: 'types.SimpleNamespace' object has no attribute 'sha256_file'`); the positive grade path was never tested, and the test asserted an unused `pilot.grade_pilot` mock while code called `pilot._legacy_grade_pilot`.
- `research/pareto3/readiness/pilot_procedure.py` still exposed a working legacy local grade path (`grade_pilot` / `_legacy_grade_pilot`) that bypassed timestamps, source manifest and DB reservation; legacy local lock could also create an un-reserved lock.
- `research/pareto3/trial.py` serialized lock times as `+00:00`, while Pareto 3.1 binding validation requires UTC `Z`; real integrated locking would have failed binding validation.
- `research/pareto32/first_lock_tests.log` reported old tests against a removed `first_lock.py` implementation at `61fc965` and was stale.

## 2. Implemented controls

### Atomic cross-host first lock
- Schema `pareto32_custody` in the existing ForecastEdge NFL Staging 3.1
  Supabase project (`lsedvcyicbsjtehtnqox`).
- Table primary key `(season, week)` makes reservation unique. `reserve` core
  checks season 2026, week 16–18, official cutoff, capture-window boundaries,
  server/event time, and inserts once. Only one concurrent host can win.
- Public RPCs use PostgreSQL `clock_timestamp()`; internal `_at` test cores
  accept explicit time only for local deterministic tests and are revoked from
  all API roles.
- Local filesystem reservation functions in `first_lock.py` and legacy
  `pilot_procedure.lock_pilot` are disabled and raise stable legacy-disabled
  codes. The rehearsal harness keeps its own local test helper only.
- `reference` lock flow: build in memory -> stage/verify binding and source
  manifest/snapshot bundle -> atomic Supabase reserve (`RESERVE`) -> exclusive
  write of lock, handoff, binding -> verify written hashes. A failure after
  reserve consumes the week permanently; nothing is released or overwritten.

### Permissions and immutability
- Dedicated nologin role `pareto32_custody_runner`; granted to `authenticator`
  when present. No table privileges for public/anon/authenticated/service_role/
  runner; RLS enabled with no direct policy; only four public RPCs executable by
  runner. Trigger blocks UPDATE/DELETE/TRUNCATE on reservations. Default
  privileges revoke future objects.
- Client `SupabaseCustodyStore` pins the staging host, requires the publishable
  key + runner-role JWT, rejects secret/service_role keys and wrong project refs,
  and accepts only the four RPC names. No local fallback.

### Legacy bypass closure
- `grade_pilot` and `_legacy_grade_pilot` raise `LEGACY_GRADING_DISABLED`.
- `pilot_procedure.py lock`/`lock_pilot` raise `LEGACY_LOCAL_LOCK_DISABLED`.
- `first_lock.reserve/require/reserve_binding/require_binding` raise
  `LEGACY_LOCAL_FIRST_LOCK_DISABLED`.
- Only `research/pareto32/integration.py` can produce authoritative verified/
  graded artifacts, and it requires the immutable Supabase reservation, exact
  binding, dual distinct RFC 3161 receipts with original requests, source
  manifest + snapshot bundle verification, Model B hash binding and independent
  reviewer GitHub receipt + server-timestamped comment.
- `grade` repeats all material checks immediately before `trial.grade`, checks
  binding/lock file hashes again, writes `grade-<week>.json` exclusively, and
  refuses duplicate grades (including file-exists races).

### Timestamp canonicalization
- `trial.build` now emits UTC `Z` total-order strings and preserves fractional
  seconds when present; `trial.grade` reconstruction remains byte-identical in
  meaning. `test_pilot` 30/30 still passes; no predictive strategy was changed.

## 3. Test execution (actual commands, actual results)

Working directory for commands: `research/pareto32` unless noted. PGlite
packages were installed only in `/tmp/pglite-p32/node_modules` (local test tool,
not committed).

| Command | Result |
| --- | --- |
| `P32_NODE_MODULES=/tmp/pglite-p32/node_modules node tools/verify_p32_sql.mjs --out results/sql_security_concurrency.json` | **63/63 PASS**; `concurrent_race_exactly_one_winner winners=1`; all other concurrent attempts `RESERVATION_EXISTS`; single stored row; table/function/role denials; RLS enabled; trigger immutability; apply/reapply; deadline and exact-cutoff rejections; server clock wrapper before window rejected. |
| `python3 -m unittest -v test_first_lock test_custody_store test_integration test_p32_crypto` | **34 tests OK** (`test_first_lock` 4, `test_custody_store` 8, `test_integration` 15, `test_p32_crypto` 7) |
| `python3 tools/live_p32_crypto.py --out-dir results/live_p32_crypto_20261220 --timeout 25` | **PASS**; real public `freetsa`, `open-tsa`, `sigstore` 3/3 verified; original `.tsq` retained; dual policy bundle + real source manifest verified; rehearsal/single-receipt/missing-request/tampered-snapshot rejections pass. Gen times 2026-12-20T10:41:27Z–10:41:28Z. Fixture is a synthetic rehearsal binding, **not** a real Week 16 lock. |
| `python3 reviewer_alternatives.py --out results/reviewer_alternatives_live.json` | No independent reviewer identity; see §4. |
| `python3 readiness.py --out-dir results` | Checked 2026-12-20T10:48:49Z; `PRE_WINDOW`; live pilot NO-GO. |
| `cd ../pareto3 && python3 -m unittest -v test_pilot` | **30/30 OK** |
| `cd ../pareto3/readiness && python3 -m unittest -v test_readiness` | **27/27 OK** |
| `cd ../pareto3/readiness && python3 rehearse.py --out ../../pareto32/results/rehearsal_synthetic_20261220.json` | **30/30 PASS** |
| `cd ../pareto31 && python3 -m unittest -v test_timestamp_custody` | **15/15 OK** |
| `cd .. && sh pareto3/replay.sh` | **55/55 OK** (20 + 30 + 5 historical benchmark/pilot replay) |

Test-double boundary: integration happy-path tests inject an in-memory store
implementing the exact RPC contract and monkeypatch only the Pareto 3.1
`verify_timestamp_bundle` call, because OpenSSL/TSA servers cannot sign at the
future simulated Dec 23 lock time before the window. The test still calls the
real `tc.verify_binding_materials` against real source manifests/snapshots and
verifies the exact policy arguments (`require_rfc3161=2`, `allow_rehearsal=False`).
Real OpenSSL dual-TSA + source-manifest crypto is covered separately by
`test_p32_crypto.py` and the live free-TSA run above. No production code has a
test bypass.

SQL harness limitation: PGlite's socket multiplexer ignores the connection
username and shares session state; the harness resets role after every check
and tests runtime denials with explicit non-owner roles plus catalog ACL
membership checks. It is not a substitute for running the same migration on
live staging Supabase, which is blocked by missing credentials.

## 4. Independent reviewer alternatives (live, read-only)

Live probe at 2026-12-20T10:48:49Z (`results/reviewer_alternatives_live.json`):

- Authenticated identity: `williamsba7379` (collector).
- Repositories accessible: only `williamsba7379/ForcastEdge-2.0`.
- Collaborators: only `williamsba7379`; other collaborators `[]`.
- Organizations: `[]`; repository invitations API 403; user SSH/GPG keys 0.
- `GH_RECEIPT_TOKEN` unset; `PARETO32_REVIEWER`/`PARETO32_REVIEWER_REPO` unset.

Alternatives evaluated without weakening blind testing:

1. **Independent person commits receipt in their own GitHub repo** — free,
   valid, keeps the existing gate unchanged. **Blocked:** no second independent
   person exists; creating another account/key controlled by the collector is
   not independent and is forbidden.
2. **Free GitHub organization with external human member** — valid. **Blocked:**
   no external human available to invite or act; no organization exists.
3. **Free RFC 3161/OpenTimestamps notaries** — free and already used for the
   mandatory timestamp layer, but they do not review slates, feeds, source
   snapshots, evidence, hashes or weather issue times. **Rejected as reviewer**
   because substituting them would weaken blind testing.
4. **Collector-controlled second account/key** — rejected as non-independent.
5. **Free third-party notary/provenance platforms** — timing/integrity only; no
   genuine independent sports-evidence review without a human.

Exact unblock: an independent human GitHub account, distinct from
`williamsba7379`, owns a repository and commits `week16/receipt.json` with the
exact eight keys; posts the exact receipt comment on that commit; both commit
and comment timestamps are between lock and cutoff, within 300 seconds of
`recorded`. Public repo verification needs no reviewer token.

## 5. Exact live blockers and required actions

| Blocker | Observed | Exact unblock |
| --- | --- | --- |
| Staging Supabase not configured/applied | Env missing `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `PARETO32_CUSTODY_JWT`; no owner/DB token. Host reachable, unauthenticated `/rest/v1/` returns HTTP 401 `No API key found in request`. | Staging owner applies `migrations/001_pareto32_custody.sql`, exposes schema `pareto32_custody` in API settings, creates/obtains a `pareto32_custody_runner` JWT, sets the three env vars as secrets. Run `python3 pareto32_cli.py store-status` and require `STORE_OK`; then run `lock` during the window. |
| Independent reviewer missing | Only collector account; sole collaborator; no orgs; invitations 403; no reviewer token/identity. | Independent human with own GitHub account + repo completes the receipt commit and comment between lock and cutoff. |
| Original Model B archive missing | `archive_retrieval` live checks on `main` and integration branch: both four-model `2026-week-16.json` and prospective `2026-12-24.json` return `MISSING` (no commit on branch). | Only an original production archive with `frozenAt < cutoff` and valid adapter checks is acceptable. Do not modify production schedules or backfill. If absent by the recommended lock time, record Week 16 missing. |
| Window not open | At 2026-12-20T10:48Z state `PRE_WINDOW`; opens 2026-12-22T16:00:00Z. | Execute collection, lock, timestamps and reviewer receipt inside the window, strictly before 2026-12-23T16:00:00Z. |
| Live happy path not observed | Real receipts cannot have gen time ≥ future simulated lock before the window; live TSA run used a synthetic current-time fixture. | In-window run using staging Supabase + real original archive + real reviewer + real dual TSAs, then `verify` and post-cutoff `grade`. |

Production note: `ESPN` host HTTP 403 from inherited readiness work remains;
unknown QB/OL evidence remains null. No production workflow/schedule was
changed; no ATS or paid service was used.

## 6. Separate GO/NO-GO certifications

- **Research: GO.** Implementation, SQL security/concurrency harness, 34
  Pareto 3.2 tests, real OpenSSL dual-TSA + manifest tests, live free-TSA
  evidence and all 157 regression/rehearsal checks pass (63 SQL checks + 34
  Pareto 3.2 tests are in addition). Scope is research only.
- **Live pilot: NO-GO.** Blocked by missing Supabase configuration/applied
  schema, absent genuine independent reviewer, absent original Week 16 Model B
  archive and closed capture window. Conditions: all three external
  prerequisites PASS, `readiness.py` shows `WINDOW_OPEN`, then execute within
  the window; any missing item records the week missing without backfill.
- **Unattended execution: NO-GO.** No provisioned unattended credentials, no
  reviewer automation/monitoring and no real in-window rehearsal. Do not enable
  scheduling.
- **Production: NO-GO.** Out of scope and explicitly prohibited in this task:
  no production merges/deployments, no production data/credentials, no pilot
  result. Production scheduling remains unchanged.

## 7. Repository hygiene

- Unrelated untracked pre-existing files (`raw/`, `research/pareto3/readiness/REVIEWER_HANDOFF.md`, `__pycache__`) were not committed or modified.
- No token values are stored in files, logs or this report; only env variable names and set/unset booleans are recorded.
- Audit package includes code, migration, tests, tools, logs, readiness JSON,
  live TSA artifacts, patch, commit log and SHA-256 manifest.
