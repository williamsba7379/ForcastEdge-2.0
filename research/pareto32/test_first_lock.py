import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import first_lock
import timestamp_custody as tc


def valid_binding():
    return {
        "protocol": tc.BINDING_PROTOCOL,
        "season": 2026,
        "week": 16,
        "rehearsal": False,
        "locked": "2026-12-23T15:00:00Z",
        "cutoff": "2026-12-23T16:00:00Z",
        "canonical_digest": "c" * 64,
        "lock_sha256": "d" * 64,
        "execution_commit": "e" * 40,
        "source_manifest_sha256": "f" * 64,
        "snapshot_bundle_sha256": "1" * 64,
        "model_b_commit": "2" * 40,
        "model_b_sha256": "3" * 64,
        "collector": "collector-test",
    }


class FirstLockTests(unittest.TestCase):
    def test_local_filesystem_reservation_is_disabled(self):
        for fn in (first_lock.reserve, first_lock.require,
                   first_lock.reserve_binding, first_lock.require_binding):
            with self.assertRaises(first_lock.LegacyLocalFirstLockDisabled) as ctx:
                fn("/tmp/never-created", 16, "a" * 64)
            self.assertIn("LEGACY_LOCAL_FIRST_LOCK_DISABLED", str(ctx.exception))

    def test_attempt_id_is_deterministic_and_validated(self):
        one = first_lock.attempt_id("b" * 64, "e" * 40)
        two = first_lock.attempt_id("b" * 64, "e" * 40)
        self.assertEqual(one, two)
        self.assertRegex(one, r"^[0-9a-f]{64}$")
        self.assertNotEqual(one, first_lock.attempt_id("b" * 64, "f" * 40))
        with self.assertRaises(ValueError):
            first_lock.attempt_id("B" * 64, "e" * 40)
        with self.assertRaises(ValueError):
            first_lock.attempt_id("b" * 64, "e" * 39)

    def test_reservation_fields_bind_exact_binding(self):
        binding = valid_binding()
        fields = first_lock.reservation_fields(binding, "b" * 64, "e" * 40)
        self.assertEqual(fields["season"], 2026)
        self.assertEqual(fields["week"], 16)
        self.assertEqual(fields["binding_sha256"], "b" * 64)
        self.assertEqual(fields["canonical_digest"], "c" * 64)
        self.assertEqual(fields["lock_sha256"], "d" * 64)
        self.assertEqual(fields["execution_commit"], "e" * 40)
        self.assertEqual(fields["source_manifest_sha256"], "f" * 64)
        self.assertEqual(fields["snapshot_bundle_sha256"], "1" * 64)
        self.assertEqual(fields["locked_at"], "2026-12-23T15:00:00Z")
        self.assertEqual(fields["cutoff_at"], "2026-12-23T16:00:00Z")
        self.assertEqual(fields["collector"], "collector-test")
        self.assertEqual(fields["attempt_id"], first_lock.attempt_id("b" * 64, "e" * 40))

    def test_reservation_fields_reject_wrong_commit_and_invalid_binding(self):
        binding = valid_binding()
        with self.assertRaises(ValueError):
            first_lock.reservation_fields(binding, "b" * 64, "f" * 40)
        broken = dict(binding, cutoff="2026-12-23T16:00:01Z")
        with self.assertRaises(tc.CustodyError):
            first_lock.reservation_fields(broken, "b" * 64, "e" * 40)


if __name__ == "__main__":
    unittest.main()
