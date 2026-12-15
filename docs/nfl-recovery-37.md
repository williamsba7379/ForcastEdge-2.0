# NFL Recovery 3.7 changes

Recovery 3.7 is an isolated repair overlay on Recovery 3.6
(`staging/nfl-36-archive-20261215`). It does not merge or deploy.

## Fixes

- `scripts/forecastedge_notify.py` now fails closed with exit code 1 when the
  webhook secret is empty. It adds a stable `eventId` for one failure class on
  one Eastern service day, and sends it as `Idempotency-Key` so retries and
  duplicate scheduled runs can be deduplicated. Manual dispatches stay unique
  by run URL.
- `scripts/forecastedge_health_alert.py` sends one alert when
  `data/forecastedge-health.json` contains unhealthy checks. The health
  workflow runs it after saving the report. A degraded report with no webhook
  exits 1 instead of passing silently.
- `model-c-draft.yml` notifies when prepare, deliver or verify is cancelled.
- `tests/test_nfl_recovery_35.py` now sets the repository root on `sys.path`,
  so the standalone loop in the Recovery 3.1 rehearsal workflow passes.
- `scripts/nfl_archive_backup.py` copies the content-addressed mirror to a
  second location, verifies both copies and manifests, and refuses conflicting
  bytes. Use a different host, disk or provider for provider-loss protection.
- `ops/nfl37/` adds SQL alerting, locking, digest verification and an honest
  private-reserve label (`userDelivered: false`).
- `data/nfl-team-strength.json` is regenerated to match the committed
  historical dataset, so `nfl_team_strength.py --check` passes on this branch.

## Not fixed here

- Production `main` is unchanged. It still lacks Recovery 3.4–3.6 code.
- GitHub schedule delay is a platform risk. Recovery 3.7 adds alerting and
  verification, not a new external scheduler.
- No real provider outage drill, live phone alert, PostgreSQL migration run,
  or actual Week 15 delivery was performed here.
