"""Week 16 readiness, isolated refreshed inputs and exact window checks.

No real lock is created here. Pre-window captures are labelled not eligible
for a prospective lock. The Week 15 completion buffer and Week 16 freeze are
fixed ATS 3.4 rules and are not extended.
"""
import argparse
import csv
import gzip
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ats34 import collector as ats34_collector
from ats34.protocol import (
    DEFAULT_COMPLETION_BUFFER_MINUTES,
    EVIDENCE_CLASSES,
    ET,
    freeze_utc,
    parse_utc,
    zulu,
)
from ats35 import protocol as p35

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
REPO = SPREADS.parent.parent
SCHEDULE_PATH = REPO / "data/nfl-schedule.json"
INPUTS_PATH = SPREADS / "ats3/inputs.csv"
FEATURES_PATH = SPREADS / "ats32/features.csv"
FEATURES33_PATH = SPREADS / "ats33/features33.csv"
OUT_DIR = ROOT / "isolated_inputs"

TEAM_NAMES = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
    "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}


class Week16Error(ValueError):
    pass


def _read_csv(path):
    with Path(path).open(newline="") as f:
        r = csv.DictReader(f)
        return list(r), list(r.fieldnames or [])


def _snapshot_bytes(store_root, record):
    raw = (Path(store_root) / record["snapshot_path"]).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw


def _csv_rows(store_root, record):
    raw = _snapshot_bytes(store_root, record)
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def latest_records(store_root):
    chain = ats34_collector.verify_chain(store_root)
    latest = {}
    for rec in ats34_collector.load_manifest(store_root):
        ats34_collector.verify_capture(store_root, rec)
        latest[rec["source_id"]] = rec
    if chain["records"] != len(ats34_collector.load_manifest(store_root)):
        raise Week16Error("collector chain record count mismatch")
    return latest, chain


def _schedule_week(schedule, week):
    for w in schedule.get("weeks", []):
        if int(w.get("week", -1)) == int(week):
            return w.get("games", [])
    return []


def verify_week16_schedule(store_root, schedule_path=None, now_utc=None):
    schedule_path = Path(schedule_path or SCHEDULE_PATH)
    schedule = json.loads(schedule_path.read_text())
    season = int(schedule.get("season", p35.WEEK16_SEASON))
    if season >= 2027:
        raise Week16Error("ATS 3.5 must not access 2027 schedule")
    latest, chain = latest_records(store_root)
    if "nfldata_games_raw" not in latest:
        raise Week16Error("nfldata_games_raw capture missing")
    rec = latest["nfldata_games_raw"]
    rows = _csv_rows(store_root, rec)
    prefix = f"{p35.WEEK16_SEASON}_{p35.WEEK16:02d}_"
    nf = {r["game_id"]: r for r in rows
          if r.get("season") == str(p35.WEEK16_SEASON)
          and r.get("week") == str(p35.WEEK16)
          and r.get("game_type") == "REG"}
    if len(nf) != 16 or set(nf) != {g for g in nf}:
        raise Week16Error("nfldata Week 16 must have 16 unique REG games")
    sched_games = _schedule_week(schedule, p35.WEEK16)
    if len(sched_games) != 16:
        raise Week16Error("schedule Week 16 must have 16 games")
    by_espn = {r.get("espn"): r for r in nf.values()}
    if len(by_espn) != 16 or None in by_espn:
        raise Week16Error("nfldata Week 16 ESPN IDs missing or duplicate")
    slate = []
    seen_ids = set()
    for g in sched_games:
        eid = str(g.get("id", ""))
        r = by_espn.get(eid)
        if r is None:
            raise Week16Error("schedule game ID not found in nfldata: " + eid)
        if not str(r["game_id"]).startswith(prefix):
            raise Week16Error("nfldata game ID has wrong season/week: " + r["game_id"])
        away = TEAM_NAMES.get(g.get("away"))
        home = TEAM_NAMES.get(g.get("home"))
        if away is None or home is None:
            raise Week16Error("unknown schedule team name in " + eid)
        if (r["away_team"], r["home_team"]) != (away, home):
            raise Week16Error("team mismatch for schedule game " + eid)
        if r["game_id"] != f"{prefix}{away}_{home}":
            raise Week16Error("actual game ID does not match schedule matchup: " + r["game_id"])
        kick_local = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"]).replace(tzinfo=ET)
        kick_utc = kick_local.astimezone(timezone.utc)
        if kick_utc != parse_utc(g["date"]):
            raise Week16Error("kickoff mismatch for " + eid)
        if r["game_id"] in seen_ids:
            raise Week16Error("duplicate game ID " + r["game_id"])
        seen_ids.add(r["game_id"])
        slate.append(dict(
            game_id=r["game_id"], espn_id=eid,
            away=away, home=home, away_name=g["away"], home_name=g["home"],
            kickoff_utc=zulu(kick_utc), gameday=r["gameday"], gametime_et=r["gametime"],
            roof=r.get("roof"), surface=r.get("surface"), stadium=r.get("stadium"),
            location=r.get("location"),
            market_snapshot=dict(
                spread_line=r.get("spread_line"), total_line=r.get("total_line"),
                away_moneyline=r.get("away_moneyline"), home_moneyline=r.get("home_moneyline"),
                away_spread_odds=r.get("away_spread_odds"), home_spread_odds=r.get("home_spread_odds"),
            ),
            source_record_sha256=rec["record_sha256"],
            source_retrieved_at_utc=rec["retrieved_at_utc"],
        ))
    missing_sched = [w for w in (17, 18)
                     if not _schedule_week(schedule, w)]
    return dict(
        verified=True,
        season=p35.WEEK16_SEASON, week=p35.WEEK16,
        game_count=len(slate),
        schedule_source=schedule.get("source"),
        schedule_updated_at=schedule.get("updatedAt"),
        schedule_missing_weeks=missing_sched,
        nfldata_game_count=len(nf),
        nfldata_record_sha256=rec["record_sha256"],
        nfldata_retrieved_at_utc=rec["retrieved_at_utc"],
        store_head_sha256=chain["head_sha256"],
        slate=slate,
        all_espn_ids_match=True, all_game_ids_match=True, all_kickoffs_match=True,
        note=("Game IDs and kickoffs verified against schedule and nfldata capture. "
              "Market values are a pre-window consensus snapshot, not executable multi-book odds."),
    )


