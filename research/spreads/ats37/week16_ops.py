"""ATS 3.7 Week 16 operational input and runbook audit (research only, NO BET).

Verifies the fixed window, all 8 required free evidence sources and 6 evidence
classes, 16 verified game IDs and complete market snapshot fields, Week 15
completion state, Weeks 17-18 isolated coverage, five-model execution package,
and the exact live commands file. Pre-window captures are explicitly marked
ineligible for a real lock. This command never creates a real lock or reservation.
"""
import argparse
import json
import shlex
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ats34 import collector, evidence
from ats34.protocol import EVIDENCE_CLASSES, parse_utc, zulu
from ats36 import protocol as p36
from ats36 import week16 as w36
from ats37 import operational, protocol as p37

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
DEFAULT_COMMANDS = ROOT / "commands_week16.json"
DEFAULT_SCHEDULE = SPREADS.parent.parent / "data/nfl-schedule.json"
MODEL_MODULES = {
    "ats3": "ats3/models.py",
    "ats31": "ats31/models.py",
    "ats32": "ats32/models.py",
    "ats33": "ats33/models.py",
    "ats34": "ats34/models.py",
    "ats35": "ats35/tsa.py",
    "ats36": "ats36/lock.py",
    "ats37": "ats37/operational.py",
}


def _read_json(path):
    return json.loads(Path(path).read_text())


def _latest_evidence(store_root):
    records = collector.load_manifest(store_root)
    chain = collector.verify_chain(store_root)
    latest = {}
    for rec in records:
        latest[rec["source_id"]] = rec
    return latest, records, chain


def _check_commands(path):
    doc = _read_json(path)
    if doc.get("version") != "ats37-week16-commands-1.0":
        raise ValueError("invalid commands file version")
    setup = doc.get("setup_commands", [])
    stages = doc.get("stages", [])
    all_lines = list(setup)
    for st in stages:
        all_lines.extend(st.get("commands", []))
    checks = {}
    checks["commands_file_warning_no_bet"] = "NO BET" in doc.get("warning", "")
    checks["commands_setup_fixed_cutoff"] = any(
        "CUTOFF=2026-12-23T16:00:00.000Z" in x for x in setup)
    checks["commands_no_force"] = all("--force" not in x and " -f " not in x for x in all_lines)
    checks["commands_no_paid_or_production"] = all(
        not any(bad in x.lower() for bad in (
            "stripe", "oddsapi", "paid", "git push origin main", "deploy"))
        for x in all_lines)
    checks["commands_all_parse"] = True
    for line in all_lines:
        try:
            shlex.split(line)
        except ValueError:
            checks["commands_all_parse"] = False
    stage_names = [s.get("stage") for s in stages]
    checks["commands_stage_order"] = stage_names == [
        "0_prewindow_verify", "1_in_window_evidence", "2_manifest_build_binding",
        "3_reservation_tsa_publish", "4_verify", "5_scores_grade"]
    required_tokens = [
        "ats34.collector capture-all", "ats34.collector verify",
        "ats36.week16 prepare", "ats37.operational gate",
        "ats36.lock manifest", "ats37.week16_build build",
        "ats36.lock binding", "ats37.operational publish",
        "ats37.path_archive publish", "ats37.operational verify",
        "ats37.path_archive verify", "ats37.operational capture-scores",
        "ats37.operational grade", "ats36.lock verify-grade"]
    joined = "\n".join(all_lines)
    checks["commands_required_steps_present"] = all(
        token in joined for token in required_tokens)
    checks["commands_paths_under_scratch"] = all(
        ("../../../scratch/" in x or any(v in x for v in (
            "$STORE", "$WORK", "$ARCHIVE", "$PATH_ARCHIVE",
            "$REGISTRY", "$PATH_REGISTRY")) or
         x.startswith("PY=") or x.startswith("mkdir") or
         x.startswith("CUTOFF=") or x.startswith("LOCKED_AT=") or
         x.startswith("SCORES_RECORD=") or x.startswith("LOCK_SHA=") or
         x.startswith("GRADE_AT=") or "unittest discover" in x)
        for x in all_lines)
    checks["commands_module_files_exist"] = all(
        (SPREADS / rel).exists() for rel in MODEL_MODULES.values())
    checks["commands_deadlines_exact"] = (
        doc.get("warning", "").find(p37.WINDOW_OPEN_UTC) >= 0 and
        doc.get("warning", "").find(p37.CUTOFF_UTC) >= 0 and
        "2026-12-21 11:30 PM Eastern" in doc.get("warning", "") and
        "2026-12-23 11:00 AM Eastern" in doc.get("warning", ""))
    checks["commands_no_placeholder_tokens"] = all(
        "<" not in x for x in all_lines)
    checks["commands_all_checks_pass"] = all(checks.values())
    return dict(
        path=str(path), version=doc.get("version"), stage_count=len(stages),
        command_count=len(all_lines),
        setup_commands=setup, stages=doc.get("stages", []),
        checks=checks, all_checks_passed=all(checks.values()))


