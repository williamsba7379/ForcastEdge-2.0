"""Synthetic fixtures shared by the independent-audit regression tests."""
import datetime as dt


def game(gid, home, away, hs, aws, offset_hours=-100, season="2024"):
    kick = dt.datetime(2024, 9, 15, 20, 15, tzinfo=dt.timezone.utc) + dt.timedelta(hours=offset_hours)
    return {"game_id": gid, "season": season, "week": 1, "home": home, "away": away,
            "kickoff": kick, "home_score": hs, "away_score": aws, "complete": True}


def synthetic_pregame():
    return {
        "game_id": "2024_02_H_A", "season": 2024, "week": 2,
        "date": "2024-09-15T20:15:00Z", "home": "H", "away": "A", "roof": "outdoors",
        "baseline_metrics": {
            "home": {"games": 2, "pointsFor": 24.0, "pointsAgainst": 14.0,
                     "pointDifferential": 10.0, "recentDifferential": 10.0, "winPct": 1.0},
            "away": {"games": 2, "pointsFor": 20.0, "pointsAgainst": 20.0,
                     "pointDifferential": 0.0, "recentDifferential": 0.0, "winPct": 0.5},
            "prior_league_total": 44.0, "prior_games_count": 32,
        },
        "evidence_timestamps": {
            "target_kickoff_utc": "2024-09-15T20:15:00Z",
            "history_cutoff_utc": "2024-09-15T17:00:00Z",
            "latest_prior_kickoff_utc": "2024-09-08T17:00:00Z",
            "latest_prior_available_at_utc": "2024-09-08T20:15:00Z",
            "weather_valid_at_utc": "2024-09-15T20:00:00Z",
            "weather_available_at_utc": "2024-09-14T20:00:00Z",
            "weather_lead_time_hours": 24,
            "max_injury_available_at_utc": "2024-09-14T18:00:00Z",
            "all_evidence_before_cutoff": True,
        },
        "inputs": {
            "sides": {
                "H": {
                    "qb_known": True, "injury_report_present": True,
                    "injury_evidence_timestamp_verified": True, "injury_status_provisional": False,
                    "oline_known": True, "receivers_known": True,
                    "qb": {"player_id": "qb1", "name": "QB H", "status": "Out", "status_source": "final_game_status"},
                    "oline": [{"player_id": "ol1", "name": "OL H", "status": "Out", "status_source": "final_game_status"}],
                    "receivers": [{"player_id": "wr1", "name": "WR H", "status": "Questionable", "status_source": "final_game_status"}],
                    "def_disruption_z": 0.5,
                },
                "A": {
                    "qb_known": True, "injury_report_present": True,
                    "injury_evidence_timestamp_verified": True, "injury_status_provisional": False,
                    "oline_known": True, "receivers_known": True,
                    "qb": {"player_id": "qba", "name": "QB A", "status": None, "status_source": None},
                    "oline": [], "receivers": [], "def_disruption_z": -0.25,
                },
            },
            "matchup": {"home_pass_edge": 0.4, "home_rush_edge": 0.2},
            "rest": {"home_days": 7, "away_days": 6},
            "weather": {"temp_f": 45.0, "wind_mph": 12.0, "precip_mm": 0.0},
        },
    }