def week15_status(store_root, schedule_path=None, now_utc=None):
    schedule_path = Path(schedule_path or SCHEDULE_PATH)
    schedule = json.loads(schedule_path.read_text())
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    latest, chain = latest_records(store_root)
    rec = latest["nfldata_games_raw"]
    rows = _csv_rows(store_root, rec)
    w15 = [r for r in rows if r.get("season") == str(p35.WEEK16_SEASON)
           and r.get("week") == "15" and r.get("game_type") == "REG"]
    if len(w15) != 16:
        raise Week16Error("nfldata Week 15 must have 16 games")
    completed, pending = [], []
    for r in sorted(w15, key=lambda x: x["game_id"]):
        if str(r.get("away_score", "")).strip() and str(r.get("home_score", "")).strip():
            completed.append(dict(game_id=r["game_id"], away_score=int(float(r["away_score"])),
                                  home_score=int(float(r["home_score"]))))
        else:
            pending.append(r["game_id"])
    sched15 = _schedule_week(schedule, 15)
    if len(sched15) != 16:
        raise Week16Error("schedule Week 15 must have 16 games")
    last15_kick = max(parse_utc(g["date"]) for g in sched15)
    earliest_window = last15_kick + timedelta(minutes=DEFAULT_COMPLETION_BUFFER_MINUTES)
    freeze = freeze_utc(p35.WEEK16_SEASON, p35.WEEK16)
    if now < earliest_window:
        state = "NOT_OPEN"
    elif now < freeze:
        state = "OPEN"
    else:
        state = "PASSED_DEADLINE"
    team_rows = _csv_rows(store_root, latest["nflverse_stats_team_week_2026"])
    player_rows = _csv_rows(store_root, latest["nflverse_stats_player_week_2026"])
    team_w15_games = sorted({r.get("game_id") for r in team_rows if r.get("week") == "15"})
    player_w15_games = sorted({r.get("game_id") for r in player_rows if r.get("week") == "15"})
    completed_ids = sorted(x["game_id"] for x in completed)
    return dict(
        as_of_utc=zulu(now),
        week15_games=len(w15),
        week15_completed_games=len(completed),
        week15_pending_games=len(pending),
        week15_complete=(len(completed) == len(w15)),
        completed_game_ids=completed_ids,
        completed=completed,
        pending_game_ids=pending,
        completed_games_with_team_stats=sum(1 for g in completed_ids if g in team_w15_games),
        completed_games_with_player_stats=sum(1 for g in completed_ids if g in player_w15_games),
        last_week15_kickoff_utc=zulu(last15_kick),
        completion_buffer_minutes=DEFAULT_COMPLETION_BUFFER_MINUTES,
        earliest_evidence_window_utc=zulu(earliest_window),
        week16_freeze_cutoff_utc=zulu(freeze),
        window_state=state,
        window_open=bool(now >= earliest_window and now < freeze),
        seconds_until_window=int((earliest_window - now).total_seconds()),
        seconds_until_cutoff=int((freeze - now).total_seconds()),
        no_retrospective_lock=True,
        deadline_extended=False,
        source_record_sha256=rec["record_sha256"],
        source_retrieved_at_utc=rec["retrieved_at_utc"],
        store_head_sha256=chain["head_sha256"],
    )


