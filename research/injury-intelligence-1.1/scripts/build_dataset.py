#!/usr/bin/env python3
"""Build authentic 2023-2026 NFL QB game-level datasets from free nflverse files.

Inputs are raw CSV/CSV.GZ files in the cache directory (see acquire_data.py).
Outputs are deterministic CSV/JSON files under research/injury-intelligence-1.1/data/.
No outcome information after a game's kickoff is used to build pregame features.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

PKG = Path(__file__).resolve().parents[1]
DATA = PKG / "data"
ET = ZoneInfo("America/New_York")
SEASONS = (2023, 2024, 2025, 2026)
K_PASS = 100.0
K_RUSH = 40.0
K_SACK = 100.0
K_OPP_PASS = 100.0
MIN_ADJ_DROPBACKS = 24.0
MIN_CQB_ATTEMPTS = 80.0

# Pre-freeze freeze for the 2026 Week 15 Wednesday rehearsal.
WEEK15_FREEZE = dt.datetime(2026, 12, 16, 16, 0, tzinfo=dt.timezone.utc)
WEEK15_GAME_ID = "2026_15_JAX_HOU"
JAX = "JAX"
HOU = "HOU"
LAWRENCE_ID = "00-0036971"
EWERS_ID = "00-0040234"
LAWRENCE = "Trevor Lawrence"
EWERS = "Quinn Ewers"
STROUD_ID = "00-0039163"
STROUD = "C.J. Stroud"


def norm_name(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    text = text.lower().replace(".", "").replace("'", "").replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_float(value: object, default: float = 0.0) -> float:
    try:
        text = str(value).strip()
        return default if text == "" or text.lower() in ("na", "nan", "none") else float(text)
    except (TypeError, ValueError):
        return default


def parse_int(value: object, default: int = 0) -> int:
    return int(round(parse_float(value, float(default))))


def parse_kickoff(game: dict) -> dt.datetime:
    day = str(game.get("gameday") or "").strip()
    tm = str(game.get("gametime") or "00:00").strip() or "00:00"
    if not day:
        raise ValueError("missing gameday")
    local = dt.datetime.fromisoformat(f"{day}T{tm}:00").replace(tzinfo=ET)
    return local.astimezone(dt.timezone.utc)


def iso_z(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def load_games(cache: Path) -> tuple[list[dict], dict[str, dict]]:
    games: list[dict] = []
    with (cache / "games.csv").open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("season") not in {str(y) for y in SEASONS}:
                continue
            if row.get("game_type") != "REG":
                continue
            try:
                kickoff = parse_kickoff(row)
            except ValueError:
                continue
            game = {
                "game_id": str(row["game_id"]),
                "season": int(row["season"]),
                "week": int(float(row["week"])),
                "gameday": row.get("gameday", ""),
                "kickoff_utc": iso_z(kickoff),
                "kickoff": kickoff,
                "home": row.get("home_team", ""),
                "away": row.get("away_team", ""),
                "home_qb_name": row.get("home_qb_name", ""),
                "away_qb_name": row.get("away_qb_name", ""),
                "home_score": row.get("home_score", ""),
                "away_score": row.get("away_score", ""),
                "home_rest": parse_float(row.get("home_rest"), 0.0),
                "away_rest": parse_float(row.get("away_rest"), 0.0),
            }
            hs, as_ = row.get("home_score", ""), row.get("away_score", "")
            game["completed"] = hs not in ("", None) and as_ not in ("", None)
            if game["completed"]:
                game["home_score"] = parse_int(hs)
                game["away_score"] = parse_int(as_)
            else:
                game["home_score"] = None
                game["away_score"] = None
            games.append(game)
    games.sort(key=lambda g: (g["kickoff"], g["game_id"]))
    return games, {g["game_id"]: g for g in games}


def load_qb_games(cache: Path, games_by_id: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    for season in SEASONS:
        path = cache / f"stats_player_week_{season}.csv"
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if str(row.get("position", "")).strip().upper() != "QB":
                    continue
                if str(row.get("season_type", "")).strip().upper() != "REG":
                    continue
                game_id = str(row.get("game_id", ""))
                game = games_by_id.get(game_id)
                if not game or not game["completed"]:
                    continue
                team = str(row.get("team", ""))
                if team not in (game["home"], game["away"]):
                    continue
                attempts = parse_int(row.get("attempts"))
                sacks = parse_int(row.get("sacks_suffered"))
                carries = parse_int(row.get("carries"))
                # Keep all QB rows with a recorded play; this preserves authentic depth and team changes.
                if attempts + sacks + carries <= 0:
                    continue
                rows.append({
                    "season": season,
                    "week": game["week"],
                    "game_id": game_id,
                    "kickoff_utc": game["kickoff_utc"],
                    "kickoff": game["kickoff"],
                    "team": team,
                    "opponent": str(row.get("opponent_team", "")),
                    "player_id": str(row.get("player_id") or ""),
                    "player_name": str(row.get("player_display_name") or row.get("player_name") or ""),
                    "listed_starter": game["home_qb_name"] if team == game["home"] else game["away_qb_name"],
                    "attempts": attempts,
                    "completions": parse_int(row.get("completions")),
                    "passing_yards": parse_int(row.get("passing_yards")),
                    "passing_tds": parse_int(row.get("passing_tds")),
                    "passing_interceptions": parse_int(row.get("passing_interceptions")),
                    "sacks_suffered": sacks,
                    "sack_yards_lost": parse_float(row.get("sack_yards_lost")),
                    "passing_epa": parse_float(row.get("passing_epa")),
                    "passing_first_downs": parse_int(row.get("passing_first_downs")),
                    "carries": carries,
                    "rushing_yards": parse_int(row.get("rushing_yards")),
                    "rushing_tds": parse_int(row.get("rushing_tds")),
                    "rushing_epa": parse_float(row.get("rushing_epa")),
                    "rushing_first_downs": parse_int(row.get("rushing_first_downs")),
                    "sack_fumbles_lost": parse_int(row.get("sack_fumbles_lost")),
                    "rushing_fumbles_lost": parse_int(row.get("rushing_fumbles_lost")),
                    "source": f"https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{season}.csv",
                })
    rows.sort(key=lambda r: (r["kickoff"], r["game_id"], r["team"], -r["attempts"], r["player_id"]))
    # Mark primary passer per team-game.
    primary: dict[tuple[str, str], dict] = {}
    for row in rows:
        key = (row["game_id"], row["team"])
        cur = primary.get(key)
        if cur is None or (row["attempts"], row["passing_yards"], row["player_id"]) > (
            cur["attempts"], cur["passing_yards"], cur["player_id"]
        ):
            primary[key] = row
    for row in rows:
        p = primary[(row["game_id"], row["team"])]
        row["is_primary_passer"] = int(row["player_id"] == p["player_id"] and row["attempts"] == p["attempts"])
    return rows


def load_injuries(cache: Path) -> list[dict]:
    out: list[dict] = []
    for season in SEASONS:
        path = cache / f"injuries_{season}.csv"
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if str(row.get("position", "")).strip().upper() != "QB":
                    continue
                out.append({
                    "season": int(season),
                    "week": parse_int(row.get("week")),
                    "team": str(row.get("team", "")),
                    "player_id": str(row.get("gsis_id", "")),
                    "player_name": str(row.get("full_name", "")),
                    "report_status": str(row.get("report_status", "")),
                    "practice_status": str(row.get("practice_status", "")),
                    "primary_injury": str(row.get("report_primary_injury") or row.get("practice_primary_injury") or ""),
                    "date_modified": str(row.get("date_modified", "")),
                    "timestamped": bool(str(row.get("date_modified", "")).strip()),
                    "source": f"https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.csv",
                })
    return out


def load_depth_charts(cache: Path) -> list[dict]:
    """Extract only timestamped QB1/QB2 rows from 2025-2026 depth charts (dt schema)."""
    out: list[dict] = []
    for season, filename in ((2025, "depth_charts_2025.csv.gz"), (2026, "depth_charts_2026.csv.gz")):
        path = cache / filename
        opener = gzip.open if filename.endswith(".gz") else open
        with opener(path, "rt", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if str(row.get("pos_abb", "")).strip().upper() != "QB":
                    continue
                rank = parse_int(row.get("pos_rank"), 99)
                if rank not in (1, 2):
                    continue
                dt_text = str(row.get("dt", "")).strip()
                if not dt_text:
                    continue
                out.append({
                    "season": season,
                    "timestamp_utc": dt_text,
                    "team": str(row.get("team", "")),
                    "player_name": str(row.get("player_name", "")),
                    "player_id": str(row.get("gsis_id", "")),
                    "pos_rank": rank,
                    "position": "QB",
                    "evidence_type": "NFLVERSE_DEPTH_CHART_SNAPSHOT",
                    "official_team_confirmation": False,
                    "source": f"https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_{season}.csv.gz",
                })
    return out


def load_weekly_rosters(cache: Path) -> list[dict]:
    """Extract QB roster rows for team-change context; roster files have no row timestamp."""
    out: list[dict] = []
    for season in SEASONS:
        path = cache / f"roster_weekly_{season}.csv.gz"
        with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if str(row.get("position", "")).strip().upper() != "QB":
                    continue
                out.append({
                    "season": season,
                    "week": parse_int(row.get("week")),
                    "team": str(row.get("team", "")),
                    "player_id": str(row.get("gsis_id", "")),
                    "player_name": str(row.get("full_name", "")),
                    "status": str(row.get("status", "")),
                    "source": f"https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_{season}.csv.gz",
                })
    return out


def build_records(cache: Path) -> dict:
    games, games_by_id = load_games(cache)
    qb_rows = load_qb_games(cache, games_by_id)
    injury_rows = load_injuries(cache)
    depth_rows = load_depth_charts(cache)
    roster_rows = load_weekly_rosters(cache)

    # Index QB games by player_id and chronological order.
    qb_by_id: dict[str, list[dict]] = defaultdict(list)
    for r in qb_rows:
        qb_by_id[r["player_id"]].append(r)
    for rows in qb_by_id.values():
        rows.sort(key=lambda r: (r["kickoff"], r["game_id"]))

    # Sorted all-QB-games for pre-kickoff league averages and opponent pass defense.
    all_qbs = sorted(qb_rows, key=lambda r: (r["kickoff"], r["game_id"], r["team"], r["player_id"]))
    qb_kicks = [r["kickoff"] for r in all_qbs]
    cum_pass_epa = [0.0]
    cum_db = [0.0]
    cum_rush_epa = [0.0]
    cum_carries = [0.0]
    cum_sacks = [0.0]
    for r in all_qbs:
        db = r["attempts"] + r["sacks_suffered"]
        cum_pass_epa.append(cum_pass_epa[-1] + r["passing_epa"])
        cum_db.append(cum_db[-1] + db)
        cum_rush_epa.append(cum_rush_epa[-1] + r["rushing_epa"])
        cum_carries.append(cum_carries[-1] + r["carries"])
        cum_sacks.append(cum_sacks[-1] + r["sacks_suffered"])

    def league_at(kickoff: dt.datetime) -> dict:
        # Number of all-QB rows with kickoff strictly before target kickoff.
        lo, hi = 0, len(qb_kicks)
        while lo < hi:
            mid = (lo + hi) // 2
            if qb_kicks[mid] < kickoff:
                lo = mid + 1
            else:
                hi = mid
        n = lo
        db = cum_db[n]
        carries = cum_carries[n]
        return {
            "qb_rows": n,
            "pass_epa_pdb": cum_pass_epa[n] / db if db > 0 else 0.0,
            "rush_epa_pc": cum_rush_epa[n] / carries if carries > 0 else 0.0,
            "sack_rate": cum_sacks[n] / db if db > 0 else 0.0,
        }

    # Completed games sorted for pregame team/opponent scoring and defense.
    completed = [g for g in games if g["completed"]]
    completed.sort(key=lambda g: (g["kickoff"], g["game_id"]))
    game_kicks = [g["kickoff"] for g in completed]

    team_points: dict[str, tuple[float, float]] = defaultdict(lambda: (0.0, 0.0))  # sum, count
    team_allowed: dict[str, tuple[float, float]] = defaultdict(lambda: (0.0, 0.0))
    league_points_sum = 0.0
    league_team_games = 0.0
    team_game_history: dict[str, list[dict]] = defaultdict(list)

    # We need pre-kickoff team/opponent stats for each game; process in chronological order,
    # snapshotting state before adding current game's result.
    def team_state() -> tuple[dict, dict, float, float]:
        return (
            {k: (v[0], v[1]) for k, v in team_points.items()},
            {k: (v[0], v[1]) for k, v in team_allowed.items()},
            league_points_sum,
            league_team_games,
        )

    # Process games group by group to snapshot state at each kickoff.
    team_games_out: list[dict] = []
    i_game = 0
    while i_game < len(completed):
        kick = completed[i_game]["kickoff"]
        # Snapshot all state strictly before this kickoff (all earlier groups already applied).
        state_points = {k: v for k, v in team_points.items()}
        state_allowed = {k: v for k, v in team_allowed.items()}
        lp_sum, ltg = league_points_sum, league_team_games
        league_avg_pts = lp_sum / ltg if ltg > 0 else 0.0
        # Process all games at this kickoff.
        group = []
        while i_game < len(completed) and completed[i_game]["kickoff"] == kick:
            group.append(completed[i_game]); i_game += 1
        for game in group:
            # Team-Game rows for both sides.
            for side in ("home", "away"):
                team = game[side]
                opp = game["away" if side == "home" else "home"]
                pf = game["home_score"] if side == "home" else game["away_score"]
                pa = game["away_score"] if side == "home" else game["home_score"]
                ts, tc = state_points.get(team, (0.0, 0.0))
                os_, oc = state_allowed.get(opp, (0.0, 0.0))
                team_off = (ts / tc - league_avg_pts) if tc > 0 else 0.0
                opp_def = (os_ / oc - league_avg_pts) if oc > 0 else 0.0
                # opponent pass defense EPA allowed per dropback from prior QB rows vs opponent.
                # Computed via helper below using opponent and kick (strictly prior rows).
                team_games_out.append({
                    "season": game["season"],
                    "week": game["week"],
                    "game_id": game["game_id"],
                    "kickoff_utc": game["kickoff_utc"],
                    "team": team,
                    "opponent": opp,
                    "home": 1 if side == "home" else 0,
                    "points_for": pf,
                    "points_against": pa,
                    "margin": pf - pa,
                    "listed_starter": game["home_qb_name"] if side == "home" else game["away_qb_name"],
                    "opponent_rest": game["away_rest"] if side == "home" else game["home_rest"],
                    "team_rest": game["home_rest"] if side == "home" else game["away_rest"],
                    "team_off_points_rel": team_off,
                    "opp_def_points_rel": opp_def,
                    "team_prior_games": int(tc),
                    "opp_prior_games": int(oc),
                    "league_avg_points": league_avg_pts,
                })
        # Apply group results after all snapshots at this kickoff.
        for game in group:
            hs, as_ = game["home_score"], game["away_score"]
            team_points[game["home"]] = (team_points[game["home"]][0] + hs, team_points[game["home"]][1] + 1)
            team_points[game["away"]] = (team_points[game["away"]][0] + as_, team_points[game["away"]][1] + 1)
            team_allowed[game["home"]] = (team_allowed[game["home"]][0] + as_, team_allowed[game["home"]][1] + 1)
            team_allowed[game["away"]] = (team_allowed[game["away"]][0] + hs, team_allowed[game["away"]][1] + 1)
            league_points_sum += hs + as_
            league_team_games += 2
            for team in (game["home"], game["away"]):
                team_game_history[team].append(game)

    # Prior opponent passing EPA allowed per dropback (strictly prior games/QB rows).
    # Build map opponent -> sorted prior QB rows against them with cumulative sums.
    vs_opp: dict[str, list[dict]] = defaultdict(list)
    for r in all_qbs:
        vs_opp[r["opponent"]].append(r)

    def opp_pass_def_rel(opp: str, kickoff: dt.datetime, league: dict) -> tuple[float, int]:
        rows = vs_opp.get(opp, [])
        # rows sorted by kickoff; binary search first >= kickoff
        lo, hi = 0, len(rows)
        while lo < hi:
            mid = (lo + hi) // 2
            if rows[mid]["kickoff"] < kickoff:
                lo = mid + 1
            else:
                hi = mid
        prior = rows[:lo]
        db = sum(r["attempts"] + r["sacks_suffered"] for r in prior)
        epa = sum(r["passing_epa"] for r in prior)
        if db <= 0:
            return 0.0, 0
        shrunk = (epa + K_OPP_PASS * league["pass_epa_pdb"]) / (db + K_OPP_PASS)
        return shrunk - league["pass_epa_pdb"], db

    # Precompute player cumulative sums by player_id for fast pregame profile.
    player_series: dict[str, list[tuple[dt.datetime, dict]]] = {}
    player_cum: dict[str, list[tuple[dt.datetime, float, float, float, float, float, float, str]]] = {}
    for pid, rows in qb_by_id.items():
        cum = []
        ce = cdb = cre = cca = 0.0
        for r in rows:
            cum.append((r["kickoff"], r["passing_epa"], r["attempts"] + r["sacks_suffered"],
                        r["rushing_epa"], r["carries"], r["sacks_suffered"], r["season"], r["team"]))
        player_series[pid] = [(r["kickoff"], r) for r in rows]
        # prefix arrays
        pass_e = [0.0]; db_ = [0.0]; rush_e = [0.0]; carr = [0.0]; sacks = [0.0]
        for r in rows:
            pass_e.append(pass_e[-1] + r["passing_epa"])
            db_.append(db_[-1] + r["attempts"] + r["sacks_suffered"])
            rush_e.append(rush_e[-1] + r["rushing_epa"])
            carr.append(carr[-1] + r["carries"])
            sacks.append(sacks[-1] + r["sacks_suffered"])
        player_cum[pid] = (rows, pass_e, db_, rush_e, carr, sacks)

    def qb_profile(pid: str, team: str, kickoff: dt.datetime, league: dict) -> dict:
        data = player_cum.get(pid)
        if not data:
            return {
                "player_id": pid, "prior_games": 0, "prior_dropbacks": 0.0, "prior_attempts": 0.0,
                "prior_carries": 0.0, "pass_epa_pdb_shrunk": league["pass_epa_pdb"],
                "rush_epa_pc_shrunk": league["rush_epa_pc"], "sack_rate_shrunk": league["sack_rate"],
                "team_changed": 0, "prior_teams": "", "prior_attempts_raw": 0.0,
                "pass_epa_raw_per_db": 0.0, "rush_epa_raw_per_carry": 0.0,
                "same_team_attempts": 0.0, "same_team_pass_attempts": 0.0,
            }
        rows, pass_e, db_, rush_e, carr, sacks = data
        # strictly prior rows
        lo, hi = 0, len(rows)
        while lo < hi:
            mid = (lo + hi) // 2
            if rows[mid]["kickoff"] < kickoff:
                lo = mid + 1
            else:
                hi = mid
        n = lo
        prior = rows[:n]
        prior_games = n
        dropbacks = db_[n]
        attempts = sum(r["attempts"] for r in prior)
        carries = carr[n]
        prior_teams = []
        for r in prior:
            if r["team"] not in prior_teams:
                prior_teams.append(r["team"])
        # Team change: current team is different from the most recent prior season team,
        # or current team is different from any prior team and no same-team game exists.
        prior_seasons = {r["season"] for r in prior}
        current_season = max(prior_seasons) if prior_seasons else 0
        # use prior rows from all earlier seasons as the prior-season identity
        prior_season_rows = [r for r in prior if r["season"] < max(prior_seasons) + 1 and r["season"] != rows[n]["season"]] if n < len(rows) else prior
        # More explicit: team_changed = 1 if any prior season team differs from current team.
        earlier_seasons = {r["season"] for r in prior}
        current_row_season = rows[n]["season"] if n < len(rows) else (prior[-1]["season"] if prior else 0)
        prev_season_teams = {r["team"] for r in prior if r["season"] < current_row_season}
        if prev_season_teams:
            team_changed = 1 if team not in prev_season_teams else 0
        else:
            team_changed = 1 if prior and prior[-1]["team"] != team else 0
        if dropbacks > 0:
            pass_raw = pass_e[n] / dropbacks
        else:
            pass_raw = league["pass_epa_pdb"]
        if carries > 0:
            rush_raw = rush_e[n] / carries
        else:
            rush_raw = league["rush_epa_pc"]
        pass_shrunk = (pass_e[n] + K_PASS * league["pass_epa_pdb"]) / (dropbacks + K_PASS)
        rush_shrunk = (rush_e[n] + K_RUSH * league["rush_epa_pc"]) / (carries + K_RUSH)
        sack_shrunk = (sacks[n] + K_SACK * league["sack_rate"]) / (dropbacks + K_SACK)
        same_team_rows = [r for r in prior if r["team"] == team]
        same_team_attempts = float(sum(r["attempts"] for r in same_team_rows))
        return {
            "player_id": pid,
            "prior_games": prior_games,
            "prior_dropbacks": round(dropbacks, 4),
            "prior_attempts": float(attempts),
            "prior_attempts_raw": float(attempts),
            "prior_carries": float(carries),
            "pass_epa_pdb_shrunk": round(pass_shrunk, 6),
            "rush_epa_pc_shrunk": round(rush_shrunk, 6),
            "sack_rate_shrunk": round(sack_shrunk, 6),
            "pass_epa_raw_per_db": round(pass_raw, 6),
            "rush_epa_raw_per_carry": round(rush_raw, 6),
            "team_changed": team_changed,
            "prior_teams": "|".join(prior_teams),
            "same_team_attempts": same_team_attempts,
            "same_team_pass_attempts": same_team_attempts,
            "prior_rows": prior,
        }

    # Map team-game to QB rows; primary passer and listed starter IDs.
    team_qb_rows: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in qb_rows:
        team_qb_rows[(r["game_id"], r["team"])].append(r)

    def match_starter(game: dict, team: str, rows: list[dict]) -> dict | None:
        name = game["home_qb_name"] if team == game["home"] else game["away_qb_name"]
        target = norm_name(name)
        if target:
            for r in rows:
                if norm_name(r["player_name"]) == target:
                    return r
            # fallback: unique last-name match (handles initials in games.csv)
            last = target.split()[-1] if target.split() else target
            matches = [r for r in rows if norm_name(r["player_name"]).split()[-1:] == [last]]
            if matches:
                return max(matches, key=lambda r: (r["attempts"], r["passing_yards"]))
        if not rows:
            return None
        return max(rows, key=lambda r: (r["attempts"], r["passing_yards"], r["player_id"]))

    # Team baseline starter history: previous game's listed starter, or prior season mode.
    games_by_team: dict[str, list[dict]] = defaultdict(list)
    for g in completed:
        games_by_team[g["home"]].append(g)
        games_by_team[g["away"]].append(g)
    for team in games_by_team:
        games_by_team[team].sort(key=lambda g: (g["kickoff"], g["game_id"]))
    team_season_starter_counts: dict[tuple[str, int], Counter] = defaultdict(Counter)
    for g in completed:
        for side in ("home", "away"):
            team = g[side]
            nm = g["home_qb_name"] if side == "home" else g["away_qb_name"]
            if nm:
                team_season_starter_counts[(team, g["season"])][nm] += 1

    final_team_games: list[dict] = []
    for tg in team_games_out:
        game = games_by_id[tg["game_id"]]
        team = tg["team"]
        rows = team_qb_rows.get((game["game_id"], team), [])
        starter_row = match_starter(game, team, rows)
        if starter_row is None:
            # Cannot identify a QB for this team-game; skip it for QB modeling.
            continue
        primary_row = max(rows, key=lambda r: (r["attempts"], r["passing_yards"], r["player_id"]))
        # Baseline: most recent completed team game strictly before this kickoff in same season;
        # if none, prior season's mode starter; if still none, same starter (no change).
        prior_team_games = [g for g in games_by_team[team] if g["kickoff"] < game["kickoff"]]
        same_season = [g for g in prior_team_games if g["season"] == game["season"]]
        baseline_name = ""
        baseline_row = None
        if same_season:
            prev = same_season[-1]
            baseline_name = prev["home_qb_name"] if prev["home"] == team else prev["away_qb_name"]
        else:
            prior_season_counts = team_season_starter_counts.get((team, game["season"] - 1))
            if prior_season_counts:
                baseline_name = prior_season_counts.most_common(1)[0][0]
        # Resolve baseline QB id from all historical QB rows for this team up to prior season/team.
        if baseline_name:
            target = norm_name(baseline_name)
            candidates = [r for r in qb_rows if r["team"] == team and r["kickoff"] < game["kickoff"]
                          and norm_name(r["player_name"]) == target]
            if not candidates:
                last = target.split()[-1]
                candidates = [r for r in qb_rows if r["team"] == team and r["kickoff"] < game["kickoff"]
                              and norm_name(r["player_name"]).split()[-1:] == [last]]
            if candidates:
                baseline_row = max(candidates, key=lambda r: (r["kickoff"], r["attempts"]))
        if baseline_row is None:
            baseline_row = starter_row
            baseline_name = starter_row["player_name"]
        league = league_at(game["kickoff"])
        opp_def_pass_rel, opp_pass_db = opp_pass_def_rel(tg["opponent"], game["kickoff"], league)
        starter_profile = qb_profile(starter_row["player_id"], team, game["kickoff"], league)
        baseline_profile = qb_profile(baseline_row["player_id"], team, game["kickoff"], league)
        changed = 1 if starter_row["player_id"] != baseline_row["player_id"] else 0
        row = dict(tg)
        row.update({
            "kickoff": game["kickoff"],
            "starter_player_id": starter_row["player_id"],
            "starter_name": starter_row["player_name"],
            "primary_player_id": primary_row["player_id"],
            "primary_passer": primary_row["player_name"],
            "baseline_player_id": baseline_row["player_id"],
            "baseline_starter": baseline_row["player_name"],
            "qb_changed": changed,
            "starter_is_primary": int(starter_row["player_id"] == primary_row["player_id"]),
            "starter_prior_games": starter_profile["prior_games"],
            "starter_prior_dropbacks": starter_profile["prior_dropbacks"],
            "starter_prior_attempts": starter_profile["prior_attempts"],
            "starter_prior_carries": starter_profile["prior_carries"],
            "starter_pass_epa_shrunk": starter_profile["pass_epa_pdb_shrunk"],
            "starter_rush_epa_shrunk": starter_profile["rush_epa_pc_shrunk"],
            "starter_sack_rate_shrunk": starter_profile["sack_rate_shrunk"],
            "starter_team_changed": starter_profile["team_changed"],
            "starter_prior_teams": starter_profile["prior_teams"],
            "starter_same_team_attempts": starter_profile["same_team_attempts"],
            "starter_pass_epa_x_changed": round(
                starter_profile["pass_epa_pdb_shrunk"] * starter_profile["team_changed"], 6),
            "baseline_prior_games": baseline_profile["prior_games"],
            "baseline_prior_dropbacks": baseline_profile["prior_dropbacks"],
            "baseline_prior_attempts": baseline_profile["prior_attempts"],
            "baseline_prior_carries": baseline_profile["prior_carries"],
            "baseline_pass_epa_shrunk": baseline_profile["pass_epa_pdb_shrunk"],
            "baseline_rush_epa_shrunk": baseline_profile["rush_epa_pc_shrunk"],
            "baseline_sack_rate_shrunk": baseline_profile["sack_rate_shrunk"],
            "baseline_team_changed": baseline_profile["team_changed"],
            "baseline_prior_teams": baseline_profile["prior_teams"],
            "baseline_same_team_attempts": baseline_profile["same_team_attempts"],
            "baseline_pass_epa_x_changed": round(
                baseline_profile["pass_epa_pdb_shrunk"] * baseline_profile["team_changed"], 6),
            "opp_def_pass_epa_rel": round(opp_def_pass_rel, 6),
            "opp_pass_prior_dropbacks": opp_pass_db,
            "league_qb_rows_prior": league["qb_rows"],
            "league_pass_epa_pdb": round(league["pass_epa_pdb"], 6),
            "league_rush_epa_pc": round(league["rush_epa_pc"], 6),
            "league_sack_rate": round(league["sack_rate"], 6),
            "league_avg_points": round(league_avg_pts, 6),
        })
        # raw C-QB pregame AYA for starter and baseline (same team, prior attempts)
        def same_team_aya(profile: dict) -> tuple[float | None, float]:
            att = profile["same_team_attempts"]
            if att <= 0:
                return None, att
            rows_ = profile.get("prior_rows", [])
            pts = sum(r["passing_yards"] + 20 * r["passing_tds"] - 45 * r["passing_interceptions"] for r in rows_)
            return pts / att, att
        # Profiles were built with player rows; prior_rows filtered to current team for AYA.
        def same_team_aya_name(pid: str, team: str, kickoff: dt.datetime) -> tuple[float | None, float]:
            rows_ = [r for r in qb_by_id.get(pid, []) if r["kickoff"] < kickoff and r["team"] == team]
            att = sum(r["attempts"] for r in rows_)
            if att <= 0:
                return None, 0.0
            pts = sum(r["passing_yards"] + 20 * r["passing_tds"] - 45 * r["passing_interceptions"] for r in rows_)
            return pts / att, float(att)
        s_aya, s_att = same_team_aya_name(starter_row["player_id"], team, game["kickoff"])
        b_aya, b_att = same_team_aya_name(baseline_row["player_id"], team, game["kickoff"])
        row["starter_same_team_aya"] = round(s_aya, 6) if s_aya is not None else ""
        row["baseline_same_team_aya"] = round(b_aya, 6) if b_aya is not None else ""
        row["c_qb_eligible"] = int(bool(changed and s_aya is not None and b_aya is not None
                                       and s_att >= MIN_CQB_ATTEMPTS and b_att >= MIN_CQB_ATTEMPTS))
        if row["c_qb_eligible"]:
            raw = 0.35 * (s_aya - b_aya)
            row["c_qb_adjustment"] = round(max(-3.0, min(3.0, raw)), 2)
        else:
            row["c_qb_adjustment"] = 0.0
        row["new_eligible"] = int(bool(
            changed and starter_profile["prior_dropbacks"] >= MIN_ADJ_DROPBACKS
            and baseline_profile["prior_dropbacks"] >= MIN_ADJ_DROPBACKS
        ))
        final_team_games.append(row)

    # QB game-level output rows with selected columns (all QB passers, 2023-2026).
    qb_export = []
    for r in qb_rows:
        qb_export.append({
            "season": r["season"], "week": r["week"], "game_id": r["game_id"],
            "kickoff_utc": r["kickoff_utc"], "team": r["team"], "opponent": r["opponent"],
            "player_id": r["player_id"], "player_name": r["player_name"],
            "listed_starter": r["listed_starter"], "is_primary_passer": r["is_primary_passer"],
            "attempts": r["attempts"], "completions": r["completions"],
            "passing_yards": r["passing_yards"], "passing_tds": r["passing_tds"],
            "passing_interceptions": r["passing_interceptions"],
            "sacks_suffered": r["sacks_suffered"], "sack_yards_lost": r["sack_yards_lost"],
            "passing_epa": round(r["passing_epa"], 6), "passing_first_downs": r["passing_first_downs"],
            "carries": r["carries"], "rushing_yards": r["rushing_yards"],
            "rushing_tds": r["rushing_tds"], "rushing_epa": round(r["rushing_epa"], 6),
            "rushing_first_downs": r["rushing_first_downs"],
            "sack_fumbles_lost": r["sack_fumbles_lost"], "rushing_fumbles_lost": r["rushing_fumbles_lost"],
            "dropbacks": r["attempts"] + r["sacks_suffered"],
            "source": r["source"],
        })

    # Starter evidence: depth chart QB1/QB2 timestamped (2025-2026), injury report QB rows
    # with timestamps where present (2023-2024), plus game-level actual starters 2023-2026.
    evidence = []
    for d in depth_rows:
        if d["timestamp_utc"] and d["timestamp_utc"] < "2027-01-01":
            evidence.append({
                "evidence_type": d["evidence_type"],
                "timestamp_utc": d["timestamp_utc"],
                "season": d["season"],
                "week": "",
                "team": d["team"],
                "player_id": d["player_id"],
                "player_name": d["player_name"],
                "qb_depth_rank": d["pos_rank"],
                "status": "QB1_LISTED" if d["pos_rank"] == 1 else "QB2_LISTED",
                "official_team_confirmation": 0,
                "timestamp_source": "depth_chart_dt",
                "source": d["source"],
            })
    for r in injury_rows:
        evidence.append({
            "evidence_type": "NFLVERSE_INJURY_REPORT",
            "timestamp_utc": r["date_modified"] if r["timestamped"] else "",
            "season": r["season"],
            "week": r["week"],
            "team": r["team"],
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "qb_depth_rank": "",
            "status": r["report_status"] or r["practice_status"],
            "official_team_confirmation": 0,
            "timestamp_source": "date_modified" if r["timestamped"] else "MISSING_TIMESTAMP",
            "source": r["source"],
        })
    for g in completed:
        for side in ("home", "away"):
            team = g[side]
            nm = g["home_qb_name"] if side == "home" else g["away_qb_name"]
            players = [r for r in team_qb_rows.get((g["game_id"], team), [])
                       if norm_name(r["player_name"]) == norm_name(nm)]
            if not players and nm:
                last = norm_name(nm).split()[-1]
                players = [r for r in team_qb_rows.get((g["game_id"], team), [])
                           if norm_name(r["player_name"]).split()[-1:] == [last]]
            pid = max(players, key=lambda r: (r["attempts"], r["passing_yards"]))["player_id"] if players else ""
            evidence.append({
                "evidence_type": "ACTUAL_GAME_STARTER",
                "timestamp_utc": g["kickoff_utc"],
                "season": g["season"],
                "week": g["week"],
                "team": team,
                "player_id": pid,
                "player_name": nm,
                "qb_depth_rank": 1,
                "status": "LISTED_GAME_STARTER",
                "official_team_confirmation": 0,
                "timestamp_source": "kickoff_utc",
                "source": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
            })
    evidence.sort(key=lambda e: (e["timestamp_utc"] == "", e["timestamp_utc"], e["season"], e["team"], e["player_name"], e["evidence_type"]))

    # Team changes: player_id -> season/team history, plus explicit changed-team rows.
    team_changes = []
    by_player_season: dict[tuple[str, int], set[str]] = defaultdict(set)
    player_names: dict[str, str] = {}
    for r in qb_rows:
        by_player_season[(r["player_id"], r["season"])].add(r["team"])
        player_names[r["player_id"]] = r["player_name"]
    for pid in sorted({r["player_id"] for r in qb_rows}):
        seasons_rows = sorted((s, sorted(ts)) for (p, s), ts in by_player_season.items() if p == pid)
        teams_by_season = {s: ts for s, ts in seasons_rows}
        all_seasons = sorted(teams_by_season)
        for idx, season in enumerate(all_seasons):
            if idx > 0:
                prev_season = all_seasons[idx - 1]
                prev_teams = set(teams_by_season[prev_season])
                cur_teams = set(teams_by_season[season])
                changed = bool(prev_teams and cur_teams and prev_teams != cur_teams)
                team_changes.append({
                    "player_id": pid, "player_name": player_names[pid],
                    "season": season, "prior_season": prev_season,
                    "prior_season_teams": "|".join(sorted(prev_teams)),
                    "current_season_teams": "|".join(sorted(cur_teams)),
                    "changed_team": int(changed),
                })

    # Dataset manifest and source manifest (from cache files used).
    used_files = ["games.csv"] + [f"stats_player_week_{y}.csv" for y in SEASONS] + [
        f"injuries_{y}.csv" for y in SEASONS] + [f"roster_weekly_{y}.csv.gz" for y in SEASONS] + [
        "depth_charts_2023.csv", "depth_charts_2024.csv.gz", "depth_charts_2025.csv.gz", "depth_charts_2026.csv.gz"]
    source_manifest = []
    for name in used_files:
        p = cache / name
        if p.exists():
            source_manifest.append({
                "file": name,
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
                "source_url": {
                    "games.csv": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
                    "depth_charts_2023.csv": "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2023.csv",
                    "depth_charts_2024.csv.gz": "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2024.csv.gz",
                    "depth_charts_2025.csv.gz": "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2025.csv.gz",
                    "depth_charts_2026.csv.gz": "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2026.csv.gz",
                }.get(name, (
                    f"https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{name.split('_')[-1].split('.')[0]}.csv"
                    if name.startswith("stats_player_week_") else
                    f"https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{name.split('_')[-1].split('.')[0]}.csv"
                    if name.startswith("injuries_") else
                    f"https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_{name.split('_')[-1].split('.')[0]}.csv.gz"
                )),
            })
    return {
        "qb_rows": qb_export,
        "team_game_rows": final_team_games,
        "evidence_rows": evidence,
        "team_change_rows": team_changes,
        "injury_rows": injury_rows,
        "roster_rows": roster_rows,
        "source_manifest": source_manifest,
        "games_completed": len(completed),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("/workspace/chats/f08de51b29bcc5f0a44bc618/modelb_work/injury11_cache"))
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    result = build_records(args.cache)

    qb_fields = ["season", "week", "game_id", "kickoff_utc", "team", "opponent", "player_id",
                 "player_name", "listed_starter", "is_primary_passer", "attempts", "completions",
                 "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered",
                 "sack_yards_lost", "passing_epa", "passing_first_downs", "carries", "rushing_yards",
                 "rushing_tds", "rushing_epa", "rushing_first_downs", "sack_fumbles_lost",
                 "rushing_fumbles_lost", "dropbacks", "source"]
    write_csv(out / "qb_game_level_2023_2026.csv", qb_fields, result["qb_rows"])

    team_fields = ["season", "week", "game_id", "kickoff_utc", "team", "opponent", "home",
                   "points_for", "points_against", "margin", "listed_starter", "starter_player_id",
                   "starter_name", "primary_passer", "primary_player_id", "baseline_starter",
                   "baseline_player_id", "qb_changed", "starter_is_primary", "team_rest", "opponent_rest",
                   "team_off_points_rel", "opp_def_points_rel", "opp_def_pass_epa_rel",
                   "team_prior_games", "opp_prior_games", "league_avg_points",
                   "starter_prior_games", "starter_prior_dropbacks", "starter_prior_attempts",
                   "starter_prior_carries", "starter_pass_epa_shrunk", "starter_rush_epa_shrunk",
                   "starter_sack_rate_shrunk", "starter_team_changed", "starter_prior_teams",
                   "starter_same_team_attempts", "starter_pass_epa_x_changed",
                   "baseline_prior_games", "baseline_prior_dropbacks", "baseline_prior_attempts",
                   "baseline_prior_carries", "baseline_pass_epa_shrunk", "baseline_rush_epa_shrunk",
                   "baseline_sack_rate_shrunk", "baseline_team_changed", "baseline_prior_teams",
                   "baseline_same_team_attempts", "baseline_pass_epa_x_changed",
                   "starter_same_team_aya", "baseline_same_team_aya",
                   "c_qb_eligible", "c_qb_adjustment", "new_eligible",
                   "league_qb_rows_prior", "league_pass_epa_pdb", "league_rush_epa_pc",
                   "league_sack_rate", "opp_pass_prior_dropbacks"]
    write_csv(out / "team_game_level_2023_2026.csv", team_fields, result["team_game_rows"])

    evidence_fields = ["evidence_type", "timestamp_utc", "season", "week", "team", "player_id",
                       "player_name", "qb_depth_rank", "status", "official_team_confirmation",
                       "timestamp_source", "source"]
    write_csv(out / "starter_evidence_2023_2026.csv", evidence_fields, result["evidence_rows"])

    change_fields = ["player_id", "player_name", "season", "prior_season", "prior_season_teams",
                     "current_season_teams", "changed_team"]
    write_csv(out / "qb_team_changes_2023_2026.csv", change_fields, result["team_change_rows"])

    (out / "sources_manifest.json").write_text(json.dumps({
        "created_at_utc": iso_z(dt.datetime.now(dt.timezone.utc)),
        "sources": result["source_manifest"],
        "note": "Free nflverse public data releases and official NFL team web pages only. Raw files remain in the local acquisition cache; processed files are included for offline execution.",
    }, indent=2) + "\n", encoding="utf-8")

    # Manifest for processed data files.
    manifest = {}
    for name in ("qb_game_level_2023_2026.csv", "team_game_level_2023_2026.csv",
                 "starter_evidence_2023_2026.csv", "qb_team_changes_2023_2026.csv",
                 "sources_manifest.json"):
        p = out / name
        manifest[name] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
    (out / "dataset_manifest.json").write_text(json.dumps({
        "created_at_utc": iso_z(dt.datetime.now(dt.timezone.utc)),
        "seasons": list(SEASONS),
        "completed_games": result["games_completed"],
        "qb_game_rows": len(result["qb_rows"]),
        "team_game_rows": len(result["team_game_rows"]),
        "starter_evidence_rows": len(result["evidence_rows"]),
        "team_change_rows": len(result["team_change_rows"]),
        "files": manifest,
    }, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "completed_games": result["games_completed"],
        "qb_game_rows": len(result["qb_rows"]),
        "team_game_rows": len(result["team_game_rows"]),
        "qb_changed_team_games": sum(r["qb_changed"] for r in result["team_game_rows"]),
        "c_qb_eligible_events": sum(r["c_qb_eligible"] for r in result["team_game_rows"]),
        "new_eligible_events": sum(r["new_eligible"] for r in result["team_game_rows"]),
        "starter_evidence_rows": len(result["evidence_rows"]),
        "timestamped_depth_rows": sum(1 for e in result["evidence_rows"] if e["evidence_type"] == "NFLVERSE_DEPTH_CHART_SNAPSHOT"),
        "timestamped_injury_rows": sum(1 for e in result["evidence_rows"] if e["evidence_type"] == "NFLVERSE_INJURY_REPORT" and e["timestamp_utc"]),
        "team_change_rows": len(result["team_change_rows"]),
    }, indent=2))


if __name__ == "__main__":
    main()
