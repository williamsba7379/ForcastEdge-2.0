# Recovery 3.7 — alerting, honest reserve label, archive verification

This folder adds isolated staging hardening on top of Recovery 3.6. It does
not merge into `main`, does not deploy, and does not change frozen predictions,
NO BET policy, KILLA B pools, historical results, or existing 3.4–3.6 objects.

## Files

- `01_reserve_alerts.sql` — new `nfl37` schema. It keeps the 3.6 `nfl36`
  tables and functions in place, adds append-only alert tables, puts an
  advisory lock on the reserve function, records `RESERVE_ERROR` and other
  failures as durable alerts, adds a five-minute watchdog, and flushes alerts
  to a webhook from Vault secret `nfl_alert_webhook` (no URL in Git).
- `02_archive_hardening.sql` — revokes `service_role` access to the `nfl34`
  and `nfl36` staging archives and adds a periodic digest check that alerts on
  a corrupt archive or inbox row.
- `test_reserve_alerts.sql` — rollback-only SQL test. It uses a future
  Wednesday slot, checks the honest reserve label, duplicate suppression and
  the window gate. It was reviewed statically, not run on PostgreSQL here.

## Important limit: private reserve is not user delivery

`nfl37.reserve()` copies a sealed card into the private `nfl36.inbox` table.
It is storage, not delivery to the user. The alert explicitly carries
`"privateStorageOnly": true` and `"userDelivered": false`. A database row or a
private backup receipt does not prove that predictions reached the user.

## Protection limits

Triggers block UPDATE, DELETE and TRUNCATE through normal roles. They do not
stop the database owner or project administrator, cannot prevent service
suspension, and do not survive database loss. Keep a second copy outside the
database and outside this account with `scripts/nfl_archive_backup.py`, and
test restore from a different machine.

## Apply only in isolated staging

1. Confirm Recovery 3.4 staging (`nfl34`) and Recovery 3.6 (`nfl36`) exist.
2. Set Vault secret `nfl_alert_webhook` to the operator HTTPS webhook.
3. Apply `01_reserve_alerts.sql`, then `02_archive_hardening.sql`.
4. Run `test_reserve_alerts.sql` in a rollback transaction.
5. Confirm no production schema or workflow was changed.

## Rollback

Drop the `nfl37` schema and unschedule `nfl37-*` jobs. Keep `nfl34` and
`nfl36` unchanged. Alerts and receipts in `nfl37` are append-only; export them
before any rollback if needed.
