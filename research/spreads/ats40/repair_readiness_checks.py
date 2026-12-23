"""ATS40-05 real Week 17-18 runbook and readiness gate checks."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from ats34 import grade as grade_mod
from ats36 import reservation
from ats38 import hardening as h38
from ats40 import package_fixture, readiness, rehearsals
from ats40 import protocol as p40
from ats40.timeparse import parse_utc, zulu

PACKAGE_DIR = Path(__file__).resolve().parent
CODE_REPO = str(PACKAGE_DIR.parents[2])
DEV_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"


def _expect(fn, *args, **kwargs):
    try:
        return {"rejected": False, "value": fn(*args, **kwargs), "error": None}
    except Exception as exc:
        return {"rejected": True, "value": None,
                "error": type(exc).__name__ + ": " + str(exc)}


def run_week_readiness_checks():
    checks = {}
    details = {}
    # Plans for both weeks include all required gates and exact timestamps.
    plans = {wk: readiness.execution_plan(2026, wk) for wk in (17, 18)}
    expected = {
        17: ("2026-12-29T04:30:00.000Z", "2026-12-30T16:00:00.000Z",
             "2027-01-05T01:15:00.000Z", "2027-01-05T04:30:00.000Z"),
        18: ("2027-01-05T04:30:00.000Z", "2027-01-06T16:00:00.000Z",
             "2027-01-10T18:00:00.000Z", "2027-01-10T21:15:00.000Z"),
    }
    stage_names = {s["name"] for s in plans[17]["stages"]}
    required_stages = {
        "prior_week_completion", "eligible_evidence_collection",
        "reservation", "custody_and_crypto", "publication", "verification",
        "grading",
    }
    for wk in (17, 18):
        t = plans[wk]["timeline_utc"]
        exp = expected[wk]
        checks[f"plan_week{wk}_exact_deadlines"] = bool(
            t["window_open_utc"] == exp[0] and t["cutoff_utc"] == exp[1] and
            t["last_kickoff_utc"] == exp[2] and
            t["earliest_score_capture_utc"] == exp[3])
        checks[f"plan_week{wk}_complete_gate_stages"] = bool(
            stage_names == required_stages and
            plans[wk]["premature_lock_created"] is False and
            plans[wk]["no_bet"] == p40.NO_BET)
    details["plans"] = plans

    # Eligible evidence boundaries for both weeks.
    for wk in (17, 18):
        cfg = p40.week_config(2026, wk)
        open_dt = parse_utc(cfg["window_open_utc"])
        cut_dt = parse_utc(cfg["cutoff_utc"])
        lock_dt = open_dt + (cut_dt - open_dt) / 2
        ok = _expect(readiness.validate_evidence_capture_eligibility,
                     2026, wk, zulu(open_dt), zulu(open_dt), zulu(lock_dt))
        before = _expect(readiness.validate_evidence_capture_eligibility,
                         2026, wk, zulu(open_dt - __import__("datetime").timedelta(seconds=1)),
                         zulu(open_dt), zulu(lock_dt))
        at_lock = _expect(readiness.validate_evidence_capture_eligibility,
                          2026, wk, zulu(open_dt), zulu(lock_dt), zulu(lock_dt))
        at_cutoff = _expect(readiness.validate_evidence_capture_eligibility,
                            2026, wk, zulu(open_dt), zulu(cut_dt), zulu(cut_dt))
        checks[f"week{wk}_eligible_evidence_open_accepted"] = bool(
            ok["rejected"] is False and ok["value"]["eligible"] is True)
        checks[f"week{wk}_pre_window_evidence_rejected"] = bool(
            before["rejected"] and "before" in (before["error"] or "").lower())
        checks[f"week{wk}_at_lock_evidence_rejected"] = bool(at_lock["rejected"])
        checks[f"week{wk}_at_cutoff_evidence_rejected"] = bool(at_cutoff["rejected"])
        details[f"week{wk}_evidence_boundaries"] = {
            "ok": ok["value"] if not ok["rejected"] else ok["error"],
            "before": before["error"], "at_lock": at_lock["error"],
            "at_cutoff": at_cutoff["error"],
        }

    # Runbook completeness.
    runbook = PACKAGE_DIR / "WEEK17_WEEK18_RUNBOOK.md"
    exists = runbook.is_file()
    text = runbook.read_text(encoding="utf-8").lower() if exists else ""
    tokens = [
        "eligible evidence", "prior-week completion", "deadline",
        "shared remote atomic", "custody", "publication", "verification",
        "grading", "recovery", "2026-12-29t04:30:00.000z",
        "2026-12-30t16:00:00.000z", "2027-01-05t04:30:00.000z",
        "2027-01-06t16:00:00.000z", "2027-01-10t21:15:00.000z",
        "no bet",
    ]
    missing = [t for t in tokens if t not in text]
    checks["runbook_exists_and_has_all_required_gates"] = bool(
        exists and not missing)
    details["runbook"] = {"path": str(runbook), "exists": exists,
                          "missing_tokens": missing}

    # Week 17 readiness without creating any file or premature lock.
    with tempfile.TemporaryDirectory(prefix="ats40_ready_") as td:
        base = Path(td)
        empty_root = base / "empty_archive"
        before_now = readiness.week_readiness_check(
            17, now_utc="2026-12-23T12:00:00.000Z", archive_root=empty_root)
        checks["week17_before_window_waiting_no_lock_created"] = bool(
            before_now["phase"] == "WAITING_FOR_PUBLICATION_WINDOW" and
            before_now["ready_to_publish_now"] is False and
            before_now["premature_lock_created"] is False and
            before_now["files_created"] == [] and
            not empty_root.exists())
        at_open = readiness.week_readiness_check(
            17, now_utc="2026-12-29T04:30:00.000Z", archive_root=empty_root)
        checks["week17_at_open_requires_prior_completion_no_lock"] = bool(
            at_open["phase"] == "PUBLICATION_WINDOW_OPEN" and
            at_open["ready_to_publish_now"] is False and
            at_open["prior_week"]["completed"] is False and
            not empty_root.exists())
        after_cut = readiness.week_readiness_check(
            17, now_utc="2026-12-30T16:00:00.000Z", archive_root=empty_root)
        checks["week17_at_cutoff_publication_closed"] = bool(
            after_cut["phase"] == "AWAITING_FINAL_SCORES" and
            after_cut["ready_to_publish_now"] is False)
        grading = readiness.week_readiness_check(
            17, now_utc="2027-01-05T04:30:00.000Z", archive_root=empty_root)
        checks["week17_at_grading_deadline_grading_phase"] = bool(
            grading["phase"] == "GRADING_WINDOW_OPEN" and
            grading["ready_to_publish_now"] is False)
        details["week17_readiness"] = {
            "before_window": {k: before_now[k] for k in (
                "phase", "ready_to_publish_now", "premature_lock_created",
                "files_created", "reasons")},
            "at_open": {k: at_open[k] for k in (
                "phase", "ready_to_publish_now", "prior_week", "reasons")},
            "after_cutoff_phase": after_cut["phase"],
            "grading_phase": grading["phase"],
        }

        # Prior-week completion gate: missing Week 17 grade blocks Week 18;
        # a real verified synthetic Week 17 grade passes and recomputes.
        info = package_fixture.build_synthetic_package(
            base / "package_w17", base / "roots_w17", 17,
            CODE_REPO, DEV_COMMIT)
        pkg = Path(info["package"])
        archive_root = pkg / "artifacts/archive"
        store_root = pkg / "artifacts/store"
        anchors_doc = json.loads(
            (pkg / "artifacts/anchors/anchors.json").read_text())
        anchors = {a["authority_id"]: a for a in anchors_doc["anchors"]}
        roots = info["root_overrides"]
        missing_grade = _expect(
            readiness.prior_week_completion_gate, archive_root, 2026, 18,
            anchors=anchors, root_pems=roots, evidence_store=store_root,
            allow_synthetic=True)
        checks["prior_week_missing_grade_blocks_week18"] = bool(
            missing_grade["rejected"] and
            "grade.json missing" in (missing_grade["error"] or ""))
        # Capture complete final scores at the fixed Week 17 grading deadline.
        deadline_s = p40.week_config(2026, 17)["earliest_score_capture_utc"]
        games = rehearsals._synthetic_week_games(17)
        scores = rehearsals._synthetic_scores(games)
        rec = rehearsals.capture_scores(
            store_root, 17, scores, parse_utc(deadline_s), "readiness_grade")
        lock_payload = json.loads(
            (archive_root / "2026/week-17/lock.json").read_text())
        lock_sha = info["lock_sha256"]
        graded = grade_mod.grade_archive(
            archive_root, 2026, 17, store_root, rec,
            graded_at_utc=zulu(parse_utc(deadline_s).replace(
                microsecond=0) + __import__("datetime").timedelta(minutes=5)),
            expected_lock_sha256=lock_sha)
        completed = _expect(
            readiness.prior_week_completion_gate, archive_root, 2026, 18,
            anchors=anchors, root_pems=roots, evidence_store=store_root,
            allow_synthetic=True)
        checks["prior_week_verified_grade_allows_next_publication"] = bool(
            completed["rejected"] is False and
            completed["value"]["prior_week_completed"] is True and
            completed["value"]["grade_recomputed_from_store"] is True and
            completed["value"]["grade_summary"]["path_rows"] == 0 and
            completed["value"]["grade_summary"]["results"] == 128)
        details["prior_week"] = {
            "missing_grade_error": missing_grade["error"],
            "grade_sha256": graded["grade_sha256"],
            "completed": (completed["value"] if not completed["rejected"]
                          else completed["error"]),
        }
    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-repair-week-readiness-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks), "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks, "details": details,
    }
