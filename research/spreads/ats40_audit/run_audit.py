"""Audit evidence summarizer for frozen ATS 4.0 commit 88c0348.

Reads the fresh-checkout reproduction outputs and the adversarial audit output.
Verifies the frozen evidence checksum manifest independently. Writes summary
JSON only; does not modify any implementation file.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from ats40.timeparse import zulu

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"
REPRO = EVIDENCE / "reproduced"
AUDITED_COMMIT = "88c03483caa2846db6c55791335163b93ddce3a3"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _test_count(path):
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"Ran (\d+) tests", text)
    count = int(m.group(1)) if m else None
    ok = bool(re.search(r"^OK\s*$", text, re.M))
    return count, ok


def reproduction_summary():
    test_logs = {
        "ats40_original": REPRO / "test_results_ats40.log",
        "ats40_final_readiness": REPRO / "test_results_ats40_final_readiness.log",
        "ats40_recovery_repair": REPRO / "test_results_ats40_recovery_repair.log",
        "ats37_reproduced": REPRO / "test_results_ats37.log",
        "ats38_reproduced": REPRO / "test_results_ats38.log",
        "ats39_reproduced": REPRO / "test_results_ats39.log",
    }
    logs = {}
    for name, path in test_logs.items():
        count, ok = _test_count(path)
        logs[name] = {"file": str(path.relative_to(ROOT)),
                      "ran_tests": count, "ok": ok}

    orig = json.loads((REPRO / "existing_64_checks_original.json").read_text())
    a39 = json.loads((REPRO / "ats39_live_verify_reproduced.json").read_text())
    audit = json.loads((REPRO / "independent_audit_211_reproduced.json").read_text())
    live = json.loads((REPRO / "ats40_live_week16_verify.json").read_text())
    w17 = json.loads((REPRO / "ats40_synthetic_package_verify_week17.json").read_text())
    w18 = json.loads((REPRO / "ats40_synthetic_package_verify_week18.json").read_text())
    reh = json.loads((REPRO / "ats40_rehearsals_week17_week18.json").read_text())
    m104 = json.loads((REPRO / "ats40_repair_checks.json").read_text())
    m52 = json.loads((REPRO / "ats40_recovery_repair_checks.json").read_text())
    ready = json.loads((REPRO / "week17_readiness_check.json").read_text())
    port = json.loads((REPRO / "portable_reproduce_offline.json").read_text())
    net = json.loads((REPRO / "portable_network_block_probe.json").read_text())

    orig_total = orig.get("checks_total", orig.get("total"))
    a39_sum = a39.get("summary", {})
    audit_sum = audit.get("summary", audit)
    live_sum = live.get("summary", {})
    w17_sum = w17.get("summary", {})
    w18_sum = w18.get("summary", {})
    results = {
        "existing_64_checks_original": {
            "file": "evidence/reproduced/existing_64_checks_original.json",
            "passed": orig_total, "total": orig_total,
            "all_passed": bool(orig.get("checks_passed", orig_total) == orig_total),
        },
        "ats39_live_verify_reproduced": {
            "file": "evidence/reproduced/ats39_live_verify_reproduced.json",
            "passed": a39_sum.get("checks_passed"), "total": a39_sum.get("checks_total"),
            "all_passed": a39_sum.get("all_passed") is True,
        },
        "independent_audit_211_reproduced": {
            "file": "evidence/reproduced/independent_audit_211_reproduced.json",
            "passed": audit_sum.get("passed"), "total": audit_sum.get("total"),
            "all_passed": audit_sum.get("passed") == audit_sum.get("total") == 211,
        },
        "ats40_live_week16_verify": {
            "file": "evidence/reproduced/ats40_live_week16_verify.json",
            "passed": live_sum.get("checks_passed"), "total": live_sum.get("checks_total"),
            "all_passed": live_sum.get("checks_passed") == live_sum.get("checks_total") == 30,
        },
        "ats40_synthetic_week17": {
            "file": "evidence/reproduced/ats40_synthetic_package_verify_week17.json",
            "passed": w17_sum.get("checks_passed"), "total": w17_sum.get("checks_total"),
            "all_passed": w17_sum.get("checks_passed") == w17_sum.get("checks_total") == 27,
        },
        "ats40_synthetic_week18": {
            "file": "evidence/reproduced/ats40_synthetic_package_verify_week18.json",
            "passed": w18_sum.get("checks_passed"), "total": w18_sum.get("checks_total"),
            "all_passed": w18_sum.get("checks_passed") == w18_sum.get("checks_total") == 27,
        },
        "ats40_operational_rehearsals": {
            "file": "evidence/reproduced/ats40_rehearsals_week17_week18.json",
            "passed": reh.get("checks_passed"), "total": reh.get("checks_total"),
            "all_passed": reh.get("checks_passed") == reh.get("checks_total") == 76,
        },
    }
    prior_513 = (
        logs["ats40_original"]["ran_tests"] +
        logs["ats37_reproduced"]["ran_tests"] +
        logs["ats38_reproduced"]["ran_tests"] +
        logs["ats39_reproduced"]["ran_tests"] +
        orig_total + a39_sum["checks_passed"] + audit_sum["passed"] +
        live_sum["checks_passed"] + w17_sum["checks_passed"] +
        w18_sum["checks_passed"] + reh["checks_passed"]
    )
    existing_628 = (
        prior_513 + m104["checks_passed"] +
        logs["ats40_final_readiness"]["ran_tests"]
    )
    total_686 = (
        existing_628 + m52["checks_passed"] +
        logs["ats40_recovery_repair"]["ran_tests"]
    )
    logs_all_ok = all(
        v["ok"] for v in logs.values()
    )
    json_all_ok = all(v["all_passed"] for v in results.values()) and bool(
        m104["checks_passed"] == m104.get("checks_total") == 104 and
        m104.get("status") == "PASS" and
        m52["checks_passed"] == m52.get("check_count") == 52 and
        m52.get("status") == "PASS" and
        ready.get("phase") == "WAITING_FOR_PUBLICATION_WINDOW" and
        ready.get("premature_lock_created") is False and
        ready.get("files_created") == [] and
        port.get("all_passed") is True and net.get("network_blocked") is True
    )
    return {
        "version": "ats40-certification-audit-reproduction-1.0",
        "generated_at_utc": zulu(datetime.now(timezone.utc)),
        "audited_commit": AUDITED_COMMIT,
        "fresh_checkout": True,
        "test_logs": logs,
        "evidence_results": results,
        "prior_targeted_104": {
            "file": "evidence/reproduced/ats40_repair_checks.json",
            "passed": m104["checks_passed"], "total": m104.get("checks_total"),
            "status": m104.get("status"),
        },
        "new_recovery_52": {
            "file": "evidence/reproduced/ats40_recovery_repair_checks.json",
            "passed": m52["checks_passed"], "total": m52.get("check_count"),
            "status": m52.get("status"),
        },
        "final_readiness_11": {
            "log": "evidence/reproduced/test_results_ats40_final_readiness.log",
            "ran_tests": logs["ats40_final_readiness"]["ran_tests"],
            "ok": logs["ats40_final_readiness"]["ok"],
        },
        "new_recovery_tests_6": {
            "log": "evidence/reproduced/test_results_ats40_recovery_repair.log",
            "ran_tests": logs["ats40_recovery_repair"]["ran_tests"],
            "ok": logs["ats40_recovery_repair"]["ok"],
        },
        "prior_513_checks": prior_513,
        "existing_628_checks": existing_628,
        "reported_total_686_checks": total_686,
        "portable_offline": {
            "all_passed": port.get("all_passed"),
            "network_blocked": net.get("network_blocked"),
            "feature_rows_16_sha256": port.get("feature_rows_16", {}).get("sha256"),
            "historical_games_29_sha256": port.get("historical_games_29", {}).get("sha256"),
        },
        "week17_readiness": {
            "phase": ready.get("phase"),
            "premature_lock_created": ready.get("premature_lock_created"),
            "files_created": ready.get("files_created"),
        },
        "all_686_reproduced": bool(
            logs_all_ok and json_all_ok and
            prior_513 == 513 and existing_628 == 628 and total_686 == 686
        ),
    }


def verify_evidence_checksums():
    manifest = ROOT.parent / "ats40/evidence/EVIDENCE_SHA256SUMS.txt"
    lines = [ln for ln in manifest.read_text(encoding="utf-8").splitlines() if ln.strip()]
    records = []
    failed = []
    for line in lines:
        m = re.match(r"^([0-9a-f]{64})\s+\*?(.+)$", line)
        if not m:
            failed.append({"line": line, "error": "malformed manifest line"})
            continue
        expected, rel = m.group(1), m.group(2)
        path = manifest.parent / rel
        actual = _sha(path) if path.is_file() else None
        ok = actual == expected
        records.append({"file": rel, "expected": expected,
                        "actual": actual, "ok": ok})
        if not ok:
            failed.append({"file": rel, "expected": expected, "actual": actual})
    return {
        "version": "ats40-certification-audit-checksums-1.0",
        "generated_at_utc": zulu(datetime.now(timezone.utc)),
        "audited_commit": AUDITED_COMMIT,
        "manifest_file": "research/spreads/ats40/evidence/EVIDENCE_SHA256SUMS.txt",
        "manifest_sha256": _sha(manifest),
        "checks_total": len(lines),
        "checks_passed": sum(1 for r in records if r["ok"]),
        "failed": failed,
        "all_34_checksums_verified": bool(len(lines) == 34 and not failed and
                                          len(records) == 34),
        "records": records,
    }


def implementation_diff_check():
    p = subprocess.run(
        ["git", "diff", "--name-only", AUDITED_COMMIT, "--",
         "research/spreads/ats40"],
        cwd=str(ROOT.parent.parent.parent), capture_output=True, text=True)
    changed = [x for x in p.stdout.splitlines() if x.strip()]
    return {
        "audited_commit": AUDITED_COMMIT,
        "git_diff_exit": p.returncode,
        "changed_implementation_files": changed,
        "implementation_unchanged": bool(p.returncode == 0 and not changed),
    }


def main():
    rep = reproduction_summary()
    chk = verify_evidence_checksums()
    adv = json.loads((EVIDENCE / "adversarial_audit.json").read_text())
    impl = implementation_diff_check()
    findings = {
        "F1_late_recovery_commitment_using_earlier_receipts": "NO-GO",
        "F2_actual_sigkill_between_remote_commit_and_post_commit_abort": "NO-GO",
        "F3_commitment_timestamp_authenticity": "NO-GO",
        "F4_remote_abort_protection": "NO-GO",
        "F5_journal_tampering": "GO",
        "F6_pinned_remote_identity": "GO",
        "F7_clock_shim_isolation": "GO",
        "F8_week17_week18_operational_readiness": "GO",
        "F9_frozen_week16_and_2027_blind_preservation": "GO",
        "R1_reproduce_all_686_reported_checks": "GO" if rep["all_686_reproduced"] else "NO-GO",
        "R2_verify_all_34_evidence_checksums": "GO" if chk["all_34_checksums_verified"] else "NO-GO",
    }
    summary = {
        "version": "ats40-certification-audit-summary-1.0",
        "generated_at_utc": zulu(datetime.now(timezone.utc)),
        "audited_commit": AUDITED_COMMIT,
        "audit_branch": "research/forecastedge-spreads-ats-4-0-certification-audit",
        "auditor_independence": (
            "Same AI provider performed development and auditing; "
            "no organizational independence is claimed."),
        "research_only": True,
        "no_bet": "NO BET",
        "no_implementation_changes": impl,
        "reproduction": rep,
        "evidence_checksums": {
            "checks_total": chk["checks_total"],
            "checks_passed": chk["checks_passed"],
            "manifest_sha256": chk["manifest_sha256"],
            "all_34_checksums_verified": chk["all_34_checksums_verified"],
            "failed": chk["failed"],
        },
        "adversarial_audit": {
            "status": adv["status"],
            "check_count": adv["check_count"],
            "checks_passed": adv["checks_passed"],
            "failed_checks": adv["failed_checks"],
            "file": "evidence/adversarial_audit.json",
        },
        "findings": findings,
        "overall_certification": "NO-GO",
        "overall_reasons": [
            "F1: remote recovery commitment accepted when created after cutoff from earlier pre-cutoff prediction-binding receipts (primary and Path); late frozen lock/archive files written.",
            "F2: actual SIGKILL between remote commitment creation and post-commitment abort handling left no abort marker; recovery after cutoff wrote late primary/Path frozen files.",
            "F3: backdated publication_time earlier than RFC3161 receipt issuance was accepted and written as published_at_utc.",
            "F4: remote abort marker is enforced when present, but abort write failures are swallowed; a preserved journal recovered after cutoff with no abort ref.",
        ],
        "go_no_go_by_finding": findings,
    }
    (EVIDENCE / "reproduction_summary.json").write_text(
        json.dumps(rep, indent=2, sort_keys=False) + "\n")
    (EVIDENCE / "evidence_checksum_verification.json").write_text(
        json.dumps(chk, indent=2, sort_keys=False) + "\n")
    (EVIDENCE / "audit_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=False) + "\n")
    print(json.dumps({
        "all_686_reproduced": rep["all_686_reproduced"],
        "reported_total_686_checks": rep["reported_total_686_checks"],
        "checksums": [chk["checks_passed"], chk["checks_total"]],
        "adversarial": [adv["status"], adv["checks_passed"], adv["check_count"]],
        "findings": findings,
        "overall": summary["overall_certification"],
    }, indent=2))


if __name__ == "__main__":
    main()
