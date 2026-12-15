# Recovery 3.8 changes on repair/nfl-recovery-3-7-buffy-20261215

This is the second isolated repair overlay on Recovery 3.6 (`8e72ce9`) after
Recovery 3.7. It does not merge or deploy.

## Emergency Week 15 delivery and fallback

- `scripts/nfl_emergency_delivery.py`: validates an emergency archive end to end
  (all scheduled games, all four models, 16 games / 64 rows for 2026 Week 15,
  NO BET, no ties, no winner contradictions, honest timing labels). It publishes
  to the local publication service, creates signed user report/archive links,
  sends all predictions in the webhook message, and writes a channel delivery
  receipt. Missing webhook fails closed.
- `ops/nfl-backup/emergency_delivery.sh`: runs preparation and delivery in one
  run in a disposable copy. Manual workflow and independent host fallback share
  this script.
- `.github/workflows/nfl-emergency-delivery.yml`: manual `workflow_dispatch`
  with explicit `EMERGENCY-DELIVER-ALL-64` confirmation. It is not a scheduled
  workflow, uploads `emergency-out`, appends the receipt to the summary, and
  alerts on failure.
- `ops/nfl-backup/forecastedge-nfl-fallback.timer` and `.service`: weekly
  Wednesday timer from 10:20 to 11:25 AM Eastern. `nfl_emergency_delivery.py
  auto` skips if a delivery exists, uses a lock, and runs the local pipeline
  without GitHub Actions or Supabase.

## Verified user-facing delivery receipts

- `nfl_backup_publication.py` adds `/deliver/YYYY-MM-DD` signed report links,
  archive downloads, `/deliver/YYYY-MM-DD/confirm`, and
  `/delivery-receipt/YYYY-MM-DD`. Opening the link records a view; pressing
  Confirm receipt records user confirmation. A webhook 2xx records channel
  acceptance only, not user reading.
- `nfl_current_week_review_handoff.py --delivery-mode emergency` keeps the
  existing normal archive unchanged and labels emergency archives
  `EMERGENCY_DELIVERY`, `AFTER_11AM_NOT_ON_TIME` when late, with the LATE
  REVIEW ONLY notice.
- `nfl_delivery_watch.py` now recognises emergency publications and includes
  signed delivery links and user-confirmation status in its VERIFIED event.

## Earlier Recovery 3.7 repairs included on this branch

- `forecastedge_notify.py` fails closed when the webhook secret is missing and
  sends a stable `eventId` as `Idempotency-Key`.
- `forecastedge_health_alert.py` and health workflow alert on degraded checks.
- `nfl_archive_backup.py` copies, verifies and restores a second archive copy
  with write-once blobs, manifest and conflict refusal.
- `ops/nfl37` adds locking, durable alerts, digest verification, service_role
  revocation and the honest `PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY` label.
- Team-strength artifact regenerated (`--check` exit 0, 921/923 graded).
- Week 7 grading runs exit 0; totals discovery mode works; existing tests pass.

## Test result

`python3 -m unittest discover -s tests -p 'test_*.py'` -> 190 tests OK, exit 0.
