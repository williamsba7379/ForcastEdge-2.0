# Week 15 Emergency Delivery Runbook

Target: Wednesday, December 16, 2026, 11:00 AM Eastern (16:00Z).

## Why this exists

The six scheduled `model-c-draft.yml` runs on `main` for December 9 were created about 14 hours late (December 10, 05:43-06:21Z) and all six failed. A manual `workflow_dispatch` with `operation: manual-review` creates only a review-only archive; it does not run the delivery job.

This branch adds two honest delivery paths:

1. **Manual emergency delivery** - one GitHub Actions dispatch that runs the full preparation, validates all 64 predictions, publishes an emergency archive, and sends a user delivery message and signed report link.
2. **Independent automatic fallback** - a systemd timer on your own Linux host checks for a missing delivery every 5 minutes from 10:20 to 11:25 AM Eastern and runs the same local pipeline without GitHub Actions or Supabase.

Neither path fakes an on-time archive. An archive built at or after 11:00 AM Eastern is labelled `EMERGENCY_DELIVERY` and `AFTER_11AM_NOT_ON_TIME` with the LATE REVIEW ONLY notice.

## What is required for delivery

- All Wednesday games on the selected slate (16 games in Week 15).
- All four models A, B, C and C-QB for every game (64 predictions in Week 15).
- Every row keeps `wagerStatus: NO BET`.
- No projected-score tie.
- No projected-score contradiction (winner must match the higher projected score).
- Archive generated before the earliest kickoff, and delivery sent before kickoff.
- A configured user delivery webhook: `FORECASTEDGE_ALERT_WEBHOOK` or `FORECASTEDGE_DELIVERY_WEBHOOK`. The webhook message contains all 64 predictions in plain text plus a signed report link when a publication service is configured.
- Optional publication service for a signed, expiring HTTPS report link and a confirm-receipt button:
  - `FORECASTEDGE_PUBLICATION_URL`
  - `FORECASTEDGE_PUBLICATION_TOKEN`
  - `FORECASTEDGE_DELIVERY_BASE_URL` (public HTTPS base if different from the publication URL)
  - `FORECASTEDGE_DELIVERY_SECRET` (optional; defaults to the publication token)

If no webhook is configured, the delivery fails closed with exit 1 and writes `delivery-failed.json`. A local file or a private database receipt is not counted as delivery.

## Manual emergency dispatch

1. Open Actions -> **ForecastEdge NFL emergency delivery** -> Run workflow.
2. Set `eastern_date` to the current Wednesday, for example `2026-12-16`.
3. Set `confirm` to `EMERGENCY-DELIVER-ALL-64`.
4. Start the run and watch the log.

What the run does:
- Refuses a non-Wednesday or a date mismatch.
- Refuses before 10:00 AM Eastern.
- Runs `ops/nfl-backup/emergency_delivery.sh`.
- Runs `tests/test_nfl_emergency_delivery.py` first.
- Builds the four-model archive with `--delivery-mode emergency`.
- Validates 16 games, 64 rows, NO BET, zero ties, zero contradictions and timestamps.
- Writes `emergency-out/delivery-receipt.json`, `report.html`, `predictions.txt` and the archive.
- Uploads `emergency-out` as a 90-day artifact.
- Sends the webhook delivery message (all 64 predictions plus signed link when publication is configured).
- On failure, the workflow notify job sends a failure alert (missing webhook fails loudly in the job).

Receipt states:
- `DELIVERED_TO_CHANNEL`: webhook accepted the message. `userConfirmed` is still `false` until the user confirms.
- Open the signed report link on the phone and press **Confirm receipt**. The publication service records `firstViewedAt` and `confirmedAt`; `GET /delivery-receipt/YYYY-MM-DD` then returns `userConfirmed: true`.
- If the user never confirms, do not claim receipt was confirmed.

## Independent automatic fallback (no GitHub Actions, no Supabase)

A host with Python 3.11+, bash and git can run the existing preparation plus the new emergency fallback. The publication service uses SQLite and local files only; it has no Supabase dependency.

Files:
- `ops/nfl-backup/prepare.sh` - pre-cutoff preparation every 5 minutes from 10:00 to 10:55.
- `ops/nfl-backup/forecastedge-nfl-primary.timer` - primary publication from 11:00.
- `ops/nfl-backup/forecastedge-nfl-backup.timer` - backup publication tick every 10 seconds after 11:00.
- `ops/nfl-backup/forecastedge-nfl-fallback.timer` - **new** weekly Wednesday timer, 10:20-11:25 every 5 minutes.
- `ops/nfl-backup/forecastedge-nfl-fallback.service` - **new** runs `scripts/nfl_emergency_delivery.py auto`.
- `ops/nfl-backup/forecastedge-nfl-publication.service` - local SQLite publication service on loopback port 8765.
- `ops/nfl-backup/forecastedge-nfl-watch.timer` / `retry.timer` - watchdog and alert outbox retry.

Install outline (run only when you choose to enable the host; this audit did not install or enable any host service):

```bash
# On a Linux host with systemd, checkout this branch at /opt/forecastedge-nfl
# Create /etc/forecastedge-nfl.env with root-only permissions:
#   FORECASTEDGE_PUBLICATION_URL=http://127.0.0.1:8765
#   FORECASTEDGE_PUBLICATION_TOKEN=<strong random token>
#   FORECASTEDGE_ARCHIVE_DIR=/var/lib/forecastedge-nfl/archive
#   FORECASTEDGE_OUTBOX=/var/lib/forecastedge-nfl/outbox
#   FORECASTEDGE_ALERT_URL=<https operator webhook>
#   FORECASTEDGE_ALERT_WEBHOOK=<https operator webhook for delivery>
#   FORECASTEDGE_DELIVERY_BASE_URL=<public https base for signed links, or omit>
sudo cp ops/nfl-backup/forecastedge-nfl-*.service ops/nfl-backup/forecastedge-nfl-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now forecastedge-nfl-publication.service
sudo systemctl enable --now forecastedge-nfl-prepare.timer forecastedge-nfl-primary.timer \
  forecastedge-nfl-backup.timer forecastedge-nfl-fallback.timer forecastedge-nfl-watch.timer \
  forecastedge-nfl-retry.timer forecastedge-nfl-verify.timer
```

Fallback behavior:
- Only Wednesday 10:20-11:25 AM Eastern.
- Checks `/delivery-receipt/YYYY-MM-DD` first. If a verified normal or emergency delivery exists, it exits with `ALREADY_DELIVERED`.
- Uses a file lock so two fallback runs cannot prepare at the same time.
- Calls `ops/nfl-backup/emergency_delivery.sh` in a disposable checkout copy; the pipeline runs without GitHub Actions and without Supabase.
- If the fallback fails, the timer service exits nonzero and the existing alert path records/sends the failure; the watchdog continues to report missing receipts.
- The fallback stops at 11:25 AM Eastern so it does not interfere with the 11:30 deadline; a manual emergency dispatch can still deliver after 11:30 and before kickoff with the honest late label.

## Honest limits

- This audit cannot install the host timer, set repository secrets, or test live ESPN feeds, live Supabase, Render, or the operator's phone. Those remain operator verification steps.
- A GitHub Actions delay still delays the manual GitHub path. Only the host fallback timer avoids GitHub scheduling.
- If the host is off or has no network, the fallback cannot run. Use a host that stays on Wednesday morning.
- The emergency archive is not an official frozen card. It preserves all picks and NO BET labels and is labelled late when generated after 11:00 AM Eastern.
- Signed links are delivered only when the publication service has a reachable HTTPS base URL. Without one, the webhook message still carries all 64 predictions.
