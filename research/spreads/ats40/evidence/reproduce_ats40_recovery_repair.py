#!/usr/bin/env python3
"""Run targeted ATS 4.0 recovery deadline/commitment repair checks."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ats40 import protocol as p40
from ats40 import repair_recovery_commitment_checks
from ats40.timeparse import zulu

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", default=str(HERE / "ats40_recovery_repair_checks.json"))
    args = parser.parse_args()
    result = repair_recovery_commitment_checks.run_recovery_commitment_checks()
    result["generated_at_utc"] = zulu(
        datetime.now(timezone.utc).replace(microsecond=0))
    result["repair_base_commit"] = \
        "fa099ff6753ba98cde0bc8553f4c72d6abd6c746"
    result["research_only"] = True
    result["no_bet"] = p40.NO_BET
    result["no_real_week17_week18_lock_created"] = True
    Path(args.out).write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("checks", result["checks_passed"], "/", result["check_count"],
          result["status"])
    if result["failed_checks"]:
        for key in result["failed_checks"]:
            print("FAILED", key)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
