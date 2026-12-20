# ATS 3.4 prospective data investigation (research only, NO BET)

Investigated and live-captured 2026-12-20 with the isolated manual collector.
No paid service, account, API key, scheduler or production change was used.
The live smoke capture was pre-window; it was not used for any prediction lock.

## Live free sources captured

Store: workspace `scratch/ats34_collector_live/` (outside the repository).
`python -m ats34.collector verify` passed: 8 records, hash chain head
`2908488b40796a66ef63c017047641359ac8978739faa26ec6fe5a71bc5e34c1`.

| Source | Evidence classes | Bytes | SHA256 |
|---|---|---:|---|
| `nfldata_games_commits` | market | 3,254 | `3d55898e1986f85e1aeda08bb75715b32d2017e0947eef42bdc89211f7dce308` |
| `nfldata_games_raw` | market | 2,196,447 | `4c88951317511746712da31f44be413204c93a57c3418b859ace446b2fd3e7f2` |
| `open_meteo_forecast` | weather | 2,703 | `cd2cafbec91f76dfac66c0a7df5339938c8e64839f54c2907b56917116adfa2b` |
| `nflverse_injuries_2026` | injury | 105,804 | `e2f2e16b5e4ff31f0f6c9de284c66c0383589a8385997a8114af4848285efa81` |
| `nflverse_depth_charts_2026` | qb | 17,901,692 | `08c61003791588ab107493b056fb3f337cf4a917fd377687d022994f359e7eed` |
| `nflverse_weekly_rosters_2026` | qb, injury | 671,726 | `dd4ee8943ac4b6b9931d01e44ddbec0e64260378e41d0e1a7efa0b0f4fdddfde` |
| `nflverse_stats_player_week_2026` | qb | 940,091 | `60a929f1cf535642c350dec5a2965193f47c9b35cb31432ba6bebc382317d8bf` |
| `nflverse_stats_team_week_2026` | offensive_line, defensive_disruption | 56,825 | `bbedfd475cef7530e9a8339fa255ee0bc53c57ef6a0ab0ebda92152492edf03f` |

All six evidence classes (`qb`, `injury`, `offensive_line`,
`defensive_disruption`, `weather`, `market`) are covered. The records carry
immutable collector UTC receipt timestamps, HTTP metadata, content SHA256 and
a hash chain. They are marked `collector_owned_timestamp=true` and
`independent_timestamp=false`.

## Timestamp limits

- Collector receipt time and the local hash chain prove receipt by this
  collector and content integrity only. They do not prove source first
  publication or independent custody.
- `nfldata_games_commits` provides an external Git archive commit timestamp for
  the consensus games snapshot. It is not proof of first sportsbook publication
  or executable multi-book quotes.
- Historical nflverse team/QB stats prove prior-game event-time validity only;
  files were retrieved after historical seasons. Listed QB IDs are not official
  medical availability or confirmed starters.
- 2026 injuries lack `date_modified`; depth charts carry row-level `dt` from
  2025 onward. Neither is a confirmed starter/medical status.
- Weather evidence must be checked for issue time before the prediction freeze;
  the collector receipt time alone is not enough.

## Rejected or unavailable

- ESPN public scoreboard/odds endpoint returned HTTP 403 Access Denied earlier
  in this environment; no usable anonymous market feed.
- OddsPapi, EndzoneAPI, The Odds API, Statyx and similar options require account
  signup, API keys or paid tiers. Rejected: no accounts, no paid services.
- No free anonymous timestamped multi-book opening/closing quote archive was
  verified for 2023-2026. True executable opening/closing quotes and CLV remain
  unavailable. No CLV value is claimed.
- Free RFC3161 timestamp authorities tested 2026-12-20 from the workspace:
  `https://freetsa.org/tsr` returned HTTP 403; `timestamp.digicert.com` was
  unreachable. They are not used or claimed.

## Remaining-2026 feasibility

`python -m ats34.remaining` on 2026-12-20 reports `NOT_FEASIBLE_NOW`:
- Week 15 freeze `2026-12-16T16:00:00Z` has passed.
- Current time is before the earliest Week 16 evidence window
  `2026-12-22T04:30:00Z` after Week 15 completion and the 195-minute buffer.
- Week 16 freeze is `2026-12-23T16:00:00Z`; pre-freeze 2026 market snapshot,
  completed Week 15 scores/stats and fresh pre-deadline evidence do not exist.
- Locked inputs and features end at 2026 Week 14; schedule snapshot has only
  Weeks 15-16. No real lock was created.