def audit_week16_operational(store_root, now_utc=None, commands_path=None,
                             out_path=None, work_dir=None,
                             schedule_path=None):
    now = parse_utc(now_utc) if now_utc else datetime.now(timezone.utc)
    store_root = Path(store_root)
    checks = {}
    latest, all_records, chain = _latest_evidence(store_root)
    checks["collector_chain_verified"] = bool(chain.get("head_sha256"))
    checks["all_eight_sources_present"] = set(latest) >= set(collector.DEFAULT_CAPTURE_ORDER)
    checks["all_sources_http_200"] = all(
        latest.get(s, {}).get("http_status") == 200 for s in collector.DEFAULT_CAPTURE_ORDER)
    classes = set()
    source_rows = []
    for sid in collector.DEFAULT_CAPTURE_ORDER:
        rec = latest.get(sid)
        if not rec:
            continue
        cls = sorted(set(collector.SOURCES[sid].get("classes", ())))
        classes.update(cls)
        source_rows.append(dict(
            source_id=sid, kind=rec.get("kind"), evidence_classes=cls,
            http_status=rec.get("http_status"),
            retrieved_at_utc=rec.get("retrieved_at_utc"),
            record_sha256=rec.get("record_sha256"),
            sha256=rec.get("sha256"), bytes=rec.get("bytes"),
            snapshot_path=rec.get("snapshot_path")))
    checks["all_six_evidence_classes_present"] = (
        classes == set(EVIDENCE_CLASSES) and len(classes) == 6)
    pre_window_only = all(parse_utc(r["retrieved_at_utc"]) < parse_utc(p36.WINDOW_OPEN_UTC)
                          for r in source_rows)
    checks["prewindow_captures_marked_ineligible"] = bool(pre_window_only)

    work = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="ats37_w16_ops_"))
    work.mkdir(parents=True, exist_ok=True)
    readiness = w36.prepare_week16(
        store_root, now_utc=zulu(now), schedule_path=schedule_path,
        refresh_dir=work / "isolated_inputs",
        coverage_path=work / "schedule_coverage.json",
        package_path=work / "execution_package.json",
        readiness_path=work / "readiness.json")
    package = readiness["execution_package"]
    ws = readiness["window_schedule"]
    checks["fixed_window_and_target"] = bool(
        ws["official_window_open_et"] == "2026-12-21T23:30:00-05:00" and
        ws["official_target_completion_et"] == "2026-12-23T10:30:00-05:00" and
        ws["official_cutoff_et"] == "2026-12-23T11:00:00-05:00" and
        ws["official_window_open_utc"] == "2026-12-22T04:30:00.000Z" and
        ws["target_completion_utc"] == "2026-12-23T15:30:00.000Z" and
        ws["official_cutoff_utc"] == "2026-12-23T16:00:00.000Z" and
        ws["deadline_extension_allowed"] is False and
        ws["retrospective_lock_allowed"] is False)
    checks["prewindow_not_ready"] = bool(
        now < parse_utc(p36.WINDOW_OPEN_UTC) and
        readiness["status"] == "NOT_READY_PRE_WINDOW" and
        readiness["ready_for_real_lock"] is False and
        readiness["window_state"] == "NOT_OPEN" and
        readiness["no_real_lock_created"] is True and
        readiness["no_2027_rows"] is True and
        readiness["no_bet"] == p37.NO_BET) if now < parse_utc(p36.WINDOW_OPEN_UTC) else \
        (readiness["ready_for_real_lock"] is True and readiness["window_state"] == "OPEN")
    ids = readiness["week16_game_ids"]
    checks["sixteen_verified_week16_game_ids"] = bool(
        len(ids) == 16 and len(set(ids)) == 16 and
        all(str(x).startswith("2026_16_") for x in ids) and
        readiness["schedule_coverage"]["week16_verified"] is True)
    checks["week15_state_recorded"] = bool(
        readiness["week15"]["week15_games"] == 16 and
        len(readiness["week15"]["completed_game_ids"]) ==
        readiness["week15"]["week15_completed_games"] and
        readiness["week15"]["completed_game_ids"] == readiness["week15"]["completed_game_ids"])
    checks["evidence_missing_classes_empty"] = readiness["evidence"]["missing_classes"] == []
    blockers = " ".join(readiness["blockers"]).lower()
    if now < parse_utc(p36.WINDOW_OPEN_UTC):
        checks["prewindow_blockers_disclosed"] = all(
            x in blockers for x in (
                "before the week 16 evidence window", "week 15 is incomplete",
                "pre-window", "independent human evidence review", "multi-book odds"))
    else:
        checks["prewindow_blockers_disclosed"] = True
    checks["week17_18_isolated_coverage"] = bool(
        readiness["schedule_coverage"]["week17_game_count"] == 16 and
        readiness["schedule_coverage"]["week18_game_count"] == 16 and
        readiness["schedule_coverage"]["total_games"] == 48 and
        readiness["schedule_coverage"]["production_schedule_modified"] is False)
    checks["five_model_160_row_package"] = bool(
        [m["model"] for m in package["models"]] == list(p37.RESEARCH_MODELS) and
        package["expected_archive_predictions"] == 128 and
        package["expected_path_shadow_predictions"] == 32 and
        package["expected_total_research_predictions"] == 160)
    checks["path_not_in_locked_payload"] = bool(
        "path" not in package["secondary_archive_models"] and
        package["models"][0]["model"] == "path" and
        package["models"][0]["path_research_shadow"] is True and
        package["models"][0]["in_locked_ats34_archive_rows"] is False)
    # Required market and feature inputs on all 16 games.
    market_rows = []
    market_ok = True
    for g in readiness["week16_slate"]:
        ms = g.get("market_snapshot", {})
        vals = {}
        for key in ("spread_line", "home_moneyline", "away_moneyline",
                    "home_spread_odds", "away_spread_odds", "total_line"):
            raw = str(ms.get(key, "")).strip()
            vals[key] = raw
            if raw == "":
                market_ok = False
        try:
            line = float(vals["spread_line"])
            if not (2 * line).is_integer():
                market_ok = False
            for key in ("home_spread_odds", "away_spread_odds"):
                price = float(vals[key])
                if not price.is_integer() or abs(price) < 100:
                    market_ok = False
        except ValueError:
            market_ok = False
        market_rows.append(dict(game_id=g["game_id"], market_snapshot=ms))
    checks["all_sixteen_market_snapshots_complete"] = market_ok and len(market_rows) == 16
    req_blocks = package["required_feature_blocks_by_model"]
    checks["required_feature_blocks_declared"] = bool(
        len(req_blocks) == 5 and
        all("movement" in req_blocks[m] and "core" in req_blocks[m] for m in req_blocks) and
        "path" in req_blocks["path"] and
        "disruption" in req_blocks["ats33_market_disruption"] and
        "agreement" in req_blocks["ats33_market_agreement_only"] and
        "trenches" in req_blocks["ats32_market_trenches"])
    # Gate must fail closed before window and with pre-window readiness.
    gate_rejected_before_window = False
    try:
        operational.assert_week16_ready(readiness, store_root, zulu(now))
    except operational.OperationalGateError as exc:
        gate_rejected_before_window = "before the official window" in str(exc) or \
            "not ready" in str(exc) or "window_state" in str(exc)
    checks["gate_fails_closed_prewindow"] = gate_rejected_before_window
    cmd = _check_commands(commands_path or DEFAULT_COMMANDS)
    checks["runbook_commands_valid"] = cmd["all_checks_passed"]
    all_passed = all(checks.values())
    out = dict(
        version="ats37-week16-operational-audit-1.0",
        status="PASS_PREWINDOW_GATES_VERIFIED" if all_passed and now < parse_utc(p36.WINDOW_OPEN_UTC)
        else "PASS" if all_passed else "FAIL",
        generated_at_utc=zulu(now),
        no_bet=p37.NO_BET,
        no_real_lock_created=True,
        no_real_reservation_created=True,
        no_2027_rows=True,
        ready_for_real_lock=bool(readiness["ready_for_real_lock"] and
                                 parse_utc(p36.WINDOW_OPEN_UTC) <= now <
                                 parse_utc(p36.CUTOFF_UTC)),
        window_state=readiness["window_state"],
        target_state=readiness["target_state"],
        official_window_open_utc=p37.WINDOW_OPEN_UTC,
        target_completion_utc=p37.TARGET_COMPLETION_UTC,
        official_cutoff_utc=p37.CUTOFF_UTC,
        earliest_score_capture_utc=p37.EARLIEST_SCORE_CAPTURE_UTC,
        store=dict(
            store_head_sha256=chain["head_sha256"],
            record_count=len(all_records),
            sources=source_rows,
            captured_classes=sorted(classes),
            missing_classes=sorted(set(EVIDENCE_CLASSES) - classes),
            pre_window_only=pre_window_only,
            eligible_for_real_lock_now=False if pre_window_only else True),
        week15=dict(
            week15_completed_games=readiness["week15"]["week15_completed_games"],
            week15_games=readiness["week15"]["week15_games"],
            week15_complete=readiness["week15"]["week15_complete"],
            pending_game_ids=readiness["week15"]["pending_game_ids"],
            completed_game_ids=readiness["week15"]["completed_game_ids"]),
        week16=dict(
            game_count=16, game_ids=ids,
            schedule_verified=readiness["schedule_coverage"]["week16_verified"],
            weeks17_18_isolated_games=32,
            production_schedule_modified=False,
            market_rows=market_rows),
        execution_package=dict(
            research_models=list(p37.RESEARCH_MODELS),
            secondary_archive_models=list(p37.SECONDARY_MODELS),
            expected_archive_predictions=128,
            expected_path_shadow_predictions=32,
            expected_total_research_predictions=160,
            path_separate=True, path_graded=False,
            required_feature_blocks_by_model=req_blocks),
        readiness_snapshot=dict(
            status=readiness["status"], window_state=readiness["window_state"],
            target_state=readiness["target_state"],
            ready_for_real_lock=readiness["ready_for_real_lock"],
            blockers=readiness["blockers"],
            evidence_missing_classes=readiness["evidence"]["missing_classes"]),
        runbook=dict(
            commands_file=str(commands_path or DEFAULT_COMMANDS),
            version=cmd["version"], stage_count=cmd["stage_count"],
            command_count=cmd["command_count"], checks=cmd["checks"],
            all_checks_passed=cmd["all_checks_passed"]),
        checks=checks,
        check_count=len(checks),
        checks_passed=sum(1 for v in checks.values() if v),
        note=("Pre-window audit only. No real Week 16 lock or reservation exists. "
              "All pre-window evidence is preserved for review but is not lock eligible."))
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 Week 16 operational input/runbook audit (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--store", required=True)
    a.add_argument("--now")
    a.add_argument("--commands")
    a.add_argument("--work-dir")
    a.add_argument("--schedule")
    a.add_argument("--out", required=True)
    args = p.parse_args()
    out = audit_week16_operational(
        args.store, now_utc=args.now, commands_path=args.commands,
        out_path=args.out, work_dir=args.work_dir, schedule_path=args.schedule)
    print(json.dumps(dict(
        status=out["status"], check_count=out["check_count"],
        checks_passed=out["checks_passed"],
        failed=[k for k, v in out["checks"].items() if not v],
        window_state=out["window_state"],
        ready_for_real_lock=out["ready_for_real_lock"],
        no_real_lock_created=out["no_real_lock_created"],
        no_bet=out["no_bet"]), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