def window_plan(schedule_verified):
    freeze = freeze_utc(p35.WEEK16_SEASON, p35.WEEK16)
    return dict(
        freeze_rule="Wednesday 11:00 America/New_York (locked ATS 3.1/3.2/3.3/3.4 rule)",
        cutoff_utc=zulu(freeze),
        evidence_window_start_utc=None,  # filled by caller from Week 15 completion
        evidence_must_be_strictly_before_lock=True,
        lock_must_be_strictly_before_cutoff=True,
        first_kickoff_utc=min(g["kickoff_utc"] for g in schedule_verified["slate"]),
        last_kickoff_utc=max(g["kickoff_utc"] for g in schedule_verified["slate"]),
        earliest_score_capture_utc=zulu(
            max(parse_utc(g["kickoff_utc"]) for g in schedule_verified["slate"])
            + timedelta(minutes=DEFAULT_COMPLETION_BUFFER_MINUTES)),
        no_2027=True, status=p35.NO_BET,
    )


def _source_summary(store_root, latest, cutoff, window_start):
    cutoff_dt = parse_utc(cutoff)
    window_dt = parse_utc(window_start)
    out = []
    classes = set()
    for sid in sorted(latest):
        rec = latest[sid]
        retrieved = parse_utc(rec["retrieved_at_utc"])
        src_classes = sorted(set(rec.get("evidence_classes") or
                                 ats34_collector.SOURCES.get(sid, {}).get("classes", ())))
        classes.update(src_classes)
        out.append(dict(
            source_id=sid, seq=rec["seq"], http_status=rec["http_status"],
            bytes=rec["bytes"], sha256=rec["sha256"],
            retrieved_at_utc=rec["retrieved_at_utc"],
            requested_at_utc=rec.get("requested_at_utc"),
            evidence_classes=src_classes,
            record_sha256=rec["record_sha256"],
            before_cutoff=retrieved < cutoff_dt,
            in_prospective_window=(window_dt <= retrieved < cutoff_dt),
            pre_window_only=retrieved < window_dt,
            collector_owned_timestamp=True,
            independent_timestamp=False,
        ))
    missing = sorted(c for c in EVIDENCE_CLASSES if c not in classes)
    return dict(sources=out, captured_classes=sorted(classes), missing_classes=missing)


