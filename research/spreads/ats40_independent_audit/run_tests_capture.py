#!/usr/bin/env python3
"""Run audit-selected unittest modules and capture every primary/Path subtest."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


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
        self.test_cases.append({"test": test.id(), "status": "PASS"})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.test_cases.append({
            "test": test.id(), "status": "FAIL",
            "error": "%s: %s" % (err[0].__name__, err[1])})

    def addError(self, test, err):
        super().addError(test, err)
        self.test_cases.append({
            "test": test.id(), "status": "ERROR",
            "error": "%s: %s" % (err[0].__name__, err[1])})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("modules", nargs="+")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite()
    for name in args.modules:
        suite.addTests(loader.loadTestsFromName(name))
    runner = unittest.TextTestRunner(
        verbosity=2, resultclass=RecordingResult, stream=sys.stdout)
    result = runner.run(suite)
    out = {
        "version": "ats40-independent-audit-subtests-1.0",
        "generated_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"),
        "modules": args.modules,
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
    Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print("AUDIT_CAPTURE", out["tests_run"], "tests,",
          out["subtests_passed"], "/", out["subtests_total"], "subtests;",
          "tests_ok", out["tests_ok"])
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
