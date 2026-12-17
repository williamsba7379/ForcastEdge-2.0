#!/usr/bin/env python3
"""Run the Injury Intelligence 1.1 offline regression tests (no network needed)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent
REPO = PKG.parents[1]


def main() -> int:
    os.chdir(REPO)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(PKG / "scripts"))
    suite = unittest.defaultTestLoader.discover(str(PKG / "tests"), pattern="test_*.py", top_level_dir=str(PKG / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"Injury Intelligence 1.1 offline test summary: ran={result.testsRun} "
          f"failures={len(result.failures)} errors={len(result.errors)} skipped={len(result.skipped)}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
