# Week 15 Emergency Delivery Runbook (Recovery 3.9)

Target: Wednesday, December 16, 2026, 11:00 AM Eastern cutoff (16:00Z), 11:30 AM Eastern hard delivery deadline (16:30Z).

## Current status and honest limits

The emergency GitHub workflow on branch `repair/nfl-recovery-3-7-buffy-20261215` (and the 3.9 branch) is dormant until it exists on the default `main` branch. GitHub does not dispatch `on.workflow_dispatch` workflows that are absent from the default branch. The main branch currently offers only review-only manual operation. This branch does not merge into `main`.

**Therefore the host fallback is the primary emergency path for Week 15.** It uses the local publication service and a Linux systemd timer. The GitHub manual dispatch is a secondary path that works only after the owner merges the workflow to `main`.

This audit did not install or enable host services, set repository secrets, merge to `main`, query live ESPN/Supabase/Render, or deliver to the operator's phone. Those remain operator steps.

## Two delivery paths

1. **Primary host fallback** - `forecastedge-nfl-fallback.timer` runs `scripts/nfl_emergency_delivery.py auto` on Wednesdays at 10:20, 10:25, ... 10:55 and 11:00, 11:05, ... 11:25 Eastern. It is independent of GitHub Actions and Supabase. From 11:00 onward it first checks for the original frozen normal archive and delivers that archive; it never regenerates picks when the original frozen archive exists. It regenerates an emergency archive only when no frozen archive is stored, and labels it `AFTER_11AM_NOT_ON_TIME` / `LATE REVIEW ONLY`.
2. **Secondary GitHub manual dispatch** - `ForecastEdge NFL emergency delivery` (`workflow_dispatch` only). It works only once the workflow is merged to the default branch. It requires the Wednesday date and `EMERGENCY-DELIVER-ALL-64`, runs the same local pipeline, and uploads only a sanitized public receipt (`emergency-public`), never the full `emergency-out` directory.

Neither path fakes an on-time archive. An emergency archive generated at or after 11:00 AM Eastern is labelled `EMERGENCY_DELIVERY` and `AFTER_11AM_NOT_ON_TIME` with the `LATE REVIEW ONLY` notice. The original pre-cutoff frozen archive retains `PRE_CUTOFF_PREPARATION` and `frozenArchive: true`.

## Required for delivery

- All Wednesday games on the selected slate (16 games in Week 15).
- All four models A, B, C and C-QB for every game (64 predictions in Week 15).
- Every row keeps `wagerStatus: NO BET`.
- No projected-score tie and no projected-score contradiction.
- Archive generated before the earliest kickoff, and delivery sent before kickoff.
- A configured user delivery webhook: `FORECASTEDGE_DELIVERY_WEBHOOK` or `FORECASTEDGE_ALERT_WEBHOOK`. The message contains all 64 predictions plus a signed report link when a publication service is configured.
- Optional publication service for signed, expiring HTTPS report links and staged receipts:
  - `FORECASTEDGE_PUBLICATION_URL`
  - `FORECASTEDGE_PUBLICATION_TOKEN`
  - `FORECASTEDGE_DELIVERY_BASE_URL`
  - `FORECASTEDGE_DELIVERY_SECRET` (optional; defaults to the publication token)

## Deadlines and dry-run safety

- Prediction cutoff: 11:00 AM Eastern. Anything generated at or after the cutoff is late review only.
- Hard delivery deadline: 11:30 AM Eastern, or the earliest kickoff if earlier. The client checks the deadline before publication, before channel claim, before send and after send. The publication service also rejects a post-deadline channel claim.
- An operation starting before 11:30 whose send finishes after 11:30 is reported as `DELIVERED_AFTER_DEADLINE_NOT_VERIFIED` with `success: false`, never on-time success.
- A manual late review after the deadline requires explicit `--allow-after-deadline`, `FORECASTEDGE_ALLOW_AFTER_DEADLINE=1`, or the workflow `ALLOW-LATE-REVIEW-AFTER-DEADLINE` input. It is reported as `LATE_REVIEW_ONLY_AFTER_DEADLINE_SENT` with `success: false` and `AFTER_11AM_NOT_ON_TIME`.
- `dry_run` validates the archive and writes local files only. It performs zero publication, channel-state and webhook writes.

## Four delivery stages

A single `VERIFIED` publication status is not proof of user receipt. `delivery-receipt.json` and `GET /delivery-receipt/YYYY-MM-DD` track four separate stages:

1. `archivePublished` - archive is published and digest verified.
2. `channelAccepted` - the webhook endpoint accepted the delivery message.
3. `reportOpened` - the operator opened the signed report link.
4. `userConfirmed` - the operator pressed the confirm-receipt action.

`DELIVERED_TO_CHANNEL` with `userConfirmed: false` means only stages 1 and 2 completed. Automatic fallback does not skip a delivery that is published-only; it reports `AWAITING_USER_CONFIRMATION` after channel acceptance and only reports `ALREADY_DELIVERED` when `userConfirmed` is true.

Webhook outcomes are explicit: definite rejection/unreachable may be safely retried; an ambiguous timeout or unknown outcome is recorded as `CHANNEL_OUTCOME_UNKNOWN` and automatic resend is blocked to avoid duplicate delivery.

## Host installation outline

Run only when you choose to enable the host; this audit did not install or enable any host service:

```bash
# On a Linux host with systemd, checkout this branch at /opt/forecastedge-nfl.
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

The fallback unit sets `StateDirectory=forecastedge-nfl`, `FORECASTEDGE_STATE_DIR=/var/lib/forecastedge-nfl`, `FORECASTEDGE_EMERGENCY_OUT=/var/lib/forecastedge-nfl/emergency-out`, `UMask=0077`, `TimeoutStartSec=35min`, and uses `Wants=` for the publication service so a failed publication unit does not block the emergency unit from starting. `Persistent=true` catches up a missed run after a host restart, but the 11:30 deadline still rejects an on-time claim if the catch-up is late.

Timer schedule validation uses explicit calendar lines because systemd rejects `10:20..11:25/5:00` across an hour boundary:

```
OnCalendar=Wed *-*-* 10:20,25,30,35,40,45,50,55:00 America/New_York
OnCalendar=Wed *-*-* 11:00,05,10,15,20,25:00 America/New_York
```

ChatGPT's proposed `11:07,12,17,22,27:00` parses, but it starts at 11:07 and misses the 10:20-11:06 window; it is not used.

## Privacy and artifacts

- Do not upload or print the full `emergency-out` directory. It contains `predictions.txt`, `report.html`, the archive and signed URLs.
- The workflow uploads only `emergency-public/` containing sanitized `delivery-receipt.json` / `delivery-failed.json`. The `sanitize` CLI keeps only aggregate receipt fields and drops links, payload text, predictions, local paths and errors with URLs.
- Signed links stay private in mode-0700 directories and mode-0600 files, and in the private webhook message.
- Logs, workflow summaries and exception messages redact URLs, tokens and signed query values. The watcher prints sanitized events and keeps signed links only in its private event file.

## Honest limits

- The branch-only workflow cannot be dispatched until merged to the default branch; do not rely on it for Week 15 unless the owner merges it.
- A complete GitHub outage blocks the GitHub path; the host fallback and local publication service remain independent of GitHub Actions and Supabase.
- If the host is off or has no network, the fallback cannot run. Use a host that stays on Wednesday morning.
- The emergency archive is not an official frozen card. It preserves all picks and NO BET labels and is labelled late when generated after 11:00 AM Eastern.
- Signed links are delivered only when the publication service has a reachable HTTPS base URL. Without one, the webhook message still carries all 64 predictions.
