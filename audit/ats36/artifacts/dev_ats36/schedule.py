"""Isolated schedule coverage for Week 16 and prepared Weeks 17-18."""
import json
from datetime import datetime, timezone
from pathlib import Path

from ats34.protocol import ET, parse_utc, zulu
from ats35 import week16 as w35
from ats36 import protocol as p36
from ats36.binding import canonical_json_bytes, sha256_bytes

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
REPO = SPREADS.parent.parent
DEFAULT_SCHEDULE_PATH = REPO / "data/nfl-schedule.json"


class ScheduleError(ValueError):
    pass


def schedule_weeks_present(schedule_path=None):
    schedule_path = Path(schedule_path or DEFAULT_SCHEDULE_PATH)
    data = json.loads(schedule_path.read_text())
    weeks = sorted({int(w["week"]) for w in data.get("weeks", [])})
    return data, weeks


def verify_week16(store_root, schedule_path=None, now_utc=None):
    return w35.verify_week16_schedule(store_root, schedule_path=schedule_path,
                                      now_utc=now_utc)


def _week_from_nfldata(store_root, week):
    latest, chain = w35.latest_records(store_root)
    rec = latest.get("nfldata_games_raw")
    if rec is None:
        raise ScheduleError("nfldata games capture missing")
    rows = [r for r in w35._csv_rows(store_root, rec)
            if r.get("season") == str(p36.SEASON)
            and r.get("week") == str(int(week))
            and r.get("game_type") == "REG"]
    if len(rows) != 16:
        raise ScheduleError(f"Week {week} must have 16 games; got {len(rows)}")
    known = set(w35.TEAM_NAMES.values())
    seen_ids, seen_espn, teams, games = set(), set(), set(), []
    prefix = f"{p36.SEASON}_{int(week):02d}_"
    for r in sorted(rows, key=lambda x: x["game_id"]):
        gid = r["game_id"]
        away, home = r.get("away_team"), r.get("home_team")
        if away not in known or home not in known or away == home:
            raise ScheduleError("invalid or duplicate team in game " + str(gid))
        if gid != f"{prefix}{away}_{home}":
            raise ScheduleError("game ID does not match matchup/season/week: " + str(gid))
        if gid in seen_ids:
            raise ScheduleError("duplicate game ID " + gid)
        seen_ids.add(gid)
        espn = str(r.get("espn", "")).strip()
        if not espn.isdigit():
            raise ScheduleError("missing or invalid ESPN game ID for " + gid)
        if espn in seen_espn:
            raise ScheduleError("duplicate ESPN game ID " + espn)
        seen_espn.add(espn)
        teams.update((away, home))
        if not r.get("gameday") or not r.get("gametime"):
            raise ScheduleError("missing kickoff date/time for " + gid)
        try:
            local = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"]).replace(tzinfo=ET)
        except ValueError as exc:
            raise ScheduleError("invalid kickoff for " + gid + ": " + str(exc))
        kick = local.astimezone(timezone.utc)
        if r.get("weekday"):
            if local.strftime("%A") != r["weekday"]:
                raise ScheduleError("weekday mismatch for " + gid)
        games.append(dict(
            game_id=gid, espn_id=espn,
            away=away, home=home,
            away_name=w35.TEAM_NAMES and next(k for k, v in w35.TEAM_NAMES.items() if v == away),
            home_name=next(k for k, v in w35.TEAM_NAMES.items() if v == home),
            kickoff_utc=zulu(kick), gameday=r["gameday"], gametime_et=r["gametime"],
            weekday=r.get("weekday"), roof=r.get("roof"), surface=r.get("surface"),
            stadium=r.get("stadium"),
            market_fields_populated=bool(str(r.get("spread_line", "")).strip()),
            source_record_sha256=rec["record_sha256"],
            source_retrieved_at_utc=rec["retrieved_at_utc"],
        ))
    if len(teams) != 32:
        raise ScheduleError(f"Week {week} must cover 32 teams; got {len(teams)}")
    games.sort(key=lambda g: (g["kickoff_utc"], g["game_id"]))
    return dict(
        week=int(week), game_count=len(games), unique_game_ids=len(seen_ids),
        unique_espn_ids=len(seen_espn), teams_count=len(teams),
        all_game_ids_valid=True, all_espn_ids_valid=True,
        kickoffs_verified_internal=True,
        game_ids=[g["game_id"] for g in games],
        espn_ids=[g["espn_id"] for g in games],
        first_kickoff_utc=games[0]["kickoff_utc"],
        last_kickoff_utc=games[-1]["kickoff_utc"],
        games=games,
        source_record_sha256=rec["record_sha256"],
        source_retrieved_at_utc=rec["retrieved_at_utc"],
        store_head_sha256=chain["head_sha256"],
    )


