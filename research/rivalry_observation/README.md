# Rivalry & Coaching 1.1 — manual prospective observation, NO BET

**2026-12-28 decision:** GO for manual rehearsal/preparation; **NO-GO for real Week 17 capture today**. Week 16 NYG at DET remains incomplete. Week 18 kickoff assignments are not official yet. No prediction generated, no automation, no deployment or production edits. Frozen RC1 parent `06c95ffba996026ac157b30830b79d6f786f18e2` remains unchanged; `run.py` byte hash `298dab0c98c86638ec7945da988d7ed6243f8f0e6d3dce17018b927762c459b3`. Only new files under `research/rivalry_observation/`. Existing five ChatGPT schedules are not touched. Preserve frozen cards and manual KILLA B picks. 2027 season blind validation is completely out of scope: January/February 2027 games are part of the **2026** season only.

## Pregame coverage (preflight.json, no picks)

- Week 17: all 16 matchups and ET kickoff times independently checked against NFL's Dec 22 finalized schedule; six divisional matchups BAL–CIN, KC–LAC, NO–ATL, NYG–DAL, BUF–MIA, DET–CHI. First kickoff Dec 31 8:15 PM ET.
- Week 18: all 16 pairings checked against NFL record book, all divisional. Exact kickoff times are TBD; nflverse Jan 10 1 PM placeholders are not official. NFL announces dates/times following Week 17. Recheck at actual capture.
- All 22 divisional games have 7–11 eligible prior regular-season head-to-head records in the frozen lookback (through Week 15, no later outcomes used for the preview). Preview can grow using complete prior weeks at actual capture.
- Week 15 last-known head coach data has 32/32 names, manually cross-checked with the independent Statz Dec 27 public list. **Listed identity only, not confirmation of sideline availability for either upcoming week.** No coach impacts RC1. During each freeze verify against current official team announcements or reputable reporting; label verified game availability, listed only, unavailable, or unknown. Do not assume availability from missing news. Coaching is observational metadata only; RC2–4 are not run for selection.
- Free source: `https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv`, retrieved Dec 28, SHA256 `bab30977b5d1925bac649fffbde5a90a164b9e071112a5520c0814917e55b8c4`; source master HEAD `2880f8e04ba1bdf55eeb57b70c4fb85f73a0eff7` matches previously pinned bytes. NFL references in preflight.json plus `https://static.www.nfl.com/image/upload/league/apps/league-site/media-guides/2026/2026-Record-and-Fact-Book.pdf`.

## Manual timing / no activation

| Slate | Freeze (Eastern) | First game | Status today |
|---|---|---|---|
| Week 17 | Dec 30, 2026 11:00 AM | Dec 31, 8:15 PM | prior week incomplete; wait |
| Week 18 | Jan 6, 2027 11:00 AM | Jan 9–10, TBD | wait for Week 17 final + official kickoffs |
| Wild Card / Divisional / Conference / Super Bowl | Wednesday 11 AM ET preceding each official slate | verify bracket/kickoff | not yet known |

The observer can be executed manually, without any new schedule. Capture all verified materials in the prior 24 hours; finish before or at freeze. The RC1 implementation is imported unchanged; source data is restricted to completed games before the calendar date cutoff. All 7,191 pinned historical football rows through Week 15 must match before appending completed prior weeks. Prior playoff games are never admitted to RC1 residual history. For a playoff slate only, carry forward the frozen regular-season RC1 adjustment and apply it to a **verified numeric frozen Model B home edge** (obtained from archived inputs, not newly reconstructed from future outcomes). This is explicitly a separate out-of-domain observation, not part of 1.0 validation. If numeric edge is absent or unverified, no matched playoff comparison. Never change actual B or KILLA B. For nondivision games RC1 adds exactly zero.

### Manual file inputs

