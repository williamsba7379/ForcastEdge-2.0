"""Real Week 17-18 execution readiness gates and plans (research only, NO BET).

This module prepares and checks the real operational sequence without creating
any lock, receipt, grade, bet or 2027 outcome. It checks eligible evidence
collection, prior-week completion, fixed deadlines, reservation requirements,
custody, publication, verification and grading gates.
"""
from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path

from ats34 import collector
from ats34 import grade as grade_mod
from ats34 import archive as a34_archive
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import protocol as p40
from ats40 import runtime
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu


class ReadinessError(ValueError):
    """Raised when Week 17-18 readiness checks fail closed."""


def _require(condition, message):
    if not condition:
        raise ReadinessError(str(message))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise ReadinessError(label + ": " + str(exc)) from exc


def _hex64(value):
    return h38.is_hex64(value)


def validate_evidence_capture_eligibility(season, week, requested_at_utc,
                                           retrieved_at_utc, locked_at_utc):
    """Require evidence requested/retrieved inside the eligible window."""
    try:
        cfg = p40.week_config(season, week)
    except ValueError as exc:
        raise ReadinessError(str(exc)) from exc
    open_dt = parse_utc(cfg["window_open_utc"])
    cut_dt = parse_utc(cfg["cutoff_utc"])
    req = _strict_parse(requested_at_utc, "requested_at_utc")
    ret = _strict_parse(retrieved_at_utc, "retrieved_at_utc")
    lock = _strict_parse(locked_at_utc, "locked_at_utc")
    _require(open_dt <= req, "evidence request is before the fixed week window opens")
    _require(req <= ret, "evidence retrieval precedes request")
    _require(lock < cut_dt, "locked_at_utc must be strictly before fixed cutoff")
    _require(lock >= open_dt, "locked_at_utc is before the fixed window opens")
    _require(ret < lock,
             "evidence must be retrieved strictly before lock time")
    _require(ret < cut_dt,
             "evidence must be retrieved strictly before hard cutoff")
    return {
        "version": "ats40-evidence-eligibility-1.0",
        "season": int(season), "week": int(week),
        "window_open_utc": zulu(open_dt),
        "requested_at_utc": zulu(req),
        "retrieved_at_utc": zulu(ret),
        "locked_at_utc": zulu(lock),
        "cutoff_utc": zulu(cut_dt),
        "eligible": True,
        "pre_window_evidence_rejected": True,
        "post_lock_evidence_rejected": True,
        "post_cutoff_evidence_rejected": True,
    }


