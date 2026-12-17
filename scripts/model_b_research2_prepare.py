#!/usr/bin/env python3
"""Build timestamp-verified pregame snapshots for Model B Research 2.0.

Reads free nflverse-data CSVs and Open-Meteo Previous Runs weather from the
cache created by model_b_research2_fetch.py. Outcomes and market lines are
written to a separate file and never enter predict_research2.

Fail-closed evidence rules:
- Prior games: same season only; prior kickoff + 195 minutes < target kickoff.
- Injury rows: admitted only when the row carries date_modified and that
  timestamp is strictly before target kickoff. 2025-2026 files lack the column,
  so those rows are excluded and flagged.
- Weather: archived forecast with explicit 24-hour lead time; available_at is
  valid hour minus 24 hours and must be before kickoff.
- Rest: computed from target kickoff minus last same-season prior kickoff.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from model_b_research2 import (
    COMPLETION_BUFFER_MINUTES,
    EVIDENCE_POLICY,
    clamp,
    game_kickoff,
    model_b_baseline,
    parse_utc,
)

POSITION_OL = {"T", "G", "C", "OT", "OG", "OC", "OL"}
POSITION_RECEIVER = {"WR", "TE"}
STATUS_ORDER = {
    "Out": 4, "Doubtful": 3, "Questionable": 2, "Probable": 1, "Note": 0,
    "Did Not Participate In Practice": 1, "Limited Participation in Practice": 0,
    "Full Participation in Practice": 0,
}
FINAL_STATUSES = {"Out", "Doubtful", "Questionable", "Probable"}


def read_csv(path: Path) -> List[Dict[str, str]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace", newline="") as handle:
        return list(csv.DictReader(handle))


def fnum(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def norm_name(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().replace(".", "").replace("'", "").split())


def load_games(games_path: Path, seasons: Sequence[str] = ("2023", "2024", "2025", "2026")) -> List[Dict[str, Any]]:
    rows = read_csv(games_path)
    out = []
    for r in rows:
        if str(r.get("season")) not in seasons or r.get("game_type") != "REG":
            continue
        date = None
        if r.get("gameday") and r.get("gametime"):
            try:
                date = parse_utc(f"{r['gameday']}T{r['gametime']}").strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:
                date = None
        home_score = r.get("home_score", "")
        away_score = r.get("away_score", "")
        out.append({
            "game_id": r["game_id"], "season": int(r["season"]), "week": int(r["week"]),
            "date": date, "gameday": r.get("gameday"), "gametime": r.get("gametime"),
            "home": r.get("home_team"), "away": r.get("away_team"),
            "home_score": float(home_score) if home_score not in ("", None) else None,
            "away_score": float(away_score) if away_score not in ("", None) else None,
            "roof": (r.get("roof") or "").strip().lower(),
            "rest_home": int(float(r["home_rest"])) if r.get("home_rest") not in ("", None) else None,
            "rest_away": int(float(r["away_rest"])) if r.get("away_rest") not in ("", None) else None,
            "spread_line": r.get("spread_line") if r.get("spread_line") not in ("", None) else None,
            "total_line": r.get("total_line") if r.get("total_line") not in ("", None) else None,
            "home_qb_name": r.get("home_qb_name") or "",
            "away_qb_name": r.get("away_qb_name") or "",
        })
    return sorted(out, key=lambda g: (g["season"], game_kickoff(g), g["game_id"]))


def load_team_stats(directory: Path, seasons: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for season in seasons:
        path = directory / f"stats_team_week_{season}.csv.gz"
        if not path.exists():
            path = directory / f"stats_team_week_{season}.csv"
        if not path.exists():
            continue
        for r in read_csv(path):
            if r.get("season_type") != "REG":
                continue
            key = f"{r['game_id']}|{r['team']}"
            index[key] = {
                "game_id": r["game_id"], "team": r["team"], "opponent": r.get("opponent_team"),
                "season": r.get("season"), "week": r.get("week"),
                "attempts": fnum(r.get("attempts")), "passing_yards": fnum(r.get("passing_yards")),
                "carries": fnum(r.get("carries")), "rushing_yards": fnum(r.get("rushing_yards")),
                "def_sacks": fnum(r.get("def_sacks")), "def_qb_hits": fnum(r.get("def_qb_hits")),
                "def_tackles_for_loss": fnum(r.get("def_tackles_for_loss")),
                "def_interceptions": fnum(r.get("def_interceptions")),
                "fumble_recovery_opp": fnum(r.get("fumble_recovery_opp")),
            }
    return index


def load_player_stats(directory: Path, seasons: Sequence[str]) -> Dict[Tuple[int, str], List[Dict[str, Any]]]:
    index: Dict[Tuple[int, str], List[Dict[str, Any]]] = defaultdict(list)
    for season in seasons:
        path = directory / f"stats_player_week_{season}.csv.gz"
        if not path.exists():
            path = directory / f"stats_player_week_{season}.csv"
        if not path.exists():
            continue
        for r in read_csv(path):
            if r.get("season_type") != "REG":
                continue
            try:
                key = (int(r["season"]), r["team"])
            except (KeyError, ValueError):
                continue
            index[key].append({
                "game_id": r["game_id"], "team": r["team"], "player_id": r.get("player_id") or "",
                "name": r.get("player_display_name") or r.get("player_name") or "",
                "position": (r.get("position") or "").upper(),
                "attempts": fnum(r.get("attempts")), "targets": fnum(r.get("targets")),
                "receptions": fnum(r.get("receptions")), "receiving_yards": fnum(r.get("receiving_yards")),
            })
    return index


def load_snap_counts(directory: Path, seasons: Sequence[str]) -> Dict[Tuple[int, str], List[Dict[str, Any]]]:
    index: Dict[Tuple[int, str], List[Dict[str, Any]]] = defaultdict(list)
    for season in seasons:
        path = directory / f"snap_counts_{season}.csv.gz"
        if not path.exists():
            path = directory / f"snap_counts_{season}.csv"
        if not path.exists():
            continue
        for r in read_csv(path):
            if r.get("game_type") not in ("REG", ""):
                continue
            try:
                key = (int(r["season"]), r["team"])
            except (KeyError, ValueError):
                continue
            index[key].append({
                "game_id": r["game_id"], "team": r["team"], "name": r.get("player") or "",
                "position": (r.get("position") or "").upper(),
                "offense_snaps": fnum(r.get("offense_snaps")), "offense_pct": fnum(r.get("offense_pct")),
            })
    return index


def load_injuries(directory: Path, seasons: Sequence[str]) -> Dict[Tuple[int, int, str], List[Dict[str, Any]]]:
    index: Dict[Tuple[int, int, str], List[Dict[str, Any]]] = defaultdict(list)
    for season in seasons:
        path = directory / f"injuries_{season}.csv.gz"
        if not path.exists():
            path = directory / f"injuries_{season}.csv"
        if not path.exists():
            continue
        for r in read_csv(path):
            if r.get("game_type") not in ("REG", ""):
                continue
            try:
                key = (int(r["season"]), int(str(r["week"]).strip()), r["team"])
            except (KeyError, ValueError):
                continue
            index[key].append({
                "season": r.get("season"), "week": r.get("week"), "team": r.get("team"),
                "gsis_id": r.get("gsis_id") or "", "full_name": r.get("full_name") or "",
                "position": (r.get("position") or "").upper(),
                "report_status": (r.get("report_status") or "").strip(),
                "practice_status": (r.get("practice_status") or "").strip(),
                "report_primary_injury": r.get("report_primary_injury") or "",
                "practice_primary_injury": r.get("practice_primary_injury") or "",
                "date_modified": (r.get("date_modified") or "").strip(),
            })
    return index


def _status_for_player(rows: Sequence[Dict[str, Any]], player_id: Optional[str], name: str,
                       mode: str) -> Tuple[Optional[str], Optional[str], Optional[Dict[str, Any]]]:
    norm = norm_name(name)
    matched = []
    for r in rows:
        if player_id and r.get("gsis_id") and r["gsis_id"] == player_id:
            matched.append(r)
        elif norm and norm_name(r.get("full_name")) == norm:
            matched.append(r)
    if not matched:
        return None, None, None
    if mode == "final":
        best = max(matched, key=lambda r: STATUS_ORDER.get(r.get("report_status", ""), -1))
        return (best.get("report_status") or None), "final_game_status", best
    best = max(matched, key=lambda r: STATUS_ORDER.get(r.get("practice_status", ""), -1))
    return (best.get("practice_status") or None), "practice_report_provisional", best


def split_timestamp_verified_injuries(raw_rows: Sequence[Dict[str, Any]],
                                      target_kickoff: dt.datetime) -> Tuple[List[Dict[str, Any]], int, int]:
    """Return (verified rows, missing-timestamp count, late-timestamp count)."""
    verified: List[Dict[str, Any]] = []
    missing_ts = 0
    late_ts = 0
    for row in raw_rows:
        dm = row.get("date_modified") or ""
        if not dm:
            missing_ts += 1
            continue
        try:
            stamp = parse_utc(dm)
        except (ValueError, TypeError):
            missing_ts += 1
            continue
        if stamp < target_kickoff:
            verified.append(row)
        else:
            late_ts += 1
    return verified, missing_ts, late_ts


def _injury_mode(team_rows: Sequence[Dict[str, Any]]) -> Optional[str]:
    if not team_rows:
        return None
    if any((r.get("report_status") or "") in FINAL_STATUSES for r in team_rows):
        return "final"
    return "provisional"


def _recent_prior_games(prior_games: Sequence[Dict[str, Any]], team: str, n: int = 4) -> List[Dict[str, Any]]:
    rows = [g for g in prior_games if team in (g.get("home"), g.get("away"))]
    rows.sort(key=lambda g: (game_kickoff(g), str(g["game_id"])))
    return rows[-n:]


def build_features(
    target: Dict[str, Any],
    completed_games: Sequence[Dict[str, Any]],
    weather_doc: Dict[str, Any],
    team_stats: Dict[str, Dict[str, Any]],
    player_stats: Dict[Tuple[int, str], List[Dict[str, Any]]],
    snap_counts: Dict[Tuple[int, str], List[Dict[str, Any]]],
    injuries: Dict[Tuple[int, int, str], List[Dict[str, Any]]],
) -> Dict[str, Any]:
    season = int(target["season"])
    target_kick = game_kickoff(target)
    cutoff = target_kick - dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES)
    prior_games = sorted(
        [g for g in completed_games if int(g["season"]) == season and game_kickoff(g) < cutoff],
        key=lambda g: (game_kickoff(g), g["game_id"]),
    )
    prior_ids = {str(g["game_id"]) for g in prior_games}
    prior_order = {str(g["game_id"]): i for i, g in enumerate(prior_games)}

    base = model_b_baseline(prior_games, target["home"], target["away"], prior_games)

    league_rows = [row for row in team_stats.values() if row["game_id"] in prior_ids]
    def_value = lambda r: (r["def_sacks"] + 0.5 * r["def_qb_hits"] + r["def_tackles_for_loss"]
                           + 1.5 * (r["def_interceptions"] + r["fumble_recovery_opp"]))
    league_def_values = [def_value(r) for r in league_rows]
    league_def_avg = sum(league_def_values) / len(league_def_values) if league_def_values else None
    league_def_std = None
    if league_def_avg is not None and len(league_def_values) >= 10:
        var = sum((x - league_def_avg) ** 2 for x in league_def_values) / len(league_def_values)
        league_def_std = var ** 0.5

    total_pass_att = sum(r["attempts"] for r in league_rows)
    total_pass_yds = sum(r["passing_yards"] for r in league_rows)
    total_rush_att = sum(r["carries"] for r in league_rows)
    total_rush_yds = sum(r["rushing_yards"] for r in league_rows)
    league_pass_ypa = total_pass_yds / total_pass_att if total_pass_att > 0 else None
    league_rush_ypc = total_rush_yds / total_rush_att if total_rush_att > 0 else None

    sides: Dict[str, Any] = {}
    team_raw: Dict[str, Any] = {}
    injury_verified_times: List[dt.datetime] = []

    for team in (target["home"], target["away"]):
        team_rows = [r for r in team_stats.values() if r["game_id"] in prior_ids and r["team"] == team]
        team_rows.sort(key=lambda r: prior_order.get(r["game_id"], 0))
        p_rows = [r for r in player_stats.get((season, team), []) if r["game_id"] in prior_ids]
        s_rows = [r for r in snap_counts.get((season, team), []) if r["game_id"] in prior_ids]

        qb_attempts: Dict[str, Dict[str, Any]] = {}
        for r in p_rows:
            if r["position"] != "QB" or r["attempts"] <= 0:
                continue
            ent = qb_attempts.setdefault(r["player_id"] or norm_name(r["name"]),
                                        {"player_id": r["player_id"], "name": r["name"], "attempts": 0.0})
            ent["attempts"] += r["attempts"]
        prior_team_games = [g for g in prior_games if team in (g.get("home"), g.get("away"))]
        prior_team_games.sort(key=lambda g: (game_kickoff(g), str(g["game_id"])))
        primary_qb = None
        if prior_team_games:
            last_game = prior_team_games[-1]
            last_starter = last_game.get("home_qb_name") if last_game.get("home") == team else last_game.get("away_qb_name")
            if last_starter:
                for ent in qb_attempts.values():
                    if norm_name(ent["name"]) == norm_name(last_starter):
                        primary_qb = ent
                        break
        if primary_qb is None and qb_attempts:
            primary_qb = max(qb_attempts.values(), key=lambda x: (x["attempts"], x["name"]))
        qb_known = bool(primary_qb and primary_qb["attempts"] >= 10)

        oline_starters = []
        oline_game = None
        for g in reversed(prior_team_games):
            gid = str(g["game_id"])
            rows = [r for r in s_rows if r["game_id"] == gid and r["position"] in POSITION_OL and r["offense_pct"] >= 0.45]
            if rows:
                by_name: Dict[str, Dict[str, Any]] = {}
                for r in rows:
                    prev = by_name.get(r["name"])
                    if prev is None or r["offense_pct"] > prev["offense_pct"]:
                        by_name[r["name"]] = r
                oline_starters = sorted(by_name.values(), key=lambda r: (-r["offense_pct"], r["name"]))[:5]
                oline_game = gid
                break
        oline_known = len(oline_starters) >= 5

        recent_gids = {str(g["game_id"]) for g in _recent_prior_games(prior_games, team, 4)}
        rec_targets: Dict[str, Dict[str, Any]] = {}
        for r in p_rows:
            if r["game_id"] not in recent_gids or r["position"] not in POSITION_RECEIVER or r["targets"] <= 0:
                continue
            key = r["player_id"] or norm_name(r["name"])
            ent = rec_targets.setdefault(key, {"player_id": r["player_id"], "name": r["name"],
                                               "position": r["position"], "targets": 0.0})
            ent["targets"] += r["targets"]
        receivers = sorted(rec_targets.values(), key=lambda x: (-x["targets"], x["name"]))[:3]
        receivers_known = bool(receivers)

        # Timestamp-verified injury rows only. A row's date_modified must exist
        # and be strictly before target kickoff; otherwise it is fail-closed.
        raw_inj = injuries.get((season, int(target["week"]), team), [])
        verified_inj, missing_ts_rows, late_ts_rows = split_timestamp_verified_injuries(raw_inj, target_kick)
        for row in verified_inj:
            injury_verified_times.append(parse_utc(row["date_modified"]))
        report_present = bool(raw_inj)
        verified_present = bool(verified_inj)
        mode = _injury_mode(verified_inj) if verified_present else None
        provisional = mode == "provisional"

        qb_status = qb_source = None
        if primary_qb and mode:
            qb_status, qb_source, _ = _status_for_player(verified_inj, primary_qb["player_id"], primary_qb["name"], mode)
        listed_starter = target.get("home_qb_name") if target.get("home") == team else target.get("away_qb_name")
        # Listed starter change is retained for audit only. It is not used as
        # an adjustment because the game-file field has no pregame timestamp.
        qb_info = {
            "player_id": primary_qb["player_id"] if primary_qb else None,
            "name": primary_qb["name"] if primary_qb else None,
            "attempts_prior": round(primary_qb["attempts"], 1) if primary_qb else 0.0,
            "listed_game_starter": listed_starter or None,
            "status": qb_status, "status_source": qb_source,
            "listed_starter_change_not_admitted": bool(
                qb_known and listed_starter and primary_qb
                and norm_name(listed_starter) != norm_name(primary_qb["name"])
            ),
        }

        ol_list = []
        for st in oline_starters:
            status, source, _ = _status_for_player(verified_inj, None, st["name"], mode) if mode else (None, None, None)
            ol_list.append({
                "name": st["name"], "position": st["position"],
                "offense_pct": round(st["offense_pct"], 3),
                "status": status, "status_source": source,
            })
        rec_list = []
        for rc in receivers:
            status, source, _ = _status_for_player(verified_inj, rc["player_id"], rc["name"], mode) if mode else (None, None, None)
            rec_list.append({
                "player_id": rc["player_id"], "name": rc["name"], "position": rc["position"],
                "targets_prior": round(rc["targets"], 1),
                "status": status, "status_source": source,
            })

        team_def_values = [def_value(r) for r in team_rows]
        def_z = None
        def_avg = None
        if len(team_def_values) >= 2 and league_def_avg is not None and league_def_std and league_def_std > 1e-9:
            def_avg = sum(team_def_values) / len(team_def_values)
            shrink = len(team_def_values) / (len(team_def_values) + 4.0)
            def_z = round(clamp(shrink * (def_avg - league_def_avg) / league_def_std, -2.0, 2.0), 4)

        pass_att = sum(r["attempts"] for r in team_rows)
        pass_yds = sum(r["passing_yards"] for r in team_rows)
        rush_att = sum(r["carries"] for r in team_rows)
        rush_yds = sum(r["rushing_yards"] for r in team_rows)
        off_pass = pass_yds / pass_att if pass_att > 0 else None
        off_rush = rush_yds / rush_att if rush_att > 0 else None

        def_pass_yds = def_pass_att = def_rush_yds = def_rush_att = 0.0
        def_games_used = 0
        for r in team_rows:
            opp = team_stats.get(f"{r['game_id']}|{r.get('opponent')}")
            if not opp:
                continue
            def_games_used += 1
            def_pass_yds += opp["passing_yards"]
            def_pass_att += opp["attempts"]
            def_rush_yds += opp["rushing_yards"]
            def_rush_att += opp["carries"]
        def_pass = def_pass_yds / def_pass_att if def_pass_att > 0 else None
        def_rush = def_rush_yds / def_rush_att if def_rush_att > 0 else None

        rest_days = None
        if prior_team_games:
            last_prior_kick = game_kickoff(prior_team_games[-1])
            rest_days = int(round((target_kick - last_prior_kick).total_seconds() / 86400.0))

        sides[team] = {
            "qb_known": qb_known, "qb": qb_info,
            "oline_known": oline_known, "oline": ol_list, "oline_reference_game_id": oline_game,
            "receivers_known": receivers_known, "receivers": rec_list,
            "injury_report_present": report_present,
            "injury_evidence_timestamp_verified": verified_present,
            "injury_status_provisional": provisional,
            "injury_mode": mode,
            "injury_rows_total": len(raw_inj),
            "injury_rows_timestamp_verified": len(verified_inj),
            "injury_rows_timestamp_missing": missing_ts_rows,
            "injury_rows_timestamp_late": late_ts_rows,
            "def_disruption_games": len(team_def_values),
            "def_disruption_avg": round(def_avg, 4) if def_avg is not None else None,
            "def_disruption_z": def_z,
        }
        team_raw[team] = {
            "prior_games_used": len(team_rows),
            "off_pass_ypa": round(off_pass, 4) if off_pass is not None else None,
            "off_rush_ypc": round(off_rush, 4) if off_rush is not None else None,
            "def_pass_ypa_allowed": round(def_pass, 4) if def_pass is not None else None,
            "def_rush_ypc_allowed": round(def_rush, 4) if def_rush is not None else None,
            "def_games_used": def_games_used,
            "computed_rest_days": rest_days,
        }

    home_raw, away_raw = team_raw[target["home"]], team_raw[target["away"]]
    matchup = {"home_pass_edge": None, "home_rush_edge": None, "components": {"home": home_raw, "away": away_raw}}
    if all(v is not None for v in (home_raw["off_pass_ypa"], home_raw["def_pass_ypa_allowed"],
                                   away_raw["off_pass_ypa"], away_raw["def_pass_ypa_allowed"],
                                   home_raw["off_rush_ypc"], home_raw["def_rush_ypc_allowed"],
                                   away_raw["off_rush_ypc"], away_raw["def_rush_ypc_allowed"])) \
            and min(home_raw["prior_games_used"], away_raw["prior_games_used"],
                    home_raw["def_games_used"], away_raw["def_games_used"]) >= 2:
        matchup["home_pass_edge"] = round(
            (home_raw["off_pass_ypa"] - away_raw["def_pass_ypa_allowed"])
            - (away_raw["off_pass_ypa"] - home_raw["def_pass_ypa_allowed"]), 4)
        matchup["home_rush_edge"] = round(
            (home_raw["off_rush_ypc"] - away_raw["def_rush_ypc_allowed"])
            - (away_raw["off_rush_ypc"] - home_raw["def_rush_ypc_allowed"]), 4)

    weather = (weather_doc.get("games") or {}).get(str(target["game_id"]))
    latest_prior_kick = max((game_kickoff(g) for g in prior_games), default=None)
    prior_available_times = [game_kickoff(g) + dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES) for g in prior_games]
    latest_prior_available = max(prior_available_times, default=None)
    weather_valid_at = parse_utc(weather["forecast_hour_utc"]) if weather and weather.get("forecast_hour_utc") else None
    weather_available_at = parse_utc(weather["available_at_utc"]) if weather and weather.get("available_at_utc") else None
    max_injury_time = max(injury_verified_times, default=None)
    all_before = (
        (latest_prior_kick is None or latest_prior_kick < cutoff)
        and (latest_prior_available is None or latest_prior_available < target_kick)
        and (weather_available_at is None or weather_available_at < target_kick)
        and (weather_valid_at is None or weather_valid_at <= target_kick)
        and (max_injury_time is None or max_injury_time < target_kick)
    )
    evidence_timestamps = {
        "target_kickoff_utc": target_kick.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "history_cutoff_utc": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latest_prior_kickoff_utc": latest_prior_kick.strftime("%Y-%m-%dT%H:%M:%SZ") if latest_prior_kick else None,
        "latest_prior_available_at_utc": latest_prior_available.strftime("%Y-%m-%dT%H:%M:%SZ") if latest_prior_available else None,
        "weather_valid_at_utc": weather_valid_at.strftime("%Y-%m-%dT%H:%M:%SZ") if weather_valid_at else None,
        "weather_available_at_utc": weather_available_at.strftime("%Y-%m-%dT%H:%M:%SZ") if weather_available_at else None,
        "weather_lead_time_hours": weather.get("lead_time_hours") if weather else None,
        "max_injury_available_at_utc": max_injury_time.strftime("%Y-%m-%dT%H:%M:%SZ") if max_injury_time else None,
        "all_evidence_before_cutoff": bool(all_before),
    }

    return {
        "game_id": str(target["game_id"]), "season": season, "week": int(target["week"]),
        "date": target["date"], "home": target["home"], "away": target["away"],
        "roof": target.get("roof"),
        "baseline_metrics": {
            "home": base["home_metrics"], "away": base["away_metrics"],
            "prior_league_total": base["total"], "prior_games_count": len(prior_games),
        },
        "evidence_timestamps": evidence_timestamps,
        "inputs": {
            "sides": sides,
            "rest": {
                "home_days": home_raw["computed_rest_days"],
                "away_days": away_raw["computed_rest_days"],
                "source": "derived from target kickoff minus last same-season prior kickoff",
                "schedule_home_rest": target.get("rest_home"),
                "schedule_away_rest": target.get("rest_away"),
            },
            "weather": weather,
            "matchup": matchup,
            "league": {
                "def_disruption_avg": round(league_def_avg, 4) if league_def_avg is not None else None,
                "def_disruption_std": round(league_def_std, 4) if league_def_std is not None else None,
                "pass_ypa": round(league_pass_ypa, 4) if league_pass_ypa is not None else None,
                "rush_ypc": round(league_rush_ypc, 4) if league_rush_ypc is not None else None,
            },
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--out-pregame", type=Path, required=True)
    parser.add_argument("--out-outcomes", type=Path, required=True)
    parser.add_argument("--metadata-out", type=Path, default=None)
    args = parser.parse_args(argv)

    cache = args.cache_dir
    seasons = ("2023", "2024", "2025", "2026")
    games = load_games(cache / "games.csv.gz", seasons)
    completed = [g for g in games if g["home_score"] is not None and g["away_score"] is not None]
    weather = json.loads((cache / "weather_pregame.json").read_text(encoding="utf-8"))
    team_stats = load_team_stats(cache, seasons)
    player_stats = load_player_stats(cache, seasons)
    snap_counts = load_snap_counts(cache, seasons)
    injuries = load_injuries(cache, seasons)

    pregame_records = []
    outcomes = {}
    for game in completed:
        rec = build_features(game, completed, weather, team_stats, player_stats, snap_counts, injuries)
        pregame_records.append(rec)
        outcomes[game["game_id"]] = {
            "home_score": game["home_score"], "away_score": game["away_score"],
            "spread_line": game["spread_line"], "total_line": game["total_line"],
            "roof": game["roof"],
        }

    generated = dt.datetime.now(dt.timezone.utc).isoformat()
    args.out_pregame.parent.mkdir(parents=True, exist_ok=True)
    args.out_pregame.write_text(json.dumps({
        "model_version": "Research 2.0",
        "generated_at_utc": generated,
        "evidence_policy": EVIDENCE_POLICY,
        "leakage_controls": {
            "completion_buffer_minutes": COMPLETION_BUFFER_MINUTES,
            "history_scope": "same-season prior games; prior kickoff < target kickoff - 195 minutes",
            "injury_report": "date_modified required and strictly before kickoff; unverified rows fail closed",
            "weather": "Open-Meteo Previous Runs API, fixed 24-hour lead time, archived forecast not observation",
            "outcomes": "separate file; never passed to prediction",
        },
        "games": pregame_records,
    }, indent=1) + "\n", encoding="utf-8")
    args.out_outcomes.write_text(json.dumps({
        "generated_at_utc": generated,
        "note": "Outcomes and market lines are evaluation-only; never passed to predict_research2.",
        "games": outcomes,
    }, indent=1) + "\n", encoding="utf-8")
    if args.metadata_out:
        verified_side = sum(1 for r in pregame_records for t in ("home", "away")
                            if r["inputs"]["sides"][r[t]].get("injury_evidence_timestamp_verified"))
        args.metadata_out.write_text(json.dumps({
            "generated_at_utc": generated,
            "completed_games": len(completed),
            "pregame_records": len(pregame_records),
            "weather_games_loaded": len(weather.get("games") or {}),
            "injury_timestamp_verified_team_games": verified_side,
            "total_team_games": 2 * len(pregame_records),
            "all_evidence_before_cutoff": sum(1 for r in pregame_records if r["evidence_timestamps"]["all_evidence_before_cutoff"]),
        }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "pregame_records": len(pregame_records),
        "weather_games_loaded": len(weather.get("games") or {}),
        "all_evidence_before_cutoff": sum(1 for r in pregame_records if r["evidence_timestamps"]["all_evidence_before_cutoff"]),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
