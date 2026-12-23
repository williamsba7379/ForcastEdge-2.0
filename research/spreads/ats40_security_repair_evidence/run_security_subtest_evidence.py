#!/usr/bin/env python3
"""Run the 7 new security tests and capture every primary/Path subtest result.

Research only. NO BET. Uses only temporary synthetic resources.
"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.subtests = []
        self.test_cases = []

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        self.subtests.append({
            "test": test.id(),
            "subtest": subtest._subDescription(),
            "status": "PASS" if err is None else "FAIL",
            "error": (None if err is None
                      else "%s: %s" % (err[0].__name__, err[1])),
        })

    def addSuccess(self, test):
        super().addSuccess(test)
        self.test_cases.append({
            "test": test.id(),
            "status": "PASS",
        })

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.test_cases.append({
            "test": test.id(),
            "status": "FAIL",
            "error": "%s: %s" % (err[0].__name__, err[1]),
        })

    def addError(self, test, err):
        super().addError(test, err)
        self.test_cases.append({
            "test": test.id(),
            "status": "ERROR",
            "error": "%s: %s" % (err[0].__name__, err[1]),
        })


def main():
    suite = unittest.defaultTestLoader.loadTestsFromName(
        "ats40.test_ats40_commitment_security")
    runner = unittest.TextTestRunner(
        verbosity=2, resultclass=RecordingResult, stream=sys.stdout)
    result = runner.run(suite)
    out = {
        "version": "ats40-new-security-subtests-1.0",
        "generated_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"),
        "research_only": True,
        "no_bet": "NO BET",
        "tests_run": result.testsRun,
        "test_cases": result.test_cases,
        "subtests_total": len(result.subtests),
        "subtests_passed": sum(
            1 for x in result.subtests if x["status"] == "PASS"),
        "subtests_failed": sum(
            1 for x in result.subtests if x["status"] != "PASS"),
        "subtests": result.subtests,
        "tests_ok": result.wasSuccessful(),
    }
    (HERE / "new_security_subtests.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n")
    print("SECURITY_SUBTESTS", out["tests_run"], out["subtests_passed"],
          "/", out["subtests_total"], "tests_ok", out["tests_ok"])
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
