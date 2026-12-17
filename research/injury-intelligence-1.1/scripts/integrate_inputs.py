#!/usr/bin/env python3
"""Integrate timestamped injury triage into actual Week 15 staging and B-FO inputs.

- Staging input: data/nfl-draft-picks.json (actual tracked Week 15 auto-draft input).
  Adds injuryTriage metadata only. Winner, scores, rating, notes and all picks stay unchanged.
- B-FO input: actual Week 15 B-FO snapshot (2026_15_JAX_HOU, 16 games).
  Adds verified pre-freeze triage fields to the JAX side and evidence timestamps.
  No official Model B, frozen prediction, KILLA B, or NO BET state is changed.

The source snapshots are retained under inputs/ for byte-for-byte comparison.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

from injury_triage import assess, assess_team_qbs

PKG = Path(__file__).resolve().parents[1]
REPO = PKG.parents[1]
DATA = PKG / "data"
INPUTS = PKG / "inputs"
LOGS = PKG / "logs"
GAME_ID = "2026_15_JAX_HOU"
FREEZE = "2026-12-16T16:00:00Z"
JAX = "JAX"
LAWRENCE = "Trevor Lawrence"
EWERS = "Quinn Ewers"
BFO_SOURCE_DEFAULT = Path("/workspace/chats/f08de51b29bcc5f0a44bc618/modelb_work/bfo26_work/week15_snapshots.json")
FORBIDDEN_KEYS = {
    "home_score", "away_score", "scoreHome", "scoreAway", "homeScore", "awayScore",
    "spread_line", "total_line", "winner", "result", "actual_margin",
    "home_moneyline", "away_moneyline", "home_spread_odds", "away_spread_odds",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def find_forbidden(obj, found=None):
    if found is None:
        found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_KEYS:
                found.append(key)
            find_forbidden(value, found)
    elif isinstance(obj, list):
        for item in obj:
            find_forbidden(item, found)
    return found


def triage_block(triage_player: dict, triage_ewers: dict, team: dict, evidence: dict) -> dict:
    return {
        "version": "ForecastEdge NFL Injury Intelligence 1.1",
        "status": team["team_status"],
        "reviewRequired": True,
        "officialStarterConfirmed": False,
        "wager": "NO BET",
        "bet": "NO BET",
        "points": None,
        "pointsApplied": 0.0,
        "cutoffUtc": FREEZE,
        "evidenceFile": "research/injury-intelligence-1.1/data/week15_official_evidence.json",
        "evidenceSha256": sha256_file(DATA / "week15_official_evidence.json"),
        "players": {
            LAWRENCE: {
                "status": triage_player["status"],
                "starterStatus": triage_player["starter_status"],
                "officialStarterConfirmed": triage_player["official_starter_confirmed"],
                "reviewRequired": triage_player["review"],
                "evidence": triage_player["evidence"],
                "rejectedEvidence": triage_player["rejected_evidence"],
                "rejectedLateCount": triage_player["rejected_late_count"],
                "points": None,
                "bet": "NO BET",
            },
            EWERS: {
                "status": triage_ewers["status"],
                "starterStatus": triage_ewers["starter_status"],
                "officialStarterConfirmed": triage_ewers["official_starter_confirmed"],
                "reviewRequired": triage_ewers["review"],
                "evidence": triage_ewers["evidence"],
                "rejectedEvidence": triage_ewers["rejected_evidence"],
                "rejectedLateCount": triage_ewers["rejected_late_count"],
                "points": None,
                "bet": "NO BET",
            },
        },
        "starterEvidence": evidence.get("starter_evidence", []),
        "note": "Official pre-freeze evidence shows Lawrence in concussion protocol and Ewers as conditional backup only. No starter is confirmed at the cutoff. No automatic points; NO BET.",
    }


def integrate_staging(source_path: Path, out_path: Path, triage: dict, evidence: dict) -> dict:
    source_bytes = source_path.read_bytes()
    src = json.loads(source_bytes)
    out = copy.deepcopy(src)
    # Top-level metadata only.
    out["injuryTriage"] = triage
    matched = 0
    for game in out.get("games", []):
        if "Jacksonville Jaguars" in (game.get("away", ""), game.get("home", "")) and "Houston Texans" in (
                game.get("away", ""), game.get("home", "")):
            game["injuryTriage"] = {
                "gameId": GAME_ID,
                "status": triage["status"],
                "reviewRequired": True,
                "officialStarterConfirmed": False,
                "cutoffUtc": FREEZE,
                "players": triage["players"],
                "starterEvidence": triage["starterEvidence"],
                "wager": "NO BET",
                "points": None,
                "note": "Timestamped triage added by Injury Intelligence 1.1. Original winner, scores, rating and NO BET unchanged.",
            }
            matched += 1
    if matched != 1:
        raise ValueError(f"expected one JAX-HOU staging game, found {matched}")
    # Verify every original field is preserved unchanged.
    for key, value in src.items():
        if key != "injuryTriage":
            if key == "games":
                for old_game, new_game in zip(value, out["games"]):
                    for gk, gv in old_game.items():
                        if new_game.get(gk) != gv:
                            raise ValueError(f"staging field changed: {gk}")
            elif out.get(key) != value:
                raise ValueError(f"staging top-level field changed: {key}")
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return {"source_sha256": sha256_bytes(source_bytes), "integrated_sha256": sha256_file(out_path),
            "matched_games": matched, "old_fields_preserved": True}


def integrate_bfo(source_path: Path, out_path: Path, triage: dict, evidence: dict) -> dict:
    source_bytes = source_path.read_bytes()
    src = json.loads(source_bytes)
    out = copy.deepcopy(src)
    games = out.get("games", [])
    matches = [g for g in games if g.get("game_id") == GAME_ID]
    original_matches = [g for g in src.get("games", []) if g.get("game_id") == GAME_ID]
    if len(matches) != 1 or len(original_matches) != 1:
        raise ValueError(f"expected one BFO game {GAME_ID}, found {len(matches)}")
    game = matches[0]
    original_game = original_matches[0]
    if game.get("away") != JAX or game.get("home") != "HOU":
        raise ValueError("BFO game matchup mismatch")
    game["injury_triage"] = triage
    ev = game.setdefault("evidence_timestamps", {})
    verified_time = "2026-12-16T14:53:26.153Z"
    # All admitted timestamps must be strictly before the Wednesday freeze and target kickoff.
    if not (verified_time < FREEZE < game["date"]):
        raise ValueError("verified injury timestamp violates freeze/kickoff ordering")
    ev["max_injury_available_at_utc"] = verified_time
    ev["injury_evidence_cutoff_utc"] = FREEZE
    ev["injury_triage_evidence_sha256"] = triage["evidenceSha256"]

    side = game["inputs"]["sides"][JAX]
    before_counts = {
        "injury_report_present": side.get("injury_report_present"),
        "injury_rows_total": side.get("injury_rows_total"),
        "injury_rows_timestamp_missing": side.get("injury_rows_timestamp_missing"),
    }
    # Keep original unverified rows counted as missing; add one verified pre-freeze official row.
    original_total = int(side.get("injury_rows_total") or 0)
    original_missing = int(side.get("injury_rows_timestamp_missing") or 0)
    side["injury_report_present"] = True
    side["injury_evidence_timestamp_verified"] = True
    side["injury_status_provisional"] = True  # no final game designation by the pre-freeze freeze
    side["injury_mode"] = "provisional"
    side["injury_rows_total"] = original_total + 1
    side["injury_rows_timestamp_verified"] = 1
    side["injury_rows_timestamp_missing"] = original_missing
    side["injury_rows_timestamp_late"] = 0
    triage_row = {
        "season": 2026, "season_type": "REG", "game_type": "REG", "team": JAX, "week": 15,
        "gsis_id": "00-0036971", "position": "QB", "full_name": LAWRENCE,
        "report_primary_injury": "Concussion", "report_secondary_injury": "",
        "report_status": "",
        "practice_primary_injury": "Concussion", "practice_secondary_injury": "",
        "practice_status": "Concussion protocol (no final game status)",
        "date_modified": verified_time,
        "source": triage["players"][LAWRENCE]["evidence"][0]["source"],
        "evidence_classification": "OFFICIAL_PRE_FREEZE_TRIAGE",
    }
    side["injury_triage_verified_rows"] = [triage_row]
    # Update the QB status fields in the B-FO input schema; provisional non-DNP status
    # intentionally receives zero penalty weight and keeps the B-FO input fail-closed.
    qb = side.setdefault("qb", {})
    qb["status"] = "Concussion protocol (no final game status)"
    qb["status_source"] = "practice_report_provisional"
    side["injury_triage_cutoff_utc"] = FREEZE
    side["injury_triage_note"] = "Verified pre-freeze official triage for Trevor Lawrence; no final game status; B-FO remains fail-closed and NO BET."

    # Verify untouched games and untouched prediction-bearing fields.
    for old, new in zip(src["games"], out["games"]):
        if old.get("game_id") != GAME_ID:
            if old != new:
                raise ValueError(f"unmodified BFO game changed: {old.get('game_id')}")
    for key, value in src.items():
        if key not in ("games",):
            # Top-level BFO document unchanged except inside game record.
            if out.get(key) != value:
                raise ValueError(f"unexpected top-level BFO change: {key}")
    # For the modified game, verify all fields except the triage additions stayed equal.
    allowed_changed = {"injury_triage", "evidence_timestamps", "inputs"}
    for key, value in original_game.items():
        if key not in allowed_changed and game.get(key) != value:
            raise ValueError(f"unexpected BFO game field change: {key}")
    orig_inputs = original_game.get("inputs", {})
    for key, value in orig_inputs.items():
        if key != "sides" and game["inputs"].get(key) != value:
            raise ValueError(f"unexpected BFO input change: {key}")
    for team, side_value in orig_inputs.get("sides", {}).items():
        if team != JAX and game["inputs"]["sides"].get(team) != side_value:
            raise ValueError(f"unexpected BFO side change: {team}")
    allowed_side_changed = {
        "injury_report_present", "injury_evidence_timestamp_verified", "injury_status_provisional",
        "injury_mode", "injury_rows_total", "injury_rows_timestamp_verified",
        "injury_rows_timestamp_missing", "injury_rows_timestamp_late", "qb",
        "injury_triage_verified_rows", "injury_triage_cutoff_utc", "injury_triage_note",
    }
    for key, value in orig_inputs.get("sides", {}).get(JAX, {}).items():
        if key not in allowed_side_changed and side.get(key) != value:
            raise ValueError(f"unexpected BFO JAX side field change: {key}")
    for key, value in (orig_inputs.get("sides", {}).get(JAX, {}).get("qb") or {}).items():
        if key not in ("status", "status_source") and qb.get(key) != value:
            raise ValueError(f"unexpected BFO JAX QB field change: {key}")
    forbidden = find_forbidden(out)
    if forbidden:
        raise ValueError(f"forbidden keys in enriched BFO input: {sorted(set(forbidden))}")
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return {
        "source_sha256": sha256_bytes(source_bytes),
        "integrated_sha256": sha256_file(out_path),
        "game_id": GAME_ID,
        "side_counts_before": before_counts,
        "side_counts_after": {k: side.get(k) for k in (
            "injury_rows_total", "injury_rows_timestamp_verified",
            "injury_rows_timestamp_missing", "injury_rows_timestamp_late",
            "injury_evidence_timestamp_verified", "injury_status_provisional", "injury_mode")},
        "other_games_unchanged": True,
        "forbidden_keys": forbidden,
        "prediction_fields_changed": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bfo-source", type=Path, default=BFO_SOURCE_DEFAULT)
    args = parser.parse_args()
    INPUTS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    evidence = json.loads((DATA / "week15_official_evidence.json").read_text(encoding="utf-8"))
    events = evidence["events"]
    cutoff = evidence["freeze_utc"]
    lawrence = assess(events, {"game": GAME_ID, "team": JAX, "player": LAWRENCE}, cutoff)
    ewers = assess(events, {"game": GAME_ID, "team": JAX, "player": EWERS}, cutoff)
    team = assess_team_qbs(events, GAME_ID, JAX, [LAWRENCE, EWERS], cutoff)
    if lawrence["status"] != "UNCERTAIN" or lawrence["rejected_late_count"] != 1:
        raise ValueError("Lawrence triage did not produce expected fail-closed result")
    if ewers["starter_status"] != "CONDITIONAL_ONLY" or ewers["official_starter_confirmed"]:
        raise ValueError("Ewers triage must remain conditional only")
    if team["official_starter_confirmed"] or team["wager"] != "NO BET" or team["points"] is not None:
        raise ValueError("team triage must remain unconfirmed and NO BET")
    triage = triage_block(lawrence, ewers, team, evidence)

    staging_source = INPUTS / "staging_week15_source.json"
    if not staging_source.exists():
        staging_source.write_bytes((REPO / "data" / "nfl-draft-picks.json").read_bytes())
    staging_out = INPUTS / "staging_week15_integrated.json"
    staging_result = integrate_staging(staging_source, staging_out, triage, evidence)
    # Apply the enriched staging input to the actual tracked Week 15 staging file.
    (REPO / "data" / "nfl-draft-picks.json").write_bytes(staging_out.read_bytes())

    bfo_source = INPUTS / "bfo_week15_source.json"
    if not bfo_source.exists():
        if not args.bfo_source.exists():
            raise FileNotFoundError("B-FO source snapshot not found; pass --bfo-source")
        bfo_source.write_bytes(args.bfo_source.read_bytes())
    bfo_out = INPUTS / "bfo_week15_integrated.json"
    bfo_result = integrate_bfo(bfo_source, bfo_out, triage, evidence)

    summary = {
        "status": "INJURY_TRIAGE_INTEGRATED_INTO_STAGING_AND_BFO_INPUTS",
        "research_only": True,
        "wager": "NO BET",
        "cutoff_utc": cutoff,
        "triage": {
            "team_status": team["team_status"],
            "review_required": team["review_required"],
            "official_starter_confirmed": team["official_starter_confirmed"],
            "lawrence": {
                "status": lawrence["status"], "starter_status": lawrence["starter_status"],
                "evidence_count": len(lawrence["evidence"]),
                "rejected_late_count": lawrence["rejected_late_count"],
                "points": lawrence["points"], "wager": lawrence["wager"],
            },
            "ewers": {
                "status": ewers["status"], "starter_status": ewers["starter_status"],
                "evidence_count": len(ewers["evidence"]),
                "rejected_late_count": ewers["rejected_late_count"],
                "points": ewers["points"], "wager": ewers["wager"],
            },
            "late_evidence_rejected": {
                "source": "https://www.houstontexans.com/news/week-15-injury-report-texans-vs-jaguars",
                "published": "2026-12-16T23:13:38.486Z",
                "reason": "PUBLISHED_AT_OR_AFTER_CUTOFF",
            },
        },
        "staging": staging_result,
        "bfo": bfo_result,
        "preserved": {
            "official_model_b_changed": False,
            "frozen_predictions_changed": False,
            "killa_b_changed": False,
            "no_bet_preserved": True,
            "production_deployed": False,
        },
    }
    (LOGS / "08_integration.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
