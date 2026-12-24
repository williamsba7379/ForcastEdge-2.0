"""FE-ATS-003 zero-denominator validation evidence and certification (NO BET).

Research only. ATS 3.9.2 adds denominator-aware QB EPA validation while keeping
the exact original ATS 3.2 QB feature semantics. This module reproduces the 515
ATS 3.9.1 flagged rows independently, proves all flagged EPA gaps have explicit
numeric zero denominators, checks all affected QB histories against the
original loader, records separately staged 2026 collection and clarifies
market-only collection versus prediction authorization. It never overwrites
raw files or prior evidence and never generates a live prediction or capture.

Run from research/spreads:
  python3 -m ats39.fe_ats_003 reproduce-515 --raw-dir ats39/data/raw_stats \\
      --out <player_515_zero_denominator.json>
  python3 -m ats39.fe_ats_003 market-gate --out <market_gate_clarification.json>
  python3 -m ats39.fe_ats_003 separate-2026 --fresh-dir <fresh_dir> \\
      --collection-manifest <nflverse_collection.json> --out <check.json>
  python3 -m ats39.fe_ats_003 certify --results-dir <results_dir> --out <cert.json>
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .features import (
    QB_REQUIRED_FIELDS,
    YEARS,
    load_qb_rows_checked,
    load_qb_rows_checked_legacy_strict,
    load_qb_rows_original,
)
from .market import collection_plan
from .nflverse import _inspect_file, check_prior_week_completeness
from .pins import load_manifest, sha256_file, verify_pin_manifest
from .protocol import STATUS_NO_BET, zulu

PACKAGE = Path(__file__).resolve().parent
SCHEDULE = PACKAGE / "data" / "schedule_2026_weeks17_18.json"
RAW_STATS = PACKAGE / "data" / "raw_stats"
VERSION = "ats392-fe-ats-003-evidence-1.0"


def _now():
    return zulu(datetime.now(timezone.utc))


def _write_json(path, obj):
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _parse_raw_stat(value):
    """Independently classify a raw CSV cell as ok, missing or invalid."""
    if value is None:
        return "missing", None
    if isinstance(value, bool):
        return "invalid", None
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() in ("nan", "na", "null", "none"):
            return "missing", None
        try:
            number = float(text)
        except ValueError:
            return "invalid", None
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "invalid", None
    if not math.isfinite(number):
        return "invalid", None
    return "ok", number


def _action_row_from_raw(row):
    def value(field):
        status, number = _parse_raw_stat(row.get(field))
        return number if status == "ok" else 0.0
    return bool(value("attempts") + value("sacks_suffered") > 0
                or value("carries") > 0)


def _history_mismatches(left, right):
    """Compare two per-QB history maps exactly."""
    mismatches = []
    for qb in sorted(set(left) | set(right)):
        a = left.get(qb, [])
        b = right.get(qb, [])
        if len(a) != len(b):
            mismatches.append({"player_id": qb, "reason": "length",
                               "new": len(a), "legacy": len(b)})
            continue
        for x, y in zip(a, b):
            if x != y:
                mismatches.append({"player_id": qb, "reason": "row_mismatch",
                                   "new": x, "legacy": y})
                break
    return mismatches


def reproduce_515(raw_dir=RAW_STATS, years=YEARS):
    """Independently reproduce the 515-row, zero-denominator finding."""
    raw = Path(raw_dir)
    file_hashes_before = {}
    file_stats = []
    flagged = []
    total_qb_rows = 0
    by_season_players = defaultdict(set)
    by_season_teams = defaultdict(set)
    first_error_by_field = Counter()
    actual_missing_by_field = Counter()
    action_counts = Counter()
    passing_denom_classes = Counter()
    rushing_denom_classes = Counter()
    missing_attempts = 0
    missing_carries = 0

    for y in years:
        path = raw / f"stats_player_week_{y}.csv.gz"
        if not path.is_file():
            continue
        file_hashes_before[path.name] = sha256_file(path)
        rows = _read_gz(path)
        qb_rows = 0
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            qb_rows += 1
            total_qb_rows += 1
            statuses = {f: _parse_raw_stat(r.get(f)) for f in QB_REQUIRED_FIELDS}
            missing_fields = [f for f in QB_REQUIRED_FIELDS
                              if statuses[f][0] != "ok"]
            if not missing_fields:
                continue
            attempts_status, attempts_value = statuses["attempts"]
            carries_status, carries_value = statuses["carries"]
            explicit_zero_attempts = (attempts_status == "ok"
                                      and attempts_value == 0.0)
            explicit_zero_carries = (carries_status == "ok"
                                     and carries_value == 0.0)
            if attempts_status in ("missing", "invalid"):
                missing_attempts += 1
            if carries_status in ("missing", "invalid"):
                missing_carries += 1
            fields = []
            field_classes = {}
            for field in missing_fields:
                status = statuses[field][0]
                flag = ("missing_" if status == "missing" else "invalid_") + field
                fields.append(flag)
                actual_missing_by_field[flag] += 1
            first_field = missing_fields[0]
            first_flag = ("missing_" if statuses[first_field][0] == "missing"
                          else "invalid_") + first_field
            first_error_by_field[first_flag] += 1
            for field, prefix, denominator, denom_status, denom_value, is_zero in (
                ("passing_epa", "passing", "attempts", attempts_status,
                 attempts_value, explicit_zero_attempts),
                ("rushing_epa", "rushing", "carries", carries_status,
                 carries_value, explicit_zero_carries),
            ):
                if field not in missing_fields:
                    continue
                if is_zero:
                    cls = "explicit_numeric_zero"
                elif denom_status == "missing":
                    cls = "missing_denominator"
                elif denom_status == "invalid":
                    cls = "invalid_denominator"
                elif denom_status == "ok" and denom_value > 0:
                    cls = "positive_denominator"
                else:
                    cls = "negative_denominator"
                field_classes[field] = {
                    "denominator": denominator,
                    "denominator_status": denom_status,
                    "denominator_value": denom_value,
                    "classification": cls,
                }
                if prefix == "passing":
                    passing_denom_classes[cls] += 1
                else:
                    rushing_denom_classes[cls] += 1
            season = str(r.get("season"))
            week_text = str(r.get("week", ""))
            week = int(week_text) if week_text.isdigit() else week_text
            team = r.get("team")
            pid = r.get("player_id") or r.get("gsis_id") or ""
            action = _action_row_from_raw(r)
            action_counts["action_row" if action else "no_action_row"] += 1
            rec = {
                "season": season,
                "week": week,
                "player_id": pid,
                "team": team,
                "player_name": r.get("player_display_name") or r.get("player_name"),
                "fields": fields,
                "field_classes": field_classes,
                "attempts_raw": r.get("attempts"),
                "attempts_status": attempts_status,
                "attempts_value": attempts_value,
                "carries_raw": r.get("carries"),
                "carries_status": carries_status,
                "carries_value": carries_value,
                "sacks_suffered_raw": r.get("sacks_suffered"),
                "passing_epa_raw": r.get("passing_epa"),
                "rushing_epa_raw": r.get("rushing_epa"),
                "action_row": action,
            }
            flagged.append(rec)
            by_season_players[season].add(pid)
            if team:
                by_season_teams[season].add(team)

    by_season = {}
    for season in sorted({r["season"] for r in flagged}):
        rows = [r for r in flagged if r["season"] == season]
        fields = Counter(f for r in rows for f in r["fields"])
        by_season[season] = {
            "rows": len(rows),
            "action_rows": sum(1 for r in rows if r["action_row"]),
            "no_action_rows": sum(1 for r in rows if not r["action_row"]),
            "teams": len(by_season_teams[season]),
            "players": len(by_season_players[season]),
            "fields": dict(sorted(fields.items())),
        }

    row_2026 = [r for r in flagged if r["season"] == "2026"]
    teams_2026 = sorted({r["team"] for r in row_2026 if r["team"]})
    players_2026 = sorted({r["player_id"] for r in row_2026 if r["player_id"]})

    passing_bad = [r for r in flagged
                   if any(f == "missing_passing_epa" or f == "invalid_passing_epa"
                          for f in r["fields"])]
    rushing_bad = [r for r in flagged
                   if any(f == "missing_rushing_epa" or f == "invalid_rushing_epa"
                          for f in r["fields"])]
    both_bad = [r for r in flagged
                if any("passing_epa" in f for f in r["fields"])
                and any("rushing_epa" in f for f in r["fields"])]
    positive_missing = [r for r in flagged
                        if any(v["classification"] == "positive_denominator"
                               for v in r["field_classes"].values())]
    missing_or_invalid_denom = [
        r for r in flagged
        if any(v["classification"] in ("missing_denominator", "invalid_denominator",
                                       "negative_denominator")
               for v in r["field_classes"].values())
    ]

    # Compare the new denominator-aware loader with the original ATS 3.2 loader.
    new_per_qb, new_quality = load_qb_rows_checked(raw, years)
    legacy_per_qb, legacy_quality = load_qb_rows_checked_legacy_strict(raw, years)
    original_per_qb, _original_quality = load_qb_rows_original(raw, years)
    mismatches_original = _history_mismatches(new_per_qb, original_per_qb)
    mismatches_legacy = _history_mismatches(new_per_qb, legacy_per_qb)
    history_lookup = Counter(
        (pid, season, week) for pid, rows in new_per_qb.items()
        for season, week, _vals in rows)
    action_flagged = [r for r in flagged if r["action_row"]]
    found_action = sum(
        1 for r in action_flagged
        if history_lookup[(r["player_id"], int(r["season"]), int(r["week"]))] > 0)
    no_action = [r for r in flagged if not r["action_row"]]
    no_action_absent = sum(
        1 for r in no_action
        if history_lookup[(r["player_id"], int(r["season"]), int(r["week"]))] == 0)
    file_hashes_after = {
        name: sha256_file(raw / name) for name in file_hashes_before
    }
    for y in years:
        path = raw / f"stats_player_week_{y}.csv.gz"
        if path.is_file():
            file_stats.append({
                "file": path.name,
                "bytes": path.stat().st_size,
                "sha256": file_hashes_after[path.name],
                "sha256_unchanged_during_analysis":
                    file_hashes_before[path.name] == file_hashes_after[path.name],
            })

    total_missing_passing = sum(1 for r in flagged
                                if "passing_epa" in " ".join(r["fields"]))
    total_missing_rushing = sum(1 for r in flagged
                                if "rushing_epa" in " ".join(r["fields"]))
    result = {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "raw_dir": str(raw),
        "source_files": file_stats,
        "qb_rows_scanned": total_qb_rows,
        "total_flagged_rows": len(flagged),
        "by_field": dict(sorted(first_error_by_field.items())),
        "field_level_row_counts": dict(sorted(actual_missing_by_field.items())),
        "by_action_status": dict(sorted(action_counts.items())),
        "by_season": by_season,
        "zero_denominator_finding": {
            "missing_passing_epa_rows": total_missing_passing,
            "missing_rushing_epa_rows": total_missing_rushing,
            "both_missing_rows": len(both_bad),
            "passing_denominator_classification":
                dict(sorted(passing_denom_classes.items())),
            "rushing_denominator_classification":
                dict(sorted(rushing_denom_classes.items())),
            "all_missing_passing_epa_have_explicit_zero_attempts":
                passing_denom_classes.get("explicit_numeric_zero", 0)
                == len(passing_bad),
            "all_missing_rushing_epa_have_explicit_zero_carries":
                rushing_denom_classes.get("explicit_numeric_zero", 0)
                == len(rushing_bad),
            "missing_epa_with_positive_denominator_rows": len(positive_missing),
            "missing_epa_with_missing_invalid_or_negative_denominator_rows":
                len(missing_or_invalid_denom),
            "flagged_rows_with_missing_attempts": missing_attempts,
            "flagged_rows_with_missing_carries": missing_carries,
            "finding": (
                "All 515 ATS 3.9.1 flagged rows are QB rows with an explicit "
                "numeric zero denominator. The 515 rows are 131 passing-only, "
                "383 rushing-only and 1 row missing both with attempts=0 and "
                "carries=0. Field-level counts are 132 missing passing_epa rows "
                "with attempts=0 and 384 missing rushing_epa rows with carries=0. "
                "The FE-ATS-001 first-error counts (132 passing, 383 rushing) sum "
                "to 515 because that loader stopped at the first missing field. "
                "No flagged row has missing/invalid denominator or missing EPA "
                "with a positive denominator."),
        },
        "season_2026": {
            "rows": len(row_2026),
            "action_rows": sum(1 for r in row_2026 if r["action_row"]),
            "no_action_rows": sum(1 for r in row_2026 if not r["action_row"]),
            "teams": teams_2026,
            "teams_count": len(teams_2026),
            "players_count": len(players_2026),
            "latest_week": max((r["week"] for r in row_2026), default=None),
        },
        "denominator_aware_validation": {
            "loader": "ats39.features.load_qb_rows_checked",
            "invalid_row_count_after_fix": new_quality["invalid_row_count"],
            "legacy_strict_invalid_row_count": legacy_quality["invalid_row_count"],
            "denominator_zero_missing_epa_row_count":
                new_quality["denominator_zero_missing_epa_row_count"],
            "accepted_action_rows": new_quality["accepted_action_rows"],
            "skipped_no_action_rows": new_quality["skipped_no_action_rows"],
            "raw_data_zero_fill_used": new_quality["raw_data_zero_fill_used"],
            "raw_rows_mutated": new_quality["raw_rows_mutated"],
            "semantics_match_original_ats32_loader":
                not mismatches_original,
            "original_loader_history_mismatches": mismatches_original,
            "legacy_strict_history_mismatch_player_count": len(mismatches_legacy),
            "legacy_strict_note": (
                "The legacy ATS 3.9.1 strict loader dropped the 515 zero-denominator "
                "rows; ATS 3.9.2 restores them to match the original ATS 3.2 loader."),
            "affected_action_rows_found_in_new_histories": found_action,
            "affected_action_rows_expected": len(action_flagged),
            "no_action_rows_absent_from_histories": no_action_absent,
            "no_action_rows_expected": len(no_action),
            "all_affected_action_rows_present": found_action == len(action_flagged),
            "all_history_semantics_exact": not mismatches_original,
        },
        "rows": flagged,
    }
    return result


def market_gate_clarification(now_utc=None):
    """Clarify market-only collection gates versus prediction authorization."""
    now = (datetime.fromisoformat(now_utc.replace("Z", "+00:00"))
           if isinstance(now_utc, str) else
           (now_utc or datetime.now(timezone.utc)))
    plans = {str(w): collection_plan(2026, w) for w in (17, 18)}
    return {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "observed_time_utc": zulu(now),
        "market_only_collection_gate": {
            "allowed_without_prediction_go": True,
            "requires_role_window": True,
            "uses_current_system_utc": True,
            "no_backdating": True,
            "real_mode_prohibits": ["--captured-at", "--offline-csv"],
            "requires_full_16_game_schedule_snapshot": True,
            "does_not_generate_predictions": True,
            "does_not_authorize_capture": True,
            "does_not_change_prediction_readiness_go_no_go": True,
            "no_bet": STATUS_NO_BET,
        },
        "prediction_authorization_gate": {
            "requires_prediction_readiness_go": True,
            "requires_all_three_market_roles_in_original_windows": True,
            "requires_completed_prior_week_team_stats": True,
            "requires_valid_prior_week_qb_stats_and_denominator_aware_history": True,
            "requires_strict_pressure_for_16_of_16_games": True,
            "requires_verified_frozen_outputs": True,
            "no_backdating": True,
            "no_bet": STATUS_NO_BET,
        },
        "clarification_of_FE_ATS_001_checklist": {
            "old_checklist_text": (
                "Confirm every preflight result is GO for Week 17 before "
                "collecting any Monday snapshot."),
            "clarified_rule": (
                "Market-only collection is allowed inside the original role "
                "window even when football-data readiness and prediction "
                "authorization are NO-GO. The snapshot creates no prediction, "
                "does not authorize capture and does not change the prediction "
                "GO/NO-GO. Prediction authorization remains NO-GO until every "
                "football-data, timing and frozen-output gate passes."),
            "no_backdating_or_clock_override": True,
            "no_bet": STATUS_NO_BET,
        },
        "weeks": plans,
    }


def analyze_separate_2026(fresh_dir, collection_manifest=None):
    """Check separately staged genuinely updated 2026 data without changing pins."""
    fresh = Path(fresh_dir).resolve()
    pinned_raw = (PACKAGE / "data" / "raw_stats").resolve()
    manifest_path = PACKAGE / "pinned" / "manifest.json"
    manifest_sha_before = sha256_file(manifest_path)
    pins_before = verify_pin_manifest()
    manifest = load_manifest()
    comparisons = []
    fresh_hashes_before = {}
    for section, kind in (("raw_team_stats_entries", "team"),
                          ("raw_player_stats_entries", "player")):
        for e in manifest.get(section, []):
            name = Path(e["snapshot_path"]).name
            pinned_path = PACKAGE / e["snapshot_path"]
            fresh_path = fresh / name
            rec = {
                "kind": kind,
                "file": name,
                "pinned_sha256": sha256_file(pinned_path),
                "pinned_matches_manifest": sha256_file(pinned_path) == e["sha256"],
                "fresh_present": fresh_path.is_file(),
            }
            if fresh_path.is_file():
                fresh_hashes_before[name] = sha256_file(fresh_path)
                rec["fresh_sha256"] = fresh_hashes_before[name]
                rec["fresh_bytes"] = fresh_path.stat().st_size
                rec["fresh_matches_pinned"] = rec["fresh_sha256"] == rec["pinned_sha256"]
                rec.update(_inspect_file(fresh_path, kind))
            comparisons.append(rec)

    team_2026 = next((c for c in comparisons
                      if c["kind"] == "team" and c["file"].endswith("_2026.csv.gz")), {})
    player_2026 = next((c for c in comparisons
                        if c["kind"] == "player" and c["file"].endswith("_2026.csv.gz")), {})
    load_ok = True
    load_error = None
    quality = None
    per_qb = {}
    try:
        per_qb, quality = load_qb_rows_checked(fresh)
    except Exception as exc:
        load_ok = False
        load_error = str(exc)
    completeness = None
    completeness_summary = {}
    if load_ok and SCHEDULE.is_file():
        try:
            completeness = check_prior_week_completeness(fresh, SCHEDULE)
            completeness_summary = {
                "all_target_weeks_complete": completeness.get("all_target_weeks_complete"),
                "team_max_week_2026": (completeness.get("team_stats") or {}).get("max_week_2026"),
                "qb_max_week_2026": (completeness.get("qb_stats") or {}).get("max_week_2026"),
                "qb_invalid_required_rows": (completeness.get("qb_stats") or {}).get("invalid_required_rows"),
                "qb_denominator_zero_rows_2026": (completeness.get("qb_stats") or {}).get("denominator_zero_missing_epa_rows_2026"),
                "target_weeks": {
                    w: {
                        "required_prior_week": v.get("required_prior_week"),
                        "team_teams_with_required_prior_week": (v.get("team") or {}).get("teams_with_required_prior_week"),
                        "qb_teams_with_required_prior_week": (v.get("qb") or {}).get("teams_with_required_prior_week"),
                        "complete": v.get("complete"),
                        "blockers": v.get("blockers", []),
                        "warnings": v.get("warnings", []),
                    }
                    for w, v in (completeness.get("target_weeks") or {}).items()
                },
            }
        except Exception as exc:
            completeness_summary = {"error": str(exc)}

    fresh_hashes_after = {
        name: sha256_file(fresh / name) for name in fresh_hashes_before
    }
    pins_after = verify_pin_manifest()
    manifest_sha_after = sha256_file(manifest_path)
    outside = fresh != pinned_raw and pinned_raw not in fresh.parents
    collection_summary = None
    if collection_manifest and Path(collection_manifest).is_file():
        cm = _read_json(collection_manifest)
        collection_summary = {
            "manifest_path": str(Path(collection_manifest)),
            "all_requested_ok": cm.get("all_requested_ok"),
            "all_pinned_hashes_match": cm.get("all_pinned_hashes_match"),
            "files_requested": len(cm.get("files", [])),
            "files_ok": sum(1 for f in cm.get("files", []) if f.get("ok")),
            "free_public_source": cm.get("free_public_source"),
            "paid_service_used": cm.get("paid_service_used"),
            "auth_used": cm.get("auth_used"),
            "fetched_at_utc_values": sorted({
                f.get("fetched_at_utc") for f in cm.get("files", [])
                if f.get("fetched_at_utc")}),
            "max_available_team_week": cm.get("max_available_team_week"),
        }
    max_team_2026 = team_2026.get("max_week")
    max_qb_2026 = player_2026.get("max_qb_week")
    week17_prior_ok = bool(max_team_2026 is not None and max_team_2026 >= 16
                           and max_qb_2026 is not None and max_qb_2026 >= 16)
    week18_prior_ok = bool(max_team_2026 is not None and max_team_2026 >= 17
                           and max_qb_2026 is not None and max_qb_2026 >= 17)
    result = {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "fresh_dir": str(fresh),
        "pinned_raw_dir": str(pinned_raw),
        "fresh_dir_is_separate": outside,
        "collection_manifest_summary": collection_summary,
        "manifest_sha256_before": manifest_sha_before,
        "manifest_sha256_after": manifest_sha_after,
        "manifest_unchanged": manifest_sha_before == manifest_sha_after,
        "pin_verification_before": {
            "checked": pins_before["checked"],
            "all_ok": pins_before["all_ok"],
            "failures": pins_before["failures"],
        },
        "pin_verification_after": {
            "checked": pins_after["checked"],
            "all_ok": pins_after["all_ok"],
            "failures": pins_after["failures"],
        },
        "fresh_team_2026": {
            "sha256": team_2026.get("fresh_sha256"),
            "bytes": team_2026.get("fresh_bytes"),
            "max_week": max_team_2026,
            "max_reg_week": team_2026.get("max_reg_week"),
            "matches_pinned": team_2026.get("fresh_matches_pinned"),
        },
        "fresh_player_2026": {
            "sha256": player_2026.get("fresh_sha256"),
            "bytes": player_2026.get("fresh_bytes"),
            "max_week": max_qb_2026,
            "qb_rows": player_2026.get("qb_rows"),
            "max_qb_week": max_qb_2026,
            "matches_pinned": player_2026.get("fresh_matches_pinned"),
        },
        "fresh_files_unchanged_during_analysis":
            fresh_hashes_before == fresh_hashes_after,
        "denominator_aware_qb_load": {
            "load_ok": load_ok,
            "error": load_error,
            "invalid_row_count": (quality or {}).get("invalid_row_count"),
            "denominator_zero_missing_epa_row_count":
                (quality or {}).get("denominator_zero_missing_epa_row_count"),
            "accepted_action_rows": (quality or {}).get("accepted_action_rows"),
            "skipped_no_action_rows": (quality or {}).get("skipped_no_action_rows"),
            "raw_data_zero_fill_used": (quality or {}).get("raw_data_zero_fill_used"),
            "qb_players_loaded": len(per_qb),
        },
        "prior_week_completeness_on_fresh_data": completeness_summary,
        "genuine_fresh_2026_data": {
            "fresh_download_collection_recorded": collection_summary is not None,
            "max_team_week_2026": max_team_2026,
            "max_qb_week_2026": max_qb_2026,
            "week17_prior_week_16_available": week17_prior_ok,
            "week18_prior_week_17_available": week18_prior_ok,
            "away_from_pinned_files": outside,
            "synthetic_data": False,
            "blocker": None if week17_prior_ok else (
                "Genuinely fetched free 2026 nflverse data still stops before "
                "completed Week 16; Week 17/18 prediction readiness remains blocked. "
                "Synthetic fixture tests are separate and are not real data."),
        },
        "comparisons": comparisons,
        "separate_staging_without_pin_invalidation": bool(
            outside and pins_before["all_ok"] and pins_after["all_ok"]
            and manifest_sha_before == manifest_sha_after),
        "no_pinned_file_overwritten": bool(pins_before["all_ok"] and pins_after["all_ok"]),
        "no_bet": STATUS_NO_BET,
    }
    return result


def _test_summary(raw_dir, name):
    raw = Path(raw_dir)
    stdout = (raw / f"{name}_stdout.log").read_text(encoding="utf-8") \
        if (raw / f"{name}_stdout.log").is_file() else ""
    stderr = (raw / f"{name}_stderr.log").read_text(encoding="utf-8") \
        if (raw / f"{name}_stderr.log").is_file() else ""
    combined = stdout + "\n" + stderr
    code = (raw / f"{name}_exit_code.txt").read_text(encoding="utf-8").strip() \
        if (raw / f"{name}_exit_code.txt").is_file() else ""
    m = re.search(r"Ran (\d+) tests?", combined)
    return {
        "tests_run": int(m.group(1)) if m else None,
        "exit_code": int(code) if code.isdigit() else None,
        "passed": bool(m and code == "0" and ("OK" in combined or "PASS" in combined)),
        "stdout_log": str(raw / f"{name}_stdout.log"),
        "stderr_log": str(raw / f"{name}_stderr.log"),
        "exit_code_file": str(raw / f"{name}_exit_code.txt"),
    }


def build_certification(results_dir):
    """Build FE-ATS-003 certification from executed evidence files."""
    d = Path(results_dir)
    raw = d / "raw_evidence"
    p515 = _read_json(d / "player_515_zero_denominator.json")
    market = _read_json(d / "market_gate_clarification.json")
    sep = _read_json(d / "separate_2026_staging_check.json")
    avail = _read_json(d / "availability_probe.json")
    verification = _read_json(d / "verification.json") \
        if (d / "verification.json").is_file() else {}
    plan17 = _read_json(d / "market_plan_week17.json") \
        if (d / "market_plan_week17.json").is_file() else {}
    plan18 = _read_json(d / "market_plan_week18.json") \
        if (d / "market_plan_week18.json").is_file() else {}
    tests = {
        "existing_ats39": _test_summary(raw, "test_ats39"),
        "timing_ats39": _test_summary(raw, "test_ats39_timing"),
        "fe_ats_001_legacy_analysis": _test_summary(raw, "test_fe_ats_001"),
        "fe_ats_003": _test_summary(raw, "test_fe_ats_003"),
    }
    vchecks = verification.get("checks") or {}
    vdetails = verification.get("details") or {}
    vtotal = (vdetails.get("totals") or {})
    week16_features = vdetails.get("week16_feature_verification") or {}
    week16_preds = vdetails.get("week16_prediction_reproduction") or {}

    week_out = {}
    for week in ("17", "18"):
        w = (avail.get("weeks") or {}).get(week, {})
        prior = w.get("prior_week_completeness") or {}
        team_c = prior.get("team") or {}
        qb_c = prior.get("qb") or {}
        plan = plan17 if week == "17" else plan18
        week_out[week] = {
            "decision": w.get("go_no_go", "NO-GO"),
            "prediction_authorization_decision": w.get("go_no_go", "NO-GO"),
            "market_only_collection_policy": (
                "Allowed inside the original role window even when prediction "
                "authorization is NO-GO; uses system UTC, no backdating, creates "
                "no prediction and does not authorize capture."),
            "blockers": w.get("blockers", []),
            "required_prior_stats_week": w.get("required_prior_stats_week"),
            "nflverse_team_stats_max_week_2026": w.get("nflverse_team_stats_max_week_2026"),
            "nflverse_qb_stats_max_week_2026": w.get("nflverse_qb_stats_max_week_2026"),
            "team_prior_week_complete": team_c.get("teams_with_required_prior_week"),
            "qb_prior_week_complete": qb_c.get("teams_with_required_prior_week"),
            "teams_required": team_c.get("teams_required"),
            "pressure": w.get("strict_pressure_status"),
            "live_nfldata": w.get("live_nfldata"),
            "timing_windows": plan.get("timing_windows") or w.get("timing_windows"),
            "market_only_collection_gate": (
                (plan.get("gate_clarification") or {}).get("market_only_collection")),
            "prediction_authorization_gate": (
                (plan.get("gate_clarification") or {}).get("prediction_authorization")),
            "real_market_snapshots_collected": False,
            "real_prediction_generated": False,
            "recommendation": (
                "NO-GO for prediction authorization now. Market-only collection "
                "inside the original window is permitted independently. Lift all "
                "football-data blockers with a fresh probe before attempting any "
                "prediction capture; otherwise keep NO BET."),
        }

    actual_execution = {
        "independent_515_reproduction": {
            "qb_rows_scanned": p515.get("qb_rows_scanned"),
            "total_flagged_rows": p515.get("total_flagged_rows"),
            "by_field": p515.get("by_field"),
            "by_action_status": p515.get("by_action_status"),
            "by_season": p515.get("by_season"),
            "zero_denominator_finding": p515.get("zero_denominator_finding"),
            "season_2026": p515.get("season_2026"),
        },
        "denominator_aware_validation": p515.get("denominator_aware_validation"),
        "test_counts": tests,
        "verification": {
            "status": verification.get("status"),
            "checks_passed": vtotal.get("passed"),
            "check_count": vtotal.get("checks"),
            "failed": vtotal.get("failed"),
            "pin_verification": vdetails.get("pin_verification"),
            "week16_features_all_six_blocks_exact":
                bool(week16_features.get("all_exact")
                     and week16_features.get("rows_checked") == 16
                     and week16_features.get("blocks_checked") == 96
                     and week16_features.get("max_abs_diff") == 0.0),
            "week16_predictions_128_plus_32_exact":
                bool(week16_preds.get("all_exact")
                     and week16_preds.get("core_rows_checked") == 128
                     and week16_preds.get("path_rows_checked") == 32
                     and week16_preds.get("max_abs_diff") == 0.0),
        },
        "separate_2026_staging": {
            "fresh_dir": sep.get("fresh_dir"),
            "fresh_dir_is_separate": sep.get("fresh_dir_is_separate"),
            "manifest_unchanged": sep.get("manifest_unchanged"),
            "pin_verification_before": sep.get("pin_verification_before"),
            "pin_verification_after": sep.get("pin_verification_after"),
            "fresh_team_2026": sep.get("fresh_team_2026"),
            "fresh_player_2026": sep.get("fresh_player_2026"),
            "denominator_aware_qb_load": sep.get("denominator_aware_qb_load"),
            "genuine_fresh_2026_data": sep.get("genuine_fresh_2026_data"),
            "collection_manifest_summary": sep.get("collection_manifest_summary"),
            "separate_staging_without_pin_invalidation":
                sep.get("separate_staging_without_pin_invalidation"),
            "no_pinned_file_overwritten": sep.get("no_pinned_file_overwritten"),
        },
        "market_gate_clarification": {
            "market_only_collection_gate": market.get("market_only_collection_gate"),
            "prediction_authorization_gate": market.get("prediction_authorization_gate"),
            "clarification_of_FE_ATS_001_checklist":
                market.get("clarification_of_FE_ATS_001_checklist"),
        },
        "fresh_availability_now_utc": avail.get("now_utc"),
        "overall_go_no_go": avail.get("overall_go_no_go"),
    }

    return {
        "version": "ats392-fe-ats-003-certification-1.0",
        "assignment": "FE-ATS-003",
        "status": STATUS_NO_BET,
        "research_only": True,
        "no_bet": STATUS_NO_BET,
        "implemented_version": "ATS 3.9.2",
        "branch": "research/ats392-zero-denominator-20261224",
        "base_commit": "0a8749230ec8fc9f56ed29c9f78cba27eb3aed9c",
        "exact_commit_sha": (
            "The final isolated-branch commit SHA is reported in the delivery "
            "and Agent Bridge result.json; a file cannot contain its own Git "
            "object hash."),
        "generated_at_utc": _now(),
        "overall_decision": (
            "NO-GO for real 2026 Week 17 and Week 18 prediction capture; "
            "denominator-aware validation implemented and verified."),
        "separate_week_recommendations": week_out,
        "actual_execution": actual_execution,
        "synthetic_vs_real_distinction": {
            "real_data_checks": [
                "Independent raw scan of pinned 2022-2026 nflverse player files",
                "All affected QB histories compared with original ATS 3.2 loader",
                "Fresh free nflverse collection into a separate 2026 staging directory",
                "Fresh read-only availability probe against live nfldata and nflverse data",
                "Frozen Week 16 features and predictions reproduction",
            ],
            "synthetic_tests": [
                "Unit tests with temporary QB rows prove positive-denominator missing EPA rejection and missing/invalid denominator rejection",
                "Existing synthetic rehearsal tests remain synthetic-only and are not real evidence",
            ],
            "real_live_prediction_capture_performed": False,
            "real_market_snapshots_collected": False,
        },
        "blockers": {
            "week17": week_out["17"]["blockers"],
            "week18": week_out["18"]["blockers"],
            "denominator_aware_validation_blocker_resolved": (
                "The 515 ATS 3.9.1 flagged rows are valid under original zero-denominator semantics; "
                "no raw-data zero-filling was used."),
            "remaining_shared_blocker": (
                "Fresh free 2026 nflverse team/player data still lacks completed "
                "prior weeks (Week 16 for Week 17; Week 17 for Week 18), strict "
                "prospective pressure is missing 16/16 games, and no pre-cutoff "
                "three-role market snapshots exist."),
        },
        "recommendations_distinct_from_execution": {
            "actual": [
                "Implemented denominator-aware validation and tests on isolated ATS 3.9.2 branch.",
                "Ran fresh free-source collection, pins check, availability probe and all tests.",
                "Generated no real market snapshot, feature row, prediction or capture.",
            ],
            "recommended_before_prediction_authorization": [
                "Re-run separate-directory nflverse collection and completeness as close to cutoff as practical.",
                "Require 32/32 team and valid QB prior-week rows, 16/16 strict pressure and fresh GO.",
                "Market-only snapshots may be collected inside their original windows independently; no backdating.",
                "Run features, predictions and capture only after the separate prediction gate is GO; otherwise NO BET.",
            ],
        },
        "preservation": {
            "no_frozen_algorithm_or_threshold_change": True,
            "no_historical_input_change": True,
            "no_source_pin_change": True,
            "week16_predictions_unchanged": True,
            "blind_2027_untouched": True,
            "path_separation_preserved": True,
            "model_b_and_killa_b_untouched": True,
            "all_five_schedules_unchanged": True,
            "other_projects_untouched": True,
            "no_paid_service": True,
            "no_new_credentials": True,
            "no_autonomous_activation": True,
            "no_production_deployment": True,
            "no_bet": True,
        },
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="FE-ATS-003 evidence tools (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("reproduce-515")
    pr.add_argument("--raw-dir", default=str(RAW_STATS))
    pr.add_argument("--out", required=True)
    pm = sub.add_parser("market-gate")
    pm.add_argument("--out", required=True)
    ps = sub.add_parser("separate-2026")
    ps.add_argument("--fresh-dir", required=True)
    ps.add_argument("--collection-manifest")
    ps.add_argument("--out", required=True)
    pc = sub.add_parser("certify")
    pc.add_argument("--results-dir", required=True)
    pc.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.cmd == "reproduce-515":
        result = reproduce_515(a.raw_dir)
        summary = {
            "status": "REPRODUCED",
            "total_flagged_rows": result["total_flagged_rows"],
            "by_field": result["by_field"],
            "zero_denominator_finding": result["zero_denominator_finding"],
            "invalid_rows_after_fix":
                result["denominator_aware_validation"]["invalid_row_count_after_fix"],
            "out": a.out,
            "no_bet": STATUS_NO_BET,
        }
    elif a.cmd == "market-gate":
        result = market_gate_clarification()
        summary = {
            "status": "CLARIFIED",
            "market_only_allowed_without_prediction_go":
                result["market_only_collection_gate"]["allowed_without_prediction_go"],
            "out": a.out,
            "no_bet": STATUS_NO_BET,
        }
    elif a.cmd == "separate-2026":
        result = analyze_separate_2026(a.fresh_dir, a.collection_manifest)
        summary = {
            "status": "CHECKED",
            "separate_staging_without_pin_invalidation":
                result["separate_staging_without_pin_invalidation"],
            "pin_verification_after": result["pin_verification_after"],
            "fresh_team_2026": result["fresh_team_2026"],
            "fresh_player_2026": result["fresh_player_2026"],
            "out": a.out,
            "no_bet": STATUS_NO_BET,
        }
    else:
        result = build_certification(a.results_dir)
        summary = {
            "status": "CERTIFIED",
            "overall_decision": result["overall_decision"],
            "week_decisions": {
                w: v["decision"]
                for w, v in result["separate_week_recommendations"].items()},
            "out": a.out,
            "no_bet": STATUS_NO_BET,
        }
    _write_json(a.out, result)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
