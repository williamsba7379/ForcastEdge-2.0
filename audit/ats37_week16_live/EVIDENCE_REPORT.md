# ATS 3.7 Week 16 Live Execution Evidence

Research only. **NO BET.** This report records the live Week 16 execution on
2026-12-23. It does not claim independent human evidence review. No grading or
score capture was run.

## Execution timeline (UTC)

| Event | Time / value |
| --- | --- |
| Official window open | `2026-12-22T04:30:00.000Z` |
| Final in-window captures (latest seq 10) | `2026-12-23T08:55:38.415Z` |
| Locked at | `2026-12-23T08:56:10.000Z` |
| Secondary reservation created | `2026-12-23T08:56:39.000Z` |
| Secondary receipt genTimes | `2026-12-23T08:56:41.000Z` / `08:56:41.364Z` |
| Separate Path reservation created | `2026-12-23T08:56:55.000Z` |
| Path receipt genTimes | `2026-12-23T08:56:57.000Z` / `08:56:57.509Z` |
| Target completion | `2026-12-23T15:30:00.000Z` |
| Hard cutoff | `2026-12-23T16:00:00.000Z` |

`target_state=BEFORE_TARGET`, `window_state=OPEN`, and the lock and all receipts
are strictly before cutoff. Execution was not backdated and no deadline
extension was used.

## Pre-write inspection

At `2026-12-23T08:56:32Z`, before publication:

- `git ls-remote` for the target remote repository returned no refs under
  `refs/ats37-reservations/*` or `refs/ats37-path-archive-reservations/*`.
- Both local archive roots (`scratch/ats37_week16_archive` and
  `scratch/ats37_week16_path_archive`) were empty.
- Existing synthetic test refs under `refs/ats37-synthetic-tests/` were not
  touched. Production branches were not touched.

Final host and branch baseline after publication:

| Item | SHA |
| --- | --- |
| Verified development commit | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Verified audit commit | `779781895536046dd4216cc318888cae88144534` |
| Remote dev branch head at run time | `56172bc365918d6ad22f077d93dd3721d8e86c8e` |
| Remote audit branch head at run time | `779781895536046dd4216cc318888cae88144534` |

## Evidence and readiness

- Store: 16 live capture records in `artifacts/store/captures.jsonl`; store head
  `705ba6920a7aaee73658b59b7597942d92c907c190044f9910ce1032ae498691`.
- Sources captured: `nfldata_games_commits`, `nfldata_games_raw`,
  `open_meteo_forecast`, `nflverse_injuries_2026`,
  `nflverse_depth_charts_2026`, `nflverse_weekly_rosters_2026`,
  `nflverse_stats_player_week_2026`, `nflverse_stats_team_week_2026`.
- Required classes captured: `market`, `weather`, `injury`, `qb`,
  `offensive_line`, `defensive_disruption`; missing classes `[]`.
- Manifest contains 16 entries across two in-window capture rounds; every entry
  is inside `2026-12-22T04:30:00Z <= retrieved_at < locked_at`. The latest
  live nfldata snapshot is seq 10:
  `1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8`.
- Readiness gate: `READY_TO_PREPARE_LOCK`, `ready_for_real_lock=true`,
  `window_state=OPEN`, `target_state=BEFORE_TARGET`, `no_bet=NO BET`.
- Week 15: 16/16 final, 16/16 with player stats, 16/16 with team stats,
  0 pending, `week15_complete=true`, `deadline_extended=false`.
- Week 16 slate: 16 verified games:
  `2026_16_ARI_NO`, `2026_16_BUF_DEN`, `2026_16_CAR_PIT`,
  `2026_16_CIN_IND`, `2026_16_CLE_BAL`, `2026_16_GB_CHI`,
  `2026_16_HOU_PHI`, `2026_16_JAX_DAL`, `2026_16_LAC_MIA`,
  `2026_16_LA_SEA`, `2026_16_NE_NYJ`, `2026_16_NYG_DET`,
  `2026_16_SF_KC`, `2026_16_TB_ATL`, `2026_16_TEN_LV`,
  `2026_16_WAS_MIN`.
- Readiness disclosed blockers: production schedule snapshot lacks Weeks 17-18
  (isolated coverage prepared only), no independent human evidence review, no
  executable multi-book odds/true CLV, and production schedule not modified.
  These do not invalidate the Week 16 lock and are disclosed as limitations.

## Build and binding

- Reviewed feature rows: 16 rows, file SHA
  `5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c`.
- Provenance: deterministic derivation from the locked ATS 3.1-3.4 pipeline.
  Market inputs: Monday nfldata snapshot at
  `1b080b44d5725665756d4207b87be7b4c2340f90` (pre-window; Path lead/prev only),
  early snapshot at `6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2` (in-window)
  and live seq 10 late snapshot. Raw stats: locked 2022-2025 files plus live
  in-window 2026 captures. Locked Week 13-14 reproduction: 29 games,
  `all_passed=true`, all five checked features true.
- Feature provenance explicitly records `human_evidence_review_status:
  NOT_PERFORMED` and `independent_human_evidence_review: false`.
- Gate 1 output: `ready=true`, 8 evidence sources, 16 Week 16 game IDs.
- Build summary: 128 archive predictions, 32 Path shadow predictions,
  `path_shadow_separate=true`, `path_shadow_graded=false`, `no_bet=NO BET`,
  `human_evidence_review_status=NOT_PERFORMED`.
