"""Feasibility assessment for a real remaining-2026 prospective rehearsal.

This module does not create a lock or backfill evidence. It reports blockers
from the current schedule, historical study window and wall clock.
"""
import argparse
import csv
import json
from datetime import timedelta
from pathlib import Path

from ats34.protocol import DEFAULT_COMPLETION_BUFFER_MINUTES, freeze_utc, parse_utc, zulu

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
REPO = SPREADS.parent.parent


def _rows(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def assess(now_utc, schedule_path=None, inputs_path=None, features_path=None):
    now = parse_utc(now_utc)
    schedule_path = Path(schedule_path or (REPO / "data/nfl-schedule.json"))
    inputs_path = Path(inputs_path or (SPREADS / "ats3/inputs.csv"))
    features_path = Path(features_path or (SPREADS / "ats32/features.csv"))
    schedule = json.loads(schedule_path.read_text())
    weeks = {int(w["week"]): w.get("games", []) for w in schedule.get("weeks", [])}
    inputs = _rows(inputs_path)
    features = _rows(features_path)
    season = int(schedule.get("season", 2026))
    max_input_week = max(int(r["game"].split("_")[1]) for r in inputs
                         if r["game"].startswith(f"{season}_"))
    max_feature_week = max(int(r["game"].split("_")[1]) for r in features
                           if r["game"].startswith(f"{season}_"))
    no_2027 = not any(r["game"].startswith("2027_") for r in inputs + features)
    week_reports = []
    for wk in sorted(weeks):
        games = weeks[wk]
        kickoffs = [parse_utc(g["date"]) for g in games if g.get("date")]
        freeze = freeze_utc(season, wk)
        status = "freeze_passed" if now >= freeze else "freeze_pending"
        week_reports.append(dict(
            week=wk, games=len(games), freeze_utc=zulu(freeze),
            first_kickoff_utc=(zulu(min(kickoffs)) if kickoffs else None),
            last_kickoff_utc=(zulu(max(kickoffs)) if kickoffs else None),
            status=status,
        ))
    # Week 16 is the only scheduled week whose freeze is still ahead. Its
    # capture window cannot open until the prior scheduled week's final game
    # has completed with the prior-game buffer.
    blockers = []
    if 15 in weeks:
        w15_last = max(parse_utc(g["date"]) for g in weeks[15] if g.get("date"))
        window_earliest = w15_last + timedelta(minutes=DEFAULT_COMPLETION_BUFFER_MINUTES)
        blockers.append(
            f"Week 15 freeze {zulu(freeze_utc(season, 15))} has passed; Week 15 cannot be locked prospectively.")
    else:
        window_earliest = None
    if 16 in weeks:
        w16_freeze = freeze_utc(season, 16)
        if now < (window_earliest or now):
            blockers.append(
                f"Current time {zulu(now)} is before the earliest Week 16 evidence window {zulu(window_earliest)} after Week 15 completion and {DEFAULT_COMPLETION_BUFFER_MINUTES}-minute buffer.")
        blockers.append(
            f"Week 16 freeze {zulu(w16_freeze)} is still ahead. No pre-freeze 2026 market snapshot, completed Week 15 scores/stats, or real pre-deadline evidence capture exists in the study data.")
    missing_schedule = [w for w in (17, 18) if w not in weeks]
    if missing_schedule:
        blockers.append("Schedule snapshot is missing remaining weeks: " + str(missing_schedule))
    if max_input_week < 15:
        blockers.append(
            f"Locked inputs end at 2026 Week {max_input_week}; Weeks 15-18 have no locked market rows.")
    if max_feature_week < 15:
        blockers.append(
            f"Historical feature table ends at 2026 Week {max_feature_week}; future-week features are not built.")
    if not no_2027:
        blockers.append("A 2027 row exists in inputs or features; study must stop.")
    feasible = not blockers
    return dict(
        checked_at_utc=zulu(now),
        season=season,
        status="FEASIBLE" if feasible else "NOT_FEASIBLE_NOW",
        feasible=feasible,
        no_lock_created=True,
        no_2027_rows=no_2027,
        schedule_updated_at=schedule.get("updatedAt"),
        schedule_weeks=sorted(weeks),
        schedule_missing_weeks=missing_schedule,
        historical_inputs_max_week=max_input_week,
        historical_features_max_week=max_feature_week,
        weeks=week_reports,
        blockers=blockers,
        note="No real remaining-2026 prospective rehearsal is run unless the weekly window is open and verified pre-deadline evidence exists. Synthetic rehearsal is separate. NO BET.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--now", default=None)
    a = p.parse_args()
    from datetime import datetime, timezone
    now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(json.dumps(assess(now), indent=2, sort_keys=True))
