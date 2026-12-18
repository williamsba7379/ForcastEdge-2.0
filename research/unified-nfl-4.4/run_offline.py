#!/usr/bin/env python3
"""Run the 4.4 local test suite."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(PKG / "tests"), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
