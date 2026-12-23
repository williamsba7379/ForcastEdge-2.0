"""ATS 3.8 independent verification hardening regression tests (NO BET)."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from ats38 import hardening as h
from ats38 import protocol as p38
from ats38 import verify_package as vp

ZERO64 = "0" * 64
HEX_A = "a" * 64
HEX_B = "b" * 64
LOCKED_AT = "2026-12-23T08:56:10.000Z"
CUTOFF = "2026-12-23T16:00:00.000Z"


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _write_json(path, obj):
    return _write(path, json.dumps(obj, indent=2, sort_keys=True) + "\n")


def make_spread_files(root):
    for rel in [
        "ats3/models.py", "ats31/models.py", "ats31/protocol_2027.md",
        "ats32/models.py", "ats33/models.py", "ats34/models.py",
    ]:
        _write(Path(root) / rel, "# synthetic source " + rel + "\n")


def make_payload():
    ids = [f"2026_16_T{i:02d}_H{i:02d}" for i in range(16)]
    games = [{
        "game_id": gid, "away": f"T{i:02d}", "home": f"H{i:02d}",
        "kickoff_utc": f"2026-12-27T{i:02d}:00:00.000Z",
        "market_line": float(i - 7), "home_price": -110, "away_price": -110,
    } for i, gid in enumerate(ids)]
    preds = []
    for gid in ids:
        for model in p38.EXPECTED_PRIMARY_MODELS:
            for mode in p38.EXPECTED_MODES:
                preds.append({"game_id": gid, "model": model, "mode": mode,
                              "p": 0.5, "side": "HOME"})
    return {
        "version": p38.EXPECTED_LOCK_VERSION,
        "season": 2026,
        "week": 16,
        "status": "NO BET",
        "research_only": True,
        "no_2027": True,
        "primary_validation_untouched": True,
        "synthetic_only": False,
        "synthetic_rehearsal": False,
        "locked_at_utc": LOCKED_AT,
        "cutoff_utc": CUTOFF,
        "models": list(p38.EXPECTED_PRIMARY_MODELS),
        "games": games,
        "predictions": preds,
        "evidence_manifest_sha256": HEX_A,
        "feature_snapshot_sha256": HEX_B,
        "schedule_sha256": "c" * 64,
    }


def make_manifest():
    return {
        "manifest_sha256": HEX_A,
        "cutoff_utc": CUTOFF,
        "as_of_utc": "2026-12-23T08:55:38.415Z",
        "store_head_sha256": "d" * 64,
        "captured_classes": p38.EXPECTED_EVIDENCE_CLASSES,
        "expected_classes": p38.EXPECTED_EVIDENCE_CLASSES,
        "missing_classes": [],
        "records_considered": 1,
        "entries": [{
            "source_id": "nfldata_games_raw",
            "record_sha256": "e" * 64,
            "sha256": "f" * 64,
            "bytes": 1234,
            "retrieved_at_utc": "2026-12-23T08:55:38.415Z",
            "evidence_classes": ["market"],
        }],
    }


def make_shadow(payload):
    preds = []
    for g in payload["games"]:
        for mode in p38.EXPECTED_MODES:
            preds.append({"game_id": g["game_id"], "model": "path", "mode": mode,
                          "p": 0.5, "side": "HOME"})
    return {
        "version": p38.PATH_SHADOW_VERSION,
        "season": 2026,
        "week": 16,
        "model": "path",
        "status": "NO BET",
        "research_only": True,
        "predictions": preds,
    }


def make_receipt(binding_sha, authority_id="freetsa", operator="Free TSA",
                 endpoint="https://freetsa.org/tsr", root_sha=HEX_A,
                 purpose=p38.PRIMARY_TIMESTAMP_PURPOSE):
    query = b"synthetic-rfc3161-query-bytes"
    response = b"synthetic-rfc3161-response-bytes"
    receipt = {
        "version": "ats35-tsa-receipt-1.0",
        "scheme": "rfc3161",
        "hash_algorithm": "sha256",
        "authority_id": authority_id,
        "operator": operator,
        "anchor_id": authority_id,
        "anchor_operator": operator,
        "anchor_root_der_sha256": root_sha,
        "endpoint": endpoint,
        "purpose": purpose,
        "binding_sha256": binding_sha,
        "message_imprint_sha256": binding_sha,
        "query_sha256": h.sha256_bytes(query),
        "response_sha256": h.sha256_bytes(response),
        "query_b64": base64.b64encode(query).decode(),
        "response_b64": base64.b64encode(response).decode(),
        "requested_at_utc": "2026-12-23T08:56:41.000Z",
        "retrieved_at_utc": "2026-12-23T08:56:41.500Z",
        "gen_time_utc": "2026-12-23T08:56:41.364Z",
        "serial": "0B118C52",
        "signer_cert_der_sha256": HEX_B,
        "openssl_ts_verify": "OK",
        "openssl_signer_verify": "OK",
    }
    receipt["receipt_sha256"] = h.sha256_bytes(h.canonical_json_bytes(receipt))
    return receipt


def make_schedule_fixture():
    teams = [f"T{i:02d}" for i in range(32)]
    week_specs = {
        16: ("2026-12-24", "20:15", "2026-12-25T01:15:00.000Z"),
        17: ("2026-12-31", "20:15", "2027-01-01T01:15:00.000Z"),
        18: ("2027-01-10", "13:00", "2027-01-10T18:00:00.000Z"),
    }
    rows = []
    for wk, (gameday, gametime, _) in week_specs.items():
        for i in range(16):
            away, home = teams[i], teams[16 + i]
            rows.append({
                "game_id": f"2026_{wk:02d}_{away}_{home}",
                "season": "2026", "game_type": "REG", "week": str(wk),
                "gameday": gameday, "gametime": gametime,
                "away_team": away, "home_team": home,
                "espn": str(900000 + wk * 100 + i),
            })
    csv_text = io.StringIO()
    writer = csv.DictWriter(csv_text, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    raw_bytes = csv_text.getvalue().encode("utf-8")
    week_entries = {}
    for wk, (gameday, gametime, kickoff) in week_specs.items():
        wk_rows = [r for r in rows if r["week"] == str(wk)]
        games = [{
            "game_id": r["game_id"], "away": r["away_team"], "home": r["home_team"],
            "espn_id": r["espn"], "gameday": r["gameday"], "gametime_et": r["gametime"],
            "kickoff_utc": kickoff,
        } for r in wk_rows]
        week_entries[f"week{wk}"] = {
            "week": wk,
            "game_count": 16,
            "unique_game_ids": 16,
            "unique_espn_ids": 16,
            "teams_count": 32,
            "game_ids": sorted(r["game_id"] for r in wk_rows),
            "espn_ids": sorted(r["espn"] for r in wk_rows),
            "first_kickoff_utc": kickoff,
            "last_kickoff_utc": kickoff,
            "games": sorted(games, key=lambda g: g["game_id"]),
            "source_record_sha256": "9" * 64,
            "source_retrieved_at_utc": "2026-12-23T08:55:38.415Z",
        }
    coverage = {
        "version": "ats36-schedule-coverage-1.0",
        "season": 2026,
        "no_bet": "NO BET",
        "research_only": True,
        "no_2027_season_rows": True,
        "schedule_snapshot_weeks_present": [15, 16],
        "schedule_snapshot_missing_weeks": [17, 18],
        "weeks_covered": [16, 17, 18],
        "total_games": 48,
        "unique_game_ids": 48,
        "unique_espn_ids": 48,
        "cross_week_ids_unique": True,
        "cross_week_espn_ids_unique": True,
        "isolated_coverage_prepared": True,
        "production_schedule_modified": False,
        **week_entries,
    }
    production = {"weeks": [{"week": 15, "games": []}, {"week": 16, "games": []}]}
    raw_sha = h.sha256_bytes(raw_bytes)
    capture = {
        "source_id": "nfldata_games_raw",
        "sha256": raw_sha,
        "record_sha256": "9" * 64,
        "retrieved_at_utc": "2026-12-23T08:55:38.415Z",
    }
    return coverage, raw_bytes, production, capture


class ATS38Tests(unittest.TestCase):
    def test_01_protocol_and_isolation(self):
        self.assertEqual(p38.NO_BET, "NO BET")
        self.assertEqual(p38.SEASON, 2026)
        self.assertEqual(p38.WEEK, 16)
        self.assertNotEqual(p38.PRIMARY_TIMESTAMP_PURPOSE, p38.PATH_TIMESTAMP_PURPOSE)
        self.assertEqual(p38.HUMAN_REVIEW_POLICIES,
                         ("HUMAN_REVIEW_REQUIRED", "DISCLOSED_ABSENCE_ALLOWED"))
        self.assertEqual(p38.PATH_WARNING,
                         "SEPARATE PATH RESEARCH ARCHIVE ONLY. NO BET. NOT THE LOCKED ATS 3.4 "
                         "SECONDARY ARCHIVE AND NOT INCLUDED IN GRADING. PRIMARY 2027 PROTOCOL "
                         "PRESERVED AND NOT EVALUATED.")
        root = Path(__file__).resolve().parent
        self.assertEqual(list(root.glob("**/lock.json")), [])
        self.assertTrue((root / "PROTOCOL_CLARIFICATION_DRAFT.md").exists())

    def test_02_human_review_policy_fail_closed(self):
        absent = {"independent_human_evidence_review": False,
                  "human_evidence_review_status": "NOT_PERFORMED"}
        performed = {"independent_human_evidence_review": True,
                     "human_evidence_review_status": "PERFORMED"}
        for bad_policy in (None, "", "UNKNOWN", "required"):
            with self.assertRaises(h.HumanReviewPolicyError):
                h.evaluate_human_review(absent, bad_policy)
        with self.assertRaises(h.HumanReviewPolicyError):
            h.evaluate_human_review(absent, p38.HUMAN_REVIEW_POLICY_REQUIRED)
        ok = h.evaluate_human_review(
            absent, p38.HUMAN_REVIEW_POLICY_DISCLOSED_ABSENCE)
        self.assertTrue(ok["allowed"])
        self.assertFalse(ok["human_evidence_review_performed"])
        self.assertTrue(ok["disclosure_required"])
        for policy in p38.HUMAN_REVIEW_POLICIES:
            res = h.evaluate_human_review(performed, policy)
            self.assertTrue(res["allowed"])
            self.assertTrue(res["human_evidence_review_performed"])
        contradictory = [
            {"independent_human_evidence_review": True,
             "human_evidence_review_status": "NOT_PERFORMED"},
            {"independent_human_evidence_review": False,
             "human_evidence_review_status": "PERFORMED"},
            {"independent_human_evidence_review": 1,
             "human_evidence_review_status": "PERFORMED"},
            {"independent_human_evidence_review": False,
             "human_evidence_review_status": "PENDING"},
            {},
        ]
        for subject in contradictory:
            for policy in p38.HUMAN_REVIEW_POLICIES:
                with self.assertRaises(h.HumanReviewPolicyError):
                    h.evaluate_human_review(subject, policy)

    def test_03_canonical_bytes_file_and_manifest_chain(self):
        obj = {"b": 1, "a": [2, 3]}
        self.assertEqual(h.canonical_json_bytes(obj), b'{"a":[2,3],"b":1}')
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "lock.json"
            good.write_bytes(h.canonical_json_bytes(obj) + b"\n")
            self.assertEqual(h.verify_canonical_file(good, obj),
                             h.sha256_bytes(good.read_bytes()))
            bad = Path(td) / "bad.json"
            bad.write_text(json.dumps(obj, indent=2) + "\n")
            with self.assertRaises(h.VerificationError):
                h.verify_canonical_file(bad, obj)
        rec1 = {"seq": 1, "prev_record_sha256": ZERO64,
                "lock_path": "2026/week-16/lock.json", "lock_sha256": HEX_A,
                "locked_at_utc": LOCKED_AT, "season": 2026, "week": 16}
        rec1["record_sha256"] = h.sha256_bytes(h.canonical_json_bytes(rec1))
        rec2 = {"seq": 2, "prev_record_sha256": rec1["record_sha256"],
                "lock_path": "2026/week-17/lock.json", "lock_sha256": HEX_B,
                "locked_at_utc": LOCKED_AT, "season": 2026, "week": 17}
        rec2["record_sha256"] = h.sha256_bytes(h.canonical_json_bytes(rec2))
        lines = [json.dumps(rec1, sort_keys=True), json.dumps(rec2, sort_keys=True)]
        result = h.verify_archive_manifest_chain(
            lines, expected_lock_sha256=HEX_A,
            expected_lock_path="2026/week-16/lock.json",
            expected_locked_at_utc=LOCKED_AT)
        self.assertEqual(result["record_count"], 2)
        self.assertEqual(result["head_sha256"], rec2["record_sha256"])
        tampered = dict(rec2)
        tampered["lock_sha256"] = "1" * 64
        with self.assertRaises(h.VerificationError):
            h.verify_archive_manifest_chain([
                json.dumps(rec1), json.dumps(tampered)])
        with self.assertRaises(h.VerificationError):
            h.verify_archive_manifest_chain(lines, expected_lock_sha256="c" * 64)
        with self.assertRaises(h.VerificationError):
            h.verify_archive_manifest_chain(list(reversed(lines)))

    def test_04_model_versions_binding_and_path_archive_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            spreads = Path(td) / "spreads"
            make_spread_files(spreads)
            models = h.model_versions_from_directory(spreads)
            self.assertEqual([m["model"] for m in models],
                             [s["model"] for s in p38.MODEL_SPECS])
            self.assertEqual(models[0]["protocol_file"], "ats31/protocol_2027.md")
            before = models[0]["source_files"]["ats31/models.py"]
            _write(spreads / "ats31/models.py", "# changed\n")
            changed = h.model_versions_from_directory(spreads)
            self.assertNotEqual(before, changed[0]["source_files"]["ats31/models.py"])

            make_spread_files(spreads)
            models = h.model_versions_from_directory(spreads)
            payload = make_payload()
            manifest = make_manifest()
            shadow = make_shadow(payload)
            shadow_sha = h.sha256_bytes(h.canonical_json_bytes(shadow) + b"\n")
            binding, binding_sha = h.build_binding(
                payload, manifest, shadow_sha, models)
            self.assertTrue(h.verify_binding(
                binding, binding_sha, payload, manifest, shadow_sha, models))
            # Tamper each bound component with the old binding.
            for mutated in (
                {**payload, "feature_snapshot_sha256": "2" * 64},
                {**manifest, "entries": manifest["entries"] + [manifest["entries"][0]]},
                {**payload, "games": [{**payload["games"][0], "market_line": 99.0}] +
                 payload["games"][1:]},
            ):
                with self.assertRaises(h.VerificationError):
                    h.verify_binding(binding, binding_sha, mutated, manifest,
                                     shadow_sha, models)
            changed_models = [dict(m) for m in models]
            changed_models[0] = dict(changed_models[0],
                                     source_files={"ats3/models.py": "1" * 64,
                                                   "ats31/models.py": "2" * 64})
            with self.assertRaises(h.VerificationError):
                h.verify_binding(binding, binding_sha, payload, manifest,
                                 shadow_sha, changed_models)
            with self.assertRaises(h.VerificationError):
                h.verify_binding(binding, binding_sha, payload, manifest,
                                 "1" * 64, models)
            with self.assertRaises(h.VerificationError):
                h.verify_binding(binding, "1" * 64, payload, manifest,
                                 shadow_sha, models)

            record = h.build_path_archive_record(shadow, payload, manifest, models)
            verified = h.verify_path_archive_record(
                record, payload, h.sha256_bytes(h.canonical_json_bytes(payload) + b"\n"),
                manifest, shadow, shadow_sha, models)
            self.assertEqual(verified["archive_sha256"], record["archive_sha256"])
            bad_record = json.loads(json.dumps(record))
            bad_record["archive"]["predictions"][0]["p"] = 0.99
            with self.assertRaises(h.VerificationError):
                h.verify_path_archive_record(
                    bad_record,
                    payload, h.sha256_bytes(h.canonical_json_bytes(payload) + b"\n"),
                    manifest, shadow, shadow_sha, models)
            bad_record2 = json.loads(json.dumps(record))
            bad_record2["warning"] = "different warning"
            with self.assertRaises(h.VerificationError):
                h.verify_path_archive_record(
                    bad_record2,
                    payload, h.sha256_bytes(h.canonical_json_bytes(payload) + b"\n"),
                    manifest, shadow, shadow_sha, models)
            bad_record3 = json.loads(json.dumps(record))
            bad_record3["archive"]["model_versions"][0]["version"] = "changed"
            with self.assertRaises(h.VerificationError):
                h.verify_path_archive_record(
                    bad_record3,
                    payload, h.sha256_bytes(h.canonical_json_bytes(payload) + b"\n"),
                    manifest, shadow, shadow_sha, models)

    def test_05_receipt_record_tamper_without_openssl(self):
        binding_sha = HEX_B
        anchors = [{"authority_id": "freetsa", "operator": "Free TSA",
                    "endpoint": "https://freetsa.org/tsr",
                    "root_der_sha256": HEX_A}]
        receipt = make_receipt(binding_sha, root_sha=HEX_A)
        result = h.verify_receipt_record(
            receipt, binding_sha, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
            locked_at_utc=LOCKED_AT, cutoff_utc=CUTOFF, verify_openssl=False)
        self.assertEqual(result["authority_id"], "freetsa")
        for mutate in (
            lambda r: r.update(purpose="WRONG"),
            lambda r: r.update(binding_sha256="1" * 64),
            lambda r: r.update(anchor_root_der_sha256="2" * 64),
            lambda r: r.update(operator="Other"),
            lambda r: r.update(requested_at_utc="2026-12-23T17:00:00.000Z"),
            lambda r: r.update(gen_time_utc="2026-12-23T08:00:00.000Z"),
            lambda r: r.update(signer_cert_der_sha256=None),
        ):
            bad = json.loads(json.dumps(receipt))
            mutate(bad)
            with self.assertRaises(h.VerificationError):
                h.verify_receipt_record(
                    bad, binding_sha, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
                    locked_at_utc=LOCKED_AT, cutoff_utc=CUTOFF, verify_openssl=False)
        # Tamper base64 payload and recompute the record digest: byte-hash must fail.
        bad = json.loads(json.dumps(receipt))
        bad["response_b64"] = base64.b64encode(b"different").decode()
        body = {k: v for k, v in bad.items() if k != "receipt_sha256"}
        bad["receipt_sha256"] = h.sha256_bytes(h.canonical_json_bytes(body))
        with self.assertRaises(h.VerificationError):
            h.verify_receipt_record(
                bad, binding_sha, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
                locked_at_utc=LOCKED_AT, cutoff_utc=CUTOFF, verify_openssl=False)
        with self.assertRaises(h.VerificationError):
            h.verify_receipt_record(
                receipt, binding_sha, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
                locked_at_utc=LOCKED_AT, cutoff_utc=CUTOFF, verify_openssl=True)

    def test_06_schedule_coverage_weeks_17_18_and_tamper(self):
        coverage, raw_bytes, production, capture = make_schedule_fixture()
        with tempfile.TemporaryDirectory() as td:
            raw_path = Path(td) / "late.csv"
            raw_path.write_bytes(raw_bytes)
            raw_sha = h.sha256_bytes(raw_bytes)
            result = h.verify_schedule_coverage(
                coverage, raw_path, raw_snapshot_sha256=raw_sha,
                captures=[capture], production_schedule=production,
                production_week16_ids=coverage["week16"]["game_ids"])
            self.assertEqual(result["weeks"]["week17"]["first_kickoff_utc"],
                             "2027-01-01T01:15:00.000Z")
            self.assertEqual(result["weeks"]["week18"]["gamedays"], ["2027-01-10"])
            self.assertTrue(result["calendar_2027_events_in_season_2026"]["week17"])
            self.assertTrue(result["no_2027_season_rows"])
            # 2027 season rows are forbidden even when calendar dates are 2027.
            with_2027 = raw_bytes + (b"2027_01_AAA_BBB,2027,REG,1,2027-01-01,"
                                     b"20:15,AAA,BBB,1\n")
            bad_path = Path(td) / "with_2027.csv"
            bad_path.write_bytes(with_2027)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, bad_path, captures=None,
                    production_schedule=production,
                    production_week16_ids=coverage["week16"]["game_ids"])
            # Coverage kickoff tamper.
            bad_cov = json.loads(json.dumps(coverage))
            bad_cov["week17"]["games"][0]["kickoff_utc"] = "2027-01-02T00:00:00.000Z"
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(bad_cov, raw_path, captures=[capture],
                                           production_schedule=production)
            # Production schedule must not add Weeks 17-18.
            bad_prod = {"weeks": production["weeks"] + [{"week": 17, "games": []}]}
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(coverage, raw_path, captures=[capture],
                                           production_schedule=bad_prod)
            # Production modified claim is rejected.
            bad_cov2 = json.loads(json.dumps(coverage))
            bad_cov2["production_schedule_modified"] = True
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(bad_cov2, raw_path, captures=[capture],
                                           production_schedule=production)
            # Wrong Week 16 production ID comparison fails.
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, captures=[capture],
                    production_schedule=production,
                    production_week16_ids=["2026_16_WRONG_ID"])
            # Capture link tamper.
            bad_capture = dict(capture, record_sha256="8" * 64)
            with self.assertRaises(h.VerificationError):
                h.verify_schedule_coverage(
                    coverage, raw_path, raw_snapshot_sha256=raw_sha,
                    captures=[bad_capture], production_schedule=production)

    def test_07_reproduction_artifacts_and_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td) / "package"
            rep = Path(td) / "repro"
            rows_bytes = (json.dumps(
                {"version": "ats37-week16-reviewed-feature-rows-1.0",
                 "rows": [{"game": "2026_16_A_B"}]}, sort_keys=True) + "\n").encode()
            (pkg / "artifacts/work").mkdir(parents=True)
            (pkg / "artifacts/provenance").mkdir(parents=True)
            (pkg / "artifacts/work/reviewed_feature_rows.json").write_bytes(rows_bytes)
            prof = {
                "version": "ats37-week16-feature-provenance-1.0",
                "development_commit": "1" * 40,
                "locked_pipeline_code_sha256": {"ats3/models.py": HEX_A},
                "raw_stats": [{"file": "stats.csv.gz", "sha256": HEX_B}],
                "games": [{"game": "2026_16_A_B"}],
                "flags": {"independent_human_evidence_review": False,
                          "human_evidence_review_status": "NOT_PERFORMED"},
                "feature_rows_sha256": h.sha256_bytes(rows_bytes),
                "market_snapshots": {
                    "monday": {"sha256": "1" * 64, "commit_sha": "m" * 40,
                               "commit_time_utc": "2026-12-21T15:45:19Z"},
                    "early": {"sha256": "2" * 64, "commit_sha": "e" * 40,
                              "commit_time_utc": "2026-12-22T14:45:19Z"},
                    "late": {"sha256": "3" * 64, "seq": 10,
                             "record_sha256": "4" * 64,
                             "retrieved_at_utc": "2026-12-23T08:55:38.415Z",
                             "source_id": "nfldata_games_raw"},
                },
            }
            repro29 = {
                "version": "ats37-week14-locked-feature-reproduction-1.0",
                "weeks": ["2026_13", "2026_14"], "game_count": 29,
                "weeks_game_counts": {"2026_13": 14, "2026_14": 15},
                "checks": {"agreement": True, "disruption": True,
                           "qb_pass_epa_diff": True, "rest_diff": True,
                           "trenches": True},
                "all_passed": True,
            }
            _write_json(pkg / "artifacts/provenance/locked_week14_reproduction.json",
                        repro29)
            _write_json(pkg / "artifacts/work/feature_provenance.json", prof)
            rep.mkdir()
            (rep / "reviewed_feature_rows.json").write_bytes(rows_bytes)
            _write_json(rep / "feature_provenance.json", prof)
            _write_json(
                rep / "cwd/scratch/ats37_week16_provenance/locked_week14_reproduction.json",
                repro29)
            result = h.verify_reproduction_artifacts(pkg, rep)
            self.assertEqual(result["games"], 1)
            self.assertEqual(result["historical_games"], 29)
            # Row tamper.
            (rep / "reviewed_feature_rows.json").write_bytes(rows_bytes + b" ")
            with self.assertRaises(h.VerificationError):
                h.verify_reproduction_artifacts(pkg, rep)
            (rep / "reviewed_feature_rows.json").write_bytes(rows_bytes)
            # 29-game failure tamper.
            bad29 = dict(repro29, all_passed=False)
            _write_json(
                rep / "cwd/scratch/ats37_week16_provenance/locked_week14_reproduction.json",
                bad29)
            with self.assertRaises(h.VerificationError):
                h.verify_reproduction_artifacts(pkg, rep)

    def test_08_live_package_integration_if_configured(self):
        required = ["ATS38_LIVE_PACKAGE", "ATS38_ROOTS_DIR", "ATS38_CODE_REPO",
                    "ATS38_DEV_COMMIT", "ATS38_LIVE_REPO"]
        if any(not os.environ.get(k) for k in required):
            self.skipTest("live package integration env vars not set")
        kwargs = dict(
            package_root=os.environ["ATS38_LIVE_PACKAGE"],
            roots_dir=os.environ["ATS38_ROOTS_DIR"],
            code_repo=os.environ["ATS38_CODE_REPO"],
            dev_commit=os.environ["ATS38_DEV_COMMIT"],
            live_repo=os.environ["ATS38_LIVE_REPO"],
            live_commit=os.environ.get("ATS38_LIVE_COMMIT"),
            repro_dir=os.environ.get("ATS38_REPRO_DIR"),
            verify_openssl=True,
        )
        disclosed = vp.verify_live_package(
            policy=p38.HUMAN_REVIEW_POLICY_DISCLOSED_ABSENCE, **kwargs)
        self.assertTrue(disclosed["summary"]["all_passed"],
                        disclosed["summary"]["failed_checks"])
        self.assertGreaterEqual(disclosed["summary"]["checks_total"], 25)
        required_res = vp.verify_live_package(
            policy=p38.HUMAN_REVIEW_POLICY_REQUIRED, **kwargs)
        self.assertFalse(required_res["summary"]["all_passed"])
        failed_names = {c["name"] for c in required_res["summary"]["failed_checks"]}
        self.assertEqual(failed_names, {
            "human_review.timestamps", "human_review.path_timestamps",
            "human_review.published", "human_review.path_published",
            "human_review.feature_provenance"})
        # Unset policy must fail closed through the evaluator/CLI.
        with self.assertRaises(h.HumanReviewPolicyError):
            h.evaluate_human_review(disclosed.get("human_review_policy_results", {}), None)


if __name__ == "__main__":
    unittest.main()
