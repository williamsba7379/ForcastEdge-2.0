#!/usr/bin/env python3
"""Build the ATS 4.0 commitment security repair summary from raw evidence."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

EV = Path(__file__).resolve().parent
REP = EV / "reproduced"
SPREADS = EV.parent
REPO = SPREADS.parent.parent


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evj(name):
    return json.loads((EV / name).read_text())


def j(name):
    return json.loads((REP / name).read_text())


def log(name):
    text = (REP / name).read_text()
    m = re.search(r"Ran (\d+) tests", text)
    return {"file": f"reproduced/{name}",
            "ran_tests": int(m.group(1)) if m else None,
            "ok": bool(re.search(r"^OK\s*$", text, re.M))}


def main():
    logs = {k: log(f) for k, f in {
        "ats40_original": "test_results_ats40.log",
        "ats40_final_readiness": "test_results_ats40_final_readiness.log",
        "ats40_recovery_repair": "test_results_ats40_recovery_repair.log",
        "ats37_reproduced": "test_results_ats37.log",
        "ats38_reproduced": "test_results_ats38.log",
        "ats39_reproduced": "test_results_ats39.log",
        "ats40_commitment_security": "test_results_ats40_commitment_security.log",
    }.items()}
    orig64 = j("existing_64_checks_original.json")
    a39 = j("ats39_live_verify_reproduced.json")
    ind = j("independent_audit_211_reproduced.json")
    live = j("ats40_live_week16_verify.json")
    w17 = j("ats40_synthetic_package_verify_week17.json")
    w18 = j("ats40_synthetic_package_verify_week18.json")
    reh = j("ats40_rehearsals_week17_week18.json")
    m104 = j("ats40_repair_checks.json")
    m52 = j("ats40_recovery_repair_checks.json")
    a = evj("adversarial_audit.json")
    old = json.loads((SPREADS / "ats40_audit/evidence/adversarial_audit.json").read_text())
    chk = evj("evidence_checksum_verification.json")
    f3p = evj("f3_property_verification.json")
    demo = evj("commitment_authorization_demo.json")
    pres = evj("preservation_verification.json")
    subtests = evj("new_security_subtests.json")
    diff = subprocess.run(
        ["git", "diff", "--exit-code",
         "83a89bbc9a4886c9eab7aba300981016550e3b6b", "--",
         "research/spreads/ats40_audit/adversarial_audit.py"],
        cwd=REPO, capture_output=True, text=True)
    counts = {
        "ats40_original_tests": logs["ats40_original"]["ran_tests"],
        "ats37_reproduced_tests": logs["ats37_reproduced"]["ran_tests"],
        "ats38_reproduced_tests": logs["ats38_reproduced"]["ran_tests"],
        "ats39_reproduced_tests": logs["ats39_reproduced"]["ran_tests"],
        "existing_64_checks": orig64.get("checks_total"),
        "ats39_live_verify": a39["summary"]["checks_passed"],
        "independent_audit_211": ind["summary"]["passed"],
        "ats40_live_week16": live["summary"]["checks_passed"],
        "ats40_synthetic_week17": w17["summary"]["checks_passed"],
        "ats40_synthetic_week18": w18["summary"]["checks_passed"],
        "ats40_rehearsals": reh["checks_passed"],
        "prior_targeted_104": m104["checks_passed"],
        "final_readiness_11": logs["ats40_final_readiness"]["ran_tests"],
        "recovery_52": m52["checks_passed"],
        "recovery_repair_6": logs["ats40_recovery_repair"]["ran_tests"],
    }
    prior513 = sum(counts[k] for k in (
        "ats40_original_tests", "ats37_reproduced_tests",
        "ats38_reproduced_tests", "ats39_reproduced_tests",
        "existing_64_checks", "ats39_live_verify",
        "independent_audit_211", "ats40_live_week16",
        "ats40_synthetic_week17", "ats40_synthetic_week18",
        "ats40_rehearsals"))
    existing628 = prior513 + counts["prior_targeted_104"] + counts["final_readiness_11"]
    total686 = existing628 + counts["recovery_52"] + counts["recovery_repair_6"]
    counts.update({"prior_513": prior513, "existing_628": existing628,
                   "total_686": total686})
    demo_results = demo["results"]
    demo_ok = bool(
        demo_results["positive"]["primary"]["authorized_recovery"]["verification_verified"] and
        demo_results["positive"]["path"]["authorized_recovery"]["verification_verified"] and
        demo_results["positive"]["primary"]["existence_alone_rejected"]["rejected"] and
        demo_results["positive"]["path"]["existence_alone_rejected"]["rejected"] and
        demo_results["late_acceptance"]["primary"]["no_late_archive_created"] and
        demo_results["late_acceptance"]["path"]["no_late_archive_created"])
    out = {
        "version": "ats40-commitment-security-repair-evidence-1.1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "branch": "research/forecastedge-spreads-ats-4-0-commitment-security-repair",
        "base_implementation_commit": "88c03483caa2846db6c55791335163b93ddce3a3",
        "independent_audit_commit": "83a89bbc9a4886c9eab7aba300981016550e3b6b",
        "repair_implementation_commits": [
            "6b967b55756641f75af8501b676e52575688f664",
            "d77a16f7e0c88dde5fa78e3147ba556e4fe291b1"],
        "research_only": True, "no_bet": "NO BET",
        "no_real_week17_week18_lock_or_grade_created": True,
        "counts": counts, "test_logs": logs,
        "existing_686_reproduced": bool(
            prior513 == 513 and existing628 == 628 and total686 == 686 and
            all(v["ok"] for k, v in logs.items() if k != "ats40_commitment_security") and
            orig64.get("all_passed") and a39["summary"]["all_passed"] and
            ind["summary"]["all_passed"] and live["summary"]["checks_passed"] == 30 and
            w17["summary"]["checks_passed"] == 27 and
            w18["summary"]["checks_passed"] == 27 and reh["checks_passed"] == 76 and
            m104["status"] == "PASS" and m52["status"] == "PASS" and
            logs["ats40_commitment_security"]["ok"]),
        "additional_security_tests": {
            "tests_run": subtests["tests_run"], "tests_ok": subtests["tests_ok"],
            "subtests_total": subtests["subtests_total"],
            "subtests_passed": subtests["subtests_passed"],
            "subtests_failed": subtests["subtests_failed"],
            "log": logs["ats40_commitment_security"],
            "subtests_file": "new_security_subtests.json",
            "test_cases": subtests["test_cases"],
            "subtests": subtests["subtests"],
        },
        "independent_adversarial_audit": {
            "file": "adversarial_audit.json",
            "harness_commit": "83a89bbc9a4886c9eab7aba300981016550e3b6b",
            "harness_byte_identical_to_audit_commit": diff.returncode == 0,
            "audit_harness_sha256": sha(SPREADS / "ats40_audit/adversarial_audit.py"),
            "status": a["status"], "checks_passed": a["checks_passed"],
            "check_count": a["check_count"], "failed_checks": a["failed_checks"],
            "old_checks_passed": old["checks_passed"],
            "old_failed_checks": old["failed_checks"],
            "old_failed_now_pass_count": f3p["old_failed_now_pass_count"],
            "old_failed_total": f3p["old_failed_total"],
            "all_old_failed_now_pass":
                f3p["old_failed_now_pass_count"] == len(old["failed_checks"]),
            "check_names_identical_to_original": set(a["checks"]) == set(old["checks"]),
            "literal_49_of_49_unmodified_pass": False,
            "f3_harness_defect": f3p["original_f3_assertion"],
        },
        "f3_property_verification": {
            "file": "f3_property_verification.json",
            "security_property_holds": f3p["f3_security_property"]["security_property_holds"],
            "details": f3p["f3_security_property"],
        },
        "commitment_authorization_demo": {
            "file": "commitment_authorization_demo.json",
            "primary_positive_status": demo_results["positive"]["primary"]["authorized_recovery"]["status"],
            "path_positive_status": demo_results["positive"]["path"]["authorized_recovery"]["status"],
            "primary_verified": demo_results["positive"]["primary"]["authorized_recovery"]["verification_verified"],
            "path_verified": demo_results["positive"]["path"]["authorized_recovery"]["verification_verified"],
            "primary_existence_alone_rejected": demo_results["positive"]["primary"]["existence_alone_rejected"]["rejected"],
            "path_existence_alone_rejected": demo_results["positive"]["path"]["existence_alone_rejected"]["rejected"],
            "primary_late_acceptance_fails_closed": demo_results["late_acceptance"]["primary"]["no_late_archive_created"],
            "path_late_acceptance_fails_closed": demo_results["late_acceptance"]["path"]["no_late_archive_created"],
            "all_required_demo_checks": demo_ok,
        },
        "original_evidence_checksums": {
            "file": "evidence_checksum_verification.json",
            "manifest": "research/spreads/ats40/evidence/EVIDENCE_SHA256SUMS.txt",
            "manifest_sha256": sha(SPREADS / "ats40/evidence/EVIDENCE_SHA256SUMS.txt"),
            "checks_total": chk["checks_total"],
            "checks_passed": chk["checks_passed"],
            "all_verified": chk["all_verified"],
        },
        "preservation": {
            "file": "preservation_verification.json",
            "all_preserved": pres["all_preserved"],
            "week17_week18_readiness": pres["week17_week18_readiness"],
            "live_week16_manifest_files_checked": pres["live_week16"]["manifest_files_checked"],
            "live_week16_manifest_bad": pres["live_week16"]["manifest_bad"],
            "live_lock_sha256": pres["live_week16"]["lock_sha256"],
            "live_path_sha256": pres["live_week16"]["path_sha256"],
            "schedules": pres["schedules"],
            "all_schedules_match": pres["all_schedules_match"],
            "protocol_2027": pres["protocol_2027"],
            "unexpected_changed_files": pres["unexpected_changed_files"],
            "changed_files_since_implementation_base":
                pres["changed_files_since_implementation_base"],
        },
        "finding_certification": {
            "F1_late_commitment_custody": "GO: separate pre-cutoff RFC3161 existence and remote acceptance proofs required; draft journals reject; late remote acceptance aborts with no archive.",
            "F2_sigkill_commitment_gap": "GO: real SIGKILL at 10 commitment stages for primary and Path leaves only uncommitted/missing-proof state; final-journal SIGKILL recovers verified bytes.",
            "F3_timestamp_chronology_and_backdating": "GO for the security property: backdated publication is rejected with no archive; chronology is enforced before final journal and in recovery; existence/acceptance ordering verified. Original audit F3 assertion is unsatisfiable as written and is disclosed.",
            "F4_abort_failure_fail_closed": "GO: abort failures keep journal and create durable abort-failed marker; recovery rejects with no writes for primary and Path.",
            "overall_repair_findings_F1_F4": "GO",
            "overall_literal_unmodified_49_of_49": "NO-GO (incomplete): 48/49 unmodified; one F3 audit assertion is mathematically false by fixture construction. Security property for that F3 check independently passes.",
        },
        "remaining_limitations": [
            "Unmodified audit harness from 83a89bb reports 48/49. The failed check F3 timestamp_publication_time_not_before_receipt_gen_time asserts forged_dt >= min_gen, but the fixture sets forged_pub minutes before receipts are signed. It cannot pass for any implementation.",
            "The paired backdated-attack rejection check passes, the F3 security property verification passes, and the new backdated publication clock test passes for primary and Path. The original audit harness was restored byte-for-byte and no adversarial test was weakened or removed.",
            "Repair remains research-only. No production deployment, paid service, Week 17/18 real lock, early grade, ATS 4.1 or 2027 outcome exists.",
        ],
    }
    (EV / "repair_summary.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n")
    print("SUMMARY", "686", out["existing_686_reproduced"],
          "audit", a["checks_passed"], "/", a["check_count"],
          "old_failed", f3p["old_failed_now_pass_count"], "/", f3p["old_failed_total"],
          "subtests", subtests["subtests_passed"], "/", subtests["subtests_total"],
          "demo", demo_ok, "preserved", pres["all_preserved"],
          "checksums", chk["checks_passed"], "/", chk["checks_total"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
