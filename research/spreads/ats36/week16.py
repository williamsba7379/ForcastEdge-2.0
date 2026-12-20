"""ATS 3.6 Week 16 readiness, execution package and isolated Week 15 refresh."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ats34.protocol import EVIDENCE_CLASSES, parse_utc, zulu
from ats35 import week16 as w35
from ats36 import binding, schedule as s36
from ats36 import protocol as p36

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
DEFAULT_REFRESH_DIR = ROOT / "isolated_inputs"


def window_info(now_utc=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    open_dt = parse_utc(p36.WINDOW_OPEN_UTC)
    cutoff_dt = parse_utc(p36.CUTOFF_UTC)
    target_dt = parse_utc(p36.TARGET_COMPLETION_UTC)
    if now < open_dt:
        state = "NOT_OPEN"
    elif now >= cutoff_dt:
        state = "PASSED_DEADLINE"
    else:
        state = "OPEN"
    if now < target_dt:
        target_state = "BEFORE_TARGET"
    elif now < cutoff_dt:
        target_state = "TARGET_PASSED_REVIEW_REQUIRED"
    else:
        target_state = "PASSED_DEADLINE"
    return dict(
        official_window_open_et=p36.WINDOW_OPEN_ET,
        official_cutoff_et=p36.CUTOFF_ET,
        official_target_completion_et=p36.TARGET_COMPLETION_ET,
        official_window_open_utc=p36.WINDOW_OPEN_UTC,
        official_cutoff_utc=p36.CUTOFF_UTC,
        target_completion_utc=p36.TARGET_COMPLETION_UTC,
        window_state=state,
        window_open=bool(open_dt <= now < cutoff_dt),
        target_state=target_state,
        seconds_to_open=int((open_dt - now).total_seconds()),
        seconds_to_cutoff=int((cutoff_dt - now).total_seconds()),
        seconds_to_target=int((target_dt - now).total_seconds()),
        target_met=bool(now < target_dt) if state == "OPEN" else False,
        deadline_extension_allowed=False,
        retrospective_lock_allowed=False,
        first_kickoff_utc=p36.FIRST_KICKOFF_UTC,
        last_kickoff_utc=p36.LAST_KICKOFF_UTC,
        earliest_score_capture_utc=p36.EARLIEST_SCORE_CAPTURE_UTC,
    )


def build_execution_package(base, coverage, now, ready):
    """Prepare the five-model Week 16 research execution package."""
    models = []
    versions = {m["model"]: m for m in binding.model_versions()}
    for name in p36.RESEARCH_MODELS:
        info = p36.MODEL_SPECS[name]
        v = versions[name]
        model = dict(
            model=name,
            spec=list(info["spec"]),
            required_feature_blocks=list(info["required_feature_blocks"]),
            role=info["role"],
            locked_version=info["version"],
            source_files=v["source_files"],
            protocol_file=v.get("protocol_file"),
            protocol_sha256=v.get("protocol_sha256"),
            in_locked_ats34_archive_rows=(name in p36.SECONDARY_MODELS),
            path_research_shadow=(name == p36.PATH_MODEL),
            modes=list(p36.MODES),
            target_game_count=16,
            expected_prediction_rows=32,
        )
        models.append(model)
    week16_ids = base["week16_game_ids"]
    package = dict(
        version="ats36-week16-execution-package-1.0",
        status=("READY_TO_EXECUTE" if ready else
                "PREPARED_NOT_EXECUTED_PRE_WINDOW"),
        prepared_at_utc=zulu(now),
        no_bet=p36.NO_BET,
        research_only=True,
        no_real_lock_created=True,
        no_2027_rows=True,
        preserve_primary_2027_protocol=True,
        path_shadow_note=("Path is required in the Week 16 research execution "
                          "package as a separate research shadow. It is not added "
                          "to the locked ATS 3.4 archive model set or grading; the "
                          "original 2027 validation protocol is preserved and not evaluated."),
        secondary_archive_models=list(p36.SECONDARY_MODELS),
        research_models=list(p36.RESEARCH_MODELS),
        modes=list(p36.MODES),
        models=models,
        target_games=dict(
            season=p36.SEASON, week=p36.WEEK, game_count=16,
            game_ids=week16_ids,
            first_kickoff_utc=base["window"]["first_kickoff_utc"],
            last_kickoff_utc=base["window"]["last_kickoff_utc"],
        ),
        expected_archive_predictions=128,
        expected_path_shadow_predictions=32,
        expected_total_research_predictions=160,
        required_feature_blocks_by_model={m["model"]: m["required_feature_blocks"]
                                          for m in models},
        evidence_requirements=dict(
            evidence_classes=sorted(EVIDENCE_CLASSES),
            source_count=len(base["evidence"]["sources"]),
            source_ids=[s["source_id"] for s in base["evidence"]["sources"]],
            capture_window_open_utc=p36.WINDOW_OPEN_UTC,
            hard_cutoff_utc=p36.CUTOFF_UTC,
            target_completion_utc=p36.TARGET_COMPLETION_UTC,
            all_evidence_strictly_before_lock=True,
            all_evidence_strictly_before_cutoff=True,
            no_incomplete_or_ineligible_evidence=True,
        ),
        custody_requirements=dict(
            binding_version=p36.BINDING_VERSION,
            bundle_version=p36.BUNDLE_VERSION,
            path_shadow_version=p36.PATH_SHADOW_VERSION,
            binding_components=[
                "lock_sha256", "evidence_manifest_sha256 and manifest summary",
                "model_versions and model_versions_sha256",
                "game_ids, game_count and game_ids_sha256",
                "market_snapshot and market_snapshot_sha256",
                "feature_snapshot_sha256", "schedule_sha256",
                "path_shadow_sha256",
            ],
            minimum_authorities=p36.MIN_TSA_AUTHORITIES,
            minimum_operators=p36.MIN_TSA_OPERATORS,
            pinned_authorities=["freetsa", "digicert", "sectigo", "globalsign"],
            fallback_required=True,
            atomic_reservation_required=True,
            first_lock_immutable=True,
            independent_timestamp_proof_only=True,
            independent_human_evidence_review=False,
            human_evidence_review_status="NOT_PERFORMED",
        ),
        schedule=dict(
            week16_verified=coverage["week16"]["verified_against_schedule"],
            week16_game_ids=coverage["week16"]["game_ids"],
            weeks17_18_isolated_coverage_prepared=True,
            week17_game_count=coverage["week17"]["game_count"],
            week18_game_count=coverage["week18"]["game_count"],
            production_schedule_modified=False,
        ),
        execution_steps=[
            "Wait for official window opening 2026-12-21 11:30 PM Eastern (2026-12-22T04:30:00Z).",
            "Capture all 8 free evidence sources inside the window with cutoff 2026-12-23T16:00:00Z; verify chain.",
            "Refresh isolated Week 15 results only from verified completed games; do not modify locked benchmarks.",
            "Require Week 15 complete (16/16), 16 verified Week 16 game IDs, all six evidence classes in-window and store-verified.",
            "Build reviewed feature rows for core, movement, path, disruption, agreement and trenches; generate 128 secondary predictions and 32 Path research-shadow predictions.",
            "Build mandatory evidence manifest, Path shadow file and lock payload; compute complete ATS 3.6 binding.",
            "Create atomic first-lock reservation before timestamp network calls; duplicate or conflicting digest must be refused.",
            "Issue RFC 3161 receipts to pinned authorities with retries and fallback; require at least two independently operated verified TSAs strictly before cutoff.",
            "Write first immutable lock, Path shadow and receipt bundle; verify archive and complete binding independently.",
            f"Target completion {p36.TARGET_COMPLETION_UTC} (Dec 23 10:30 AM Eastern); hard cutoff {p36.CUTOFF_UTC} is never extended.",
            f"Capture final scores no earlier than {p36.EARLIEST_SCORE_CAPTURE_UTC}, then grade with locked ATS 3.4 grade and verify.",
        ],
        blockers=list(base["blockers"]),
        ready_for_execution=ready,
    )
    return package


def prepare_week16(store_root, now_utc=None, schedule_path=None, refresh_dir=None,
                   coverage_path=None, package_path=None, readiness_path=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    base = w35.prepare_week16(store_root, out_path=None, now_utc=zulu(now))
    coverage = s36.schedule_coverage(store_root, schedule_path=schedule_path,
                                     out_path=coverage_path)
    win = window_info(zulu(now))
    base_window = dict(base["window"])
    base_window.update(dict(
        official_window_open_et=p36.WINDOW_OPEN_ET,
        official_cutoff_et=p36.CUTOFF_ET,
        official_target_completion_et=p36.TARGET_COMPLETION_ET,
        target_completion_utc=p36.TARGET_COMPLETION_UTC,
    ))
    blockers = list(base["blockers"])
    if win["window_state"] == "NOT_OPEN" and not any(
            "before the Week 16 evidence window" in b for b in blockers):
        blockers.insert(0, "Official window is not open until " + p36.WINDOW_OPEN_UTC)
    if win["window_state"] == "PASSED_DEADLINE":
        blockers.append("Official hard cutoff 2026-12-23T16:00:00Z has passed; no lock may be created.")
    if win["target_state"] == "TARGET_PASSED_REVIEW_REQUIRED":
        blockers.append(
            "Target completion 2026-12-23T15:30:00Z (10:30 AM Eastern) passed; "
            "review required and hard cutoff remains 2026-12-23T16:00:00Z.")
    if coverage["schedule_snapshot_missing_weeks"]:
        blockers.append(
            "Production schedule snapshot has weeks " +
            str(coverage["schedule_snapshot_weeks_present"]) +
            "; Weeks 17-18 isolated coverage is prepared but production snapshot is not modified.")
    ready = bool(base["ready_for_real_lock"] and win["window_state"] == "OPEN" and
                 coverage["week16"]["verified_against_schedule"] and
                 coverage["week16"]["game_count"] == 16 and
                 base["evidence"]["missing_classes"] == [])
    refresh_summary = None
    if refresh_dir is not None:
        ref = w35.refresh_inputs(store_root, out_dir=refresh_dir, now_utc=zulu(now),
                                 schedule_path=schedule_path)
        refresh_summary = dict(
            output_dir=str(refresh_dir),
            refreshed_completed_week15_count=ref["refreshed_completed_week15_count"],
            refreshed_completed_week15_games=[r["game"] for r in
                                              ref["refreshed_completed_week15_rows"]],
            week15_pending_games=ref["week15_pending_game_ids"],
            no_2027_rows=ref["no_2027_rows"],
            locked_files_unchanged=ref["locked_files_unchanged"],
            locked_inputs_max_week=ref["locked_inputs_max_week"],
            locked_features_max_week=ref["locked_features_max_week"],
            locked_features33_max_week=ref["locked_features33_max_week"],
            store_head_sha256=ref["store_head_sha256"],
            no_real_lock_created=ref["no_real_lock_created"],
            note=("Only verified completed Week 15 games were appended to an "
                  "isolated copy; locked historical benchmarks are unchanged."),
        )
    package = build_execution_package(base, coverage, now, ready)
    package["blockers"] = blockers
    out = dict(base)
    out.update(dict(
        version="ats36-week16-readiness-1.0",
        generated_at_utc=zulu(now),
        status=("READY_TO_PREPARE_LOCK" if ready else "NOT_READY_PRE_WINDOW"),
        ready_for_real_lock=ready,
        no_bet=p36.NO_BET,
        no_real_lock_created=True,
        no_2027_rows=True,
        window=base_window,
        window_schedule=win,
        window_state=win["window_state"],
        target_state=win["target_state"],
        schedule_coverage=dict(
            version=coverage["version"],
            week16_game_count=coverage["week16"]["game_count"],
            week16_verified=coverage["week16"]["verified_against_schedule"],
            week16_game_ids=coverage["week16"]["game_ids"],
            week17_game_count=coverage["week17"]["game_count"],
            week18_game_count=coverage["week18"]["game_count"],
            week17_game_ids=coverage["week17"]["game_ids"],
            week18_game_ids=coverage["week18"]["game_ids"],
            total_games=coverage["total_games"],
            schedule_snapshot_weeks_present=coverage["schedule_snapshot_weeks_present"],
            schedule_snapshot_missing_weeks=coverage["schedule_snapshot_missing_weeks"],
            isolated_week17_18_prepared=True,
            production_schedule_modified=False,
        ),
        execution_package=package,
        refresh=refresh_summary,
        blockers=blockers,
        note=("ATS 3.6 readiness only. No real Week 16 lock exists. The official "
              "window opens 2026-12-21 11:30 PM Eastern (2026-12-22T04:30:00Z), "
              "target completion is 2026-12-23 10:30 AM Eastern "
              "(2026-12-23T15:30:00Z), and hard cutoff is 2026-12-23 11:00 AM Eastern "
              "(2026-12-23T16:00:00Z). Pre-window evidence is not lock eligible."),
    ))
    if package_path:
        Path(package_path).write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
    if readiness_path:
        Path(readiness_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.6 Week 16 readiness (research only, NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("prepare")
    pr.add_argument("--store", required=True)
    pr.add_argument("--now")
    pr.add_argument("--schedule")
    pr.add_argument("--refresh-dir")
    pr.add_argument("--coverage-out")
    pr.add_argument("--package-out")
    pr.add_argument("--out")
    cp = sub.add_parser("coverage")
    cp.add_argument("--store", required=True)
    cp.add_argument("--schedule")
    cp.add_argument("--out")
    a = p.parse_args()
    if a.cmd == "coverage":
        result = s36.schedule_coverage(a.store, schedule_path=a.schedule, out_path=a.out)
    else:
        result = prepare_week16(
            a.store, now_utc=a.now, schedule_path=a.schedule,
            refresh_dir=a.refresh_dir, coverage_path=a.coverage_out,
            package_path=a.package_out, readiness_path=a.out)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