def schedule_coverage(store_root, schedule_path=None, out_path=None):
    """Verify Week 16 schedule and prepare isolated Weeks 17-18 coverage."""
    schedule_path = Path(schedule_path or DEFAULT_SCHEDULE_PATH)
    schedule_data, weeks_present = schedule_weeks_present(schedule_path)
    week16 = verify_week16(store_root, schedule_path=schedule_path)
    w16 = dict(
        week=16, game_count=week16["game_count"],
        unique_game_ids=len(set(g["game_id"] for g in week16["slate"])),
        unique_espn_ids=len(set(g["espn_id"] for g in week16["slate"])),
        teams_count=32,
        all_game_ids_valid=True, all_espn_ids_valid=True,
        all_espn_ids_match_schedule=True,
        all_game_ids_match_schedule=True,
        all_kickoffs_match_schedule=True,
        game_ids=[g["game_id"] for g in week16["slate"]],
        espn_ids=[g["espn_id"] for g in week16["slate"]],
        first_kickoff_utc=min(g["kickoff_utc"] for g in week16["slate"]),
        last_kickoff_utc=max(g["kickoff_utc"] for g in week16["slate"]),
        games=week16["slate"],
        source_record_sha256=week16["nfldata_record_sha256"],
        source_retrieved_at_utc=week16["nfldata_retrieved_at_utc"],
        verified_against_schedule=True,
    )
    w17 = _week_from_nfldata(store_root, 17)
    w18 = _week_from_nfldata(store_root, 18)
    all_ids = w16["game_ids"] + w17["game_ids"] + w18["game_ids"]
    all_espn = w16["espn_ids"] + w17["espn_ids"] + w18["espn_ids"]
    if len(all_ids) != 48 or len(set(all_ids)) != 48:
        raise ScheduleError("game IDs across weeks 16-18 are not 48 unique values")
    if len(all_espn) != 48 or len(set(all_espn)) != 48:
        raise ScheduleError("ESPN IDs across weeks 16-18 are not 48 unique values")
    if not (w16["last_kickoff_utc"] < w17["first_kickoff_utc"]):
        raise ScheduleError("Week 17 does not follow Week 16")
    if not (w17["last_kickoff_utc"] < w18["first_kickoff_utc"]):
        raise ScheduleError("Week 18 does not follow Week 17")
    out = dict(
        version="ats36-schedule-coverage-1.0",
        prepared_at_utc=zulu(datetime.now(timezone.utc)),
        season=p36.SEASON,
        no_bet=p36.NO_BET,
        research_only=True,
        no_2027_season_rows=True,
        note=("Week 16 verified against data/nfl-schedule.json and nfldata. "
              "Weeks 17-18 isolated coverage prepared from verified nfldata rows; "
              "the production schedule snapshot is not modified. Week 18 games "
              "played in January 2027 calendar dates are still 2026 season, not 2027 outcomes."),
        schedule_snapshot_path=str(schedule_path),
        schedule_snapshot_weeks_present=weeks_present,
        schedule_snapshot_missing_weeks=[w for w in (17, 18) if w not in weeks_present],
        weeks_covered=[16, 17, 18],
        total_games=48,
        unique_game_ids=48,
        unique_espn_ids=48,
        cross_week_ids_unique=True,
        cross_week_espn_ids_unique=True,
        week16=w16, week17=w17, week18=w18,
        nfldata_store_head_sha256=w17["store_head_sha256"],
        isolated_coverage_prepared=True,
        production_schedule_modified=False,
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out
