#!/usr/bin/env python3
"""Build audit summary, preservation refresh and official-authority review."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

EV = Path(__file__).resolve().parent / "evidence"
SP = EV.parents[1]
REPO = SP.parent.parent
W = REPO.parent
AUDITED = "a2e9d62dff5d0a0acff8a144e4beb9b6430f246a"
AUDIT_COMMIT = "83a89bbc9a4886c9eab7aba300981016550e3b6b"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    # Refresh preservation after pycache cleanup.
    pres = json.loads((EV / "preservation_verification.json").read_text())
    tracked_diff = subprocess.run(
        ["git", "diff", "--name-only", AUDITED], cwd=REPO,
        capture_output=True, text=True).stdout.splitlines()
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=REPO,
        capture_output=True, text=True).stdout.splitlines()
    untracked = [x[3:].strip() for x in status if x.startswith("??")]
    unexpected = [x for x in tracked_diff + untracked
                  if not x.startswith("research/spreads/ats40_independent_audit/")]
    pres["generated_at_utc"] = now
    pres["implementation_tracked_diff_from_audited_commit"] = tracked_diff
    pres["audit_untracked_files"] = untracked
    pres["unexpected_changes_outside_audit_dir"] = unexpected
    pres["implementation_untouched"] = bool(tracked_diff == [] and unexpected == [])
    pres["all_preserved"] = bool(
        pres["implementation_untouched"] and
        pres["live_week16_manifest"]["all_ok"] and
        pres["live_week16_lock"]["ok"] and pres["live_week16_path"]["ok"] and
        not pres["live_week17_week18_2027_artifacts"] and
        pres["all_schedules_match"] and
        pres["protocol_2027"]["matches_expected"] and
        pres["protocol_2027"]["NO_2027"] and
        pres["protocol_2027"]["NO_2027_SEASON_OUTCOMES"] and
        pres["protocol_2027"]["ORIGINAL_2027_PROTOCOL_PRESERVED"] and
        pres["protocol_2027"]["week_config_2027_rejected"] and
        all(v["premature_lock_created"] is False and v["files_created"] == [] and
            v["ready_to_publish_now"] is False
            for v in (pres["week17_readiness"], pres["week18_readiness"])))
    (EV / "preservation_verification.json").write_text(
        json.dumps(pres, indent=2, sort_keys=True) + "\n")
    print("PRESERVATION", pres["all_preserved"], "untracked", len(untracked))

    authority_review = {
        "version": "ats40-independent-official-authority-review-1.0",
        "generated_at_utc": now, "audited_commit": AUDITED,
        "research_only": True, "no_bet": "NO BET",
        "official_gate_tests": {
            "independent_test": "test_independent_official_pinned_authority_and_remote_gates",
            "result": "PASS",
            "production_anchors": ["freetsa", "digicert", "sectigo", "globalsign"],
            "production_roots_match_pinned_sha256": True,
            "distinct_operators": 4,
            "official_anchor_gate_accepts_exact_production": True,
            "official_anchor_gate_rejects_synthetic_and_mutated_anchors": True,
            "official_requires_git_ref_remote_atomic_registry": True,
            "local_registry_rejected_for_official": True,
            "synthetic_payload_rejected_for_official": True,
            "synthetic_rehearsals_pass_76_of_76": True,
            "synthetic_week17_package_verify": "27/27 PASS",
            "synthetic_week18_package_verify": "27/27 PASS",
            "week17_readiness": "WAITING_FOR_PUBLICATION_WINDOW; ready_to_publish_now=false; premature_lock_created=false; files_created=[]",
            "week18_readiness": "WAITING_FOR_PUBLICATION_WINDOW; ready_to_publish_now=false; premature_lock_created=false; files_created=[]",
            "actual_official_publication_attempted": False,
            "reason_not_attempted": "Week 17 and Week 18 real publication windows are not open. The task prohibits premature real locks. Synthetic rehearsal success does not establish actual operational readiness.",
        },
        "recovery_anchor_review": {
            "status": "MATERIAL SOURCE-INSPECTION FINDING (not executed end-to-end because the official window is closed and real locks are prohibited)",
            "source_file": "research/spreads/ats40/recovery.py",
            "source_sha256": sha(SP / "ats40/recovery.py"),
            "lines": {
                "879_886": "doc_anchors = doc.get('anchors'); anchors = doc_anchors if anchors is None else anchors; equality checked only against doc_anchors",
                "893_1010": "recover_from_journal calls build_primary_artifacts/build_path_artifacts, verify_authorization, recover_primary/recover_path using those journal-supplied anchors",
                "393_466": "recover_primary passes anchors into archive40.verify_archive_root with allow_synthetic=not official",
                "525_612": "Path recovery passes anchors into archive40.verify_path_archive_root",
            },
            "runbook_invocation": "WEEK17_WEEK18_RUNBOOK.md section 8 calls recover_from_journal(journal_path, evidence_store=..., pinned_remote=..., official=True) without an anchors argument.",
            "findings": [
                "recovery.py does not call custody.load_anchors() or authority.validate_pinned_anchors()/validate_production_anchors().",
                "For an official=True journal, payload must be non-synthetic and the pinned remote and remote reservation are verified, but the receipt anchor set is taken from the journal itself.",
                "A crafted official journal using ephemeral synthetic TSA anchors could therefore pass the recovery authorization and archive verification checks if its payload, fixed window, remote record, remote reservation and timestamps satisfy the remaining checks.",
                "This undermines the claim that official recovery enforces the pinned production authority set.",
            ],
            "evidence_type": "source inspection; not dynamically exploited end-to-end",
        },
        "conclusion": "Publication-side official pinned authority and remote gates pass. Official recovery does not re-validate journal anchors against pinned production anchors. Actual operational readiness is not demonstrated by synthetic rehearsals.",
    }
    (EV / "official_authority_review.json").write_text(
        json.dumps(authority_review, indent=2, sort_keys=True) + "\n")

    def readlog(name):
        text = (EV / "logs" / name).read_text()
        m = re.search(r"Ran (\d+) tests", text)
        return {
            "file": "evidence/logs/" + name,
            "ran_tests": int(m.group(1)) if m else None,
            "result": ("OK" if re.search(r"^OK(?:\s|$)", text, re.M) else "FAIL/NOT-OK"),
            "did_skip": bool(re.search(r"skipped[= ]", text)),
            "tail": " ".join(text.strip().splitlines()[-4:]),
        }

    logs = {k: readlog(f) for k, f in {
        "ats40_test_ats40": "test_results_ats40_test_ats40.log",
        "ats40_test_ats40_final_readiness": "test_results_ats40_test_ats40_final_readiness.log",
        "ats40_test_ats40_recovery_repair": "test_results_ats40_test_ats40_recovery_repair.log",
        "ats37_test_ats37": "test_results_ats37_test_ats37.log",
        "ats38_test_ats38": "test_results_ats38_test_ats38.log",
        "ats39_test_ats39": "test_results_ats39_test_ats39.log",
    }.items()}
    orig64 = json.loads((EV / "existing_64_checks_original.json").read_text())
    a39 = json.loads((EV / "ats39_live_verify_31.json").read_text())
    ind = json.loads((EV / "independent_audit_211.json").read_text())
    w16 = json.loads((EV / "ats40_live_week16_verify.json").read_text())
    w17 = json.loads((EV / "ats40_synthetic_package_verify_week17.json").read_text())
    w18 = json.loads((EV / "ats40_synthetic_package_verify_week18.json").read_text())
    reh = json.loads((EV / "ats40_rehearsals_week17_week18.json").read_text())
    m104 = json.loads((EV / "ats40_repair_checks_104.json").read_text())
    m52 = json.loads((EV / "ats40_recovery_repair_checks.json").read_text())
    a49 = json.loads((EV / "adversarial_audit_49_original.json").read_text())
    old = json.loads((SP / "ats40_audit/evidence/adversarial_audit.json").read_text())
    f3 = json.loads((EV / "f3_assertion_analysis.json").read_text())
    frozen = json.loads((EV / "frozen_security_subtests.json").read_text())
    indep = json.loads((EV / "independent_audit_subtests.json").read_text())
    attack = json.loads((EV / "fabricated_acceptance_attack_result.json").read_text())
    counts = {
        "ats40_test_ats40": logs["ats40_test_ats40"]["ran_tests"],
        "ats37_test_ats37": logs["ats37_test_ats37"]["ran_tests"],
        "ats38_test_ats38": logs["ats38_test_ats38"]["ran_tests"],
        "ats39_test_ats39": logs["ats39_test_ats39"]["ran_tests"],
        "existing_64_checks": orig64["checks_total"],
        "ats39_live_verify_31": a39["summary"]["checks_passed"],
        "independent_audit_211": ind["summary"]["passed"],
        "ats40_live_week16_verify_30": w16["summary"]["checks_passed"],
        "ats40_synthetic_week17_verify_27": w17["summary"]["checks_passed"],
        "ats40_synthetic_week18_verify_27": w18["summary"]["checks_passed"],
        "ats40_rehearsals_76": reh["checks_passed"],
        "ats40_repair_checks_104": m104["checks_passed"],
        "ats40_final_readiness_11": logs["ats40_test_ats40_final_readiness"]["ran_tests"],
        "ats40_recovery_repair_52": m52["checks_passed"],
        "ats40_recovery_repair_6": logs["ats40_test_ats40_recovery_repair"]["ran_tests"],
    }
    total = sum(counts.values())
    harness_diff = subprocess.run(
        ["git", "diff", "--exit-code", AUDIT_COMMIT, "--",
         "research/spreads/ats40_audit/adversarial_audit.py"],
        cwd=REPO, capture_output=True, text=True)
    attack_keys = ("statement_issued_at_utc", "cutoff_utc",
                   "acceptance_receipt_max_gen_time_utc",
                   "acceptance_proof_before_cutoff", "precomputed_remote_head_oid",
                   "remote_ref_present_before_push", "remote_push_at_utc",
                   "remote_push_after_cutoff", "recovery_accepted",
                   "recovery_status", "recovery_fresh_trusted_time_utc",
                   "recovery_fresh_clock_after_cutoff", "archive_files",
                   "vulnerability_confirmed")
    summary = {
        "version": "ats40-independent-certification-audit-summary-1.0",
        "generated_at_utc": now,
        "auditor": "Buffy (Freebuff AI auditor) in a fresh isolated checkout; same-provider independence limitation disclosed",
        "audited_commit": AUDITED,
        "audited_repository": "https://github.com/williamsba7379/ForcastEdge-2.0.git",
        "audited_branch": "research/forecastedge-spreads-ats-4-0-commitment-security-repair",
        "audit_branch": "audit/forecastedge-spreads-ats-4-0-independent-certification",
        "fresh_checkout": str(REPO),
        "implementation_untouched": pres["implementation_untouched"],
        "research_only": True, "no_bet": "NO BET",
        "no_real_week17_week18_lock_created": True,
        "original_harness": {
            "file": "research/spreads/ats40_audit/adversarial_audit.py",
            "sha256": sha(SP / "ats40_audit/adversarial_audit.py"),
            "byte_identical_to_audit_commit": harness_diff.returncode == 0,
        },
        "existing_686_regression_checks": {
            "total": total,
            "all_passed": bool(
                total == 686 and all(l["result"] == "OK" and not l["did_skip"]
                                     for l in logs.values()) and
                orig64["all_passed"] and a39["summary"]["all_passed"] and
                ind["summary"]["all_passed"] and w16["summary"]["all_passed"] and
                w17["summary"]["all_passed"] and w18["summary"]["all_passed"] and
                reh["status"] == "PASS" and m104["status"] == "PASS" and
                m52["status"] == "PASS"),
            "counts": counts, "unit_logs": logs,
            "clock_shim_note": "ats37.test_ats37 used LD_PRELOAD audit clock shim fixed to 2026-12-23T14:00Z because its fixed cutoff 2026-12-23T16:00Z had passed; product and test code untouched.",
        },
        "original_49_adversarial_checks": {
            "status": a49["status"], "checks_passed": a49["checks_passed"],
            "checks_total": a49["check_count"],
            "failed_checks": a49["failed_checks"],
            "check_names_identical_to_original": set(a49["checks"]) == set(old["checks"]),
            "old_failed_checks": old["failed_checks"],
            "old_failed_now_pass_count": f3["old_failed_now_pass_count"],
            "old_failed_total": f3["old_failed_total"],
            "old_failed_now_pass": {k: a49["checks"].get(k) for k in old["failed_checks"]},
            "raw_result": "evidence/adversarial_audit_49_original.json",
        },
        "f3_analysis": {
            "result": "Original F3 assertion independently confirmed unsatisfiable by construction.",
            "original_f3_assertion_result": f3["original_f3_assertion"]["assertion_result"],
            "forged_time_seconds_before_first_receipt": f3["original_f3_assertion"]["forged_seconds_before_first_receipt"],
            "backdated_attack_rejected": f3["paired_f3_property"]["backdated_attack_rejected_without_archive"],
            "original_48_of_49_reported_separately_from_corrected_property": True,
            "independent_security_property_result": "PASS: backdated publication rejected with no archive; valid publication chronology accepted (2 tests, 4 primary/Path subtests)",
            "detail_file": "evidence/f3_assertion_analysis.json",
        },
        "new_security_tests": {
            "tests_run": frozen["tests_run"], "tests_ok": frozen["tests_ok"],
            "subtests_total": frozen["subtests_total"],
            "subtests_passed": frozen["subtests_passed"],
            "subtests_failed": frozen["subtests_failed"],
            "subtests_file": "evidence/frozen_security_subtests.json",
            "log": "evidence/logs/frozen_security_subtests.log",
            "test_cases": frozen["test_cases"], "subtests": frozen["subtests"],
        },
        "independent_audit_tests": {
            "tests_run": indep["tests_run"], "tests_ok": indep["tests_ok"],
            "subtests_total": indep["subtests_total"],
            "subtests_passed": indep["subtests_passed"],
            "subtests_failed": indep["subtests_failed"],
            "subtests_file": "evidence/independent_audit_subtests.json",
            "log": "evidence/logs/independent_audit_suite.log",
            "test_cases": indep["test_cases"], "subtests": indep["subtests"],
            "note": "Includes one defect-confirmation test whose PASS means the fabricated remote-acceptance exploit was reproduced.",
        },
        "evidence_checksums": {
            "original_34": {
                "manifest": "research/spreads/ats40/evidence/EVIDENCE_SHA256SUMS.txt",
                "manifest_sha256": sha(SP / "ats40/evidence/EVIDENCE_SHA256SUMS.txt"),
                "log": "evidence/logs/original_34_checksums.txt",
                "result": "34/34 OK"},
            "frozen_repair_39": {
                "manifest": "research/spreads/ats40_security_repair_evidence/SECURITY_REPAIR_SHA256SUMS.txt",
                "manifest_sha256": sha(SP / "ats40_security_repair_evidence/SECURITY_REPAIR_SHA256SUMS.txt"),
                "log": "evidence/logs/repair_39_checksums.txt",
                "result": "39/39 OK"},
        },
        "preservation": {
            "file": "evidence/preservation_verification.json",
            "all_preserved": pres["all_preserved"],
            "live_week16_manifest_files_checked": pres["live_week16_manifest"]["files_checked"],
            "live_week16_manifest_bad": pres["live_week16_manifest"]["bad"],
            "live_lock_sha256": pres["live_week16_lock"]["sha256"],
            "live_path_sha256": pres["live_week16_path"]["sha256"],
            "schedule_count": len(pres["schedules"]),
            "all_schedules_match": pres["all_schedules_match"],
            "protocol_2027": pres["protocol_2027"],
            "week17_readiness": pres["week17_readiness"],
            "week18_readiness": pres["week18_readiness"],
        },
        "official_authority_review": {
            "file": "evidence/official_authority_review.json",
            "publication_official_gates": "PASS",
            "synthetic_rehearsals": "PASS but not actual operational readiness",
            "actual_operational_readiness": "NOT DEMONSTRATED: Week17/18 WAITING_FOR_PUBLICATION_WINDOW; no real lock attempted",
            "recovery_anchor_gap": "MATERIAL source-inspection finding: official recovery uses journal-supplied anchors and does not validate pinned production anchors",
        },
        "material_blockers": [
            {
                "id": "AUDIT-B1", "finding": "F1 remote acceptance authenticity",
                "status": "NO-GO",
                "description": "A fabricated client-side remote acceptance statement can be RFC3161-timestamped before cutoff over a locally precomputed Git commit OID, while the pinned remote commitment ref is absent. The matching remote ref can then be pushed after cutoff. Recovery rebuilds the expected statement from the live ref and matches the pre-timestamped statement, accepts the proofs as pre-cutoff, and writes archive files. The remote acceptance proof proves only that the client knew the statement hash before cutoff; it does not prove the remote ref existed before cutoff.",
                "raw_result_file": "evidence/fabricated_acceptance_attack_result.json",
                "primary": {k: attack["primary"][k] for k in attack_keys},
                "path": {k: attack["path"][k] for k in attack_keys},
                "verification": "Dynamically reproduced for primary and Path using temporary synthetic resources. No implementation code changed.",
            },
            {
                "id": "AUDIT-B2", "finding": "Official recovery pinned-authority enforcement",
                "status": "OPEN material source-review finding; official readiness NO-GO",
                "description": "recover_from_journal obtains anchors from the journal when the caller omits anchors, checks only equality with journal anchors, and never compares them with custody.load_anchors()/authority.validate_pinned_anchors(). The documented official recovery call omits anchors. Official publication enforces production anchors, but official recovery does not.",
                "verification": "Source inspection only; not dynamically executed end-to-end because Week 17/18 windows are closed and real locks are prohibited. See evidence/official_authority_review.json.",
            },
        ],
        "finding_certification": {
            "F1_late_commitment_custody_remote_acceptance": "NO-GO: fabricated pre-cutoff acceptance statement accepted after post-cutoff remote push; archive written after cutoff (primary and Path). Late commitment creation and post-commit cutoff abort behaviors pass, but genuine pre-cutoff remote acceptance is not proven.",
            "F2_sigkill_commitment_gap": "GO for SIGKILL gap behavior: real SIGKILL at every commitment boundary (primary and Path) leaves pre-final states rejected and final-journal state recoverable with verified bytes. Note: recovery authorization inherits the F1 acceptance-authenticity blocker.",
            "F3_timestamp_authenticity_chronology": "GO for security property: backdated publication rejected without archive; valid chronology accepted. Original audit assertion is defective and unsatisfiable; original 48/49 is reported separately and corrected independent security-property test passes.",
            "F4_abort_failure_fail_closed": "GO: failed abort writes keep the journal, write a durable abort-failed marker, and recovery rejects before writes for primary and Path.",
            "official_pinned_authority_and_actual_readiness": "NO-GO/INCOMPLETE: publication gates pass; official recovery anchor validation is missing by source review; actual Week17/18 operational readiness is not demonstrated because windows are closed and only synthetic rehearsals pass.",
            "overall_certification": "NO-GO. Material blocker AUDIT-B1 alone prevents certification of the commitment security repair. AUDIT-B2 is an additional material official-recovery finding. Implementation commit a2e9d62 must not be certified as fully repaired.",
        },
        "same_provider_independence_limitation": "This audit was performed by an AI agent under the same provider as the repair work. It used a fresh checkout, an audit-only branch, unmodified implementation and independently written tests, but it is not an independent human audit or a separate-provider audit.",
        "audit_directory": "research/spreads/ats40_independent_audit",
        "report_file": "AUDIT_CERTIFICATION_REPORT.md",
    }
    (EV / "reproduction_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("SUMMARY 686", summary["existing_686_regression_checks"]["all_passed"],
          "total", total, "audit49", a49["checks_passed"], "/", a49["check_count"],
          "frozen", frozen["tests_run"], frozen["subtests_passed"], "/",
          frozen["subtests_total"], "indep", indep["tests_run"],
          indep["subtests_passed"], "/", indep["subtests_total"],
          "attack", attack["primary"]["vulnerability_confirmed"],
          attack["path"]["vulnerability_confirmed"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
