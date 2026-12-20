"""End-to-end Pareto 3.2 integration tests with real lock, handoff, binding,
source manifest verification and mock reviewer API.

The only test double in the happy path is the deferred timestamp receipt
verification, because the local test clock is a synthetic future window date
and OpenSSL cannot sign at that future time. Real dual RFC 3161 cryptographic
verification and source-bundle binding are exercised in test_p32_crypto.py and
by the live test log. No production code has a test bypass.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import timestamp_custody as tc  # noqa: E402
import pilot_procedure as pilot  # noqa: E402
import integration  # noqa: E402
import first_lock  # noqa: E402
from custody_store import CustodyStoreError  # noqa: E402
import rehearse as rh  # noqa: E402
from schedule_verify import verify_schedule  # noqa: E402
from live_adapter import parse_utc  # noqa: E402
from custody import make_receipt_document  # noqa: E402

UTC = timezone.utc
CACHE_SOURCE = HERE.parents[3] / "modelb_work" / "cache_r2_6"
CAPTURE_NOW = rh.CAPTURE_NOW
LOCK_NOW = datetime(2026, 12, 23, 15, 0, 15, tzinfo=UTC)
VERIFY_NOW = datetime(2026, 12, 23, 15, 45, 0, tzinfo=UTC)
GRADE_NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)
RECEIPT_RECORDED = datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC)
COLLECTOR = "collector-test"
REVIEWER = "reviewer-synthetic"
REVIEWER_REPO = "reviewer-synthetic/pareto32-receipts"
REVIEWER_PATH = "week16/receipt.json"
MODEL_B_COMMIT = "d" * 40


def _iso(value):
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeStore:
    """In-memory implementation of the exact SupabaseCustodyStore contract."""

    def __init__(self, now=LOCK_NOW):
        self.now = now
        self.rows = {}
        self.calls = []

    def server_time(self):
        return _iso(self.now)

    def reserve(self, **fields):
        self.calls.append(("reserve", dict(fields)))
        season, week = fields["season"], fields["week"]
        cutoff = datetime(2026, 12, 23, 16, 0, 0, tzinfo=UTC) + timedelta(weeks=week - 16)
        start = cutoff - timedelta(hours=24)
        if self.now < start:
            raise CustodyStoreError("BEFORE_WINDOW", "server time is before capture window")
        if self.now >= cutoff:
            raise CustodyStoreError("DEADLINE_CLOSED", "server time is at or after cutoff")
        locked = parse_utc(fields["locked_at"])
        cut = parse_utc(fields["cutoff_at"])
        if cut != cutoff:
            raise CustodyStoreError("INVALID_CUTOFF", "cutoff differs from official cutoff")
        if locked < start or locked >= cutoff:
            raise CustodyStoreError("LOCK_OUTSIDE_WINDOW", "locked_at outside capture window")
        if locked > self.now:
            raise CustodyStoreError("LOCK_IN_FUTURE", "locked_at after server time")
        if (season, week) in self.rows:
            raise CustodyStoreError("RESERVATION_EXISTS", "first lock already reserved")
        row = dict(fields)
        row.update({
            "season": season, "week": week, "reserved_at": _iso(self.now),
            "server_now": _iso(self.now), "phase": "RESERVE",
            "window_start": _iso(start),
        })
        self.rows[(season, week)] = row
        return dict(row)

    def require_binding(self, *, phase="VERIFY", **fields):
        self.calls.append(("require_binding", dict(fields, phase=phase)))
        key = (fields["season"], fields["week"])
        if key not in self.rows:
            raise CustodyStoreError("RESERVATION_MISSING", "no reservation exists")
        row = self.rows[key]
        for name, value in fields.items():
            if row.get(name) != value:
                raise CustodyStoreError("BINDING_MISMATCH", f"field differs: {name}")
        if self.now < parse_utc(row["locked_at"]):
            raise CustodyStoreError("SERVER_TIME_BEFORE_LOCK", "server time before lock")
        if phase == "GRADE" and self.now < parse_utc(row["cutoff_at"]):
            raise CustodyStoreError("GRADE_BEFORE_CUTOFF", "grading before cutoff")
        out = dict(row)
        out["server_now"] = _iso(self.now)
        out["phase"] = phase
        return out


def build_base_fixture(root: Path):
    if not CACHE_SOURCE.is_dir():
        raise unittest.SkipTest(f"synthetic rehearsal cache missing: {CACHE_SOURCE}")
    cache_dir = root / "cache"
    rh._make_synthetic_cache(CACHE_SOURCE, cache_dir)
    schedule_path = pilot.REPO_ROOT / "data" / "nfl-schedule.json"
    independent = cache_dir / "games.csv.gz"
    schedule_doc = verify_schedule(schedule_path, independent, 2026, 16)
    if schedule_doc["status"] != "VERIFIED":
        raise RuntimeError("fixture schedule did not verify")
    schedule = {g["game_id"]: g for g in schedule_doc["games"]}
    for info in schedule.values():
        info["kickoff"] = parse_utc(info["kickoff_utc"])
    weather_doc = rh._make_synthetic_weather(schedule)
    weather_path = rh._install_synthetic_weather(cache_dir, weather_doc)
    cutoff = pilot.pilot_window(16)[1]
    frozen = rh._make_frozen_card(cache_dir, schedule, cutoff)
    frozen_path = root / "model_b.json"
    frozen_path.write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")
    inputs = rh.build_live_inputs(
        schedule_path, independent, frozen_path, cache_dir, weather_path,
        now=CAPTURE_NOW, week=16,
    )
    pilot_dir = root / "pilot"
    pilot_dir.mkdir()
    rh.write_json_once(pilot_dir / "slate.json", inputs["slate"])
    rh.write_json_once(pilot_dir / "feed.json", inputs["feed"])
    files = [
        ("synthetic_schedule", schedule_path, "schedule_snapshot", "2026-12-23T13:00:00Z"),
        ("synthetic_nflverse_schedule", independent, "independent_schedule", ""),
        ("synthetic_frozen_model_b", frozen_path, "frozen_model_b_archive", "2026-12-23T14:00:00Z"),
        ("synthetic_weather", weather_path, "weather_snapshot", ""),
        ("synthetic_cache_manifest", cache_dir / "input_manifest.json", "input_manifest", ""),
    ]
    rh._build_source_snapshots(pilot_dir, files, CAPTURE_NOW)
    rh._write_finals(pilot_dir / "finals.json", schedule)
    return {
        "pilot_dir": pilot_dir,
        "model_b": frozen_path,
        "execution_commit": pilot.repo_head(pilot.REPO_ROOT),
    }


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._class_tmp = tempfile.TemporaryDirectory(prefix="pareto32-e2e-base-")
        cls.base = build_base_fixture(Path(cls._class_tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._class_tmp.cleanup()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pareto32-e2e-")
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)
        self.pilot_dir = self.work / "pilot"
        shutil.copytree(self.base["pilot_dir"], self.pilot_dir)
        self.model_b = self.work / "model_b.json"
        shutil.copy2(self.base["model_b"], self.model_b)
        self.commit = self.base["execution_commit"]
        self.store = FakeStore(now=LOCK_NOW)
        self.mock = rh.MockGitHub()
        self.addCleanup(self.mock.close)
        self.timestamp_calls = []
        self.receipts = [
            {"authority": "freetsa", "response": str(self.work / "freetsa.tsr"),
             "request": str(self.work / "freetsa.tsq")},
            {"authority": "open-tsa", "response": str(self.work / "open-tsa.tsr"),
             "request": str(self.work / "open-tsa.tsq")},
        ]
        self.receipt_sha = rh._sha("pareto32-synthetic-receipt-commit")
        self.lock_result = integration.lock(
            self.pilot_dir, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
            self.model_b, MODEL_B_COMMIT, store=self.store,
        )
        self.handoff = json.loads((self.pilot_dir / "handoff.json").read_text(encoding="utf-8"))
        receipt_doc = make_receipt_document(self.handoff, _iso(RECEIPT_RECORDED))
        self.mock.register(
            REVIEWER_REPO, self.receipt_sha, REVIEWER_PATH, receipt_doc, REVIEWER,
            _iso(RECEIPT_RECORDED + timedelta(seconds=5)),
            "Synthetic Pareto 3.2 independent receipt (TEST ONLY)",
        )

    def timestamp_ok(self, binding_path, **kwargs):
        self.timestamp_calls.append(dict(kwargs))
        if kwargs.get("allow_rehearsal") is not False:
            raise AssertionError("allow_rehearsal must be false")
        if kwargs.get("require_rfc3161") != 2:
            raise AssertionError("require_rfc3161 must be 2")
        binding = tc.load_binding(Path(binding_path))
        materials = tc.verify_binding_materials(
            binding, handoff=kwargs["handoff"], lock_path=kwargs["lock_path"],
            model_b_path=kwargs["model_b_path"], manifest_path=kwargs["manifest_path"],
            snapshot_dir=kwargs["snapshot_dir"], now=kwargs["now"],
        )
        return {
            "status": "TIMESTAMP_CUSTODY_VERIFIED",
            "binding_sha256": tc.sha256_file(Path(binding_path)),
            "week": binding["week"],
            "locked": binding["locked"],
            "cutoff": binding["cutoff"],
            "rehearsal": False,
            "materials": materials,
            "rfc3161": [
                {"authority": r["authority"], "response_sha256": "0" * 64,
                 "gen_time": "2026-12-23T15:10:00.000000Z"}
                for r in kwargs["rfc3161"]
            ],
            "ots": None,
            "policy": {"require_rfc3161": 2, "require_ots": False,
                       "trusted_authorities": ["freetsa", "open-tsa", "sigstore"]},
            "verified_at": kwargs["now"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    def verify_args(self, **kwargs):
        args = dict(
            directory=self.pilot_dir, repo=pilot.REPO_ROOT, commit=self.commit,
            model_b=self.model_b, receipts=self.receipts,
            reviewer_repo=REVIEWER_REPO, reviewer_commit=self.receipt_sha,
            reviewer_path=REVIEWER_PATH, reviewer=REVIEWER, week=16,
            store=self.store, api_base=self.mock.base_url,
        )
        args.update(kwargs)
        return args

    def test_lock_reserves_first_and_writes_exact_bound_artifacts(self):
        result = self.lock_result
        self.assertEqual(result["status"], "LOCKED")
        self.assertEqual(result["attempt_id"], first_lock.attempt_id(result["binding_sha256"], self.commit))
        self.assertEqual(result["reservation"]["phase"], "RESERVE")
        self.assertEqual(result["reservation"]["binding_sha256"], result["binding_sha256"])
        binding = tc.load_binding(self.pilot_dir / "binding.json")
        self.assertFalse(binding["rehearsal"])
        self.assertEqual(binding["cutoff"], "2026-12-23T16:00:00Z")
        self.assertEqual(tc.sha256_file(self.pilot_dir / "binding.json"), result["binding_sha256"])
        self.assertEqual(tc.sha256_file(self.pilot_dir / "pilot-16.json"), binding["lock_sha256"])
        self.assertTrue((self.pilot_dir / "handoff.json").is_file())
        self.assertEqual(len(self.store.rows), 1)

    def test_second_host_same_week_is_rejected_without_writing_files(self):
        loser = self.work / "loser"
        shutil.copytree(self.base["pilot_dir"], loser)
        other_store = FakeStore(now=LOCK_NOW)
        other_store.rows.update(self.store.rows)
        with self.assertRaises(CustodyStoreError) as ctx:
            integration.lock(
                loser, pilot.REPO_ROOT, self.commit, COLLECTOR, "reviewer-other",
                self.model_b, MODEL_B_COMMIT, store=other_store,
            )
        self.assertEqual(ctx.exception.code, "RESERVATION_EXISTS")
        for name in ("pilot-16.json", "handoff.json", "binding.json"):
            self.assertFalse((loser / name).exists(), name)

    def test_lock_before_window_and_at_cutoff_write_nothing(self):
        for moment, expected in (
            (datetime(2026, 12, 22, 15, 59, 59, tzinfo=UTC), "window"),
            (datetime(2026, 12, 23, 16, 0, 0, tzinfo=UTC), "window"),
            (datetime(2026, 12, 23, 16, 0, 1, tzinfo=UTC), "window"),
        ):
            work = self.work / f"early-{moment.timestamp()}"
            shutil.copytree(self.base["pilot_dir"], work)
            store = FakeStore(now=moment)
            with self.assertRaises(Exception) as ctx:
                integration.lock(
                    work, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
                    self.model_b, MODEL_B_COMMIT, store=store,
                )
            self.assertIn(expected, str(ctx.exception).lower())
            for name in ("pilot-16.json", "handoff.json", "binding.json"):
                self.assertFalse((work / name).exists(), name)

    def test_lock_without_store_config_fails_closed(self):
        work = self.work / "nostore"
        shutil.copytree(self.base["pilot_dir"], work)
        env = {k: v for k, v in os.environ.items()
               if k not in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "PARETO32_CUSTODY_JWT")}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(CustodyStoreError) as ctx:
                integration.lock(
                    work, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
                    self.model_b, MODEL_B_COMMIT,
                )
        self.assertEqual(ctx.exception.code, "CONFIG_MISSING")
        self.assertFalse((work / "pilot-16.json").exists())

    def test_lock_rejects_tampered_source_manifest_before_reservation(self):
        work = self.work / "badmanifest"
        shutil.copytree(self.base["pilot_dir"], work)
        manifest_path = work / "source_snapshot_manifest.csv"
        manifest_path.write_text(
            re.sub(r"[0-9a-f]{64}", "0" * 64, manifest_path.read_text(encoding="utf-8"), count=1),
            encoding="utf-8",
        )
        store = FakeStore(now=LOCK_NOW)
        with self.assertRaises(Exception):
            integration.lock(
                work, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
                self.model_b, MODEL_B_COMMIT, store=store,
            )
        self.assertEqual(store.calls, [])
        for name in ("pilot-16.json", "handoff.json", "binding.json"):
            self.assertFalse((work / name).exists(), name)

    def test_verify_success_uses_real_source_bundle_and_all_bindings(self):
        self.store.now = VERIFY_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            result = integration.verify(**self.verify_args())
        self.assertEqual(result["status"], "INTEGRATED_VERIFIED")
        self.assertEqual(result["phase"], "VERIFY")
        self.assertEqual(len(result["timestamp"]["rfc3161"]), 2)
        self.assertEqual(result["timestamp"]["materials"]["source_manifest_match"], True)
        self.assertEqual(result["timestamp"]["materials"]["snapshot_bundle_match"], True)
        self.assertEqual(result["reservation"]["phase"], "VERIFY")
        self.assertEqual(result["review"]["status"], "INDEPENDENT_RECEIPT_VERIFIED")
        call = self.timestamp_calls[0]
        self.assertEqual(call["require_rfc3161"], 2)
        self.assertIs(call["allow_rehearsal"], False)
        self.assertEqual(Path(call["manifest_path"]).name, "source_snapshot_manifest.csv")
        self.assertEqual(Path(call["snapshot_dir"]).name, "source_snapshots")

    def test_verify_requires_two_distinct_receipts_with_original_requests(self):
        self.store.now = VERIFY_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            duplicate = [dict(self.receipts[0]), dict(self.receipts[0])]
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args(receipts=duplicate))
            self.assertEqual(ctx.exception.code, "RECEIPT_DUPLICATE_AUTHORITY")
            only_one = [dict(self.receipts[0])]
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args(receipts=only_one))
            self.assertEqual(ctx.exception.code, "RECEIPT_MISSING")
            no_request = [dict(self.receipts[0]), dict(self.receipts[1], request="")]
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args(receipts=no_request))
            self.assertEqual(ctx.exception.code, "RECEIPT_INVALID")
            extra_key = [dict(self.receipts[0], extra="x"), dict(self.receipts[1])]
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args(receipts=extra_key))
            self.assertEqual(ctx.exception.code, "RECEIPT_INVALID")
        self.assertEqual(self.timestamp_calls, [])

    def test_verify_rejects_altered_binding_and_missing_reservation(self):
        self.store.now = VERIFY_NOW
        binding_path = self.pilot_dir / "binding.json"
        binding = tc.load_binding(binding_path)
        binding["collector"] = "other-collector"
        tc.write_once(binding_path, tc.binding_bytes(binding)) if not binding_path.exists() else binding_path.write_bytes(tc.binding_bytes(binding))
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(CustodyStoreError) as ctx:
                integration.verify(**self.verify_args())
        self.assertEqual(ctx.exception.code, "BINDING_MISMATCH")

        # Missing reservation on another week.
        week17 = self.work / "week17"
        week17.mkdir()
        for name in ("pilot-16.json", "handoff.json", "binding.json"):
            (week17 / name).write_bytes((self.pilot_dir / name).read_bytes())
        # Binding is week 16, so week mismatch is caught before the store.
        with self.assertRaises(tc.CustodyError):
            integration.verify(**self.verify_args(directory=week17, week=17))

    def test_verify_rejects_tampered_snapshot_manifest_model_b_and_missing_week(self):
        self.store.now = VERIFY_NOW
        snap = self.pilot_dir / "source_snapshots" / self.base["model_b"].name
        original = snap.read_bytes()
        snap.write_bytes(original + b"\n")
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(Exception):
                integration.verify(**self.verify_args())
        snap.write_bytes(original)
        self.assertEqual(self.timestamp_calls, [])

        manifest = self.pilot_dir / "source_snapshot_manifest.csv"
        original_manifest = manifest.read_bytes()
        manifest.write_bytes(original_manifest + b"\n")
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(Exception):
                integration.verify(**self.verify_args())
        manifest.write_bytes(original_manifest)

        model_b = self.model_b.read_bytes()
        self.model_b.write_bytes(model_b + b"\n")
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args())
        self.assertEqual(ctx.exception.code, "BINDING_MISMATCH")
        self.model_b.write_bytes(model_b)

        (self.pilot_dir / "missing-week.json").write_text('{"status":"MISSING_WEEK"}\n', encoding="utf-8")
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args())
        self.assertEqual(ctx.exception.code, "MISSING_WEEK")

    def test_verify_rejects_rehearsal_binding(self):
        self.store.now = VERIFY_NOW
        binding_path = self.pilot_dir / "binding.json"
        binding = tc.load_binding(binding_path)
        binding["rehearsal"] = True
        binding_path.write_bytes(tc.binding_bytes(binding))
        with self.assertRaises(tc.CustodyError) as ctx:
            integration.verify(**self.verify_args())
        self.assertEqual(ctx.exception.code, "REHEARSAL_BINDING")

    def test_verify_rejects_bad_timestamp_and_unavailable_reviewer(self):
        self.store.now = VERIFY_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=tc.CustodyError("LATE_RECEIPT", "late")):
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.verify(**self.verify_args())
        self.assertEqual(ctx.exception.code, "LATE_RECEIPT")
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(Exception):
                integration.verify(**self.verify_args(reviewer_commit="0" * 40))
            with self.assertRaises(Exception):
                integration.verify(**self.verify_args(reviewer="someone-other"))

    def test_grade_success_after_cutoff_and_duplicate_rejection(self):
        self.store.now = GRADE_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            result = integration.grade(**self.verify_args(finals=self.pilot_dir / "finals.json"))
        self.assertEqual(result["status"], "GRADED")
        self.assertTrue((self.pilot_dir / "grade-16.json").is_file())
        self.assertEqual(result["reservation"]["phase"], "GRADE")
        self.assertEqual(result["grade"]["digest"], self.handoff["canonical_digest"])
        self.assertEqual(set(result["grade"]["wins"]), {"B", "Select", "Trend", "Trench", "TwoSignals"})
        grade_bytes = (self.pilot_dir / "grade-16.json").read_bytes()
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(tc.CustodyError) as ctx:
                integration.grade(**self.verify_args(finals=self.pilot_dir / "finals.json"))
        self.assertEqual(ctx.exception.code, "DUPLICATE_GRADE")
        self.assertEqual((self.pilot_dir / "grade-16.json").read_bytes(), grade_bytes)

    def test_grade_before_cutoff_bad_timestamp_or_bad_reviewer_writes_no_grade(self):
        self.store.now = VERIFY_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(CustodyStoreError) as ctx:
                integration.grade(**self.verify_args(finals=self.pilot_dir / "finals.json"))
        self.assertEqual(ctx.exception.code, "GRADE_BEFORE_CUTOFF")
        self.assertFalse((self.pilot_dir / "grade-16.json").exists())

        self.store.now = GRADE_NOW
        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=tc.CustodyError("LATE_RECEIPT", "late")):
            with self.assertRaises(tc.CustodyError):
                integration.grade(**self.verify_args(finals=self.pilot_dir / "finals.json"))
        self.assertFalse((self.pilot_dir / "grade-16.json").exists())

        with patch.object(integration.tc, "verify_timestamp_bundle", side_effect=self.timestamp_ok):
            with self.assertRaises(Exception):
                integration.grade(**self.verify_args(finals=self.pilot_dir / "finals.json", reviewer_commit="1" * 40))
        self.assertFalse((self.pilot_dir / "grade-16.json").exists())

    def test_source_bundle_tamper_and_missing_manifest_rejected_at_lock(self):
        work = self.work / "badlock"
        shutil.copytree(self.base["pilot_dir"], work)
        snap = work / "source_snapshots" / self.base["model_b"].name
        snap.write_bytes(snap.read_bytes() + b"\n")
        store = FakeStore(now=LOCK_NOW)
        with self.assertRaises(Exception):
            integration.lock(
                work, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
                self.model_b, MODEL_B_COMMIT, store=store,
            )
        self.assertEqual(store.calls, [])
        self.assertFalse((work / "binding.json").exists())

    def test_legacy_grading_and_local_reservation_are_disabled(self):
        for fn in (pilot.grade_pilot, pilot._legacy_grade_pilot):
            with self.assertRaises(pilot.CustodyError) as ctx:
                fn(self.pilot_dir, self.pilot_dir / "finals.json", pilot.REPO_ROOT, 16,
                   self.commit, REVIEWER_REPO, self.receipt_sha, REVIEWER_PATH, REVIEWER)
            self.assertIn("LEGACY_GRADING_DISABLED", str(ctx.exception))
        self.assertFalse((self.pilot_dir / "grade-16.json").exists())
        with self.assertRaises(first_lock.LegacyLocalFirstLockDisabled):
            first_lock.reserve(self.work / "local", 16, "a" * 64)
        # Legacy local lock is disabled too: no un-reserved lock may be written.
        legacy_dir = self.work / "legacy-lock"
        shutil.copytree(self.base["pilot_dir"], legacy_dir)
        with self.assertRaises(pilot.CustodyError) as ctx:
            pilot.lock_pilot(legacy_dir, pilot.REPO_ROOT, self.commit, COLLECTOR, REVIEWER,
                             16, datetime(2026, 12, 23, 15, 0, tzinfo=UTC))
        self.assertIn("LEGACY_LOCAL_LOCK_DISABLED", str(ctx.exception))
        proc_lock = subprocess.run(
            [sys.executable, str(Path(pilot.__file__)), "lock",
             "--dir", str(legacy_dir), "--execution-commit", self.commit,
             "--collector", COLLECTOR, "--reviewer", REVIEWER, "--week", "16"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc_lock.returncode, 1, proc_lock.stdout + proc_lock.stderr)
        self.assertIn("LEGACY_LOCAL_LOCK_DISABLED", proc_lock.stdout + proc_lock.stderr)
        for name in ("pilot-16.json", "handoff.json", "binding.json", "grade-16.json"):
            self.assertFalse((legacy_dir / name).exists(), name)
        proc = subprocess.run(
            [sys.executable, str(Path(pilot.__file__)), "grade",
             "--dir", str(self.pilot_dir), "--finals", str(self.pilot_dir / "finals.json"),
             "--execution-commit", self.commit, "--receipt-repo", REVIEWER_REPO,
             "--receipt-commit", self.receipt_sha, "--receipt-path", REVIEWER_PATH,
             "--reviewer", REVIEWER],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("LEGACY_GRADING_DISABLED", proc.stdout + proc.stderr)
        self.assertFalse((self.pilot_dir / "grade-16.json").exists())


if __name__ == "__main__":
    unittest.main()
