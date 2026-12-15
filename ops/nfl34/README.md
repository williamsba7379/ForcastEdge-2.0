# Recovery 3.4 — independent backup, off-site mirror, and alert hardening

This folder adds isolation fixes on top of Recovery 3.3. It does not merge,
deploy, change frozen picks, change NO BET policy, or change KILLA B pools.

## Files

- `archive_mirror.py` — write-once content-addressed card store with an
  append-only `ledger.jsonl`. It detects corrupt blobs, orphan blobs, missing
  blobs, duplicate stores, and conflicting restore targets.
- `alert_outbox.py` — durable alert JSON files. A send marks `.acked.json` only
  after a 2xx response. Failed alerts stay pending. Event files are never deleted.
- `backup_delivery.py` — independent client that runs outside Supabase. It
  signs a request, calls the stateless Render service, validates the returned
  card (revision, nonce, status, finals, 16 games, 4 models, NO BET policy,
  no projected tie, projected winner equals frozen pick), stores the card in
  the off-site mirror, writes a receipt, and alerts on any failure.
- `migrations/001_dispatch_alert_hardening.sql` — replaces `nfl_stage.dispatch32`.
  A corrupt archive creates `ARCHIVE_CORRUPT` and continues. A per-card error
  creates `DISPATCH_FAILED` and continues. Missing archive and missing receipt
  alerts remain.
- `migrations/002_render_config_and_alert_hardening.sql` — replaces
  `nfl_stage.render33`. It removes the placeholder URL and hardcoded revision.
  It reads Vault secrets `nfl33_endpoint`, `nfl33_revision`, and `nfl33_hmac`.
  Any configuration, network, or function error creates `WORKER_ERROR` before
  returning. A rejected card creates `CARD_REJECTED_<sqlstate>`.

## Vault secrets to set before migration 002

Set these in the private staging project. Do not put values in Git.

- `nfl33_endpoint`: full `https://.../week15` URL.
- `nfl33_revision`: expected 40-character Render commit SHA.
- `nfl33_hmac`: shared key, at least 32 characters.

## Install in private staging (operator action only)

1. Apply `001_dispatch_alert_hardening.sql` with `psql` or the SQL editor.
2. Apply `002_render_config_and_alert_hardening.sql`.
3. Run the existing offline checks:
   `python3 -m unittest discover -s tests -v`.
4. Exercise preview only. Confirm that a corrupt test receipt raises an alert
   and does not stop other receipts. Confirm that a bad endpoint secret creates
   `WORKER_ERROR`. These SQL checks were not run against the live project by
   the auditor. Mark them unverified until an operator runs them.
5. Run the independent backup client on a separate host or scheduled job:
   ```
   export STAGING_HMAC=...
   export NFL33_ENDPOINT=https://host.example/week15
   export NFL33_REVISION=<40-char SHA>
   export FORECASTEDGE_ARCHIVE_MIRROR=/var/lib/forecastedge/archive-mirror
   export FORECASTEDGE_ALERT_OUTBOX=/var/lib/forecastedge/alert-outbox
   export FORECASTEDGE_BACKUP_WEBHOOK=https://...
   python3 ops/nfl34/backup_delivery.py --board board.json --history history13.json \
     --mirror "$FORECASTEDGE_ARCHIVE_MIRROR" --outbox "$FORECASTEDGE_ALERT_OUTBOX"
   ```
6. Test restore from a clean directory:
   `python3 ops/nfl34/archive_mirror.py verify --root "$FORECASTEDGE_ARCHIVE_MIRROR"`
   and restore one digest to a temporary path. Copy the mirror to a separate
   provider or machine before calling it provider-loss protection.

## Rollback

- Keep the 3.3 copies of `dispatch32` and `render33` from
  `ops/nfl32/dispatch.sql` and `ops/nfl33/render-staging.sql`.
- Re-apply the 3.3 function body with `create or replace function`. No table
  data is dropped by migration 001 or 002.
- Stop the independent client timer or scheduled job.
- Keep the mirror and outbox folders. Do not delete alert history or sealed cards.
- The Python modules are additive and can be removed without touching frozen
  predictions or grades.

## Limits

- The evidence package from the private staging run was not available to this
  audit workspace. Live Render, Supabase, and iPhone behavior is unverified.
- The 3.3 worker and SQL remain Week 15 specific. General weekly operation
  requires a configurable week table and parameterized worker. See
  `RECOVERY-3.4-ARCHITECTURE.md` in the audit package.
- SQL files were checked statically and reviewed line by line, not executed on
  PostgreSQL in this workspace.