def refresh_inputs(store_root, out_dir=None, now_utc=None, schedule_path=None):
    """Build isolated refreshed inputs past Week 14 from verified captures.

    Completed 2026 Week 15 games are appended only to the isolated copy.
    Locked ATS 3.1-3.4 files are never modified. Early-line fields are absent
    from the current snapshot and are left blank; these rows are post-hoc
    research refresh rows, not retrospective lock inputs.
    """
    out_dir = Path(out_dir or OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    latest, chain = latest_records(store_root)
    for sid in ("nfldata_games_raw", "nflverse_stats_team_week_2026",
                "nflverse_stats_player_week_2026", "nflverse_injuries_2026",
                "nflverse_depth_charts_2026", "nflverse_weekly_rosters_2026",
                "open_meteo_forecast"):
        if sid not in latest:
            raise Week16Error("required capture missing: " + sid)
    sched = verify_week16_schedule(store_root, schedule_path=schedule_path, now_utc=now)
    w15 = week15_status(store_root, schedule_path=schedule_path, now_utc=now)
    rec = latest["nfldata_games_raw"]
    rows = _csv_rows(store_root, rec)
    locked_rows, fields = _read_csv(INPUTS_PATH)
    feature_rows, _ = _read_csv(FEATURES_PATH)
    feature33_rows, _ = _read_csv(FEATURES33_PATH)
    def max_week(rows, col):
        weeks = [int(r[col].split("_")[1]) for r in rows
                 if str(r.get(col, "")).startswith(f"{p35.WEEK16_SEASON}_")]
        return max(weeks) if weeks else None
    inputs_max = max_week(locked_rows, "game")
    features_max = max_week(feature_rows, "game")
    features33_max = max_week(feature33_rows, "game")
    no_2027 = not any(
        str(r.get("game", r.get("game_id", ""))).startswith("2027_")
        for r in locked_rows + feature_rows + feature33_rows)
    if not no_2027:
        raise Week16Error("2027 row found in locked inputs/features")
    team_rows = _csv_rows(store_root, latest["nflverse_stats_team_week_2026"])
    player_rows = _csv_rows(store_root, latest["nflverse_stats_player_week_2026"])
    team_games = {r.get("game_id") for r in team_rows if r.get("week") == "15"}
    player_games = {r.get("game_id") for r in player_rows if r.get("week") == "15"}
    completed_rows = []
    for r in rows:
        if not (r.get("season") == str(p35.WEEK16_SEASON) and r.get("week") == "15"
                and r.get("game_type") == "REG"):
            continue
        if not (str(r.get("away_score", "")).strip() and str(r.get("home_score", "")).strip()):
            continue
        kick = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"]).replace(
            tzinfo=ET).astimezone(timezone.utc)
        eligible_time = kick + timedelta(minutes=DEFAULT_COMPLETION_BUFFER_MINUTES)
        retrieved = parse_utc(rec["retrieved_at_utc"])
        if retrieved < eligible_time:
            continue
        if r["game_id"] not in team_games or r["game_id"] not in player_games:
            continue
        completed_rows.append(dict(
            game=r["game_id"], date=r["gameday"], kickoff=r["gametime"],
            location=r.get("location", ""), ar=r.get("away_rest", ""),
            hr=r.get("home_rest", ""), line=r.get("spread_line", ""),
            ap=r.get("away_spread_odds", ""), hp=r.get("home_spread_odds", ""),
            division=r.get("div_game", ""), roof=r.get("roof", ""),
            turf=r.get("surface", ""), aq=r.get("away_qb_id", ""),
            hq=r.get("home_qb_id", ""), early="", eap="", ehp="",
            final_away_score=r.get("away_score"), final_home_score=r.get("home_score"),
        ))
    # Append only to an isolated copy, never to locked ats3 inputs.
    out_csv = out_dir / "inputs_refreshed.csv"
    all_fields = fields + ["final_away_score", "final_home_score"]
    with out_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, all_fields, lineterminator="\n")
        w.writeheader()
        for r in locked_rows:
            w.writerow({k: r.get(k, "") for k in fields})
        for r in completed_rows:
            w.writerow(r)
    market_preview = []
    for g in sched["slate"]:
        market_preview.append(dict(
            game_id=g["game_id"], espn_id=g["espn_id"], away=g["away"], home=g["home"],
            kickoff_utc=g["kickoff_utc"], **g["market_snapshot"],
            captured_at_utc=g["source_retrieved_at_utc"],
            source_record_sha256=g["source_record_sha256"],
            pre_window=True, eligible_for_lock=False,
            note="Current consensus snapshot captured before the Week 16 window; refresh inside window.",
        ))
    out = dict(
        version="ats35-refresh-1.0",
        generated_at_utc=zulu(now),
        no_bet=True, no_real_lock_created=True, no_2027_rows=no_2027,
        locked_files_unchanged=True,
        locked_inputs_max_week=inputs_max,
        locked_features_max_week=features_max,
        locked_features33_max_week=features33_max,
        store_head_sha256=chain["head_sha256"],
        nfldata_record=dict(record_sha256=rec["record_sha256"],
                            retrieved_at_utc=rec["retrieved_at_utc"],
                            sha256=rec["sha256"], bytes=rec["bytes"]),
        eligibility_rule=("Completed 2026 Week 15 REG game with final scores, captured after "
                          "kickoff + 195 minute buffer, with both team and player stats present. "
                          "Post-hoc research refresh only; not valid as a retrospective lock."),
        refreshed_completed_week15_count=len(completed_rows),
        refreshed_completed_week15_rows=[
            {k: r[k] for k in ("game", "date", "kickoff", "line", "ap", "hp",
                               "final_away_score", "final_home_score")}
            for r in completed_rows],
        week15_pending_game_ids=w15["pending_game_ids"],
        week15_status=w15,
        week16_schedule=sched,
        week16_market_preview=market_preview,
        notes=[
            "Early-line fields early/eap/ehp are blank because the current capture has no early snapshot.",
            "Week 15 is incomplete at capture time; do not use partial Week 15 data for a Week 16 lock.",
            "Week 16 market preview is pre-window and not eligible for a lock.",
        ],
    )
    (out_dir / "refreshed_inputs.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def prepare_week16(store_root, out_path=None, now_utc=None, anchors_required=True):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    latest, chain = latest_records(store_root)
    sched = verify_week16_schedule(store_root, now_utc=now)
    w15 = week15_status(store_root, now_utc=now)
    freeze = w15["week16_freeze_cutoff_utc"]
    window_start = w15["earliest_evidence_window_utc"]
    ev = _source_summary(store_root, latest, freeze, window_start)
    plan = window_plan(sched)
    plan["evidence_window_start_utc"] = window_start
    blockers = []
    if w15["window_state"] == "NOT_OPEN":
        blockers.append(
            f"Current time {zulu(now)} is before the Week 16 evidence window "
            f"{window_start} (Week 15 last kickoff plus 195-minute completion buffer).")
    if w15["window_state"] == "PASSED_DEADLINE":
        blockers.append("Week 16 freeze/cutoff has passed; no retrospective lock is allowed.")
    if not w15["week15_complete"]:
        blockers.append(
            f"Week 15 is incomplete: {w15['week15_completed_games']}/16 games final at capture time.")
    if ev["missing_classes"]:
        blockers.append("Missing evidence classes: " + ", ".join(ev["missing_classes"]))
    not_in_window = [s["source_id"] for s in ev["sources"] if not s["in_prospective_window"]]
    if not_in_window:
        blockers.append(
            "All current captures are pre-window and not eligible for a lock: " + ", ".join(not_in_window))
    if sched["schedule_missing_weeks"]:
        blockers.append("Schedule snapshot is missing weeks: " + str(sched["schedule_missing_weeks"]))
    blockers.append(
        "No independent human evidence review exists. Independent TSA timestamps do not "
        "prove human verification of evidence quality.")
    blockers.append(
        "No verified executable multi-book odds or true CLV; market evidence is a single consensus proxy.")
    ready = (w15["window_state"] == "OPEN" and w15["week15_complete"]
             and not ev["missing_classes"] and not not_in_window)
    out = dict(
        version="ats35-week16-readiness-1.0",
        generated_at_utc=zulu(now),
        status="READY_TO_PREPARE_LOCK" if ready else "NOT_READY_PRE_WINDOW",
        no_bet=True, no_real_lock_created=True, no_2027_rows=True,
        window=plan,
        window_state=w15["window_state"],
        week15=w15,
        week16_schedule={k: v for k, v in sched.items() if k != "slate"},
        week16_game_ids=[g["game_id"] for g in sched["slate"]],
        week16_slate=sched["slate"],
        evidence=ev,
        store=dict(root=str(store_root), head_sha256=chain["head_sha256"],
                   records=chain["records"]),
        blockers=blockers,
        ready_for_real_lock=ready,
        note=("Prepared only. No real Week 16 lock exists. Window/deadline are fixed; "
              "refresh every source inside the window before a lock."),
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.5 Week 16 readiness (research only, NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status")
    st.add_argument("--store", required=True)
    st.add_argument("--now")
    st.add_argument("--out")
    rf = sub.add_parser("refresh")
    rf.add_argument("--store", required=True)
    rf.add_argument("--now")
    rf.add_argument("--out-dir")
    pr = sub.add_parser("prepare")
    pr.add_argument("--store", required=True)
    pr.add_argument("--now")
    pr.add_argument("--out")
    a = p.parse_args()
    if a.cmd == "status":
        result = prepare_week16(a.store, out_path=a.out, now_utc=a.now)
    elif a.cmd == "refresh":
        result = refresh_inputs(a.store, out_dir=a.out_dir, now_utc=a.now)
    else:
        result = prepare_week16(a.store, out_path=a.out, now_utc=a.now)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