Use private local folders for actual cards and provenance, not the public repository. Schedule JSON: `season:2026, week:17, schedule_status:"FINAL_CONFIRMED", source:<official URL>, captured_at:<ISO timestamp>, games:[{id:"2026_17_BAL_CIN", away:"BAL", home:"CIN", div:1, game_type:"REG", kickoff:<official ISO timezone timestamp>}, ...]`. All game IDs and dates must match source, one game per team, bracket size 16/16/6/4/2/1; no placeholder times. Source receipt JSON: `source`, `captured_at`, `sha256` of untouched downloaded CSV. Coach evidence JSON keyed by team: `{name, source, captured_at, status}` where status is `CONFIRMED_FOR_GAME`, `LISTED_UNCONFIRMED`, `UNAVAILABLE`, or `UNKNOWN`. Review each manually; no fake timestamps or future actual labels.

```
# Download the locked 1.0 data and a fresh data snapshot in the actual capture window.
curl -L -o pinned.csv https://raw.githubusercontent.com/nflverse/nfldata/2880f8e04ba1bdf55eeb57b70c4fb85f73a0eff7/data/games.csv
curl -L -o current.csv https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv
python research/rivalry_observation/observe.py prepare schedule.json current.csv receipt.json coaches.json pinned.csv rc1-pregame.json
# Once genuine frozen B and KILLA B originals are available, before first kickoff:
python research/rivalry_observation/observe.py match rc1-pregame.json rc1-matched.json --B frozen-b-normalized.json --KILLA-B frozen-killa-b-normalized.json
# After official finals, create a new grade file, never overwrite.
python research/rivalry_observation/observe.py grade rc1-matched.json finals.json rc1-grade-v1.json
```

Normalize baselines from actual original archives read-only: `{season:2026, week, model:"B" or "KILLA_B", frozen_at, retrieved_at, reviewed_original:true, archive_ref:<run/artifact or actual pool card receipt>, archive_file:<relative path to original archive bytes>, archive_sha256, picks:{game_id:team}, verified_home_edges:{game_id:number}}`. Explicit manual review of original freeze/identity is required; the code checks timing, byte digest and matching pick, not authenticity of the operator's assertions or official archive server independently. Never relabel a fresh reconstruction as frozen. `verified_home_edges` optional in regular season (when absent, B winner parity only, clearly labeled); mismatching edge or winner quarantines comparison. It is mandatory for playoffs. For KILLA B do not assume it equals Model B; preserve overrides and compare RC1 vs actual pool pick. A manual pool card frozen after 11 is excluded under the chosen conservative cutoff. Missing KILLA B is missing, not fabricated or filled by B. If B absent/unmatched, KILLA B comparator is excluded from RC1 attribution. If another archive becomes available, another create-only match from the same pregame observation before kickoff is permitted; never alter old output. No match after first kickoff, no retroactive labels.

Finals JSON keyed by game ID: `{home,away,home_score,away_score,status:"FINAL",source:<official final URL>,captured_at:<ISO timestamp>}`. Missing games pending; ties excluded from decided games; use validated finals and create separate new grade versions. Summary reports all/within-division/nondivision per actual comparator: decided, pending, ties, unmatched, wins, shared wins/losses, unique wins, harmful reversals, net changes and exploratory exact paired p-value. No optimization or selection on prospective results. KILLA B gains/losses include overrides as comparator differences, not pure model improvement. No production recommendation from the small sample alone. No ATS/NO BET change.

## Verification

19 observer unit tests + 5 original frozen engine tests pass (24 total). Tests include slate scope, division/kickoff gates, missing and duplicate records, time window, coach timestamp/unknown, no baseline, late matching, real baseline byte hash, independent KILLA B comparison, harmful reversal, B mismatch, postseason numeric edge requirement, pending/tie, output create-only, and coach-independent/nondivision invariance. Real preflight verified that current incomplete prior week is correctly blocked (`incomplete prior game: 2026_16_NYG_DET`). The actual capture and genuine archive matching have not occurred. No external reviewer, automatic official-site verification, or production delivery certification is claimed.
