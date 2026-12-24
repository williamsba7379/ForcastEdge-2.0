"""Live Week 17/18 input availability probe and GO/NO-GO evidence.

Uses only free public sources (nflverse release assets already collected and
nfldata games.csv raw GitHub copy). Never fabricates missing inputs. Produces
explicit NO-GO findings when required input snapshots do not exist.
"""
import argparse
import csv
import hashlib
import io
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .features import load_qb_rows_checked
from .nflverse import check_prior_week_completeness
from .pressure import (build_pressure_for_games, load_team_rows_checked,
                       validate_team_stats)
from .protocol import SEASON, STATUS_NO_BET, WEEKS, cutoff_utc, parse_utc, zulu

NFD_GAMES_RAW = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
NFD_COMMIT_API = "https://api.github.com/repos/nflverse/nfldata/commits?path=data/games.csv&per_page=3"


def _fetch(url, timeout=45):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ats391-availability-research-no-bet/1.0",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.status


def _valid_quote(row):
    try:
        line = float(row.get("spread_line"))
        hp = float(row.get("home_spread_odds"))
        ap = float(row.get("away_spread_odds"))
        return line == line and hp == hp and ap == ap
    except (TypeError, ValueError):
        return False


def probe_availability(raw_stats_dir, schedule_path, now_utc=None,
                       live_download=True, live_snapshot_dir=None,
                       command=None):
    now = parse_utc(now_utc) if now_utc else datetime.now(timezone.utc)
    raw = Path(raw_stats_dir)
    sdoc = json.loads(Path(schedule_path).read_text(encoding="utf-8"))
    schedule_games = [g for g in sdoc.get("games", [])
                      if int(g.get("season", 0)) == SEASON and int(g.get("week", 0)) in WEEKS]
    try:
        prior_completeness = check_prior_week_completeness(
            raw, schedule_path, target_weeks=WEEKS)
    except Exception as exc:
        prior_completeness = {
            "version": "ats391-prior-week-completeness-1.0",
            "error": str(exc), "target_weeks": {},
        }
    team_quality = validate_team_stats(raw)
    team_max = team_quality.get("max_week_by_year", {})
    max_team_week_2026 = team_max.get("2026")
    team_2026_weeks = []
    try:
        import gzip
        p = raw / "stats_team_week_2026.csv.gz"
        if p.exists():
            with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
                team_2026_weeks = sorted({
                    int(r["week"]) for r in csv.DictReader(f)
                    if str(r.get("season_type", "REG")) in ("", "REG")
                    and str(r.get("week", "")).strip().isdigit()
                })
    except Exception:
        pass
    team_strict_error = None
    try:
        per_qb, qb_quality = load_qb_rows_checked(raw)
        qb_error = None
        qb_2026_weeks = sorted({
            w for q, rows in per_qb.items() for s, w, _ in rows if s == 2026
        })
    except Exception as exc:
        qb_quality, qb_error, qb_2026_weeks = None, str(exc), []
    live = None
    live_raw_path = None
    if live_download:
        try:
            raw_bytes, status = _fetch(NFD_GAMES_RAW)
            sha = hashlib.sha256(raw_bytes).hexdigest()
            commit_meta = None
            try:
                api_bytes, _ = _fetch(NFD_COMMIT_API)
                commits = json.loads(api_bytes.decode("utf-8"))
                if commits:
                    c = commits[0]
                    commit_meta = {
                        "sha": c.get("sha"),
                        "commit_time_utc": c.get("commit", {}).get("committer", {}).get("date"),
                        "message": c.get("commit", {}).get("message", "").splitlines()[0],
                    }
            except Exception as exc:
                commit_meta = {"error": str(exc)}
            if live_snapshot_dir:
                ld = Path(live_snapshot_dir)
                ld.mkdir(parents=True, exist_ok=True)
                live_raw_path = ld / "nfldata_games_live.csv"
                live_raw_path.write_bytes(raw_bytes)
                (ld / "nfldata_games_live_meta.json").write_text(
                    json.dumps({
                        "url": NFD_GAMES_RAW, "http_status": status,
                        "sha256": sha, "bytes": len(raw_bytes),
                        "retrieved_at_utc": zulu(datetime.now(timezone.utc)),
                        "github_commit": commit_meta,
                    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            rows = list(csv.DictReader(io.StringIO(raw_bytes.decode("utf-8-sig"))))
            weeks = {}
            for week in WEEKS:
                wr = [r for r in rows if str(r.get("season")) == str(SEASON)
                      and str(r.get("week")) == str(week)
                      and str(r.get("game_type", "REG")) in ("REG", "")]
                weeks[str(week)] = {
                    "games": len(wr),
                    "games_with_valid_market_quote": sum(1 for r in wr if _valid_quote(r)),
                    "games_with_home_qb_id": sum(1 for r in wr if (r.get("home_qb_id") or "").strip()),
                    "games_with_away_qb_id": sum(1 for r in wr if (r.get("away_qb_id") or "").strip()),
                    "games_with_both_qb_ids": sum(
                        1 for r in wr if (r.get("home_qb_id") or "").strip()
                        and (r.get("away_qb_id") or "").strip()),
                }
            live = {
                "url": NFD_GAMES_RAW, "http_status": status,
                "sha256": sha, "bytes": len(raw_bytes),
                "max_week": max((int(r["week"]) for r in rows
                                 if str(r.get("season")) == str(SEASON)
                                 and str(r.get("week", "")).isdigit()), default=None),
                "github_commit": commit_meta,
                "raw_snapshot_saved": str(live_raw_path) if live_raw_path else None,
                "weeks": weeks,
            }
        except Exception as exc:
            live = {"url": NFD_GAMES_RAW, "error": str(exc)}
    weeks_out = {}
    for week in WEEKS:
        games = [g for g in schedule_games if int(g["week"]) == week]
        pressures = build_pressure_for_games(raw, games, prospective=True)
        pressure_ok = sum(1 for v in pressures.values() if v["status"] == "ok")
        pressure_missing = sum(1 for v in pressures.values() if v["status"] == "missing")
        reasons = sorted({v["missing_reason"] for v in pressures.values() if v["missing_reason"]})
        cutoff = cutoff_utc(SEASON, week)
        first_kick = min((g["kickoff_utc"] for g in games), default=None)
        team_prior_week = week - 1
        cw = (prior_completeness.get("target_weeks") or {}).get(str(week), {})
        team_c = cw.get("team", {})
        qb_c = cw.get("qb", {})
        team_prior_available = bool(
            team_c.get("all_have_required_prior_week")
            and max_team_week_2026 is not None
            and max_team_week_2026 >= team_prior_week)
        qb_prior_available = bool(
            qb_c.get("all_have_required_prior_week")
            and qb_2026_weeks and max(qb_2026_weeks) >= team_prior_week)
        live_week = (live or {}).get("weeks", {}).get(str(week), {})
        blockers = []
        if not team_prior_available:
            blockers.append(
                f"nflverse team stats max week 2026={max_team_week_2026}, "
                f"Week {week} requires completed Week {team_prior_week} team stats")
            if team_c:
                blockers.append(
                    f"nflverse team prior-week completeness failed for Week {week}: "
                    f"{team_c.get('teams_with_required_prior_week', 0)}/"
                    f"{team_c.get('teams_required', 0)} teams have Week {team_prior_week}; "
                    f"all have >=16 prior games={team_c.get('all_have_at_least_16_prior_games')}")
            if prior_completeness.get("error"):
                blockers.append("prior-week completeness error: " + prior_completeness["error"])
        if not qb_prior_available:
            blockers.append(
                f"nflverse player QB stats max week 2026={max(qb_2026_weeks) if qb_2026_weeks else None}, "
                f"Week {week} requires completed Week {team_prior_week} player stats")
            if qb_c:
                blockers.append(
                    f"nflverse QB prior-week completeness failed for Week {week}: "
                    f"{qb_c.get('teams_with_required_prior_week', 0)}/"
                    f"{qb_c.get('teams_required', 0)} teams have a valid Week {team_prior_week} QB row")
        if pressure_ok < len(games):
            blockers.append(
                f"prospective pressure missing for {pressure_missing}/{len(games)} games")
        if live and live.get("error"):
            blockers.append("live nfldata probe failed: " + live["error"])
        elif not live_week:
            blockers.append("live nfldata week counts unavailable")
        else:
            if live_week.get("games_with_valid_market_quote", 0) < 16:
                blockers.append(
                    f"nfldata live Week {week} valid market quotes for "
                    f"{live_week.get('games_with_valid_market_quote', 0)}/16 games")
            if live_week.get("games_with_both_qb_ids", 0) < 16:
                blockers.append(
                    f"nfldata live Week {week} both QB IDs for "
                    f"{live_week.get('games_with_both_qb_ids', 0)}/16 games")
        blockers.append(
            f"no documented pre-cutoff monday/early/late three-role market snapshots "
            f"for Week {week}; fixed cutoff {zulu(cutoff)} has not arrived or snapshots are not collected")
        weeks_out[str(week)] = {
            "season": SEASON, "week": week,
            "cutoff_utc": zulu(cutoff),
            "first_kickoff_utc": first_kick,
            "now_utc": zulu(now),
            "required_prior_stats_week": team_prior_week,
            "nflverse_team_stats_max_week_2026": max_team_week_2026,
            "nflverse_team_stats_prior_week_available": team_prior_available,
            "nflverse_qb_stats_max_week_2026": max(qb_2026_weeks) if qb_2026_weeks else None,
            "nflverse_qb_stats_prior_week_available": qb_prior_available,
            "prior_week_completeness": cw,
            "strict_pressure_status": {
                "games": len(games),
                "ok": pressure_ok,
                "missing": pressure_missing,
                "missing_reasons": reasons,
                "no_missing_to_zero": True,
            },
            "live_nfldata": live_week,
            "documented_market_roles_available": False,
            "blockers": blockers,
            "go_no_go": "NO-GO" if blockers else "GO",
        }
    overall_go = all(v["go_no_go"] == "GO" for v in weeks_out.values())
    raw_snapshot_present = live is not None and not live.get("error")
    report = {
        "version": "ats391-availability-probe-1.2",
        "status": STATUS_NO_BET,
        "research_only": True,
        "season": SEASON,
        "now_utc": zulu(now),
        "raw_stats_dir": str(raw),
        "team_stats": {
            "quality_ok": bool(team_quality.get("ok")),
            "max_week_by_year": team_max,
            "available_weeks_2026": team_2026_weeks,
            "strict_error": team_strict_error,
        },
        "qb_stats": {
            "available_weeks_2026": qb_2026_weeks,
            "strict_prospective_loader_error": qb_error,
            "strict_prospective_invalid_rows": (qb_quality or {}).get("invalid_row_count"),
            "denominator_aware_validation": (qb_quality or {}).get("denominator_aware_validation"),
            "denominator_zero_missing_epa_row_count": (qb_quality or {}).get("denominator_zero_missing_epa_row_count"),
            "raw_data_zero_fill_used": (qb_quality or {}).get("raw_data_zero_fill_used"),
            "note": "ATS 3.9.2 prospective QB loader validates missing EPA by denominator; positive denominators still fail closed",
        },
        "schedule_games": len(schedule_games),
        "prior_week_completeness": prior_completeness,
        "missing_data_alternatives": {
            "explicit_missing_no_substitution": {
                "compatible_with_frozen_pipeline": True,
                "used": True,
                "zero_fill_used": False,
                "backfill_used": False,
                "note": "Missing pressure/blocks/predictions are explicit null/MISSING with reasons; no substitution.",
            },
            "release_tag_swap": {
                "compatible_with_frozen_pipeline": False,
                "used": False,
                "note": "See results/nflverse_alternatives.json: no free release tag supplies Week 16/17 2026 stats.",
            },
            "pbp_event_derivation": {
                "compatible_with_frozen_pipeline": False,
                "used": False,
                "note": "See results/nflverse_alternatives.json: PBP stops at Week 15 and does not reproduce canonical def_qb_hits exactly.",
            },
            "zero_fill_or_backfill": {
                "compatible_with_frozen_pipeline": False,
                "used": False,
                "note": "Prohibited by ATS 3.9.1.",
            },
        },
        "live_nfldata": live,
        "weeks": weeks_out,
        "overall_go_no_go": "GO" if overall_go else "NO-GO",
        "real_capture_allowed_now": False if not overall_go else True,
        "no_bet": "NO BET",
        "no_missing_to_zero_pressure": True,
        "no_paid_services": True,
        "no_autonomous_activation": True,
        "no_production_deployment": True,
        "conclusion": (
            "GO" if overall_go else
            "NO-GO for real Week 17/18 capture as of this probe: required completed nflverse "
            "team/QB stats for the prior week and documented pre-cutoff three-role market "
            "snapshots are not all available. Missing pressure is reported explicitly and "
            "is never converted to zero."
        ),
    }
    if command is not None:
        report["command"] = list(command)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 Week 17/18 availability probe (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("probe", help="probe free nflverse/nfldata input availability")
    pr.add_argument("--raw-stats-dir", required=True)
    pr.add_argument("--schedule", required=True)
    pr.add_argument("--out", required=True)
    pr.add_argument("--live-snapshot-dir")
    pr.add_argument("--offline", action="store_true")
    a = p.parse_args(argv)
    try:
        report = probe_availability(
            a.raw_stats_dir, a.schedule, live_download=not a.offline,
            live_snapshot_dir=a.live_snapshot_dir,
            command=["python", "-m", "ats39.availability"] + list(argv or []))
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "PROBED", "overall_go_no_go": report["overall_go_no_go"],
        "weeks": {w: v["go_no_go"] for w, v in report["weeks"].items()},
        "out": a.out, "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
