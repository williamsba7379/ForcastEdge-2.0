# ForecastEdge NFL Recovery 3.1

This branch integrates Recovery 3.0 at 54b39d87 and the four Buffy patches
from ZIP SHA-256 fc7eb2a3d9f021ff81c921805e6a5501c72179fc521dfeaf66ab2e4ccf61f4a2.
Follow the independent backup runbook for isolated hosting. Keep production
disabled until the owner approves. Rehearsal uses test data and loopback only.

## Integration decisions

- Keep the Linux-validated 15-second primary timer. Check the 28 expected
  instants during the seven minutes before backup. Correct the unavailable
  upload-artifact pin to the actual v4.6.2 commit.
- Use the configured shared service exclusively when FORECASTEDGE_PUBLICATION_URL
  is set. The archive reader needs a separate FORECASTEDGE_PUBLICATION_READ_TOKEN
  secret matching the host. Never switch to an artifact on service failure.
  In GitHub-only mode use the unique branch-scoped, digest-verified delivery
  artifact with a scheduled or authorized recovery run.
- The host still retains the full archive. Publishing review picks and projections
  to the repository is opt-in because this repository is public. The default
  branch workflow requires FORECASTEDGE_PUBLISH_DASHBOARD=true after approval.
  Its 11:47 and 12:17 Eastern syncs are secondary copies. The 11 AM deadline
  applies to the primary delivery service. Historical backfills never replace
  current views. The public dashboard is not an independent delivery receipt.
- Preserve frozen input bytes. Separate content-addressed grade snapshots go
  under data/four-model-grades/frozen and data/four-model-grades/sealed-review.
  The grade job refuses live refresh failures. Use --no-refresh-history only
  for offline analysis. The local host and GitHub jobs maintain separate stores.
- The white Next Step control checks delivery, retries if a verified review
  is unavailable and opens print for a current verified report. It cannot
  send picks, change pool entries, merge branches or deploy software.
- The workflow failure webhook uses FORECASTEDGE_ALERT_WEBHOOK. The independent
  host uses FORECASTEDGE_ALERT_URL. Confirm each separately in staging.

## Rehearsal

Run python3 -m unittest discover -s tests -v, all tests/*.py individually,
node tests/next-step.cjs and python3 ops/nfl-backup/rehearse.py. The branch
workflow runs a phone viewport smoke test in Chrome. Confirm end-to-end
operation with live feeds and a real staging recipient before release.
