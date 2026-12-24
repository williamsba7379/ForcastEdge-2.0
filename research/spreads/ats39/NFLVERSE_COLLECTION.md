# ATS 3.9.1 Free nflverse Collection and Original-Feature Compatibility

**Research only. NO BET.** Free public GitHub release assets only: no paid service, no account, no API key, no auth, no advanced cybersecurity work.

## 1. Sources and exact release tags

URL pattern: `https://github.com/nflverse/nflverse-data/releases/download/<tag>/<asset>`

| Season | Team file asset | Team release tag | Player file asset | Player release tag |
|---|---|---|---|---|
| 2022 | `stats_team_week_2022.csv.gz` | `stats_team` | `stats_player_week_2022.csv.gz` | `stats_player` |
| 2023 | `stats_team_week_2023.csv.gz` | `player_stats` | `stats_player_week_2023.csv.gz` | `player_stats` |
| 2024 | `stats_team_week_2024.csv.gz` | `player_stats` | `stats_player_week_2024.csv.gz` | `player_stats` |
| 2025 | `stats_team_week_2025.csv.gz` | `stats_team` | `stats_player_week_2025.csv.gz` | `stats_player` |
| 2026 | `stats_team_week_2026.csv.gz` | `stats_team` | `stats_player_week_2026.csv.gz` | `stats_player` |

Why mixed tags: the `stats_team` release tag currently serves updated 2023/2024 team files with hashes that differ from the frozen Week 16 provenance (`28c007a`). The pinned Week 16 hashes for 2023/2024 team files match the `player_stats` release tag assets. ATS 3.9.1 therefore uses the exact tag per season that reproduces the pinned hashes. Every downloaded file is checked against `pinned/manifest.json`.

## 2. Collection command

```bash
python -m ats39.nflverse collect \
  --out-dir /tmp/nflverse_live \
  --manifest-out ats39/results/nflverse_collection.json
```

The manifest records per file: URL, release tag, HTTP status, bytes, SHA-256, rows, columns, required-column gaps, min/max week, max regular-season week, teams/QB rows, pinned manifest hash and `matches_pinned_manifest`. It also records free-public-source and no-auth/no-paid flags.

Live collection result (`results/nflverse_collection.json`): all 10 requested files OK, all 10 hashes match the pinned snapshots; 2026 team/player stats max week = 15 (max regular week = 15).

## 3. Required columns

Team stats required fields: the 15 pressure/feature fields listed in `FOOTBALL_DATA_QUALITY.md` plus identity fields `season`, `week`, `team`, `opponent_team`.

Prospective QB stats required fields: `attempts`, `sacks_suffered`, `carries`, `passing_epa`, `completions`, `passing_interceptions`, `rushing_epa`, plus `player_id`/`gsis_id`, `position`/`position_group`, `season`, `week`.

## 4. Compatibility command and result

```bash
python -m ats39.nflverse validate \
  --raw-dir ats39/data/raw_stats \
  --out ats39/results/nflverse_compatibility.json
```

Compatibility verified (`results/nflverse_compatibility.json`):

- Team stats strict quality: zero invalid rows across 2022-2026; required columns present.
- Player files: required QB columns present for all seasons.
- Week 16 pressure: 16/16 exact (max abs diff 0.0).
- Historical pressure: 732/732 exact (max abs diff 0.0).
- Week 16 all six original feature blocks: 96/96 exact (max abs diff 0.0).
- `compatible_with_original_football_features=true`.
- No missing-to-zero conversion in prospective pressure (`strict_no_missing_to_zero=true`).

Limitation: raw historical files were retrieved after the seasons. Prior-game separation proves event-time order, not archived pregame publication; this matches the original audited ATS 3.2/3.3 limitation. The live 2026 files remain frozen snapshots and do not yet contain Week 16+ stats.

## 5. Prior-week completeness

```bash
python -m ats39.nflverse completeness \
  --raw-dir ats39/data/raw_stats \
  --schedule ats39/data/schedule_2026_weeks17_18.json \
  --out ats39/results/nflverse_prior_week_completeness.json
```

Result (`results/nflverse_prior_week_completeness.json`): `all_target_weeks_complete=false`.

- 2026 team stats and QB stats max week = 15; no invalid required team rows (`quality_ok=true`).
- Week 17 requires completed Week 16: **0/32** schedule teams have a valid Week 16 team row and **0/32** have a valid Week 16 QB row; all 32 teams do have at least 16 total prior games (min 81).
- Week 18 requires completed Week 17: **0/32** schedule teams have a valid Week 17 team row and **0/32** have a valid Week 17 QB row.
- Warning: 78 2026 QB action rows have invalid required fields across 27 teams (for example missing optional rate fields on low-action rows). Strict feature handling marks affected prior QB rows missing; they are never zero-filled. Missing Week 16/17 rows are blockers, not warnings.
- `no_missing_to_zero_or_backfill=true`.

## 6. Compatible missing-data alternatives

```bash
python -m ats39.nflverse alternatives \
  --raw-dir ats39/data/raw_stats \
  --out ats39/results/nflverse_alternatives.json
```

Live result (`results/nflverse_alternatives.json`):

| Alternative | Free | Compatible with frozen pipeline | Finding |
|---|---|---|---|
| Release-tag swap (`stats_team`/`stats_player`/`player_stats`/`pbp` releases) | Yes | **No** | `player_stats` offers no 2026 weekly stats assets; live 2026 assets for `stats_team` and `stats_player` stop at Week 15; no Week 16/17 data. |
| PBP event derivation (`play_by_play_2026.csv.gz`) | Yes | **No** | 372 columns, 15,653,502 bytes, SHA-256 `299b4366c50f2f30e588ee34bbbea66e95376fe4eae440b52ae0eaf25191048c`, 224 games, weeks 1-15 only. Week 15 comparison: `def_sacks` exact 32/32, `def_qb_hits` exact only 24/32 (BAL, BUF, DET, GB, KC, MIN, NYJ, SF differ by 1, max abs diff 1.0). Using it changes the frozen feature definition. |
| Explicit missing / no substitution | Yes | **Yes** | Missing prior stats pressure/feature blocks become explicit null/MISSING with reasons; incomplete five-model rows excluded and counted; no zero-fill, backfill or substitution. |
| Zero-fill or backfill | n/a | **No** | Prohibited by ATS 3.9.1. |

`compatible_missing_data_alternatives=["explicit_missing_no_substitution"]`; `paid_service_used=false`, `auth_used=false`, no 2027 data. Release metadata and PBP comparison details are saved in `results/nflverse_alternatives.json`.
