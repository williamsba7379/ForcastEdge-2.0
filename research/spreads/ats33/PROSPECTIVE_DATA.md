# ATS 3.3 prospective data investigation (research only, NO BET)

Investigated 2026-12-20. No paid services, no accounts, no API keys, no
production scheduling. The isolated collector is `ats33/collector.py` and is
run manually only. Capture timestamps prove when this collector received a
response and the SHA256 proves its content; they do not prove first
publication by the source.

## Free sources tested

| Source | Endpoint | Result | Timestamp / validity limit |
|---|---|---|---|
| nflverse injuries 2026 | `github.com/nflverse/nflverse-data/releases/download/injuries/injuries_2026.csv.gz` | HTTP 200, 105,804 bytes | No `date_modified` in 2026 file. Collector receipt time only. Official report status and practice status, not a confirmed starter. |
| nflverse depth charts 2026 | `.../depth_charts/depth_charts_2026.csv.gz` | HTTP 200, 17,901,692 bytes | Rows carry `dt` (observed `2026-12-19T17:01:18Z`) from 2025 onward. Daily snapshot, not a confirmed starter or medical status. |
| nflverse weekly rosters 2026 | `.../weekly_rosters/roster_weekly_2026.csv.gz` | HTTP 200, 671,726 bytes | Collector receipt time; roster membership, not an inactive list. |
| nflverse team weekly stats 2026 | `.../stats_team/stats_team_week_2026.csv.gz` | HTTP 200, 56,825 bytes | Completed-game trenches/OL/DL stats. Only prior completed weeks may enter features. |
| Open-Meteo forecast API | `api.open-meteo.com/v1/forecast` | HTTP 200, forecast JSON | Collector receipt time plus forecast model metadata in body. Not a historical publication archive. |
| nflverse/nfldata commit metadata | `api.github.com/repos/nflverse/nfldata/commits?path=data/games.csv` | HTTP 200, commit SHA and committer date (`acd04a8f...`, `2026-12-20T02:35:18Z` in smoke run) | Immutable git archive timestamp, not first sportsbook publication. |
| nflverse/nfldata games.csv | `raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv` | HTTP 200, 2,196,449 bytes | Consensus snapshot with listed QB IDs. Not multi-book executable opening/closing quotes. |

The smoke run captured all seven sources into an isolated scratch store and
`ats33.collector verify` passed with 7 records and hash-chain head
`c3d52daaac3f875688f36b2932b9b5e7d7e71d77eca54ee24c67fd10b61e848d`.
Snapshots stay in workspace `scratch/ats33_collector_smoke/`, outside the
repository and outside production.

## Rejected for this research line

- ESPN public scoreboard/odds endpoint returned HTTP 403 Access Denied from
  this environment; no usable anonymous odds feed.
- OddsPapi, EndzoneAPI, The Odds API, Statyx and similar options require account
  signup, API keys, or paid tiers. Rejected: no accounts and no paid services.
- No free anonymous archive of timestamped multi-book opening/closing quotes
  was verified for 2023-2026. True executable opening/closing quotes and CLV
  remain unavailable. The locked nflverse/nfldata git-commit consensus proxies
  remain proxies.
- Historical nflverse injuries 2025/2026 lack `date_modified`; injuries remain
  rejected as a model feature in ATS 3.3. Prospective capture can build a
  future verified panel with collector receipt timestamps, but it cannot
  retroactively verify historical publication times.

## Collector invariants

- Append-only `captures.jsonl` with `prev_record_sha256` and `record_sha256`.
- Content-addressed snapshots `snapshots/<sha256>.bin`; existing files are
  verified, never overwritten.
- UTC `requested_at_utc` and `retrieved_at_utc`, HTTP status, ETag,
  Last-Modified, content type, URL, final URL and SHA256 in every record.
- `--cutoff` fails closed if the request or response finishes after the cutoff.
- `verify_chain` checks sequence numbers, hash chain and every snapshot hash.
- No scheduler, cron, workflow, server or production change is included.
