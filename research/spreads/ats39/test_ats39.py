"""ATS 3.9 prospective policy, runtime, verification and packaging tests (NO BET)."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from ats38 import hardening as h
from ats38 import protocol as p38
from ats39 import policy
from ats39 import protocol as p39
from ats39 import runtime
from ats39 import standalone
from ats39 import verify_package as vp39

ABSENT = {"independent_human_evidence_review": False,
          "human_evidence_review_status": "NOT_PERFORMED"}
PERFORMED = {"independent_human_evidence_review": True,
             "human_evidence_review_status": "PERFORMED"}


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_json(path, obj):
    return _write(path, json.dumps(obj, indent=2, sort_keys=True) + "\n")


def _fixture(td):
    """Create a small synthetic immutable source package and metadata files."""
    base = Path(td)
    source = base / "source"
    monday_sha = "1" * 40
    early_sha = "2" * 40
    monday_time = "2026-12-21T15:45:19Z"
    early_time = "2026-12-22T14:45:19Z"
    late_sha = "3" * 64
    monday_csv = _write(source / f"artifacts/provenance/nfldata_games_monday_{monday_sha}.csv",
                        "game_id,spread_line\n2026_16_A_B,-1.5\n")
    early_csv = _write(source / f"artifacts/provenance/nfldata_games_early_{early_sha}.csv",
                       "game_id,spread_line\n2026_16_A_B,-2.0\n")
    late_csv = _write(source / f"artifacts/store/snapshots/{late_sha}.bin",
                      "game_id,spread_line\n2026_16_A_B,-3.0\n")
    lock = _write(source / "artifacts/archive/2026/week-16/lock.json",
                  '{"synthetic":"lock"}\n')
    archive_manifest = _write(source / "artifacts/archive/archive_manifest.jsonl",
                              '{"synthetic":"manifest"}\n')
    prov = {
        "version": "ats37-week16-feature-provenance-1.0",
        "development_commit": "56172bc365918d6ad22f077d93dd3721d8e86c8e",
        "locked_pipeline_code_sha256": {"ats3/models.py": "a" * 64},
        "raw_stats": [{"file": "stats_team_week_2022.csv.gz", "sha256": "b" * 64}],
        "games": [{"game_id": "2026_16_A_B"}],
        "feature_rows_sha256": "c" * 64,
        "flags": dict(ABSENT),
        "market_snapshots": {
            "monday": {
                "path": "/workspace/old/scratch/nfldata_games_monday_" + monday_sha + ".csv",
                "sha256": h.sha256_file(monday_csv), "bytes": monday_csv.stat().st_size,
                "commit_sha": monday_sha, "commit_time_utc": monday_time,
            },
            "early": {
                "path": "/workspace/old/scratch/nfldata_games_early_" + early_sha + ".csv",
                "sha256": h.sha256_file(early_csv), "bytes": early_csv.stat().st_size,
                "commit_sha": early_sha, "commit_time_utc": early_time,
            },
            "late": {
                "path": "/workspace/old/scratch/" + late_sha + ".bin",
                "sha256": h.sha256_file(late_csv), "bytes": late_csv.stat().st_size,
                "seq": 10, "record_sha256": "d" * 64,
                "retrieved_at_utc": "2026-12-23T08:55:38.415Z",
                "source_id": "nfldata_games_raw",
            },
        },
    }
    _write_json(source / "artifacts/work/feature_provenance.json", prov)
    _write_json(source / "artifacts/work/schedule_coverage.json", {
        "schedule_snapshot_path": "/workspace/old/forecastedge-ats37/data/nfl-schedule.json",
        "week16": {"games": []},
    })
    standalone._recompute_package_manifest(source)
    monday_meta = _write_json(base / "monday_meta_raw.json", {
        "sha": monday_sha,
        "commit": {"committer": {"date": monday_time}},
    })
    early_meta = _write_json(base / "early_meta_raw.json", {
        "sha": early_sha,
        "commit": {"committer": {"date": early_time}},
    })
    return {
        "source": source,
        "monday_meta": monday_meta,
        "early_meta": early_meta,
        "monday_csv": monday_csv,
        "early_csv": early_csv,
        "late_csv": late_csv,
        "lock": lock,
        "archive_manifest": archive_manifest,
    }


def _build_fixture(td):
    fx = _fixture(td)
    bundle = Path(td) / "bundle"
    report = standalone.build_standalone_bundle(
        fx["source"], bundle, monday_meta=fx["monday_meta"], early_meta=fx["early_meta"])
    fx.update({"bundle": bundle, "build_report": report})
    return fx


class ATS39Tests(unittest.TestCase):
    def test_01_protocol_approval_prospective_and_docs(self):
        self.assertEqual(p39.NO_BET, "NO BET")
        self.assertEqual(p39.SEASON, 2026)
        self.assertEqual(p39.WEEK, 16)
        self.assertTrue(p39.NO_2027)
        self.assertTrue(p39.ORIGINAL_2027_PROTOCOL_PRESERVED)
        self.assertEqual(p39.HUMAN_REVIEW_POLICY, "DISCLOSED_ABSENCE_ALLOWED")
        self.assertEqual(p39.HUMAN_REVIEW_POLICY_APPROVAL,
                         "USER_APPROVED_OPTION_B_PROSPECTIVE_ONLY")
        self.assertTrue(p39.APPLIES_PROSPECTIVELY_ONLY)
        self.assertFalse(p39.RETROACTIVE_POLICY_APPLICATION)
        self.assertEqual(p39.ALLOWED_HUMAN_REVIEW_CLAIMS,
                         ((True, "PERFORMED"), (False, "NOT_PERFORMED")))
        root = Path(__file__).resolve().parent
        self.assertEqual(list(root.glob("**/lock.json")), [])
        for name in ("PROTOCOL.md", "RUNBOOK.md", "README.md", "POLICY_APPROVAL.md"):
            self.assertTrue((root / name).is_file(), name)
        protocol_text = (root / "PROTOCOL.md").read_text(encoding="utf-8")
        runbook_text = (root / "RUNBOOK.md").read_text(encoding="utf-8")
        approval_text = (root / "POLICY_APPROVAL.md").read_text(encoding="utf-8")
        for text in (protocol_text, runbook_text, approval_text):
            self.assertIn("DISCLOSED_ABSENCE_ALLOWED", text)
            self.assertIn("prospective", text.lower())
            self.assertIn("NO BET", text)
        self.assertIn("I approve Option B", approval_text)
        self.assertIn("not retroactive", approval_text.lower())
        # ATS 3.8 draft remains historical and marked DRAFT, not silently upgraded.
        draft = root.parent / "ats38/PROTOCOL_CLARIFICATION_DRAFT.md"
        self.assertTrue(draft.is_file())
        self.assertIn("DRAFT ONLY", draft.read_text(encoding="utf-8"))

    def test_02_policy_accepts_both_consistent_pairs_and_fails_closed(self):
        absent = policy.evaluate_human_review(ABSENT)
        self.assertTrue(absent["allowed"])
        self.assertFalse(absent["human_evidence_review_performed"])
        self.assertTrue(absent["disclosure_required"])
        self.assertEqual(absent["policy"], "DISCLOSED_ABSENCE_ALLOWED")
        self.assertTrue(absent["prospective_only"])
        self.assertFalse(absent["retroactive_application"])
        self.assertEqual(absent["approval"], p39.HUMAN_REVIEW_POLICY_APPROVAL)
        performed = policy.evaluate_human_review(PERFORMED)
        self.assertTrue(performed["allowed"])
        self.assertTrue(performed["human_evidence_review_performed"])
        self.assertFalse(performed["disclosure_required"])
        self.assertTrue(policy.evaluate_human_review(ABSENT, p39.HUMAN_REVIEW_POLICY)["allowed"])
        bad_policies = (p38.HUMAN_REVIEW_POLICY_REQUIRED, "", "UNKNOWN", "required")
        for bad in bad_policies:
            with self.assertRaises(policy.HumanReviewPolicyError):
                policy.evaluate_human_review(ABSENT, bad)
        contradictory = [
            {"independent_human_evidence_review": True,
             "human_evidence_review_status": "NOT_PERFORMED"},
            {"independent_human_evidence_review": False,
             "human_evidence_review_status": "PERFORMED"},
            {"independent_human_evidence_review": 1,
             "human_evidence_review_status": "PERFORMED"},
            {"independent_human_evidence_review": False,
             "human_evidence_review_status": "PENDING"},
            {"independent_human_evidence_review": False},
            {"human_evidence_review_status": "NOT_PERFORMED"},
            {},
            None,
            [],
        ]
        for subject in contradictory:
            with self.assertRaises(policy.HumanReviewPolicyError):
                policy.evaluate_human_review(subject)
        # ATS 3.8 historical evaluator still rejects absence under Option A.
        with self.assertRaises(h.HumanReviewPolicyError):
            h.evaluate_human_review(ABSENT, p38.HUMAN_REVIEW_POLICY_REQUIRED)

    def test_03_runtime_publication_verification_and_grade_gates(self):
        doc = {
            "no_bet": "NO BET", "research_only": True, "no_2027": True,
            "independent_timestamp_proof": True, **ABSENT,
        }
        ok = runtime.publication_gate(
            doc, season=2026, now_utc="2026-12-23T09:00:00.000Z",
            locked_at_utc="2026-12-23T08:56:10.000Z",
            window_open_utc="2026-12-22T04:30:00.000Z",
            cutoff_utc="2026-12-23T16:00:00.000Z")
        self.assertFalse(ok["human_review"]["human_evidence_review_performed"])
        self.assertTrue(ok["human_review"]["disclosure_required"])
        self.assertEqual(ok["no_bet"], "NO BET")
        performed = runtime.publication_gate(
            {**doc, **PERFORMED}, season=2026,
            now_utc="2026-12-23T09:00:00.000Z",
            locked_at_utc="2026-12-23T08:56:10.000Z",
            window_open_utc="2026-12-22T04:30:00.000Z",
            cutoff_utc="2026-12-23T16:00:00.000Z")
        self.assertTrue(performed["human_review"]["human_evidence_review_performed"])
        # Missing timestamp proof, contradictions, wrong flags and bad windows fail.
        bad_docs = [
            {k: v for k, v in doc.items() if k != "independent_timestamp_proof"},
            {**doc, **{"independent_human_evidence_review": True}},
            {**doc, "no_bet": "BET"},
            {**doc, "research_only": False},
            {**doc, "no_2027": False},
            {**doc, "retrospective_policy_application": True},
            {**doc, "deadline_extension": True},
        ]
        for bad in bad_docs:
            with self.assertRaises(runtime.RuntimeGateError):
                runtime.publication_gate(bad)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_gate(doc, season=2027)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_gate(
                doc, now_utc="2026-12-22T04:29:59.000Z",
                window_open_utc="2026-12-22T04:30:00.000Z",
                cutoff_utc="2026-12-23T16:00:00.000Z")
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_gate(
                doc, now_utc="2026-12-23T16:00:00.000Z",
                window_open_utc="2026-12-22T04:30:00.000Z",
                cutoff_utc="2026-12-23T16:00:00.000Z")
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_gate(
                doc, now_utc="2026-12-23T09:00:00.000Z",
                locked_at_utc="2026-12-23T09:01:00.000Z")
        self.assertFalse(runtime.verification_gate(
            {**doc, "independent_timestamp_proof": True}, require_timestamp_proof=True)
            ["human_evidence_review_performed"])
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.verification_gate({**doc, **{"independent_human_evidence_review": True}})
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.verification_gate({"no_bet": "NO BET", **ABSENT},
                                      require_timestamp_proof=True)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.verification_gate(
                {"no_bet": "NO BET", "included_in_grading": True, **ABSENT})
        self.assertTrue(runtime.grade_gate(2026, "2026-12-29T04:30:00.000Z")["no_2027"])
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(2027, "2027-01-05T00:00:00.000Z")
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(2026, "2026-12-29T04:29:59.000Z")

    def test_04_standalone_build_repairs_paths_and_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            fx = _build_fixture(td)
            source = fx["source"]
            bundle = fx["bundle"]
            report = fx["build_report"]
            self.assertEqual(report["status"], "BUILT_DERIVED_STANDALONE_BUNDLE")
            self.assertTrue(report["source_package"]["unchanged_after_build"])
            self.assertTrue(report["lock_unchanged"])
            self.assertFalse(report["retroactive_policy_application"])
            self.assertEqual(standalone.verify_package_manifest(source),
                             standalone.verify_package_manifest(source))
            self.assertEqual((bundle / "artifacts/archive/2026/week-16/lock.json").read_bytes(),
                             fx["lock"].read_bytes())
            self.assertEqual((bundle / "artifacts/archive/archive_manifest.jsonl").read_bytes(),
                             fx["archive_manifest"].read_bytes())
            prov_raw = (bundle / "artifacts/work/feature_provenance.json").read_text()
            self.assertNotIn("/workspace/", prov_raw)
            prov = json.loads(prov_raw)
            for label in ("monday", "early", "late"):
                self.assertFalse(Path(prov["market_snapshots"][label]["path"]).is_absolute())
            sched = json.loads((bundle / "artifacts/work/schedule_coverage.json").read_text())
            self.assertEqual(sched["schedule_snapshot_path"], "code_repo:data/nfl-schedule.json")
            paths = standalone.check_feature_provenance_paths(bundle)
            self.assertEqual(paths["schedule_snapshot_path"], "code_repo:data/nfl-schedule.json")
            meta = standalone.check_nfldata_commit_metadata(bundle)
            self.assertEqual(meta["monday"]["commit_sha"], "1" * 40)
            self.assertEqual(meta["early"]["commit_time_utc"], "2026-12-22T14:45:19Z")
            self.assertTrue(standalone.check_portable_scripts(bundle))
            self.assertTrue(standalone.check_repair_manifest(bundle)["required_entries_present"])

    def test_05_standalone_failure_scenarios(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # Source package tamper is detected before copying.
            fx = _fixture(td)
            (fx["source"] / "artifacts/archive/2026/week-16/lock.json").write_text('{"tampered":true}\n')
            with self.assertRaises(h.VerificationError):
                standalone.build_standalone_bundle(
                    fx["source"], base / "out_tampered_source",
                    monday_meta=fx["monday_meta"], early_meta=fx["early_meta"])
            # Missing commit metadata fails closed.
            fx = _fixture(td)
            with self.assertRaises(h.VerificationError):
                standalone.build_standalone_bundle(fx["source"], base / "out_missing_meta")
            # Wrong metadata SHA/time fails closed.
            bad_meta = _write_json(base / "bad_meta.json", {
                "sha": "9" * 40,
                "commit": {"committer": {"date": "2026-12-21T15:45:19Z"}},
            })
            with self.assertRaises(h.VerificationError):
                standalone.build_standalone_bundle(
                    fx["source"], base / "out_bad_sha",
                    monday_meta=bad_meta, early_meta=fx["early_meta"])
            bad_time = _write_json(base / "bad_time.json", {
                "sha": "1" * 40,
                "commit": {"committer": {"date": "2026-12-21T15:46:19Z"}},
            })
            with self.assertRaises(h.VerificationError):
                standalone.build_standalone_bundle(
                    fx["source"], base / "out_bad_time",
                    monday_meta=bad_time, early_meta=fx["early_meta"])
            # Destination must be empty or absent.
            nonempty = base / "nonempty"
            (nonempty).mkdir()
            _write(nonempty / "existing.txt", "x")
            with self.assertRaises(h.VerificationError):
                standalone.build_standalone_bundle(
                    fx["source"], nonempty,
                    monday_meta=fx["monday_meta"], early_meta=fx["early_meta"])

            bundle = base / "bundle"
            standalone.build_standalone_bundle(
                fx["source"], bundle, monday_meta=fx["monday_meta"], early_meta=fx["early_meta"])
            # Absolute provenance path is rejected.
            prov_path = bundle / "artifacts/work/feature_provenance.json"
            original_prov = prov_path.read_text()
            prov = json.loads(original_prov)
            prov["market_snapshots"]["monday"]["path"] = "/workspace/evil/monday.csv"
            _write_json(prov_path, prov)
            with self.assertRaises(h.VerificationError):
                standalone.check_feature_provenance_paths(bundle)
            _write(prov_path, original_prov)
            # Tampered market input hash is rejected.
            (bundle / ("artifacts/provenance/nfldata_games_monday_" + "1" * 40 + ".csv")).write_text("changed\n")
            with self.assertRaises(h.VerificationError):
                standalone.check_feature_provenance_paths(bundle)
            standalone._recompute_package_manifest(bundle)
            # Missing metadata and tampered metadata SHA are rejected.
            meta_path = bundle / p39.NDFL_DATA_COMMIT_METADATA["early"]
            meta_original = meta_path.read_text()
            meta_obj = json.loads(meta_original)
            meta_obj[0]["sha"] = "8" * 40
            _write_json(meta_path, meta_obj)
            with self.assertRaises(h.VerificationError):
                standalone.check_nfldata_commit_metadata(bundle)
            meta_path.write_text(meta_original)
            meta_path.unlink()
            with self.assertRaises(h.VerificationError):
                standalone.check_nfldata_commit_metadata(bundle)
            meta_path.write_text(meta_original)
            standalone._recompute_package_manifest(bundle)
            # Portable script with a required option removed or absolute path fails.
            script = bundle / p39.PORTABLE_VALIDATOR
            script_original = script.read_text()
            script.write_text(script_original + "\n# /workspace/evil\n")
            with self.assertRaises(h.VerificationError):
                standalone.check_portable_scripts(bundle)
            script.write_text(script_original)
            standalone._recompute_package_manifest(bundle)
            # Unmanifested or tampered file fails repair manifest verification.
            (bundle / "artifacts/work/schedule_coverage.json").write_text("{}\n")
            with self.assertRaises(h.VerificationError):
                standalone.check_repair_manifest(bundle)

    def test_06_schedule_weeks_17_18_and_failure_scenarios(self):
        from ats38.test_ats38 import make_schedule_fixture
        coverage, raw_bytes, production, capture = make_schedule_fixture()
        with tempfile.TemporaryDirectory() as td:
            raw_path = Path(td) / "late.csv"
            raw_path.write_bytes(raw_bytes)
            raw_sha = h.sha256_bytes(raw_bytes)
            res = h.verify_schedule_coverage(
                coverage, raw_path, raw_snapshot_sha256=raw_sha,
                captures=[capture], production_schedule=production,
                production_week16_ids=coverage["week16"]["game_ids"])
            self.assertEqual(res["weeks"]["week17"]["first_kickoff_utc"],
                             "2027-01-01T01:15:00.000Z")
            self.assertEqual(res["weeks"]["week17"]["gamedays"], ["2026-12-31"])
            self.assertEqual(res["weeks"]["week18"]["gamedays"], ["2027-01-10"])
            self.assertEqual(res["weeks"]["week18"]["first_kickoff_utc"],
                             "2027-01-10T18:00:00.000Z")
            self.assertTrue(res["calendar_2027_events_in_season_2026"]["week17"])
            self.assertTrue(res["calendar_2027_events_in_season_2026"]["week18"])
            self.assertTrue(res["no_2027_season_rows"])
            self.assertFalse(res["production_schedule_modified"])
            # 2027 season row is forbidden.
            bad_raw = raw_bytes + (b"2027_01_AAA_BBB,2027,REG,1,2027-01-01,"
                                   b"20:15,AAA,BBB,1\n")
            bad_path = Path(td) / "bad.csv"
            bad_path.write_bytes(bad_raw)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, bad_path, captures=None,
                    production_schedule=production)
            # Snapshot SHA, kickoff, production schedule and capture tamper fail.
            bad_cov = json.loads(json.dumps(coverage))
            bad_cov["week17"]["games"][0]["kickoff_utc"] = "2027-01-02T00:00:00.000Z"
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    bad_cov, raw_path, captures=[capture], production_schedule=production)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, raw_snapshot_sha256="f" * 64,
                    captures=[capture], production_schedule=production)
            bad_prod = {"weeks": production["weeks"] + [{"week": 17, "games": []}]}
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, captures=[capture], production_schedule=bad_prod)
            bad_cov2 = json.loads(json.dumps(coverage))
            bad_cov2["production_schedule_modified"] = True
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    bad_cov2, raw_path, captures=[capture], production_schedule=production)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, captures=[capture],
                    production_schedule=production,
                    production_week16_ids=["2026_16_WRONG_ID"])
            bad_capture = dict(capture, record_sha256="8" * 64)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, captures=[bad_capture],
                    production_schedule=production)

    def test_07_live_integration_and_standalone_failure_if_configured(self):
        required = [
            "ATS39_LIVE_PACKAGE", "ATS39_ROOTS_DIR", "ATS39_CODE_REPO",
            "ATS39_DEV_COMMIT", "ATS39_LIVE_REPO", "ATS39_MONDAY_META",
            "ATS39_EARLY_META",
        ]
        if any(not os.environ.get(k) for k in required):
            self.skipTest("ATS 3.9 live integration env vars not set")
        live_pkg = Path(os.environ["ATS39_LIVE_PACKAGE"])
        roots = os.environ["ATS39_ROOTS_DIR"]
        code_repo = os.environ["ATS39_CODE_REPO"]
        dev_commit = os.environ["ATS39_DEV_COMMIT"]
        live_repo = os.environ["ATS39_LIVE_REPO"]
        live_commit = os.environ.get("ATS39_LIVE_COMMIT")
        before = standalone.verify_package_manifest(live_pkg)
        with tempfile.TemporaryDirectory() as td:
            bundle = Path(td) / "bundle"
            repro = Path(td) / "repro"
            build = standalone.build_standalone_bundle(
                live_pkg, bundle, monday_meta=os.environ["ATS39_MONDAY_META"],
                early_meta=os.environ["ATS39_EARLY_META"])
            self.assertTrue(build["source_package"]["unchanged_after_build"])
            repro_res = standalone.reproduce_standalone_package(bundle, code_repo, repro)
            self.assertTrue(repro_res["all_passed"])
            self.assertTrue(repro_res["feature_rows_16"]["byte_identical_to_package"])
            self.assertTrue(repro_res["historical_games_29"]["all_passed"])
            self.assertTrue(repro_res["historical_games_29"]["byte_identical_to_package"])
            standalone_res = standalone.verify_standalone_package(
                bundle, roots, code_repo, dev_commit, live_repo=live_repo,
                live_commit=live_commit, repro_dir=repro, verify_openssl=True)
            self.assertTrue(standalone_res["summary"]["all_passed"],
                            standalone_res["summary"]["failed_checks"])
            self.assertEqual(standalone_res["summary"]["checks_total"], 35)
            self.assertEqual(standalone_res["human_review_policy"],
                             "DISCLOSED_ABSENCE_ALLOWED")
            self.assertTrue(standalone_res["human_review_policy_prospective_only"])
            live_res = vp39.verify_live_package(
                live_pkg, roots, code_repo, dev_commit, live_repo=live_repo,
                live_commit=live_commit,
                repro_dir=os.environ.get("ATS39_REPRO_DIR"), verify_openssl=True)
            self.assertTrue(live_res["summary"]["all_passed"],
                            live_res["summary"]["failed_checks"])
            self.assertEqual(live_res["human_review_policy"],
                             "DISCLOSED_ABSENCE_ALLOWED")
            self.assertEqual(live_res["summary"]["checks_total"], 31)
            # Live failure scenario: tamper derived provenance path in bundle only.
            prov_path = bundle / "artifacts/work/feature_provenance.json"
            prov = json.loads(prov_path.read_text())
            prov["market_snapshots"]["early"]["path"] = "/workspace/evil/early.csv"
            prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n")
            with self.assertRaises(h.VerificationError):
                standalone.check_feature_provenance_paths(bundle)
        self.assertEqual(before, standalone.verify_package_manifest(live_pkg))


if __name__ == "__main__":
    unittest.main()