def execution_plan(season, week):
    """Return the complete real Week 17 or Week 18 execution plan."""
    if week not in (17, 18):
        raise ReadinessError("real execution plan supports Week 17 and Week 18 only")
    try:
        cfg = p40.week_config(season, week)
    except ValueError as exc:
        raise ReadinessError(str(exc)) from exc
    open_dt = parse_utc(cfg["window_open_utc"])
    cut_dt = parse_utc(cfg["cutoff_utc"])
    last_dt = parse_utc(cfg["last_kickoff_utc"])
    deadline = parse_utc(cfg["earliest_score_capture_utc"])
    prior = week - 1
    return {
        "version": "ats40-real-week-execution-plan-1.0",
        "season": int(season), "week": int(week),
        "status": p40.NO_BET,
        "research_only": True,
        "no_2027_season_outcomes": True,
        "week_config": p40.week_deadlines(season, week),
        "timeline_utc": {
            "window_open_utc": zulu(open_dt),
            "target_completion_utc": cfg["target_completion_utc"],
            "cutoff_utc": zulu(cut_dt),
            "first_kickoff_utc": cfg["first_kickoff_utc"],
            "last_kickoff_utc": cfg["last_kickoff_utc"],
            "earliest_score_capture_utc": zulu(deadline),
        },
        "stages": [
            {
                "order": 1, "name": "prior_week_completion",
                "required_before_publication": True,
                "prior_week": prior,
                "gate": "Week " + str(prior) +
                        " lock verified with actual receipts and Week " + str(prior) +
                        " grade.json verified 16/16 before Week " + str(week) +
                        " immutable publication",
            },
            {
                "order": 2, "name": "eligible_evidence_collection",
                "earliest_request_utc": zulu(open_dt),
                "latest_retrieval_strictly_before_lock_utc": True,
                "must_retrieve_strictly_before_cutoff_utc": zulu(cut_dt),
                "all_required_sources_required": True,
                "missing_evidence_fails_closed_before_reservation": True,
            },
            {
                "order": 3, "name": "reservation",
                "official_requires_shared_remote_atomic_registry": True,
                "registry": "ats36.reservation.GitRefReservationRegistry",
                "local_registry_allowed": "synthetic_only",
                "duplicate_reservation_fails_closed": True,
            },
            {
                "order": 4, "name": "custody_and_crypto",
                "minimum_authorities": 2,
                "minimum_operators": 2,
                "actual_openssl_rfc3161_verification_required": True,
                "boolean_timestamp_proof_rejected": True,
                "identical_primary_and_path_pinned_checks": True,
                "pinned_fields": ["authority_id", "operator", "endpoint",
                                  "root_der_sha256"],
            },
            {
                "order": 5, "name": "publication",
                "target_completion_utc": cfg["target_completion_utc"],
                "hard_cutoff_utc": zulu(cut_dt),
                "trusted_time_rechecked_after_network_and_before_write": True,
                "actual_publication_time_recorded": True,
                "recovery_journal_required": True,
                "immutable_first_lock_no_overwrite": True,
            },
            {
                "order": 6, "name": "verification",
                "archive": "ats40.archive.verify_archive_root",
                "path_archive": "ats40.archive.verify_path_archive_root",
                "package": "ats40.verify_package (--season 2026 --week " +
                           str(week) + ")",
                "path_never_graded": True,
            },
            {
                "order": 7, "name": "grading",
                "last_kickoff_utc": cfg["last_kickoff_utc"],
                "completion_buffer_minutes": p40.DEFAULT_COMPLETION_BUFFER_MINUTES,
                "earliest_score_capture_utc": zulu(deadline),
                "requires_verified_16_of_16_final_scores": True,
                "premature_grading_rejected": True,
                "early_week_deadline_override_rejected": True,
                "path_rows_excluded_from_grading": True,
            },
        ],
        "no_bet": p40.NO_BET,
        "premature_lock_created": False,
    }


def _validate_grade_document(grade, *, season, week, expected_lock_sha):
    _require(isinstance(grade, dict), "prior-week grade document missing")
    validate_utc_fields(grade, "prior_grade")
    _require(grade.get("version") == grade_mod.VERSION,
             "prior-week grade version invalid")
    _require(grade.get("season") == int(season) and grade.get("week") == int(week),
             "prior-week grade season/week mismatch")
    _require(grade.get("lock_sha256") == expected_lock_sha,
             "prior-week grade lock digest does not match verified lock")
    _require(grade.get("status") == p40.NO_BET, "prior-week grade must be NO BET")
    _require(grade.get("no_2027") is True and
             grade.get("primary_validation_untouched") is True,
             "prior-week grade must preserve primary validation and no_2027")
    _require(grade.get("executable_odds_verified") is False and
             grade.get("clv") == "unavailable",
             "prior-week grade must preserve unavailable CLV/executable odds")
    cfg = p40.week_config(season, week)
    deadline = parse_utc(cfg["earliest_score_capture_utc"])
    _require(grade.get("completion_buffer_minutes", 0) >=
             p40.DEFAULT_COMPLETION_BUFFER_MINUTES,
             "prior-week grade completion buffer reduced")
    meta = grade.get("scores_meta") or {}
    _require(isinstance(meta, dict), "prior-week grade scores_meta missing")
    retrieved = _strict_parse(meta.get("retrieved_at_utc"),
                              "prior_grade.scores_meta.retrieved_at_utc")
    graded = _strict_parse(grade.get("graded_at_utc"), "prior_grade.graded_at_utc")
    _require(retrieved >= deadline,
             "prior-week final scores were captured before the week deadline")
    _require(graded >= retrieved,
             "prior-week grading time is before score capture")
    results = grade.get("results")
    _require(isinstance(results, list) and len(results) == 128,
             "prior-week grade must contain 128 result rows")
    models = {r.get("model") for r in results if isinstance(r, dict)}
    _require(models == set(p40.SECONDARY_MODELS),
             "prior-week grade model set mismatch")
    _require(p40.PATH_MODEL not in models,
             "prior-week grade must not contain Path rows")
    games = {r.get("game") for r in results if isinstance(r, dict)}
    _require(len(games) == 16,
             "prior-week grade must cover 16 games")
    metrics = grade.get("metrics")
    _require(isinstance(metrics, list) and len(metrics) == 8,
             "prior-week grade must contain 8 metric rows")
    try:
        runtime.reject_unauthorized_grading(grade, "prior_week_grade")
    except runtime.RuntimeGateError as exc:
        raise ReadinessError(str(exc)) from exc
    return {
        "graded_at_utc": zulu(graded),
        "scores_retrieved_at_utc": zulu(retrieved),
        "results": len(results),
        "metrics": len(metrics),
        "path_rows": 0,
        "no_bet": p40.NO_BET,
        "no_2027": True,
    }


