# bfo_research26 migrations

Research only. **NO BET.** Apply these files only to the isolated Supabase
project or database that holds the private `bfo_research26` archive. Do not
apply them to a production ForecastEdge database. No migration changes
official Model B, KILLA B, A/B/C/C-QB, frozen picks, or NO BET state.

## Order

1. `001_bfo_research26_schema.sql`
   - Creates schema `bfo_research26` and tables `jobs`, `evidence`,
     `archive_cards`, `archive_receipts`, `supplements`, `audit_events`.
   - Enables RLS on every table and revokes all table access from `public`,
     `anon`, `authenticated`, and direct `service_role`.
   - Adds append-only mutation triggers, unique duplicate-protection
     constraints, SHA-256 checks, and deadline window checks.
2. `002_bfo_research26_functions.sql`
   - Adds security-definer RPCs with fixed `search_path`:
     `enqueue_research_job`, `claim_research_job`, `record_research_evidence`,
     `record_research_supplement`, `archive_research_card`,
     `block_research_job`, `research_server_time`.
   - Grants execute only to `service_role`; revokes from `public`, `anon`, and
     `authenticated`.
   - `archive_research_card` locks the job row, reads `clock_timestamp()` inside
     the sealing transaction, rejects early/late/exact-deadline seals, returns
     the original receipt for an identical retry, rejects conflicting retries,
     and signs the receipt with HMAC-SHA256 from Vault.
3. `003_bfo_research26_smoke_test.sql`
   - Read-only grant/RLS inspection queries.
   - A rolled-back smoke test. It skips if the Vault key is not set.

## Required Supabase configuration

1. Open the isolated Supabase project API settings and add `bfo_research26` to
   the exposed PostgREST schemas. Do not expose it to the public client.
2. In Vault, add a secret named `bfo_research26_receipt_key` with a random
   value of at least 32 characters. This is the receipt HMAC key.
3. In the Render worker environment, set:
   - `SUPABASE_URL` — the isolated Supabase project URL.
   - `SUPABASE_SERVICE_ROLE_KEY` — the service-role key. Keep it secret.
   - `RESEARCH42_RECEIPT_KEY` — the same value as the Vault secret.
   - `RESEARCH42_RECEIPT_KEY_ID` — optional key label, default
     `bfo_research26-v1`.
   - `RESEARCH42_WORKER_HMAC` — at least 32 characters, for `/tick` requests.
   - `RESEARCH42_SCHEMA` — `bfo_research26`.
4. The worker calls PostgREST RPCs with `Authorization`, `apikey`,
   `Content-Profile: bfo_research26`, and `Accept-Profile: bfo_research26`.
   It never reads or writes tables directly.

## Deadline semantics

- A job has `freeze_at`, `deadline_at`, and `earliest_kickoff_at`.
- `deadline_at` must be after freeze, at most 30 minutes after freeze, and no
  later than the earliest kickoff.
- `archive_research_card` rejects `clock_timestamp() < freeze_at` with
  `TOO_EARLY` and `clock_timestamp() >= LEAST(deadline_at, earliest_kickoff_at,
  freeze_at + 30 minutes)` with `DEADLINE_EXCEEDED`.
- The worker's clock is never trusted for sealing. It only pre-checks with the
  database clock; the sealing transaction re-checks its own database clock.

## Duplicate protection

- Unique `jobs.idempotency_key` and unique `(season, week, slot)`.
- Unique `evidence(job_id, evidence_key)`.
- Unique `archive_cards(job_id)`, `(season, week, slot)`, and `idempotency_key`.
- Unique `archive_receipts(job_id)` and `idempotency_key`.
- An identical retry of `archive_research_card` with the same job, key, slot,
  and card SHA-256 returns the original sealed receipt. Any conflicting retry
  raises `DUPLICATE_CONFLICT`.

## Authenticated receipts

The database signs this newline-separated message with HMAC-SHA256:

```text
bfo_research26.receipt.v1
<receipt_id>
<slot>
<idempotency_key>
<card_sha256>
<sealed_at UTC with 6 fractional digits and Z>
<deadline_at UTC with 6 fractional digits and Z>
<key_id>
```

The worker verifies the signature with `RESEARCH42_RECEIPT_KEY`, checks the
key id, job id, slot, idempotency key, card hash, and sealed time inside
`[freeze, deadline)`. A receipt is never accepted based on its own `verified`
field.

## Rollback

Migrations are isolated to schema `bfo_research26`. Drop only that schema in
the isolated archive project after exporting any research records you need.
Never run a rollback against production.
