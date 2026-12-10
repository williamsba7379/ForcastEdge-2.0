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
clock, and persistent local storage managed by systemd. Put the three timers and
four services in the unit search path. The publication service binds to loopback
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
availability and integrity. Recipient notification and a live host rehearsal
are outside this development branch.