def prior_week_completion_gate(archive_root, season, week, *, now_utc=None,
                               anchors=None, root_pems=None, evidence_store=None,
                               allow_synthetic=True):
    """Verify the prior week is fully locked, verified and graded before publication."""
    if isinstance(season, bool) or isinstance(week, bool):
        raise ReadinessError("season/week must be integers")
    season, week = int(season), int(week)
    try:
        p40.week_config(season, week)
    except ValueError as exc:
        raise ReadinessError(str(exc)) from exc
    if week == 16:
        return {
            "version": "ats40-prior-week-completion-1.0",
            "season": season, "week": week,
            "prior_week": None,
            "prior_week_required": False,
            "prior_week_completed": True,
            "note": "Week 16 has no prior ATS 4.0 week.",
        }
    prior = week - 1
    root = Path(archive_root)
    _require(root.is_dir(), "archive root missing for prior-week completion: " + str(root))
    if anchors is None:
        raise ReadinessError(
            "pinned anchors are required to verify prior-week completion")
    now_s = zulu(_strict_parse(now_utc, "now_utc")) if now_utc else None
    try:
        verified = archive40.verify_archive_root(
            root, anchors, season=season, week=prior,
            evidence_store=evidence_store, root_pems=root_pems,
            now_utc=now_s, allow_synthetic=allow_synthetic,
            require_reservation=True)
    except archive40.ArchiveVerificationError as exc:
        raise ReadinessError(
            f"prior Week {prior} lock/custody verification failed: " + str(exc)) from exc
    lock = verified.get("lock")
    _require(isinstance(lock, dict), "prior-week verified lock summary missing")
    lock_sha = lock.get("lock_sha256")
    _require(_hex64(lock_sha), "prior-week lock digest invalid")
    grade_path = root / str(season) / f"week-{prior:02d}" / "grade.json"
    if not grade_path.is_file():
        raise ReadinessError(
            f"prior Week {prior} is not completed: grade.json missing")
    try:
        grade = json.loads(grade_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReadinessError("prior-week grade unreadable: " + str(exc)) from exc
    grade_summary = _validate_grade_document(
        grade, season=season, week=prior, expected_lock_sha=lock_sha)
    recomputed = False
    if evidence_store is not None:
        record_sha = (grade.get("scores_meta") or {}).get("record_sha256")
        match = None
        for rec in collector.load_manifest(evidence_store):
            if rec.get("record_sha256") == record_sha:
                match = rec
                break
        _require(match is not None,
                 "prior-week score capture record is not in the collector store")
        try:
            recomputed = bool(grade_mod.verify_grade(
                root, season, prior, evidence_store, match))
        except ValueError as exc:
            raise ReadinessError(
                "prior-week grade recomputation failed: " + str(exc)) from exc
    return {
        "version": "ats40-prior-week-completion-1.0",
        "season": season, "week": week,
        "prior_week": prior,
        "prior_week_required": True,
        "prior_week_completed": True,
        "prior_week_lock_sha256": lock_sha,
        "grade_path": str(grade_path),
        "grade_summary": grade_summary,
        "grade_recomputed_from_store": recomputed,
        "human_evidence_review_implied": False,
        "no_bet": p40.NO_BET,
        "no_2027": True,
    }


def week_readiness_check(week, *, now_utc, archive_root=None,
                         anchors=None, root_pems=None, evidence_store=None,
                         allow_synthetic=True):
    """Report Week 17/18 readiness without creating any file or lock."""
    if week not in (17, 18):
        raise ReadinessError("readiness check supports Week 17 and Week 18 only")
    cfg = p40.week_config(2026, week)
    now = _strict_parse(now_utc, "now_utc")
    open_dt = parse_utc(cfg["window_open_utc"])
    cut_dt = parse_utc(cfg["cutoff_utc"])
    deadline = parse_utc(cfg["earliest_score_capture_utc"])
    if now < open_dt:
        phase = "WAITING_FOR_PUBLICATION_WINDOW"
    elif now < cut_dt:
        phase = "PUBLICATION_WINDOW_OPEN"
    elif now < deadline:
        phase = "AWAITING_FINAL_SCORES"
    else:
        phase = "GRADING_WINDOW_OPEN"
    lock_present = False
    grade_present = False
    if archive_root is not None:
        root = Path(archive_root)
        lock_present = (root / "2026" / f"week-{week:02d}" / "lock.json").is_file()
        grade_present = (root / "2026" / f"week-{week:02d}" / "grade.json").is_file()
    prior = {
        "required": True, "completed": False, "checked": False,
        "reason": "not evaluated without archive root and anchors",
    }
    if archive_root is not None and anchors is not None:
        try:
            pg = prior_week_completion_gate(
                archive_root, 2026, week, now_utc=zulu(now), anchors=anchors,
                root_pems=root_pems, evidence_store=evidence_store,
                allow_synthetic=allow_synthetic)
            prior = {"required": True, "completed": bool(pg["prior_week_completed"]),
                     "checked": True, "detail": pg}
        except (ReadinessError, ValueError) as exc:
            prior = {"required": True, "completed": False, "checked": True,
                     "reason": str(exc)}
    ready_now = (phase == "PUBLICATION_WINDOW_OPEN" and
                 prior.get("completed") is True and not lock_present)
    reasons = []
    if phase == "WAITING_FOR_PUBLICATION_WINDOW":
        reasons.append("fixed week window opens at " + cfg["window_open_utc"])
    elif phase == "PUBLICATION_WINDOW_OPEN":
        if not prior.get("completed"):
            reasons.append("prior-week completion gate not passed")
        if lock_present:
            reasons.append("lock already present; immutable and no overwrite allowed")
    elif phase == "AWAITING_FINAL_SCORES":
        reasons.append("publication cutoff passed; grading opens at " +
                       cfg["earliest_score_capture_utc"])
    else:
        reasons.append("grading window open; publication window closed")
    return {
        "version": "ats40-week-readiness-check-1.0",
        "season": 2026, "week": week,
        "checked_at_utc": zulu(now),
        "phase": phase,
        "ready_to_publish_now": ready_now,
        "reasons": reasons,
        "prior_week": prior,
        "lock_present": lock_present,
        "grade_present": grade_present,
        "premature_lock_created": False,
        "files_created": [],
        "plan": execution_plan(2026, week),
        "no_bet": p40.NO_BET,
        "no_2027_season_outcomes": True,
    }


def main():
    parser = argparse.ArgumentParser(
        description="ATS 4.0 real Week 17-18 readiness (research only, NO BET)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--week", type=int, required=True, choices=(17, 18))
    plan.add_argument("--out")
    check = sub.add_parser("check")
    check.add_argument("--week", type=int, required=True, choices=(17, 18))
    check.add_argument("--now", required=True)
    check.add_argument("--archive-root")
    check.add_argument("--anchors")
    check.add_argument("--store")
    check.add_argument("--out")
    args = parser.parse_args()
    if args.cmd == "plan":
        out = execution_plan(2026, args.week)
    else:
        anchors = None
        if args.anchors:
            from ats36 import custody
            anchors = custody.load_anchors(args.anchors)
        out = week_readiness_check(
            args.week, now_utc=args.now, archive_root=args.archive_root,
            anchors=anchors, evidence_store=args.store)
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
