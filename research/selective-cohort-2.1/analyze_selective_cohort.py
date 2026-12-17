#!/usr/bin/env python3
"""ForecastEdge Research 2.1 selective-cohort analysis.

Research only. NO BET. No production, frozen-pick, KILLA B, or official-pick
state is read or written.

The script evaluates the existing 894 graded Research 2.0 predictions by
absolute original Model B predicted margin (<1, <3, <5, <7 points). It then
repeats the calculation with all evidence restricted to Wednesday 11:00
America/New_York of the game's week. Causal adjustments are applied either to
all games or only inside each threshold, with original Model B used outside.

Inputs are read from the local Research 2.0 cache and snapshots. The raw
inputs are not committed. Wednesday weather is fetched from the free
Open-Meteo Previous Runs API and cached locally with its SHA-256.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))

import audit_first_order  # noqa: E402
import audit_spec  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
from model_b_research2 import (  # noqa: E402
    COMPLETION_BUFFER_MINUTES,
    EVIDENCE_POLICY,
    game_kickoff,
    model_b_baseline,
    parse_utc,
)
from audit_core import iso_z  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402
from audit_predict import predict_three_models  # noqa: E402

SEASONS = ("2023", "2024", "2025", "2026")
THRESHOLDS = (1, 3, 5, 7)
ET = ZoneInfo("America/New_York")
EASTERN_UTC_OFFSET_RULE = "America/New_York wall time converted to UTC"
WEATHER_MODEL = "jma_seamless"
WEATHER_SOURCE = (
    "Open-Meteo Previous Runs API archived forecast selected before the "
    "Wednesday 11:00 America/New_York freeze; not in-game observations"
)
USER_AGENT = "ForecastEdge-Research-2.1"

# Coordinates copied from the existing Research 2.0 fetch script.
COORD = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4010), "BAL": (39.2779, -76.6227),
    "BUF": (42.7738, -78.7868), "CAR": (35.2251, -80.8528), "CHI": (41.8623, -87.6167),
    "CIN": (39.0955, -84.5160), "CLE": (41.5061, -81.6995), "DAL": (32.7473, -97.0945),
    "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3240, -81.6373),
    "KC": (39.0489, -94.4839), "LV": (36.0908, -115.1833), "LAC": (33.9535, -118.3392),
    "LAR": (33.9535, -118.3392), "MIA": (25.9580, -80.2389), "MIN": (44.9736, -93.2581),
    "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158),
    "SEA": (47.5952, -122.3316), "SF": (37.4033, -121.9694), "TB": (27.9759, -82.5033),
    "TEN": (36.1665, -86.7713), "WAS": (38.9077, -76.8645),
}
ALIAS = {"LA": "LAR"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def actual_kickoff(game: Dict[str, Any]) -> dt.datetime:
    """Convert nflverse gameday + Eastern gametime to actual UTC kickoff."""
    gameday = dt.date.fromisoformat(str(game["gameday"]))
    raw_time = str(game.get("gametime") or "00:00").strip()
    pieces = raw_time.split(":")
    if len(pieces) < 2:
        raise ValueError(f"{game.get('game_id')}: invalid gametime {raw_time!r}")
    local = dt.datetime.combine(
        gameday, dt.time(int(pieces[0]), int(pieces[1])), tzinfo=ET
    )
    return local.astimezone(dt.timezone.utc)


def wednesday_freeze(game: Dict[str, Any]) -> dt.datetime:
    """Wednesday 11:00 America/New_York of the game week, as UTC."""
    gameday = dt.date.fromisoformat(str(game["gameday"]))
    days_back = (gameday.weekday() - 2) % 7  # Wednesday == 2
    wednesday = gameday - dt.timedelta(days=days_back)
    local = dt.datetime.combine(wednesday, dt.time(11, 0), tzinfo=ET)
    return local.astimezone(dt.timezone.utc)


def weather_lead_days(kickoff: dt.datetime, freeze: dt.datetime) -> Tuple[int, dt.datetime, dt.datetime]:
    """Pick smallest previous_dayN whose valid-N*24h issue time is before freeze."""
    valid = kickoff.replace(minute=0, second=0, microsecond=0)
    delta_seconds = (valid - freeze).total_seconds()
    days = max(1, int(math.floor(delta_seconds / 86400.0)) + 1)
    available = valid - dt.timedelta(days=days)
    while available >= freeze:
        days += 1
        available = valid - dt.timedelta(days=days)
    if days > 7:
        raise RuntimeError(f"weather lead {days} days exceeds API previous_day7 support")
    return days, valid, available


def fetch_url(url: str, timeout: int = 180) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if attempt == 5:
                raise
            wait = 60 if exc.code == 429 else 5
            time.sleep(wait * (attempt + 1) if exc.code == 429 else wait)
        except Exception:
            if attempt == 5:
                raise
            time.sleep(5)
    raise RuntimeError("unreachable")


def fetch_wednesday_weather(games: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Fetch archived forecasts valid at kickoff with issue time before freeze."""
    by_season: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for game in games:
        home = ALIAS.get(str(game["home"]), str(game["home"]))
        if home not in COORD:
            continue
        kickoff = parse_utc(str(game["date"]))
        freeze = parse_utc(str(game["wednesday_freeze_utc"]))
        n_days, valid, available = weather_lead_days(kickoff, freeze)
        if available >= freeze:
            raise RuntimeError(f"{game['game_id']}: weather issue time not before freeze")
        by_season[str(game["season"])].append({
            "game": game, "home": home, "valid": valid,
            "available": available, "lead_days": n_days,
        })

    out_games: Dict[str, Any] = {}
    retrieval_log: List[Dict[str, Any]] = []
    for season in sorted(by_season):
        targets = by_season[season]
        max_days = max(t["lead_days"] for t in targets)
        start = min(t["valid"].date().isoformat() for t in targets)
        end = max(t["valid"].date().isoformat() for t in targets)
        by_team_targets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for target in targets:
            by_team_targets[target["home"]].append(target)
        teams = sorted(by_team_targets)
        variables = []
        for day in range(1, max_days + 1):
            variables.extend([
                f"temperature_2m_previous_day{day}",
                f"wind_speed_10m_previous_day{day}",
                f"precipitation_previous_day{day}",
            ])
        for i in range(0, len(teams), 8):
            batch = teams[i:i + 8]
            params = {
                "latitude": ",".join(str(COORD[t][0]) for t in batch),
                "longitude": ",".join(str(COORD[t][1]) for t in batch),
                "start_date": start,
                "end_date": end,
                "hourly": ",".join(variables),
                "models": WEATHER_MODEL,
                "timezone": "UTC",
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "precipitation_unit": "mm",
            }
            url = "https://previous-runs-api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
            raw = json.loads(fetch_url(url))
            objects = raw if isinstance(raw, list) else [raw]
            for team, obj in zip(batch, objects):
                hourly = obj.get("hourly") or {}
                times = hourly.get("time") or []
                time_index = {str(tm): j for j, tm in enumerate(times)}
                for target in by_team_targets.get(team, []):
                    key = target["valid"].strftime("%Y-%m-%dT%H:%M")
                    j = time_index.get(key)
                    if j is None:
                        continue
                    day = target["lead_days"]
                    temp_series = hourly.get(f"temperature_2m_previous_day{day}") or []
                    wind_series = hourly.get(f"wind_speed_10m_previous_day{day}") or []
                    precip_series = hourly.get(f"precipitation_previous_day{day}") or []
                    if j >= len(temp_series) or j >= len(wind_series) or j >= len(precip_series):
                        continue
                    temp_f, wind_mph, precip_mm = temp_series[j], wind_series[j], precip_series[j]
                    if temp_f is None or wind_mph is None or precip_mm is None:
                        continue
                    game = target["game"]
                    out_games[str(game["game_id"])] = {
                        "forecast_hour_utc": target["valid"].strftime("%Y-%m-%dT%H:%MZ"),
                        "available_at_utc": target["available"].strftime("%Y-%m-%dT%H:%MZ"),
                        "lead_time_hours": target["lead_days"] * 24,
                        "lead_days": target["lead_days"],
                        "temp_f": round(float(temp_f), 2),
                        "wind_mph": round(float(wind_mph), 2),
                        "precip_mm": round(float(precip_mm), 3),
                        "home": team,
                        "model": WEATHER_MODEL,
                        "source": WEATHER_SOURCE,
                    }
            retrieval_log.append({
                "season": season, "start_date": start, "end_date": end,
                "batch": batch, "max_lead_days": max_days, "model": WEATHER_MODEL,
                "target_count": sum(len(by_team_targets[t]) for t in batch),
            })
            print("weather", season, start, end, "batch", i // 8 + 1, flush=True)
    return {
        "source": WEATHER_SOURCE,
        "model": WEATHER_MODEL,
        "lead_time_rule": "smallest N in 1..7 with forecast_valid_hour - N*24h < Wednesday freeze",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieval_log": retrieval_log,
        "games": dict(sorted(out_games.items())),
    }


def load_research_games(cache_dir: Path) -> List[Dict[str, Any]]:
    games = prep.load_games(cache_dir / "games.csv.gz", SEASONS)
    for game in games:
        kickoff = actual_kickoff(game)
        game["date"] = iso_z(kickoff)
        game["wednesday_freeze_utc"] = iso_z(wednesday_freeze(game))
    return games


def split_injuries_before_freeze(raw_rows: Sequence[Dict[str, Any]],
                                  freeze: dt.datetime) -> Tuple[List[Dict[str, Any]], int, int]:
    verified: List[Dict[str, Any]] = []
    missing = late = 0
    for row in raw_rows:
        modified = row.get("date_modified") or ""
        if not modified:
            missing += 1
            continue
        try:
            stamp = parse_utc(modified)
        except (ValueError, TypeError):
            missing += 1
            continue
        if stamp < freeze:
            verified.append(row)
        else:
            late += 1
    return verified, missing, late


def build_wednesday_features(
    target: Dict[str, Any],
    completed_games: Sequence[Dict[str, Any]],
    weather_doc: Dict[str, Any],
    team_stats: Dict[str, Dict[str, Any]],
    player_stats: Dict[Tuple[int, str], List[Dict[str, Any]]],
    snap_counts: Dict[Tuple[int, str], List[Dict[str, Any]]],
    injuries: Dict[Tuple[int, int, str], List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Same feature logic as Research 2.0, with the freeze moved to Wednesday."""
    season = int(target["season"])
    target_kick = parse_utc(str(target["date"]))
    freeze = parse_utc(str(target["wednesday_freeze_utc"]))
    if freeze >= target_kick:
        raise ValueError(f"{target['game_id']}: Wednesday freeze is not before kickoff")
    cutoff = freeze
    prior_games = sorted(
        [
            g for g in completed_games
            if int(g["season"]) == season
            and game_kickoff(g) + dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES) < freeze
        ],
        key=lambda g: (game_kickoff(g), g["game_id"]),
    )
    prior_ids = {str(g["game_id"]) for g in prior_games}
    prior_order = {str(g["game_id"]): i for i, g in enumerate(prior_games)}

    base = model_b_baseline(prior_games, target["home"], target["away"], prior_games)

    league_rows = [row for row in team_stats.values() if row["game_id"] in prior_ids]
    def_value = lambda r: (
        r["def_sacks"] + 0.5 * r["def_qb_hits"] + r["def_tackles_for_loss"]
        + 1.5 * (r["def_interceptions"] + r["fumble_recovery_opp"])
    )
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
            ent = qb_attempts.setdefault(
                r["player_id"] or prep.norm_name(r["name"]),
                {"player_id": r["player_id"], "name": r["name"], "attempts": 0.0},
            )
            ent["attempts"] += r["attempts"]
        prior_team_games = [g for g in prior_games if team in (g.get("home"), g.get("away"))]
        prior_team_games.sort(key=lambda g: (game_kickoff(g), str(g["game_id"])))
        primary_qb = None
        if prior_team_games:
            last_game = prior_team_games[-1]
            last_starter = last_game.get("home_qb_name") if last_game.get("home") == team else last_game.get("away_qb_name")
            if last_starter:
                for ent in qb_attempts.values():
                    if prep.norm_name(ent["name"]) == prep.norm_name(last_starter):
                        primary_qb = ent
                        break
        if primary_qb is None and qb_attempts:
            primary_qb = max(qb_attempts.values(), key=lambda x: (x["attempts"], x["name"]))
        qb_known = bool(primary_qb and primary_qb["attempts"] >= 10)

        oline_starters = []
        oline_game = None
        for g in reversed(prior_team_games):
            gid = str(g["game_id"])
            rows = [
                r for r in s_rows
                if r["game_id"] == gid and r["position"] in prep.POSITION_OL and r["offense_pct"] >= 0.45
            ]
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

        recent_gids = {str(g["game_id"]) for g in prep._recent_prior_games(prior_games, team, 4)}
        rec_targets: Dict[str, Dict[str, Any]] = {}
        for r in p_rows:
            if r["game_id"] not in recent_gids or r["position"] not in prep.POSITION_RECEIVER or r["targets"] <= 0:
                continue
            key = r["player_id"] or prep.norm_name(r["name"])
            ent = rec_targets.setdefault(
                key,
                {"player_id": r["player_id"], "name": r["name"],
                 "position": r["position"], "targets": 0.0},
            )
            ent["targets"] += r["targets"]
        receivers = sorted(rec_targets.values(), key=lambda x: (-x["targets"], x["name"]))[:3]
        receivers_known = bool(receivers)

        raw_inj = injuries.get((season, int(target["week"]), team), [])
        verified_inj, missing_ts_rows, late_ts_rows = split_injuries_before_freeze(raw_inj, freeze)
        for row in verified_inj:
            injury_verified_times.append(parse_utc(row["date_modified"]))
        report_present = bool(raw_inj)
        verified_present = bool(verified_inj)
        mode = prep._injury_mode(verified_inj) if verified_present else None
        provisional = mode == "provisional"

        qb_status = qb_source = None
        if primary_qb and mode:
            qb_status, qb_source, _ = prep._status_for_player(
                verified_inj, primary_qb["player_id"], primary_qb["name"], mode
            )
        listed_starter = target.get("home_qb_name") if target.get("home") == team else target.get("away_qb_name")
        qb_info = {
            "player_id": primary_qb["player_id"] if primary_qb else None,
            "name": primary_qb["name"] if primary_qb else None,
            "attempts_prior": round(primary_qb["attempts"], 1) if primary_qb else 0.0,
            "listed_game_starter": listed_starter or None,
            "status": qb_status, "status_source": qb_source,
            "listed_starter_change_not_admitted": bool(
                qb_known and listed_starter and primary_qb
                and prep.norm_name(listed_starter) != prep.norm_name(primary_qb["name"])
            ),
        }

        ol_list = []
        for st in oline_starters:
            status, source, _ = (
                prep._status_for_player(verified_inj, None, st["name"], mode) if mode else (None, None, None)
            )
            ol_list.append({
                "name": st["name"], "position": st["position"],
                "offense_pct": round(st["offense_pct"], 3),
                "status": status, "status_source": source,
            })
        rec_list = []
        for rc in receivers:
            status, source, _ = (
                prep._status_for_player(verified_inj, rc["player_id"], rc["name"], mode)
                if mode else (None, None, None)
            )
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
            def_z = round(
                max(-2.0, min(2.0, shrink * (def_avg - league_def_avg) / league_def_std)), 4
            )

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
    matchup = {
        "home_pass_edge": None, "home_rush_edge": None,
        "components": {"home": home_raw, "away": away_raw},
    }
    if all(v is not None for v in (
        home_raw["off_pass_ypa"], home_raw["def_pass_ypa_allowed"],
        away_raw["off_pass_ypa"], away_raw["def_pass_ypa_allowed"],
        home_raw["off_rush_ypc"], home_raw["def_rush_ypc_allowed"],
        away_raw["off_rush_ypc"], away_raw["def_rush_ypc_allowed"],
    )) and min(
        home_raw["prior_games_used"], away_raw["prior_games_used"],
        home_raw["def_games_used"], away_raw["def_games_used"],
    ) >= 2:
        matchup["home_pass_edge"] = round(
            (home_raw["off_pass_ypa"] - away_raw["def_pass_ypa_allowed"])
            - (away_raw["off_pass_ypa"] - home_raw["def_pass_ypa_allowed"]), 4
        )
        matchup["home_rush_edge"] = round(
            (home_raw["off_rush_ypc"] - away_raw["def_rush_ypc_allowed"])
            - (away_raw["off_rush_ypc"] - home_raw["def_rush_ypc_allowed"]), 4
        )

    weather = (weather_doc.get("games") or {}).get(str(target["game_id"]))
    weather_rejected = False
    weather_valid_at = parse_utc(weather["forecast_hour_utc"]) if weather and weather.get("forecast_hour_utc") else None
    weather_available_at = parse_utc(weather["available_at_utc"]) if weather and weather.get("available_at_utc") else None
    if weather is not None:
        if (weather_available_at is None or weather_available_at >= freeze
                or weather_valid_at is None or weather_valid_at > target_kick):
            weather = None
            weather_valid_at = None
            weather_available_at = None
            weather_rejected = True

    latest_prior_kick = max((game_kickoff(g) for g in prior_games), default=None)
    prior_available_times = [
        game_kickoff(g) + dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES) for g in prior_games
    ]
    latest_prior_available = max(prior_available_times, default=None)
    max_injury_time = max(injury_verified_times, default=None)
    all_before = (
        target_kick > freeze
        and (latest_prior_kick is None or latest_prior_kick < freeze)
        and (latest_prior_available is None or latest_prior_available < freeze)
        and (weather_available_at is None or weather_available_at < freeze)
        and (weather_valid_at is None or weather_valid_at <= target_kick)
        and (max_injury_time is None or max_injury_time < freeze)
    )
    evidence_timestamps = {
        "target_kickoff_utc": iso_z(target_kick),
        "wednesday_freeze_utc": iso_z(freeze),
        "history_cutoff_utc": iso_z(cutoff),
        "latest_prior_kickoff_utc": iso_z(latest_prior_kick) if latest_prior_kick else None,
        "latest_prior_available_at_utc": iso_z(latest_prior_available) if latest_prior_available else None,
        "weather_valid_at_utc": iso_z(weather_valid_at) if weather_valid_at else None,
        "weather_available_at_utc": iso_z(weather_available_at) if weather_available_at else None,
        "weather_lead_time_hours": weather.get("lead_time_hours") if weather else None,
        "max_injury_available_at_utc": iso_z(max_injury_time) if max_injury_time else None,
        "all_evidence_before_cutoff": bool(all_before),
    }

    return {
        "game_id": str(target["game_id"]), "season": season, "week": int(target["week"]),
        "date": iso_z(target_kick), "home": target["home"], "away": target["away"],
        "roof": target.get("roof"),
        "baseline_metrics": {
            "home": base["home_metrics"], "away": base["away_metrics"],
            "prior_league_total": base["total"], "prior_games_count": len(prior_games),
        },
        "evidence_timestamps": evidence_timestamps,
        "weather_rejected_future": weather_rejected,
        "inputs": {
            "sides": sides,
            "rest": {
                "home_days": home_raw["computed_rest_days"],
                "away_days": away_raw["computed_rest_days"],
                "source": "derived from target kickoff minus last same-season prior kickoff before freeze",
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


def validate_wednesday_evidence(pregame: Dict[str, Any]) -> None:
    """Fail closed unless all admitted evidence is before the Wednesday freeze."""
    ev = pregame.get("evidence_timestamps") or {}
    gid = pregame.get("game_id")
    if not ev:
        raise ValueError(f"{gid}: missing evidence_timestamps")
    kick = parse_utc(str(pregame["date"]))
    freeze = parse_utc(str(ev.get("wednesday_freeze_utc") or ""))
    if freeze >= kick:
        raise ValueError(f"{gid}: Wednesday freeze is not before kickoff")
    if ev.get("history_cutoff_utc") != iso_z(freeze):
        raise ValueError(f"{gid}: history cutoff is not Wednesday freeze")
    if ev.get("target_kickoff_utc") != iso_z(kick):
        raise ValueError(f"{gid}: target kickoff mismatch")
    for key in ("latest_prior_kickoff_utc", "latest_prior_available_at_utc",
                "weather_available_at_utc", "max_injury_available_at_utc"):
        if ev.get(key) and parse_utc(str(ev[key])) >= freeze:
            raise ValueError(f"{gid}: {key} is not before Wednesday freeze")
    if ev.get("weather_valid_at_utc") and parse_utc(str(ev["weather_valid_at_utc"])) > kick:
        raise ValueError(f"{gid}: weather valid time after kickoff")
    if ev.get("all_evidence_before_cutoff") is not True:
        raise ValueError(f"{gid}: evidence timestamp audit failed")


def graded_existing_rows(backtest_path: Path, outcomes_path: Path) -> List[Dict[str, Any]]:
    backtest = json.loads(backtest_path.read_text(encoding="utf-8"))
    outcomes_doc = json.loads(outcomes_path.read_text(encoding="utf-8"))
    outcomes = outcomes_doc["games"] if isinstance(outcomes_doc, dict) else outcomes_doc
    records = backtest["games"] if isinstance(backtest, dict) else backtest
    rows: List[Dict[str, Any]] = []
    for rec in records:
        if rec.get("status") != "PREDICTED":
            continue
        outcome = outcomes.get(str(rec["game_id"]))
        if not outcome or outcome.get("home_score") is None or outcome.get("away_score") is None:
            continue
        hs, as_ = float(outcome["home_score"]), float(outcome["away_score"])
        if hs == as_:
            continue
        winner = rec["home"] if hs > as_ else rec["away"]
        rows.append({
            "game_id": str(rec["game_id"]),
            "season": int(rec["season"]),
            "week": int(rec["week"]),
            "kickoff_utc": rec["date"],
            "actual_winner": winner,
            "original_predicted_margin": float(rec["baseline"]["predicted_margin"]),
            "b_predicted_winner": rec["baseline"]["pick"],
            "b_fo_predicted_winner": rec["b_fo"]["pick"],
            "b_so_predicted_winner": rec["b_so"]["pick"],
            "evidence_timestamps": rec.get("evidence_timestamps") or {},
        })
    rows.sort(key=lambda r: (r["season"], r["week"], r["kickoff_utc"], r["game_id"]))
    return rows


def accuracy_metric(correct: int, n: int) -> Dict[str, Any]:
    return {
        "correct": correct,
        "n": n,
        "acc_pct": round(100.0 * correct / n, 3) if n else None,
    }


def threshold_results(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    model_columns = {
        "b": "b_predicted_winner",
        "b_fo": "b_fo_predicted_winner",
        "b_so": "b_so_predicted_winner",
    }
    full: Dict[str, Any] = {}
    for model, key in model_columns.items():
        correct = sum(1 for r in rows if r[key] == r["actual_winner"])
        full[model] = accuracy_metric(correct, len(rows))

    thresholds: Dict[str, Any] = {}
    for threshold in THRESHOLDS:
        inside = [r for r in rows if abs(float(r["original_predicted_margin"])) < threshold]
        subset: Dict[str, Any] = {"n": len(inside)}
        for model, key in model_columns.items():
            correct = sum(1 for r in inside if r[key] == r["actual_winner"])
            subset[model] = accuracy_metric(correct, len(inside))
        gated_full: Dict[str, Any] = {"b": full["b"]}
        for model in ("b_fo", "b_so"):
            key = model_columns[model]
            correct = 0
            for r in rows:
                use_causal = abs(float(r["original_predicted_margin"])) < threshold
                pick = r[key] if use_causal else r["b_predicted_winner"]
                correct += int(pick == r["actual_winner"])
            gated_full[model] = accuracy_metric(correct, len(rows))
        thresholds[f"below_{threshold}"] = {
            "subset": subset,
            "gated_full": gated_full,
        }
    return {"full": full, "thresholds": thresholds}


def build_wednesday_graded_rows(
    pregame_records: Sequence[Dict[str, Any]],
    outcomes_path: Path,
    existing_graded: Sequence[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    outcomes_doc = json.loads(outcomes_path.read_text(encoding="utf-8"))
    outcomes = outcomes_doc["games"] if isinstance(outcomes_doc, dict) else outcomes_doc
    predicted = [predict_three_models(rec) for rec in pregame_records]
    by_id = {str(rec["game_id"]): rec for rec in predicted if rec.get("status") == "PREDICTED"}
    rows: List[Dict[str, Any]] = []
    for expected in existing_graded:
        gid = expected["game_id"]
        rec = by_id.get(gid)
        if rec is None:
            raise RuntimeError(f"{gid}: missing Wednesday prediction for existing graded game")
        outcome = outcomes.get(gid)
        if not outcome or outcome.get("home_score") is None or outcome.get("away_score") is None:
            raise RuntimeError(f"{gid}: missing outcome")
        hs, as_ = float(outcome["home_score"]), float(outcome["away_score"])
        if hs == as_:
            raise RuntimeError(f"{gid}: tie in existing graded cohort")
        winner = rec["home"] if hs > as_ else rec["away"]
        ev = rec.get("evidence_timestamps") or {}
        rows.append({
            "game_id": gid,
            "season": int(rec["season"]),
            "week": int(rec["week"]),
            "kickoff_utc": rec["date"],
            "wednesday_freeze_utc": ev.get("wednesday_freeze_utc"),
            "evidence_timestamps": ev,
            "original_predicted_margin": float(rec["baseline"]["predicted_margin"]),
            "b_predicted_winner": rec["baseline"]["pick"],
            "b_fo_predicted_winner": rec["b_fo"]["pick"],
            "b_so_predicted_winner": rec["b_so"]["pick"],
            "actual_winner": winner,
            "missing_flags": rec.get("missing") or [],
            "causal_violations": (rec.get("causal_audit") or {}).get("violations") or [],
        })
    rows.sort(key=lambda r: (r["season"], r["week"], r["kickoff_utc"], r["game_id"]))
    extra_ids = sorted(set(by_id) - {r["game_id"] for r in existing_graded})
    extra_non_ties = []
    for gid in extra_ids:
        outcome = outcomes.get(gid)
        if outcome and outcome.get("home_score") is not None and outcome.get("away_score") is not None:
            if float(outcome["home_score"]) != float(outcome["away_score"]):
                extra_non_ties.append(gid)
    if extra_non_ties:
        raise RuntimeError(f"Wednesday predictions include non-tied games outside existing cohort: {extra_non_ties[:5]}")
    return rows, predicted


def short_utc_minute(value: Any) -> str:
    if not value:
        return ""
    return parse_utc(str(value)).strftime("%Y-%m-%dT%H:%MZ")


def short_number(value: Any) -> str:
    return format(float(value), ".4f").rstrip("0").rstrip(".")


def write_rows_csv(rows: Sequence[Dict[str, Any]], out_dir: Path,
                   max_rows_per_file: int = 55) -> Dict[str, str]:
    fields = [
        "game_id", "season", "week", "kickoff", "wednesday_freeze",
        "history_evidence_ts", "weather_evidence_ts", "injury_evidence_ts",
        "original_predicted_margin", "b_winner", "b_fo_winner", "b_so_winner",
        "actual_winner",
    ]
    csv_dir = out_dir / "rows" / "wednesday_1100et"
    csv_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, str] = {}
    for season in sorted({int(r["season"]) for r in rows}):
        season_rows = [r for r in rows if int(r["season"]) == season]
        parts = [season_rows[i:i + max_rows_per_file]
                 for i in range(0, len(season_rows), max_rows_per_file)]
        for part_index, part_rows in enumerate(parts, start=1):
            path = csv_dir / f"selective_rows_{season}_part{part_index:02d}.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                for row in part_rows:
                    ev = row["evidence_timestamps"] or {}
                    writer.writerow({
                        "game_id": row["game_id"],
                        "season": row["season"],
                        "week": row["week"],
                        "kickoff": short_utc_minute(row["kickoff_utc"]),
                        "wednesday_freeze": short_utc_minute(row["wednesday_freeze_utc"]),
                        "history_evidence_ts": short_utc_minute(ev.get("latest_prior_available_at_utc")),
                        "weather_evidence_ts": short_utc_minute(ev.get("weather_available_at_utc")),
                        "injury_evidence_ts": ev.get("max_injury_available_at_utc") or "",
                        "original_predicted_margin": short_number(row["original_predicted_margin"]),
                        "b_winner": row["b_predicted_winner"],
                        "b_fo_winner": row["b_fo_predicted_winner"],
                        "b_so_winner": row["b_so_predicted_winner"],
                        "actual_winner": row["actual_winner"],
                    })
            written[str(path.relative_to(REPO_ROOT))] = sha256_file(path)
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=REPO_ROOT.parent / "modelb_work" / "cache_r2")
    parser.add_argument("--pregame", type=Path, default=REPO_ROOT.parent / "modelb_work" / "out_r2" / "pregame_inputs.json")
    parser.add_argument("--outcomes", type=Path, default=REPO_ROOT.parent / "modelb_work" / "out_r2" / "outcomes.json")
    parser.add_argument("--backtest", type=Path, default=REPO_ROOT.parent / "modelb_work" / "out_r2" / "backtest_full.json")
    parser.add_argument("--weather-cache", type=Path, default=REPO_ROOT.parent / "modelb_work" / "cache_r2" / "weather_wednesday_1100et.json")
    parser.add_argument("--out-dir", type=Path, default=SCRIPT_PATH.parent)
    parser.add_argument("--refresh-weather", action="store_true")
    parser.add_argument("--fetch-weather-only", action="store_true")
    parser.add_argument("--season", choices=SEASONS, default=None, help="Optional single season for weather fetch cache build")
    args = parser.parse_args(argv)

    cache_dir = args.cache_dir.resolve()
    out_dir = args.out_dir.resolve()
    existing_graded = graded_existing_rows(args.backtest, args.outcomes)
    if len(existing_graded) != 894:
        raise RuntimeError(f"expected 894 existing graded rows, got {len(existing_graded)}")

    games = load_research_games(cache_dir)
    completed = [g for g in games if g.get("home_score") is not None and g.get("away_score") is not None]

    if args.refresh_weather or not args.weather_cache.exists():
        weather_doc = fetch_wednesday_weather(completed)
        write_json(args.weather_cache, weather_doc)
    else:
        weather_doc = json.loads(args.weather_cache.read_text(encoding="utf-8"))

    if args.fetch_weather_only:
        print(json.dumps({"weather_cache": str(args.weather_cache), "weather_games": len(weather_doc.get("games") or {})}))
        return 0

    team_stats = prep.load_team_stats(cache_dir, SEASONS)
    player_stats = prep.load_player_stats(cache_dir, SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, SEASONS)
    injuries = prep.load_injuries(cache_dir, SEASONS)

    wed_records: List[Dict[str, Any]] = []
    for game in completed:
        wed_records.append(build_wednesday_features(
            game, completed, weather_doc, team_stats, player_stats, snap_counts, injuries
        ))

    # Validate calibration and evidence policy pin before predicting.
    calibration_path = REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json"
    audit_spec.load_calibration(calibration_path)
    audit_first_order.validate_pregame_evidence = validate_wednesday_evidence

    timestamp_errors: List[str] = []
    for rec in wed_records:
        bm = rec.get("baseline_metrics") or {}
        eligible = ((bm.get("home") or {}).get("games", 0) >= 2
                    and (bm.get("away") or {}).get("games", 0) >= 2)
        if not eligible:
            continue
        try:
            validate_wednesday_evidence(rec)
        except Exception as exc:
            timestamp_errors.append(str(exc))

    wed_rows, predicted = build_wednesday_graded_rows(wed_records, args.outcomes, existing_graded)
    if len(wed_rows) != 894:
        raise RuntimeError(f"expected 894 Wednesday graded rows, got {len(wed_rows)}")
    if timestamp_errors:
        raise RuntimeError(f"evidence validation errors: {timestamp_errors[:5]}")
    if any(not (r["evidence_timestamps"] or {}).get("all_evidence_before_cutoff") for r in wed_records):
        raise RuntimeError("at least one Wednesday record failed all_evidence_before_cutoff")
    forbidden = []
    for rec in wed_records:
        found = find_forbidden_keys(rec)
        if found:
            forbidden.extend(found)
    if forbidden:
        raise RuntimeError(f"forbidden outcome/market keys found: {sorted(set(forbidden))[:5]}")

    predicted_records = [p for p in predicted if p.get("status") == "PREDICTED"]
    causal_violations = sum(
        len((p.get("causal_audit") or {}).get("violations") or []) for p in predicted_records
    )
    if causal_violations:
        raise RuntimeError(f"causal parent violations: {causal_violations}")

    # Evidence coverage for predicted records under Wednesday cutoff.
    injury_by_season: Dict[str, Dict[str, int]] = {}
    weather_counts: Dict[str, int] = {"available": 0, "missing": 0}
    for rec in wed_records:
        bm = rec.get("baseline_metrics") or {}
        eligible = ((bm.get("home") or {}).get("games", 0) >= 2
                    and (bm.get("away") or {}).get("games", 0) >= 2)
        if not eligible:
            continue
        season = str(rec["season"])
        entry = injury_by_season.setdefault(season, {
            "predicted_games": 0, "team_games": 0, "injury_timestamp_verified_team_games": 0,
        })
        entry["predicted_games"] += 1
        entry["team_games"] += 2
        sides = (rec.get("inputs") or {}).get("sides") or {}
        for team in (rec["home"], rec["away"]):
            if (sides.get(team) or {}).get("injury_evidence_timestamp_verified"):
                entry["injury_timestamp_verified_team_games"] += 1
        if (rec.get("inputs") or {}).get("weather"):
            weather_counts["available"] += 1
        else:
            weather_counts["missing"] += 1

    standard_results = threshold_results(existing_graded)
    wednesday_results = threshold_results(wed_rows)

    # Measure how much the Wednesday freeze changed original Model B margins/picks.
    std_by_id = {r["game_id"]: r for r in existing_graded}
    baseline_margin_changes = sum(
        1 for r in wed_rows
        if abs(float(r["original_predicted_margin"])
               - float(std_by_id[r["game_id"]]["original_predicted_margin"])) > 1e-9
    )
    baseline_pick_changes = sum(
        1 for r in wed_rows
        if r["b_predicted_winner"] != std_by_id[r["game_id"]]["b_predicted_winner"]
    )

    csv_hashes = write_rows_csv(wed_rows, out_dir)

    weather_cache_sha = sha256_file(args.weather_cache)
    input_manifest_path = cache_dir / "input_manifest.json"
    manifest_sha = sha256_file(input_manifest_path) if input_manifest_path.exists() else None
    result = {
        "analysis": "ForecastEdge Research 2.1 selective cohort",
        "version": "Research 2.1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": "research/model-b-first-order-1",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cohort": {
            "n": len(existing_graded),
            "seasons": {str(s): sum(1 for r in existing_graded if r["season"] == s) for s in (2023, 2024, 2025, 2026)},
            "source": "existing Research 2.0 894 graded predictions matched to outcomes",
            "game_ids_sha256": sha256_bytes("\n".join(sorted(r["game_id"] for r in existing_graded)).encode("utf-8")),
        },
        "definitions": {
            "threshold": "abs(original Model B predicted margin points) < t, strict; t=1,3,5,7",
            "gated_full": "causal pick inside threshold; original B pick outside; denominator 894",
            "standard": "existing Research 2.0 cutoff: kickoff minus 195 minutes UTC",
            "wednesday": "Wednesday 11:00 America/New_York of game week; history, injury, weather issue times strictly before freeze",
            "kickoff": "raw gameday + gametime treated as America/New_York, converted to UTC",
            "metrics": "correct, n, acc_pct (percent)",
        },
        "standard": standard_results,
        "wednesday_1100_et": {
            **wednesday_results,
            "coverage": {
                "predicted_games": len(predicted_records),
                "graded_games": len(wed_rows),
                "team_games": 2 * len(predicted_records),
                "injury_verified_team_games": sum(
                    v["injury_timestamp_verified_team_games"] for v in injury_by_season.values()
                ),
                "injury_by_season_verified_of_team_games": {
                    s: [injury_by_season[s]["injury_timestamp_verified_team_games"],
                        injury_by_season[s]["team_games"]] for s in sorted(injury_by_season)
                },
                "weather_available": weather_counts["available"],
                "weather_missing": weather_counts["missing"],
                "timestamp_errors": len(timestamp_errors),
                "all_before_freeze": sum(
                    1 for r in wed_records
                    if (r["evidence_timestamps"] or {}).get("all_evidence_before_cutoff") is True
                ),
                "causal_violations": causal_violations,
                "forbidden_keys": len(forbidden),
                "baseline_margin_changes": baseline_margin_changes,
                "baseline_pick_changes": baseline_pick_changes,
            },
        },
        "provenance": {
            "calibration_pin_sha256": audit_spec.CALIBRATION_PIN_SHA256,
            "calibration_verified": True,
            "raw_input_manifest_sha256": manifest_sha,
            "weather_cache_sha256": weather_cache_sha,
            "weather_model": WEATHER_MODEL,
            "weather_lead_days_rule": "smallest N in 1..7 with valid_hour - N*24h < freeze",
            "weather_source": "Open-Meteo Previous Runs API archived forecast",
            "csv_part_count": len(csv_hashes),
        },
    }
    results_path = out_dir / "selective_cohort_results.json"
    results_path.write_text(
        json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "results": str(results_path),
        "standard_full": result["standard"]["full"],
        "wednesday_full": result["wednesday_1100_et"]["full"],
        "coverage": result["wednesday_1100_et"]["coverage"],
        "csv_files": csv_hashes,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
