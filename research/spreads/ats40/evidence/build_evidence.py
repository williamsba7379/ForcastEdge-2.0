#!/usr/bin/env python3
"""Generate ATS 4.0 execution evidence JSON files (research only, NO BET)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from ats40 import package_fixture, rehearsals, verify_package

HERE = Path(__file__).resolve().parent
CODE_REPO = str(HERE.parents[3])
DEV_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"


def _dump(name, obj):
    path = HERE / name
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    print(name, "written", path.stat().st_size, "bytes")


def main():
    # 1) Full Week 17 and Week 18 synthetic operational rehearsals.
    reh = rehearsals.run_all_rehearsals()
    _dump("ats40_rehearsals_week17_week18.json", reh)

    # 2) Synthetic Week 17 and Week 18 packages verified by the generalized
    #    ATS 4.0 package verifier (no Week 16 path hardcoding).
    with tempfile.TemporaryDirectory(prefix="ats40_evidence_pkgs_") as td:
        base = Path(td)
        for week in (17, 18):
            info = package_fixture.build_synthetic_package(
                base / f"package_w{week}", base / f"roots_w{week}",
                week, CODE_REPO, DEV_COMMIT)
            report = verify_package.verify_live_package(
                info["package"], info["roots_out"], CODE_REPO, DEV_COMMIT,
                season=2026, week=week, root_overrides=info["root_overrides"])
            _dump(f"ats40_synthetic_package_verify_week{week}.json", report)

    # 3) Live immutable Week 16 package verified with ATS 4.0 generalized
    #    verifier using environment paths from prior ATS 3.9 reproduction.
    live_pkg = os.environ.get("ATS40_LIVE_PACKAGE")
    roots = os.environ.get("ATS40_ROOTS_DIR")
    code_repo = os.environ.get("ATS40_CODE_REPO")
    dev_commit = os.environ.get("ATS40_DEV_COMMIT")
    live_repo = os.environ.get("ATS40_LIVE_REPO")
    live_commit = os.environ.get("ATS40_LIVE_COMMIT")
    repro_dir = os.environ.get("ATS40_REPRO_DIR")
    if live_pkg and roots and code_repo and dev_commit:
        report = verify_package.verify_live_package(
            live_pkg, roots, code_repo, dev_commit,
            season=2026, week=16, live_repo=live_repo,
            live_commit=live_commit, repro_dir=repro_dir)
        _dump("ats40_live_week16_verify.json", report)
    else:
        print("live Week 16 verify skipped: ATS40_LIVE_PACKAGE env not set")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
