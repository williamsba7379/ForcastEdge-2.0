#!/usr/bin/env python3
"""Run the Unified NFL Research Integration 4.2 offline test suite.

Research only. NO BET. No production service, paid service, or external
network is used. Loopback fixture servers are local only.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(PKG / "tests"), pattern="test_unified_nfl_4_2.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
