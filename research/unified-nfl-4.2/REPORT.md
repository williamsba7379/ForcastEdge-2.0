# Unified NFL Research Integration 4.2 — Execution Report

Research only. **NO BET.** No production deployment, no paid service, no
production writes. The combined commit is a true two-parent merge commit with
parents:

- Injury Intelligence 1.1: `18a013a3eac0b1cf87f32ccdebf817a5504e716c`
- Unified Research 4.0: `d2a3e400a928c6cb05db85c8e2668021c55c1d4c`

The combined merge commit SHA is shown in the final delivery message, in
`git log`, and in `ZIP_MANIFEST.json` inside the offline ZIP. A file inside that
commit cannot contain its own SHA.

## What was built

- A persistent private Python worker (`worker.py`) for one free Render Docker
  web service (`render.yaml`, `Dockerfile`), with `GET /health`, HMAC-signed
  `POST /tick`, and an in-process poll loop. The image installs Node.js for the
  exact unchanged `select.mjs` and `scenario.mjs`.
- A restricted Supabase `bfo_research26` archive:
  - `migrations/001_bfo_research26_schema.sql`: schema, six tables, row-level
    security on every table, no direct table access for anon/authenticated/
    service_role, append-only mutation triggers, unique duplicate protection,
    SHA-256 checks, receipt/card deadlines.
  - `migrations/002_bfo_research26_functions.sql`: security-definer RPCs with
    fixed search path, execute granted only to service_role:
    `enqueue_research_job`, `claim_research_job` (`FOR UPDATE SKIP LOCKED`),
    `record_research_evidence`, `record_research_supplement`,
    `archive_research_card`, `block_research_job`, `research_server_time`.
  - `archive_research_card` locks the job row, reads `clock_timestamp()` only
    after the lock, rejects early and exact-deadline seals, returns the
    original receipt for an identical retry, rejects conflicting retries, and
    signs a canonical receipt with HMAC-SHA256 keyed from Vault secret
    `bfo_research26_receipt_key`.
  - `migrations/003_bfo_research26_smoke_test.sql`: read-only privilege checks
    plus rolled-back staging mutation test.
- Authentic evidence acquisition (`evidence.py`):
  - official team pages limited to the official team domain catalog, with
    HTTPS/loopback policy, same-host redirect validation, raw HTML SHA-256 and
    byte count, and embedded publication timestamp checks; missing or late
    publication is rejected;
  - nflverse manifest verification and live raw acquisition with published
    digest and size checks;
  - Open-Meteo Previous Runs weather through the existing Wednesday feature
    builder;
  - committed Week 15 evidence and Injury 1.1 metadata.
- Duplicate protection and receipts tested on both sides of the contract:
  local SQLite transactions for offline behavior and static checks of the SQL
  migrations for the Supabase side.
- Deterministic research cards (no wall-clock execution time) so an identical
  retry hashes identically; hypothetical QB scenarios and Injury triage are
  stored only as supplements and never enter the engine card.

## Actual checks run

All logs are in `research/unified-nfl-4.2/logs/`.

| Check | Result | Log |
| --- | --- | --- |
| Live free-source evidence self-test (official Jaguars + Texans pages, committed hashes, authentic nflverse cache manifest) | Exit 0; 6/6 checks true; Jaguars page verified pre-freeze (published `2026-12-16T14:53:26.153000Z`, 870,862 bytes, SHA-256 `a49fd111...`); Texans page rejected late (published `2026-12-16T23:13:38.486000Z`, 416,393 bytes); nflverse cache 18 files verified | `01_authentic_evidence_selftest.log` |
| Offline test suite | Exit 0; 34 tests OK | `02_unit_tests.log` |
| Unattended staging rehearsal | Exit 0; 19/19 checks true; RESEARCH_ONLY; 16 games; 16 selected; 0 blocked; NO BET; authenticated receipt verified; duplicate replay idempotent; conflicting retry rejected; exact-deadline seal rejected; HTTP health 200; unauthenticated tick 403; authenticated tick IDLE; hypothetical and Injury triage separate | `03_staging_rehearsal.log`, `rehearsal.json`, `rehearsal.log` |
| Preservation pins | Verified in the test suite and rehearsal: exact calibration pin `e29c296c...`; all 33 engine manifest files; Select 2.4 SHA-256 `618e657e...`; Unified 4.0 scenario/verification files; Injury 1.1 evidence/input hashes; six protected production files; all match | included in test and rehearsal logs |

Exit codes are recorded in `logs/exit_codes.json`.

The rehearsal result matches the recorded Week 15 entrypoint winners exactly
and selects JAX over HOU. It is a local staging rehearsal with a simulated
`2026-12-16T16:10:00Z` clock and committed authentic snapshots; it is not a new
live weekly prediction.

The completed Injury Intelligence 1.1 offline walk-forward regression was not
rerun. The exact engine and selector were verified byte-for-byte and run
through the new worker path.

## Preserved behavior

- Exact calibrated engine (`research/bfo-engine-1.0`, all 33 manifest files)
  and exact Select 2.4 rule (`research/bfo-select-2.4/select.mjs`) are
  byte-for-byte unchanged and imported directly.
- Unified 4.0 scenario guard and Select 3.0 gate files are byte-for-byte
  unchanged. The Python gate mirrors the gate semantics and adds the archive
  receipt checks.
- Official Model B, KILLA B, A/B/C/C-QB, frozen predictions, and NO BET files
  and outputs are unchanged. Every card has `research_only: true`,
  `wager: "NO BET"`, and `status: "RESEARCH_ONLY"`.
- Hypothetical QB adjustments (`scenario.mjs`) are rejected if the game
  already has a QB effect; they return `HYPOTHETICAL_ONLY`, `confirmed: false`,
  `apply_to_engine: false`, and are saved only as a separate supplement.
- Injury 1.1 triage returns zero points and `apply_to_engine: false`.

## Verification limits (important)

- **Live Supabase was not executed.** No Supabase credentials or Postgres
  server exist in this environment. The migration SQL is checked statically
  for grants, RLS, uniqueness, append-only triggers, `clock_timestamp()`,
  row locks, Vault lookup, HMAC signing, and absence of embedded secrets. The
  Supabase client was exercised against a loopback fake PostgREST server
  checking headers, auth, schema profile, payloads, and key redaction. Atomic
  deadline and duplicate behavior was executed against local SQLite. Run
  `003_bfo_research26_smoke_test.sql` against an isolated staging Supabase
  project before production use.
- **Render deployment was not performed.** `render.yaml` and `Dockerfile` are
  provided, and configuration is statically checked. The Docker image was not
  built, and no free or paid Render service was created or deployed. Render
  credentials are not present.
- **Git push was not performed.** No remote write credentials are available.
  The combined merge commit is local in the provided repository worktree and
  is exported in the offline ZIP.
- Free public evidence pages can change after retrieval. Verification hashes
  bind each retrieval; historic pages are not guaranteed unchanged. Re-run
  `selftest_evidence.py` to check current public pages.
- Free Render web services spin down after 15 idle minutes; an external caller
  must send an authenticated `/tick` to wake the worker.
