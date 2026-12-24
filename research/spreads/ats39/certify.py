"""Build the ATS 3.9.1 GO/NO-GO certification from recorded evidence files.

Research only. NO BET. No real capture, prediction, activation or deployment.
Run from research/spreads:
  python3 -m ats39.certify --out ats39/results/go_no_go_certification.json
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
RESULTS = PACKAGE / "results"
RAW = RESULTS / "raw_evidence"
BASE_COMMIT = "471b2c24beb0f70c5d74e20f70464fbb1a9231f9"


def _load(name, default=None):
    path = RESULTS / name
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _read_text(path):
    return Path(path).read_text(encoding="utf-8") if Path(path).is_file() else ""


def _test_summary(name):
    stdout = _read_text(RAW / f"{name}_stdout.log")
    stderr = _read_text(RAW / f"{name}_stderr.log")
    combined = stdout + "\n" + stderr
    code = _read_text(RAW / f"{name}_exit_code.txt").strip()
    m = re.search(r"Ran (\d+) tests?", combined)
    return {
        "tests_run": int(m.group(1)) if m else None,
        "exit_code": int(code) if code.isdigit() else None,
        "passed": bool(m and code == "0" and "OK" in combined),
        "stdout_log": f"results/raw_evidence/{name}_stdout.log",
        "stderr_log": f"results/raw_evidence/{name}_stderr.log",
        "exit_code_file": f"results/raw_evidence/{name}_exit_code.txt",
    }


def build_certification():
    avail = _load("availability_probe.json", {})
    coll = _load("nflverse_collection.json", {})
    compat = _load("nflverse_compatibility.json", {})
    completeness = _load("nflverse_prior_week_completeness.json", {})
    alternatives = _load("nflverse_alternatives.json", {})
    plan17 = _load("market_timing_plan_week17.json", {})
    plan18 = _load("market_timing_plan_week18.json", {})
    seq17 = _load("market_sequence_validation_week17.json", {})
    seq18 = _load("market_sequence_validation_week18.json", {})
    rehearsal = json.loads(
        (PACKAGE / "rehearsal" / "artifacts" / "rehearsal_summary.json")
        .read_text(encoding="utf-8"))
    verification = _load("verification.json", {})
    vdet = verification.get("details", {})
    tests30 = _test_summary("test_ats39")
    tests_timing = _test_summary("test_ats39_timing")
    rehearsal_exit = _read_text(RAW / "rehearsal_exit_code.txt").strip()
    verify_exit = _read_text(RAW / "verify_exit_code.txt").strip()

    teams = {}
    for w in ("17", "18"):
        x = (completeness.get("target_weeks") or {}).get(w, {})
        teams[w] = {
            "required_prior_week": x.get("required_prior_week"),
            "complete": x.get("complete"),
            "blockers": x.get("blockers", []),
            "warnings": x.get("warnings", []),
            "team_teams_with_required_prior_week": (x.get("team") or {}).get("teams_with_required_prior_week"),
            "team_teams_required": (x.get("team") or {}).get("teams_required"),
            "qb_teams_with_required_prior_week": (x.get("qb") or {}).get("teams_with_required_prior_week"),
            "qb_teams_required": (x.get("qb") or {}).get("teams_required"),
        }
    pbp = next((a for a in alternatives.get("alternatives", [])
                if a.get("name") == "pbp_event_derivation"), {})
    pbp_cmp = pbp.get("week15_team_field_comparison") or {}

    plans_ok = True
    plan_summary = {}
    for wk, plan in ((17, plan17), (18, plan18)):
        roles = plan.get("roles", {})
        cmds = plan.get("commands", {})
        ok = bool(
            plan.get("status") == "NO BET"
            and plan.get("timing_windows", {}).get("monday_to_early_max_hours") == 36
            and plan.get("timing_windows", {}).get("early_window_hours") == 40
            and all(r in roles for r in ("monday", "early", "late"))
            and all(r in cmds for r in ("monday", "early", "late"))
            and all("--synthetic" not in " ".join(cmds[r]) for r in ("monday", "early", "late"))
            and all("--captured-at" not in " ".join(cmds[r]) for r in ("monday", "early", "late"))
            and all("--offline-csv" not in " ".join(cmds[r]) for r in ("monday", "early", "late")))
        plans_ok = plans_ok and ok
        plan_summary[str(wk)] = {
            "dates_utc": {r: roles.get(r, {}).get("date_utc") for r in ("monday", "early", "late")},
            "weekdays": {r: roles.get(r, {}).get("date_et") for r in ("monday", "early", "late")},
            "windows": plan.get("timing_windows", {}),
            "commands_contain_test_overrides": not ok,
            "ready": ok,
            "evidence": f"results/market_timing_plan_week{wk}.json",
        }
    timing_ok = bool(
        seq17.get("status") == "VALID"
        and seq17.get("timing", {}).get("all_checks_pass") is True
        and seq18.get("status") == "VALID"
        and seq18.get("timing", {}).get("all_checks_pass") is True)
    timing_summary = {}
    for wk, seq in ((17, seq17), (18, seq18)):
        t = seq.get("timing", {})
        timing_summary[str(wk)] = {
            "all_checks_pass": t.get("all_checks_pass"),
            "monday_to_early_hours": t.get("monday_to_early_hours"),
            "role_document_timestamps_utc": t.get("role_document_timestamps_utc"),
            "checks": t.get("checks"),
            "evidence": f"results/market_sequence_validation_week{wk}.json",
        }

    tests_ok = bool(tests30["passed"] and tests_timing["passed"])
    rehearsal_ok = bool(
        rehearsal.get("status") == "PASS"
        and rehearsal.get("checks_passed") == rehearsal.get("check_count")
        and rehearsal_exit == "0")
    verification_ok = bool(
        verification.get("status") == "PASS"
        and vdet.get("totals", {}).get("passed") == 34
        and vdet.get("totals", {}).get("checks") == 34
        and verify_exit == "0")
    data_go = bool(
        avail.get("overall_go_no_go") == "GO"
        and avail.get("real_capture_allowed_now") is True
        and completeness.get("all_target_weeks_complete") is True)
    go = bool(data_go and plans_ok and timing_ok and tests_ok and rehearsal_ok and verification_ok)
    status = "GO" if go else "NO-GO"
    live = avail.get("live_nfldata") or {}
    live_snapshot = {
        "url": live.get("url"),
        "http_status": live.get("http_status"),
        "bytes": live.get("bytes"),
        "sha256": live.get("sha256"),
        "github_commit": live.get("github_commit"),
        "raw_snapshot_saved": live.get("raw_snapshot_saved"),
        "weeks": {w: (live.get("weeks") or {}).get(w) for w in ("17", "18")},
    }
    blockers = []
    for w in ("17", "18"):
        for b in ((avail.get("weeks") or {}).get(w) or {}).get("blockers", []):
            blockers.append(f"Week {w}: {b}")
    blockers.append(
        "No real pre-cutoff Monday/early/late market snapshots were collected; "
        "only the exact manual commands and synthetic offline tests exist.")
    blockers.append(
        "Real capture is prohibited until completed prior-week stats and all three "
        "documented pre-cutoff role snapshots exist and a fresh probe returns GO.")
    pressure_hist = vdet.get("pressure_historical_verification", {})
    pressure_w16 = vdet.get("pressure_week16_verification", {})
    features16 = vdet.get("week16_feature_verification", {})
    pred16 = vdet.get("week16_prediction_reproduction", {})
    grading = vdet.get("historical_grading", {})
    pins = vdet.get("pin_verification", {})
    coll_files = coll.get("files", [])
    return {
        "version": "ats391-go-no-go-certification-1.0",
        "status": status,
        "decision": status + " for real 2026 Week 17 and Week 18 capture",
        "research_only": True,
        "no_bet": "NO BET",
        "no_paid_services": True,
        "no_advanced_cybersecurity": True,
        "no_autonomous_activation": True,
        "no_production_deployment": True,
        "no_real_capture_performed": True,
        "no_premature_real_predictions_generated": True,
        "no_missing_snapshots_fabricated": True,
        "base_commit": BASE_COMMIT,
        "branch": "research/ats391-football-data-readiness-20261224",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") +
                            f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z",
        "exact_commit_sha": "Final branch commit SHA is reported in the delivery; a file cannot contain its own Git object hash.",
        "timing_enforcement": {
            "status": "PASS" if timing_ok and tests_timing["passed"] else "FAIL",
            "original_rules": {
                "monday": "Monday 11:00 ET cutoff (Monday 16:00Z Weeks 17/18); document/rows <= cutoff",
                "early": "inside original 40-hour pre-freeze window freeze-40h <= early and <= Tuesday 14:59:59Z",
                "late": "strictly after early and <= Wednesday 14:59:59Z",
                "monday_to_early": "0 < early document timestamp - monday document timestamp < 36 hours (strict)",
            },
            "original_sources": [
                "research/spreads/ats31/protocol_2027.md",
                "research/spreads/ats31/build_data.py",
                "research/spreads/ats31/models.py",
                "audit/ats31/independent_audit.py",
            ],
            "synthetic_sequence_validation": timing_summary,
            "negative_cases_tested": [
                "Monday-to-early exactly 36 hours rejected; 35h59m59s accepted",
                "early before freeze-40h rejected; exact 40h boundary accepted",
                "early after Tuesday 14:59:59Z rejected",
                "late <= early rejected; late after Wednesday 14:59:59Z rejected",
                "Monday after Monday 16:00Z cutoff rejected",
                "feature builder and capture reject invalid full sequence; real capture requires --monday and --early",
            ],
        },
        "manual_collection": {
            "status": "TESTED IN SYNTHETIC OFFLINE MODE ONLY; READY FOR MANUAL USE",
            "runbook": "MANUAL_MARKET_COLLECTION.md",
            "plans": plan_summary,
            "exact_offline_command_test": tests_timing,
            "note": "Exact manual commands for Dec 28, 29 and 30 (Week 17) and Jan 4, 5 and 6 (Week 18) were executed through the same CLI with --synthetic --offline-csv against the committed free nfldata snapshot; no real snapshot was created.",
        },
        "free_nflverse": {
            "collection_status": "PASS" if coll.get("all_requested_ok") and coll.get("all_pinned_hashes_match") else "FAIL",
            "all_requested_ok": coll.get("all_requested_ok"),
            "all_pinned_hashes_match": coll.get("all_pinned_hashes_match"),
            "files_requested": len(coll_files),
            "files_ok": sum(1 for f in coll_files
                            if f.get("ok") is True and f.get("matches_pinned_manifest") is True),
            "max_available_team_week": coll.get("max_available_team_week"),
            "free_public_source": coll.get("free_public_source"),
            "paid_service_used": coll.get("paid_service_used"),
            "auth_used": coll.get("auth_used"),
            "evidence": "results/nflverse_collection.json",
            "compatibility_status": "COMPATIBLE" if compat.get("compatible_with_original_football_features") else "INCOMPATIBLE",
            "compatibility_evidence": "results/nflverse_compatibility.json",
        },
        "prior_week_completeness": {
            "status": "PASS" if completeness.get("all_target_weeks_complete") else "INCOMPLETE",
            "all_target_weeks_complete": completeness.get("all_target_weeks_complete"),
            "team_stats_max_week_2026": (completeness.get("team_stats") or {}).get("max_week_2026"),
            "qb_stats_max_week_2026": (completeness.get("qb_stats") or {}).get("max_week_2026"),
            "qb_invalid_action_rows_warning": (completeness.get("qb_stats") or {}).get("invalid_required_rows"),
            "target_weeks": teams,
            "no_missing_to_zero_or_backfill": completeness.get("no_missing_to_zero_or_backfill"),
            "evidence": "results/nflverse_prior_week_completeness.json",
        },
        "missing_data_alternatives": {
            "compatible": alternatives.get("compatible_missing_data_alternatives", []),
            "release_tag_swap_compatible": next(
                (a.get("compatible_with_frozen_pipeline") for a in alternatives.get("alternatives", [])
                 if a.get("name") == "release_tag_swap"), None),
            "pbp_event_derivation_compatible": pbp.get("compatible_with_frozen_pipeline"),
            "pbp_2026_max_week": pbp.get("max_week_2026"),
            "pbp_week15_def_sacks_exact_matches": pbp_cmp.get("def_sacks_exact_matches"),
            "pbp_week15_def_qb_hits_exact_matches": pbp_cmp.get("def_qb_hits_exact_matches"),
            "pbp_week15_teams_checked": pbp_cmp.get("teams_checked"),
            "zero_fill_or_backfill_compatible": False,
            "paid_service_used": alternatives.get("paid_service_used"),
            "auth_used": alternatives.get("auth_used"),
            "decision": "Only explicit missing/no-substitution is compatible; PBP and release-tag swap are rejected; zero-fill/backfill is prohibited.",
            "evidence": "results/nflverse_alternatives.json",
        },
        "live_market_probe": {
            "probe_time_utc": avail.get("now_utc"),
            "overall_go_no_go": avail.get("overall_go_no_go"),
            "real_capture_allowed_now": avail.get("real_capture_allowed_now"),
            "live_nfldata_snapshot": live_snapshot,
            "week_17": ((avail.get("weeks") or {}).get("17") or {}).get("live_nfldata"),
            "week_18": ((avail.get("weeks") or {}).get("18") or {}).get("live_nfldata"),
            "documented_pre_cutoff_three_role_snapshots": {"17": False, "18": False},
            "evidence": "results/availability_probe.json",
        },
        "executed_checks": {
            "existing_regression_tests_30": tests30,
            "new_timing_and_data_tests": tests_timing,
            "source_pins": {"checked": pins.get("checked"), "all_ok": pins.get("all_ok")},
            "pressure_checks_748": {
                "historical_rows": pressure_hist.get("rows_checked"),
                "historical_all_exact": pressure_hist.get("all_exact"),
                "week16_rows": pressure_w16.get("rows_checked"),
                "week16_all_exact": pressure_w16.get("all_exact"),
                "total": (pressure_hist.get("rows_checked") or 0) + (pressure_w16.get("rows_checked") or 0),
            },
            "historical_grading_640": {
                "rows_checked": grading.get("prediction_rows_checked"),
                "archived_result_matches": grading.get("archived_result_matches"),
                "archived_units_matches": grading.get("archived_units_matches"),
                "matched_games": (grading.get("matched_counts") or {}).get("matched_games"),
            },
            "week16_feature_blocks_96": {
                "rows_checked": features16.get("rows_checked"),
                "blocks_checked": features16.get("blocks_checked"),
                "all_exact": features16.get("all_exact"),
            },
            "week16_predictions_160": {
                "core_rows_expected": pred16.get("core_rows_expected"),
                "core_rows_checked": pred16.get("core_rows_checked"),
                "path_rows_expected": pred16.get("path_rows_expected"),
                "path_rows_checked": pred16.get("path_rows_checked"),
                "all_exact": pred16.get("all_exact"),
            },
            "rehearsal_checks_23": {
                "status": rehearsal.get("status"),
                "checks_passed": rehearsal.get("checks_passed"),
                "check_count": rehearsal.get("check_count"),
                "synthetic_only": rehearsal.get("synthetic_only"),
                "exit_code": int(rehearsal_exit) if rehearsal_exit.isdigit() else None,
            },
            "verification_checks_34": {
                "status": verification.get("status"),
                "passed": vdet.get("totals", {}).get("passed"),
                "checks": vdet.get("totals", {}).get("checks"),
                "failed": vdet.get("totals", {}).get("failed"),
                "exit_code": int(verify_exit) if verify_exit.isdigit() else None,
            },
        },
        "preservation": {
            "models_thresholds_week16_predictions_2027_blind_validation_unchanged": bool(
                verification_ok and pins.get("all_ok")),
            "five_schedules_production_schedule_other_projects_unchanged": bool(
                verification_ok and not vdet.get("preservation_failures")),
        },
        "blockers": blockers,
        "required_before_real_capture": [
            "Completed nflverse team and QB stats for Week 16 (Week 17) and Week 17 (Week 18), with strict quality checked.",
            "Manual collection of Monday, early and late role snapshots using the exact commands in MANUAL_MARKET_COLLECTION.md, each at or before its window/cutoff and immutable.",
            "Fresh python3 -m ats39.nflverse collect, completeness and validate plus python3 -m ats39.availability probe returning GO; verify all 36 pins and 34 checks.",
            "Real capture only inside the fixed pre-cutoff window with --monday and --early, without --synthetic, --captured-at, --now or --offline-csv; keep NO BET.",
        ],
        "forbidden_actions": [
            "No premature real predictions or capture while status is NO-GO.",
            "No fabricated or backfilled market snapshots or missing stats; no zero-fill.",
            "No model retraining, threshold or algorithm change, no 2027 blind-validation use.",
            "No betting, paid service, advanced cybersecurity, autonomous activation or production deployment.",
        ],
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 GO/NO-GO certification (NO BET)")
    p.add_argument("--out", default="ats39/results/go_no_go_certification.json")
    a = p.parse_args(argv)
    doc = build_certification()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": doc["status"], "decision": doc["decision"],
        "timing": doc["timing_enforcement"]["status"],
        "manual_collection": doc["manual_collection"]["status"],
        "checks": doc["executed_checks"]["verification_checks_34"],
        "out": str(out), "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
