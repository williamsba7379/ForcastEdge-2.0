#!/usr/bin/env python3
"""Run all ATS 4.0 final-readiness targeted check matrices and write evidence.

Research only, NO BET. All resources are isolated temporary files or isolated
bare Git repositories. No real Week 17/18 lock or grade is created.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from ats36 import custody
from ats40 import (
    readiness,
    repair_anchor_checks,
    repair_deadline_checks,
    repair_readiness_checks,
    repair_recovery_checks,
    repair_reservation_checks,
)
from ats40 import protocol as p40
from ats40.timeparse import zulu

HERE = Path(__file__).resolve().parent


def _dump(name, obj):
    path = HERE / name
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    print(name, "written", path.stat().st_size, "bytes")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(HERE / "ats40_repair_checks.json"))
    args = parser.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    results = {
        "version": "ats40-repair-checks-1.0",
        "generated_at_utc": zulu(now),
        "research_only": True,
        "no_bet": p40.NO_BET,
        "no_real_week17_week18_lock_created": True,
        "repairs": {
            "ATS40-01": repair_deadline_checks.run_deadline_crossing_checks(),
            "ATS40-02": repair_recovery_checks.run_sigkill_recovery_checks(),
            "ATS40-03": repair_reservation_checks.run_remote_reservation_checks(),
            "ATS40-04": repair_anchor_checks.run_anchor_parity_checks(),
            "ATS40-05": repair_readiness_checks.run_week_readiness_checks(),
        },
    }
    total = sum(v["check_count"] for v in results["repairs"].values())
    passed = sum(v["checks_passed"] for v in results["repairs"].values())
    results["checks_total"] = total
    results["checks_passed"] = passed
    results["failed_checks"] = {
        k: v["failed_checks"] for k, v in results["repairs"].items()
        if v["failed_checks"]
    }
    results["status"] = "PASS" if passed == total else "FAIL"
    Path(args.out).write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    print("checks", passed, "/", total, results["status"])

    # Real Week 17/18 readiness evidence; no file or lock is created.
    plans = {
        "week17_plan.json": readiness.execution_plan(2026, 17),
        "week18_plan.json": readiness.execution_plan(2026, 18),
    }
    for name, doc in plans.items():
        _dump(name, doc)
    archive = os.environ.get("ATS40_READINESS_ARCHIVE")
    store = os.environ.get("ATS40_READINESS_STORE")
    anchors = None
    if archive and store:
        anchors = custody.load_anchors()
    check17 = readiness.week_readiness_check(
        17, now_utc=zulu(now), archive_root=archive or None,
        anchors=anchors, evidence_store=store or None,
        allow_synthetic=False)
    _dump("week17_readiness_check.json", check17)
    print("week17 readiness phase:", check17["phase"],
          "ready:", check17["ready_to_publish_now"],
          "premature_lock_created:", check17["premature_lock_created"])
    return 0 if results["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