- Locked secondary models: `ats32_market_trenches`,
  `ats33_market_agreement_only`, `ats33_market_disruption`, `movement`
  (32 rows each).
- Actual lock SHA-256:
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`.
- Binding digest:
  `6f6b92d3c4fcba1b789371db113412eb21c7065b375df44ca70d3ccda9301cc3`.
- Path shadow digest:
  `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db`.
- Evidence manifest digest:
  `68d29948861990b3062ee3d7d0ca1adadb0e48bda761482795d8c090fdd02de2`.
  Manifest file SHA-256:
  `9b9d326e49cf1b75aee301af571bbe36178a38666bce34186b145b7367e9b705`.
- Feature snapshot digest: `84de56ca57d61be48e40939e7f867aef6c9d4c6af326f6174dda259670cdeb15`;
  schedule digest:
  `a4f7f981af603c04dc4eeb565f6f531cc35636c606eb294e7bf6899becfa04ee`.

## Remote reservations and readback

Secondary:

- Remote: `https://github.com/williamsba7379/ForcastEdge-2.0.git`
- Ref: `refs/ats37-reservations/2026/week-16`
- Remote ref commit: `fd1884e75276a830dfe93934c7ccd769dcff0f5d`
- Holder: `ats37-week16-primary`
- Reserved at: `2026-12-23T08:56:39.000Z`
- Reservation record SHA-256:
  `8b6ad1905e7fe56d6bb4904ef09d8b36bccfd5f1eb1f8fd0d1202ce7a5ace4c8`
- Outcome: `created=true`, `conflict=false`, `retry=false`.

Path:

- Ref: `refs/ats37-path-archive-reservations/2026/week-16`
- Remote ref commit: `9733a6f9cf42d4b91471b1764e5d5d71ec5f2310`
- Holder: `ats37-path-week16`
- Reserved at: `2026-12-23T08:56:55.000Z`
- Reservation record SHA-256:
  `ff521f02e0659ab4ab5bf41048d71a5ee2ab3bc74b798939ab7d85f8d6336a0a`
- Outcome: `created=true`, `conflict=false`, `retry=false`.

Raw readbacks are in `artifacts/work/remote_reservation_readback.json` and
`artifacts/work/remote_path_reservation_readback.json`; remote ref `ls-remote`
logs are in `artifacts/logs/`.

## Timestamp receipts and verification

Secondary lock bundle SHA-256:
`0c000fe59929c99e6b8370f8f02999ad28817a8d3d97985de7f8bcc1f275b064`.
Path bundle SHA-256:
`3d2672757ec1d5a9b89cfdaaaf2cf8d85027b46bac88938c1da74e597849dcd1`.
All four receipts passed `openssl ts -verify` and `openssl cms -verify` against
the pinned roots; detailed results are in
`artifacts/receipts/openssl_receipt_verification.json`. Each archive has two
distinct authorities and two distinct operators. Raw receipt DER and OpenSSL
verification outputs are preserved under `artifacts/receipts/`.

## Immutable archive files

Secondary archive:

| File | SHA-256 |
| --- | --- |
| `2026/week-16/lock.json` | `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9` |
| `2026/week-16/path_shadow.json` | `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db` |
| `2026/week-16/timestamps.json` | `b963272c065693a68407469f9ca510d1528f0d6699fe54af73bc27cc28ce4871` |
| `archive_manifest.jsonl` | `529483bf4ed3c3f8d5ff19b189c864fed094684fce91caf1be0e59b2714ea6ae` |

Path archive:

| File | SHA-256 |
| --- | --- |
| `2026/week-16/path_archive.json` | `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5` |
| `2026/week-16/timestamps.json` | `3a2dd0c638c84625ff0f6b5e2163788262789e22d6b4c9795fe7c8b4e91bfb3f` |

Archive verification outputs:

- Secondary: `complete_binding_verified=true`,
  `verified_locks[0].lock_sha256=c8814771...`, 2 receipts, 2 authorities,
  2 operators, `human_evidence_review_status=NOT_PERFORMED`.
- Path: 32 predictions, 16 games, `graded=false`,
  `included_in_grading=false`, `separate_from_locked_ats34_archive=true`,
  `source_lock_sha256=c8814771...`, 2 receipts.

## Raw evidence layout in this package

| Path | Contents |
| --- | --- |
| `artifacts/archive/` | Immutable secondary archive files and archive manifest |
| `artifacts/path_archive/` | Separate immutable Path archive files |
| `artifacts/work/` | Gate, manifest, feature rows, provenance, payload, binding, publish and verify outputs |
| `artifacts/store/` | `captures.jsonl` and all 11 raw live snapshot files |
| `artifacts/provenance/` | Feature builder, locked-pipeline validator, nfldata snapshots, raw stats and 29-game reproduction outputs |
| `artifacts/receipts/` | Raw RFC 3161 requests/responses/tokens and OpenSSL verification results |
| `artifacts/anchors/` | Pinned TSA trust anchors used for independent OpenSSL receipt verification |
| `artifacts/logs/` | Live capture, gate, build, publish, verify and remote-ref logs |
| `results/live_execution_summary.json` | Machine-readable summary of all key hashes, times and receipts |
| `results/package_sha256.txt` | SHA-256 manifest of every file in this package |
| `verify_week16_live.py` | Standalone stdlib/OpenSSL verifier for this package |

No grading, score capture, production deployment, schedule modification or force
push was performed. `NO BET` and the 2027 blind validation protocol are
preserved.
