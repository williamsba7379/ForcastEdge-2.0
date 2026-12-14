# Independent NFL Wednesday delivery

A Linux host with systemd runs the preparation and backup timers without a GitHub
Actions runner or a GitHub API token. Preparation uses the existing regular-season
slate selector, model commands and review report builder in a disposable copy of
the pinned checkout. All model and historical input writes happen in that copy.
The host needs the same upstream feed access as the existing preparation job.

The service validates the archive members and the A/B/C/C-QB and NO BET contract.
It accepts the first valid archive received strictly before 11:00 AM Eastern and
before the archived earliest kickoff. The service records its own receipt time
and SHA-256 in a SQLite database on local persistent storage. A weekday gate
and Wednesday date key bind the archive and publication to the same window.

When configured, both the primary Actions job and the backup call this service.
One transaction makes the receipt and exact archived bytes available together.
The backup opens at 11:07 Eastern for a normal slate and opens sooner when
kickoff shortens the window. The deadline is exclusive and is the earlier of
11:30 Eastern and earliest kickoff. For a kickoff at or before 11:00, the
primary publication window opens 30 seconds before kickoff and backup opens
at the midpoint. A missed preparation window cannot produce a backdated seal.
The timers and the service both use America/New_York.

## Staging configuration

The checked-in units assume a checkout at `/opt/forecastedge-nfl`, a
`forecastedge` service account, Python 3.11+, git, bash, a synchronized host
clock, and persistent local storage managed by systemd. Put all seven timers and
eight services in the unit search path. The publication service binds to loopback
on port 8765. For Actions access, place it behind an HTTPS reverse proxy that
passes authenticated requests through to that port. Use one service database
per environment and route both publishers to that database.

Set `FORECASTEDGE_PUBLICATION_URL=http://127.0.0.1:8765` and a strong
`FORECASTEDGE_PUBLICATION_TOKEN` in the host's protected
`/etc/forecastedge-nfl.env`. The repository variable of the same URL name
points to the HTTPS proxy and the repository secret contains the write token.
If recipients need direct retrieval, configure a separate
`FORECASTEDGE_PUBLICATION_READ_TOKEN` and distribute that read-only credential
through the chosen recipient access mechanism. `GET /receipt/YYYY-MM-DD`
returns the publisher, timestamps, digest and download path.
`GET /archive/YYYY-MM-DD` returns the exact bytes after publication.

Without the repository variable, Actions retains the inherited artifact path.
With it set, the shared service is the canonical publication destination.
The 11:30 verifier checks the canonical receipt and records a failed unit for
missing delivery on a scheduled slate. The receipt establishes archive
availability and integrity. The live webhook and host rehearsal
are outside this development branch.

## Recovery 3 operational contract

Stage on an isolated Linux host with its own secrets, test webhook and writable
storage. This branch does not provision a host or enable timers. Keep the
production endpoints disconnected until approval. Use a clean pinned checkout,
a working ESPN connection and a clock synced to UTC. The primary and backup
must share one publication service. Do not run artifact-only Actions as a
second publisher alongside the host. Route both to the same service before
enabling timers. For a host-only deployment disable the Actions publisher.

The environment file also needs these settings.

| Name | Purpose |
| --- | --- |
| FORECASTEDGE_DATABASE | /var/lib/forecastedge-nfl/publication.sqlite3, matching the service unit |
| FORECASTEDGE_ARCHIVE_DIR | Absolute persistent directory for seal, receipt, history and grade records on a separate durable volume |
| FORECASTEDGE_OUTBOX | Absolute persistent directory for alert events and acknowledgments |
| FORECASTEDGE_ALERT_URL | HTTPS JSON webhook controlled by the operator, with Idempotency-Key support |

The archive volume must support atomic hard links and fsync. Restrict directory
access to the service account. Retain off-host immutable snapshots indefinitely.
File protections prevent application overwrites but do not prevent administrator
deletion. Use a fresh database and matching mirror for staging. A previous
database without matching seal files requires reconciliation before cutover.
On database loss, stop writers, preserve damaged state, and open a new database
against the original mirror. A read or publish reconstructs that date under a
transaction and rejects conflicting bytes. Never discard the receipt files.

All times are Eastern. Preparation retries every five minutes from 10 AM until
11 AM. First eligible seal wins. Primary retries every 15 seconds from 11 AM
through 11:06. Backup checks every ten seconds and enforces the earlier kickoff
rule above. A kickoff before preparation starts needs a separate earlier plan.
The watchdog starts at 10:45, checks at 11:15 and 11:20, reports missed deadlines
at 11:30 and continues through 11:55. An independent timer retries unsent webhook
events every five minutes. A successful notification includes paths to the
authenticated printable /report/YYYY-MM-DD and archive. No access token is sent.
A 2xx webhook response acknowledges transport only. Configure external heartbeat
monitoring for host outages and confirm receipt on the recipient device.

Historical grading runs Monday, Tuesday, Wednesday and Friday at 04:10 ET for
the season in the historical file. Confirm the active season before rollover.
Frozen cards and sealed reviews are graded under separate paths. Grade files are
content addressed. No late manual archive becomes official. The web dashboard
and repository history are not updated by this service.

Before cutover run python3 -m unittest discover -s tests -v, then each tests/*.py
as a script. Check systemd-analyze verify against every service and timer.
Rehearse a full Wednesday with live feeds, authenticated report access and
alerts on staging. Verify primary, missed primary and missed deadline paths.
Keep production disabled until the delivery receipt and actual recipient
acknowledgment have been checked. Roll back by stopping the new timers and
service together, preserving volumes and reconciling any published day before
restoring an older workflow. Never issue a second receipt for the same day.

### Week 15 repeatable rehearsal

From the repository root on Linux with systemd-analyze installed, run
`python3 ops/nfl-backup/rehearse.py`. The harness binds an ephemeral loopback
port and uses only temporary state. It checks the actual primary, backup and
verification CLI paths at times calculated from the unit files. The rehearsal
uses the December 14 schedule fixture and the repository history by default.
Set NFL_REHEARSAL_HISTORY to an absolute path to archived inputs/history.json
for an alternate test. This is a transport rehearsal with incomplete historical
inputs. It cannot authorize a live card.

Each preparation job uses its own temporary directory for completed-game
summary reuse. No schedule, injury or market feed is cached across jobs.
A prior game still missing its final blocks the upcoming slate. The watchdog
retains the expected first kickoff after a successful lookup and limits each
subsequent missing-slate lookup to 25 seconds. If receipt verification or the
schedule service is unreachable at 11:30, look for DEADLINE_UNVERIFIED in
the webhook queue. Check the authenticated receipt before manual intervention.
