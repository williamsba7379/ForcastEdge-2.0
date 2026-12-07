"""Capture the public NFL injury feed for research without changing picks."""
import argparse
from datetime import datetime, time, timezone
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SOURCE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries"
ET = ZoneInfo("America/New_York")
POSITIONS = {"C", "T", "OT", "LT", "RT", "G", "OG", "LG", "RG", "OL"}
REVIEW_STATUSES = {"out", "injured reserve", "ir", "doubtful", "questionable"}


def parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def snapshot(raw, captured, sample=False):
    if captured.utcoffset() is None:
        raise ValueError("Capture timestamp needs a time zone")
    payload = json.loads(raw)
    if payload.get("status") != "success" or not isinstance(payload.get("injuries"), list):
        raise ValueError("Injury provider did not return a successful report")
    eastern = captured.astimezone(ET)
    cutoff = datetime.combine(eastern.date(), time(11), ET)
    within_window = eastern.weekday() == 2 and eastern < cutoff
    source_time = parse_time(payload.get("timestamp"))
    if source_time is None or source_time > captured:
        raise ValueError("Invalid provider timestamp")
    if not sample and not within_window:
        raise ValueError("Capture completed outside the Wednesday pre-freeze window")
    teams = {}
    for team in payload["injuries"]:
        team_id = team["id"]
        if team_id in teams or not isinstance(team["injuries"], list):
            raise ValueError(f"Invalid or duplicate team entry: {team_id}")
        entries = []
        missing_positions = 0
        for item in team["injuries"]:
            athlete = item["athlete"]
            position = (athlete.get("position") or {}).get("abbreviation")
            missing_positions += not position
            if position not in POSITIONS:
                continue
            published = parse_time(item.get("date"))
            status = item.get("status") or ""
            entries.append({
                "record_id": item["id"], "name": athlete["displayName"], "position": position,
                "provider_status": status, "provider_date": item.get("date"),
                "review_candidate": (published is not None and published <= captured
                                     and status.casefold() in REVIEW_STATUSES),
            })
        teams[team_id] = {
            "team": team["displayName"], "reported_rows": len(team["injuries"]),
            "missing_position_rows": missing_positions, "offensive_line": entries,
        }
    return {
        "schema_version": 1, "kind": "SAMPLE_ONLY" if sample else "WEDNESDAY_PRE_FREEZE",
        "captured_at": captured.isoformat(), "capture_date_eastern": eastern.date().isoformat(),
        "freeze_et": cutoff.isoformat() if eastern.weekday() == 2 else None,
        "source": SOURCE, "source_timestamp": payload["timestamp"],
        "source_response_sha256": hashlib.sha256(raw).hexdigest(), "provider_season": payload["season"],
        "provider_team_count": len(teams), "provider_has_32_teams": len(teams) == 32,
        "scope": "Provider observations only. Verify game, availability and starting role separately.",
        "teams": teams,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="Capture outside the scheduled window")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    request = Request(SOURCE, headers={"Accept": "application/json"})
    with urlopen(request, timeout=30) as response:
        raw = response.read()
    data = snapshot(raw, datetime.now(timezone.utc), sample=args.sample)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
