import unittest
from pathlib import Path

from .build_data import ROOT


class ProtocolTests(unittest.TestCase):
    def test_protocol_locked_before_2027(self):
        text = (ROOT / "protocol_2027.md").read_text()
        self.assertIn("Locked: 2026-12-19", text)
        self.assertIn("before any 2027 outcome is accessed", text)
        self.assertIn("Primary endpoint", text)
        self.assertIn("seed 2027", text)
        self.assertIn("NO BET", text)
        self.assertIn("independent review", text)

    def test_no_2027_data_in_committed_inputs(self):
        from .repairs import read_dict
        inputs = read_dict(ROOT.parent / "ats3/inputs.csv", "game")
        self.assertFalse(any(g[:4] == "2027" for g in inputs))
        self.assertEqual(max(g[:7] for g in inputs), "2026_14")
