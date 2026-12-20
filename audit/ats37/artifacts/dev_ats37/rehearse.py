"""Synthetic ATS 3.7 operational certification rehearsal.

SYNTHETIC ONLY. Ephemeral test TSAs, synthetic evidence, games, scores and
grades. No real 2026 prediction, lock, receipt or grade is created. Exercises
strict window/evidence gates, atomic reservations, TSA fallback, incomplete /
early scores, unavailable custody, interrupted publication, duplicate and
replacement protection, and the separate independently timestamped Path archive.
"""
import argparse
import copy
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34 import archive, collector, evidence, grade, rehearse as r34
from ats34.protocol import parse_utc, zulu
from ats35 import synthetic_tsa, tsa
from ats36 import custody, reservation
from ats36 import protocol as p36
from ats37 import operational, path_archive, protocol as p37

WARNING = ("SYNTHETIC ATS 3.7 REHEARSAL ONLY. TEST TSA KEYS ARE EPHEMERAL. "
           "NOT A REAL 2026 PREDICTION, LOCK, RECEIPT, GRADE OR BET. NO BET.")


def _expect(exc_types, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_types:
        return True
    return False


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_rehearsal(out_dir=None, now_utc=None):
    tempdir = None
    if out_dir is None:
        tempdir = tempfile.TemporaryDirectory(prefix="ats37_rehearsal_")
        base = Path(tempdir.name)
    else:
        base = Path(out_dir)
        base.mkdir(parents=True, exist_ok=True)
        if (base / "archive").exists() or (base / "path_archive").exists():
            raise ValueError("rehearsal output directory is not empty")
    try:
        return _run(base, out_dir is not None, now_utc)
    finally:
        if tempdir is not None:
            tempdir.cleanup()


def _run(base, persistent=False, now_utc=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    now_floor = now.replace(microsecond=0)
    lock_dt = now_floor - timedelta(minutes=5)
    cutoff_dt = parse_utc(p36.CUTOFF_UTC)
    window_open_dt = lock_dt - timedelta(hours=2)
    cutoff_s = zulu(cutoff_dt)
    lock_s = zulu(lock_dt)
    window_open_s = zulu(window_open_dt)
    score_games, synthetic_scores = r34.synthetic_games()
    max_kick = max(parse_utc(g["kickoff_utc"]) for g in score_games)
    score_dt = max_kick + timedelta(days=1)
    graded_dt = score_dt + timedelta(minutes=5)
    archive_root = base / "archive"
    path_archive_root = base / "path_archive"
    secondary_registry_root = base / "secondary_registry"
    path_registry_root = base / "path_registry"

    with synthetic_tsa.SyntheticTSA("reh37_tsa_a", "Rehearsal Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA("reh37_tsa_b", "Rehearsal Operator B") as tsa_b, \
            synthetic_tsa.SyntheticTSA("reh37_tsa_c", "Rehearsal Operator C") as tsa_c:
        by_id = {"reh37_tsa_a": tsa_a, "reh37_tsa_b": tsa_b, "reh37_tsa_c": tsa_c}
        anchors = {}
        for synth in (tsa_a, tsa_b, tsa_c):
            anchors.update(synth.anchors())
        preferred = ["reh37_tsa_a", "reh37_tsa_b", "reh37_tsa_c"]

        from ats36.concurrency import make_synthetic_inputs
        inputs = make_synthetic_inputs(
            base / "inputs", {"reh37_tsa_a": tsa_a}, now_floor, lock_dt, cutoff_dt)
        store_root = Path(inputs["store_root"])
        payload = inputs["payload"]
        manifest = inputs["manifest"]
        path_shadow = inputs["path_shadow"]
        schedule = inputs["schedule"]
        now_s = zulu(now_floor)

        calls = {}
        def secondary_issuer(aid, bsha, not_before, cutoff, anchors_arg,
                             purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                             timeout=30, endpoints=None, **kw):
            calls[aid] = calls.get(aid, 0) + 1
            if aid == "reh37_tsa_a":
                raise tsa.TSAError("simulated permanent primary TSA outage")
            return synthetic_tsa.fresh_receipt(
                by_id[aid], bsha, purpose=purpose, not_before_utc=not_before,
                cutoff_utc=cutoff, now_utc=now_utc)

        registry = reservation.LocalFileRegistry(secondary_registry_root)
        published = operational.publish_strict(
            archive_root, payload, manifest, path_shadow, cutoff_s, schedule,
            anchors, registry, "ats37-rehearsal-secondary", now_utc=now_s,
            evidence_store=store_root, preferred=preferred, retries=2,
            issuer=secondary_issuer, official=False,
            window_open_utc=window_open_s)
        lock_sha = published["written"]["lock_sha256"]
        summary = operational.verify_strict(
            archive_root, anchors, evidence_store=store_root,
            expected_digests={(2026, 16): lock_sha}, now_utc=now_s)
        loaded = custody.load_ats36_lock(
            archive_root, 2026, 16, anchors, evidence_store=store_root,
            expected_lock_sha=lock_sha, now_utc=now_s)

        # Separate Path research archive with its own registry, binding and receipts.
        path_calls = {}
        def path_issuer(aid, bsha, not_before, cutoff, anchors_arg,
                        purpose=p37.PATH_TIMESTAMP_PURPOSE, now_utc=None,
                        timeout=30, endpoints=None, **kw):
            path_calls[aid] = path_calls.get(aid, 0) + 1
            if aid == "reh37_tsa_a":
                raise tsa.TSAError("simulated permanent Path primary TSA outage")
            return synthetic_tsa.fresh_receipt(
                by_id[aid], bsha, purpose=p37.PATH_TIMESTAMP_PURPOSE,
                not_before_utc=not_before, cutoff_utc=cutoff, now_utc=now_utc)
        path_reg = reservation.LocalFileRegistry(path_registry_root)
        path_pub = path_archive.publish_path_archive(
            path_archive_root, path_shadow, payload, manifest,
            evidence_store=store_root, now_utc=now_s, registry=path_reg,
            holder="ats37-rehearsal-path", anchors=anchors, preferred=preferred,
            retries=2, issuer=path_issuer, official=False,
            window_open_utc=window_open_s, cutoff_utc=cutoff_s,
            synthetic_only=True, warning=WARNING)
        path_verified = path_archive.verify_path_archive_on_disk(
            path_archive_root, store_root=store_root, now_utc=now_s, anchors=anchors)

        checks = {}
        checks["custody_verified"] = bool(summary["independent_timestamp_proof"])
        checks["archive_verified"] = bool(
            summary["records"] == 1 and summary["timestamp_bundles"] == 1 and
            summary["path_shadows"] == 1)
        checks["complete_binding_verified"] = bool(
            summary["complete_binding_verified"] and
            loaded["lock_sha256"] == lock_sha and
            loaded["path_shadow_sha256"] == path_pub["path_shadow_sha256"])
        checks["locked_payload_128_secondary_only"] = bool(
            len(loaded["lock"]["predictions"]) == 128 and
            {p["model"] for p in loaded["lock"]["predictions"]} == set(p37.SECONDARY_MODELS) and
            p37.PATH_MODEL not in {p["model"] for p in loaded["lock"]["predictions"]})
        checks["path_shadow_32_separate"] = bool(
            len(loaded["path_shadow"]["predictions"]) == 32 and
            {p["model"] for p in loaded["path_shadow"]["predictions"]} == {p37.PATH_MODEL})
        checks["secondary_fallback_two_distinct_operators"] = bool(
            published["written"]["fallback"]["used"] and
            published["written"]["fallback"]["failed_authorities"] == ["reh37_tsa_a"] and
            published["written"]["fallback"]["verified_authorities"] == ["reh37_tsa_b", "reh37_tsa_c"] and
            published["written"]["fallback"]["verified_operators"] ==
            ["Rehearsal Operator B", "Rehearsal Operator C"])
        checks["secondary_reservation_created_before_write"] = bool(
            loaded["bundle"]["reservation"] and
            loaded["bundle"]["reservation"]["lock_sha256"] == lock_sha and
            published["written"]["reservation_outcome"]["created"] is True)
        checks["path_archive_verified_separately"] = bool(
            path_verified["included_in_grading"] is False and
            path_verified["path_predictions"] == 32 and
            path_verified["separate_from_locked_ats34_archive"] is True and
            path_verified["timestamp_custody"]["custody"]["distinct_operators"] == 2)
        checks["path_archive_fallback_two_distinct_operators"] = bool(
            path_pub["fallback"]["used"] and
            path_pub["fallback"]["failed_authorities"] == ["reh37_tsa_a"] and
            path_pub["fallback"]["verified_authorities"] == ["reh37_tsa_b", "reh37_tsa_c"])
        checks["path_reservation_separate_from_secondary"] = bool(
            path_pub["binding_sha256"] != lock_sha and
            path_reg.read(2026, 16)["lock_sha256"] == path_pub["binding_sha256"] and
            registry.read(2026, 16)["lock_sha256"] == lock_sha)
        checks["path_predictions_not_in_grade_placeholder"] = bool(
            loaded["lock"]["models"] == list(p37.SECONDARY_MODELS) and
            "path" not in loaded["lock"]["models"])

        # Strict window gates fail closed before opening and at/after cutoff.
        before_open = window_open_dt - timedelta(seconds=1)
        checks["lock_before_window_rejected"] = _expect(
            operational.OperationalGateError,
            operational.require_operation_window, zulu(before_open), lock_s,
            action="lock", official=False, window_open_utc=window_open_s,
            cutoff_utc=cutoff_s)
        checks["reservation_before_window_rejected_without_write"] = False
        fresh_reg = reservation.LocalFileRegistry(base / "before_window_registry")
        try:
            operational.publish_strict(
                base / "before_window_archive", payload, manifest, path_shadow,
                cutoff_s, schedule, anchors, fresh_reg, "early-holder",
                now_utc=zulu(before_open), evidence_store=store_root,
                preferred=preferred, issuer=secondary_issuer, official=False,
                window_open_utc=window_open_s)
        except operational.OperationalGateError:
            checks["reservation_before_window_rejected_without_write"] = bool(
                fresh_reg.list_records() == [] and
                not (base / "before_window_archive").exists())
        checks["lock_at_cutoff_rejected"] = _expect(
            operational.OperationalGateError,
            operational.require_operation_window, cutoff_s, lock_s,
            action="lock", official=False, window_open_utc=window_open_s,
            cutoff_utc=cutoff_s)
        checks["retrospective_locked_at_rejected"] = _expect(
            operational.OperationalGateError,
            operational.require_operation_window, now_s, zulu(before_open),
            action="lock", official=False, window_open_utc=window_open_s,
            cutoff_utc=cutoff_s)

        # Missing evidence class and pre-window evidence fail closed.
        manifest_no_weather = copy.deepcopy(manifest)
        manifest_no_weather["entries"] = [
            e for e in manifest_no_weather["entries"] if "weather" not in e["evidence_classes"]]
        manifest_no_weather["missing_classes"] = ["weather"]
        manifest_no_weather["manifest_sha256"] = evidence.manifest_digest(manifest_no_weather)
        payload_no_weather = copy.deepcopy(payload)
        payload_no_weather["evidence_manifest_sha256"] = manifest_no_weather["manifest_sha256"]
        checks["missing_evidence_class_rejected"] = _expect(
            (operational.OperationalGateError, ValueError),
            operational.validate_evidence_in_window, manifest_no_weather,
            payload_no_weather, official=False, window_open_utc=window_open_s,
            cutoff_utc=cutoff_s)
        manifest_pre = copy.deepcopy(manifest)
        for e in manifest_pre["entries"]:
            e["retrieved_at_utc"] = zulu(before_open)
        manifest_pre["as_of_utc"] = zulu(before_open)
        manifest_pre["manifest_sha256"] = evidence.manifest_digest(manifest_pre)
        payload_pre = copy.deepcopy(payload)
        payload_pre["evidence_manifest_sha256"] = manifest_pre["manifest_sha256"]
        checks["prewindow_evidence_rejected"] = _expect(
            operational.OperationalGateError,
            operational.validate_evidence_in_window, manifest_pre, payload_pre,
            official=False, window_open_utc=window_open_s, cutoff_utc=cutoff_s)
        manifest_late = copy.deepcopy(manifest)
        manifest_late["as_of_utc"] = cutoff_s
        manifest_late["manifest_sha256"] = evidence.manifest_digest(manifest_late)
        payload_late = copy.deepcopy(payload)
        payload_late["evidence_manifest_sha256"] = manifest_late["manifest_sha256"]
        checks["evidence_at_cutoff_rejected"] = _expect(
            (operational.OperationalGateError, ValueError),
            operational.validate_evidence_in_window, manifest_late, payload_late,
            official=False, window_open_utc=window_open_s, cutoff_utc=cutoff_s)

        # Complete score capture and strict grade; incomplete/early scores fail.
        score_body = json.dumps(dict(
            warning=WARNING,
            scores={g: dict(home=s["home"], away=s["away"])
                    for g, s in synthetic_scores.items()})).encode()
        def score_fetcher(url):
            return dict(status=200, body=score_body,
                        headers={"Content-Type": "application/json"}, final_url=url)
        scores_record = collector.CaptureStore(store_root).capture(
            "synthetic_final_scores",
            url="https://example.test/ats37/synthetic_final_scores.json",
            fetcher=score_fetcher, requested_at=score_dt, retrieved_at=score_dt)
        graded = operational.grade_strict(
            archive_root, store_root, scores_record, lock_sha,
            graded_at_utc=zulu(graded_dt), official=False,
            earliest_score_utc=zulu(score_dt))
        checks["grade_verified_strict"] = bool(
            graded["grade_sha256"] and len(graded["grade"]["results"]) == 128 and
            {r["model"] for r in graded["grade"]["results"]} == set(p37.SECONDARY_MODELS) and
            len(graded["grade"]["metrics"]) == 8 and
            graded["path_shadow_graded"] is False and
            all(m["status"] == p37.NO_BET and m["clv"] == "NA"
                for m in graded["grade"]["metrics"]))
        checks["path_not_graded"] = bool(
            "path" not in {r["model"] for r in graded["grade"]["results"]} and
            "path" not in {m["model"] for m in graded["grade"]["metrics"]})
        checks["grade_verify_recomputes"] = bool(grade.verify_grade(
            archive_root, 2026, 16, store_root, scores_record))
        incomplete_scores = dict(synthetic_scores)
        incomplete_gid = sorted(incomplete_scores)[0]
        incomplete_scores.pop(incomplete_gid)
        incomplete_body = json.dumps(dict(
            warning=WARNING,
            scores={g: dict(home=s["home"], away=s["away"])
                    for g, s in incomplete_scores.items()})).encode()
        def incomplete_fetcher(url):
            return dict(status=200, body=incomplete_body,
                        headers={"Content-Type": "application/json"}, final_url=url)
        incomplete_record = collector.CaptureStore(store_root).capture(
            "synthetic_incomplete_scores",
            url="https://example.test/ats37/synthetic_incomplete_scores.json",
            fetcher=incomplete_fetcher, requested_at=score_dt + timedelta(minutes=1),
            retrieved_at=score_dt + timedelta(minutes=1))
        checks["incomplete_scores_rejected"] = _expect(
            operational.OperationalGateError, operational.grade_strict,
            archive_root, store_root, incomplete_record, lock_sha,
            graded_at_utc=zulu(graded_dt + timedelta(minutes=2)),
            official=False, earliest_score_utc=zulu(score_dt))
        early_record = collector.CaptureStore(store_root).capture(
            "synthetic_early_scores",
            url="https://example.test/ats37/synthetic_early_scores.json",
            fetcher=score_fetcher, requested_at=max_kick,
            retrieved_at=max_kick)
        checks["early_scores_rejected"] = _expect(
            operational.OperationalGateError, operational.grade_strict,
            archive_root, store_root, early_record, lock_sha,
            graded_at_utc=zulu(graded_dt), official=False,
            earliest_score_utc=zulu(score_dt))
        checks["duplicate_grade_rejected"] = _expect(
            grade.DuplicateGradeError, operational.grade_strict,
            archive_root, store_root, scores_record, lock_sha,
            graded_at_utc=zulu(graded_dt), official=False,
            earliest_score_utc=zulu(score_dt))

        # Unavailable custody fails closed; reservation remains and retry works.
        outage_archive = base / "outage_archive"
        outage_reg = reservation.LocalFileRegistry(base / "outage_registry")
        def down_issuer(*args, **kwargs):
            raise tsa.TSAError("simulated total TSA network outage")
        checks["unavailable_custody_fails_closed"] = _expect(
            tsa.TSAError, operational.publish_strict,
            outage_archive, payload, manifest, path_shadow, cutoff_s, schedule,
            anchors, outage_reg, "outage-holder", now_utc=now_s,
            evidence_store=store_root, preferred=preferred, retries=2,
            issuer=down_issuer, official=False, window_open_utc=window_open_s)
        outage_rec = outage_reg.read(2026, 16)
        checks["failed_custody_keeps_reservation_no_lock_or_shadow"] = bool(
            outage_rec and outage_rec["lock_sha256"] == lock_sha and
            not (outage_archive / "2026/week-16/lock.json").exists() and
            not (outage_archive / "2026/week-16/path_shadow.json").exists())
        checks["conflict_blocked_after_failed_custody"] = _expect(
            reservation.ReservationConflict, outage_reg.reserve,
            2026, 16, "f" * 64, "other-holder", now_utc=now_s)
        def good_retry_issuer(aid, bsha, not_before, cutoff, anchors_arg,
                              purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                              timeout=30, endpoints=None, **kw):
            return synthetic_tsa.fresh_receipt(
                by_id[aid], bsha, purpose=purpose, not_before_utc=not_before,
                cutoff_utc=cutoff, now_utc=now_utc)
        retried = operational.publish_strict(
            outage_archive, payload, manifest, path_shadow, cutoff_s, schedule,
            anchors, outage_reg, "outage-holder", now_utc=now_s,
            evidence_store=store_root, preferred=["reh37_tsa_b", "reh37_tsa_c"],
            retries=2, issuer=good_retry_issuer, official=False,
            window_open_utc=window_open_s)
        checks["retry_after_custody_outage_same_reservation"] = bool(
            retried["written"]["reservation_outcome"]["retry"] is True and
            retried["written"]["lock_sha256"] == lock_sha)

        # Interrupted publication, orphan files and duplicate/replacement checks.
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            partial = tdp / "partial"
            shutil.copytree(archive_root, partial)
            (partial / "2026/week-16/timestamps.json").unlink()
            checks["interrupted_publication_missing_bundle_detected"] = _expect(
                (custody.CustodyError, ValueError), operational.verify_strict,
                partial, anchors, evidence_store=store_root)
            orphan = tdp / "orphan"
            (orphan / "2026/week-16").mkdir(parents=True)
            shutil.copy2(archive_root / "2026/week-16/path_shadow.json",
                         orphan / "2026/week-16/path_shadow.json")
            checks["orphan_path_shadow_detected"] = _expect(
                (custody.CustodyError, ValueError), operational.verify_strict,
                orphan, anchors, evidence_store=store_root)
            partial_path = tdp / "partial_path"
            shutil.copytree(path_archive_root, partial_path)
            (partial_path / "2026/week-16/timestamps.json").unlink()
            checks["interrupted_path_archive_detected"] = _expect(
                path_archive.PathArchiveError,
                path_archive.verify_path_archive_on_disk, partial_path,
                now_utc=now_s, anchors=anchors)
        original_lock = (archive_root / "2026/week-16/lock.json").read_bytes()
        checks["duplicate_lock_rejected"] = _expect(
            (custody.DuplicateCustodiedLockError, operational.OperationalGateError),
            operational.publish_strict, archive_root, payload, manifest,
            path_shadow, cutoff_s, schedule, anchors,
            reservation.LocalFileRegistry(base / "dup_registry"), "dup-holder",
            now_utc=now_s, evidence_store=store_root, preferred=preferred,
            issuer=good_retry_issuer, official=False,
            window_open_utc=window_open_s)
        checks["replacement_rejected_lock_bytes_unchanged"] = bool(
            (archive_root / "2026/week-16/lock.json").read_bytes() == original_lock and
            sha_file(archive_root / "2026/week-16/lock.json") == lock_sha)
        checks["duplicate_path_archive_rejected"] = _expect(
            path_archive.DuplicatePathArchiveError,
            path_archive.publish_path_archive, path_archive_root, path_shadow,
            payload, manifest, evidence_store=store_root, now_utc=now_s,
            registry=reservation.LocalFileRegistry(base / "path_dup_registry"),
            holder="path-dup", anchors=anchors, preferred=preferred,
            issuer=path_issuer, official=False, window_open_utc=window_open_s,
            cutoff_utc=cutoff_s, synthetic_only=True, warning=WARNING)
        checks["path_archive_tamper_rejected"] = False
        with tempfile.TemporaryDirectory() as td:
            tamper = Path(td) / "tamper"
            shutil.copytree(path_archive_root, tamper)
            p = tamper / "2026/week-16/path_archive.json"
            doc = json.loads(p.read_text())
            doc["archive"]["predictions"][0]["p"] = 0.99
            p.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
            checks["path_archive_tamper_rejected"] = _expect(
                path_archive.PathArchiveError,
                path_archive.verify_path_archive_on_disk, tamper,
                now_utc=now_s, anchors=anchors)
        checks["human_review_not_claimed"] = bool(
            loaded["bundle"]["independent_timestamp_proof"] is True and
            loaded["bundle"]["independent_human_evidence_review"] is False and
            loaded["bundle"]["human_evidence_review_status"] == "NOT_PERFORMED" and
            path_pub["independent_human_evidence_review"] is False)
        checks["locked_benchmarks_and_protocol_unchanged"] = bool(
            sha_file(Path(__file__).resolve().parents[1] / "ats31/protocol_2027.md") ==
            "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26" and
            sha_file(Path(__file__).resolve().parents[1] / "ats3/inputs.csv") ==
            "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37" and
            sha_file(Path(__file__).resolve().parents[1] / "ats34/models.py") ==
            "c326db81627cd6c0c83fa1f2e5efc777fe1f929b67957fe961c1664afbe22088")
        if persistent:
            anchor_rows = []
            for synth in (tsa_a, tsa_b, tsa_c):
                ca_name = synth.authority_id + "_ca.pem"
                (base / ca_name).write_bytes(synth.ca_cert.read_bytes())
                anchor_rows.append(dict(
                    authority_id=synth.authority_id, operator=synth.operator,
                    endpoint=synth.endpoint, ca_file=ca_name,
                    ca_path=ca_name,
                    ca_file_sha256=synth.anchor["ca_file_sha256"],
                    root_der_sha256=synth.anchor["root_der_sha256"]))
            (base / "synthetic_tsa_anchors.json").write_text(
                json.dumps(dict(version="ats35-anchors-1.0", warning=WARNING,
                                anchors=anchor_rows), indent=2, sort_keys=True) + "\n")

    out = dict(
        version="ats37-rehearsal-summary-1.0",
        status="PASS" if all(checks.values()) else "FAIL",
        warning=WARNING,
        synthetic_only=True,
        no_real_lock_created=True,
        no_bet=p37.NO_BET,
        season=2026, week=16,
        synthetic_window=dict(
            window_open_utc=window_open_s, locked_at_utc=lock_s,
            cutoff_utc=cutoff_s, scores_capture_utc=zulu(score_dt),
            graded_at_utc=zulu(graded_dt),
            note="Synthetic window only; actual official window was not open."),
        lock=dict(lock_path="archive/2026/week-16/lock.json",
                  lock_sha256=lock_sha,
                  path_shadow_sha256=loaded["path_shadow_sha256"],
                  bundle_sha256=loaded["bundle_sha256"]),
        path_archive=dict(
            archive_path="path_archive/2026/week-16/path_archive.json",
            archive_sha256=path_pub["archive_sha256"],
            binding_sha256=path_pub["binding_sha256"],
            path_shadow_sha256=path_pub["path_shadow_sha256"],
            bundle_sha256=path_pub["bundle_sha256"],
            path_predictions=32,
            path_shadow_graded=False,
            separate_from_locked_ats34_archive=True),
        secondary_fallback=dict(
            used=published["written"]["fallback"]["used"],
            failed_authorities=published["written"]["fallback"]["failed_authorities"],
            verified_authorities=published["written"]["fallback"]["verified_authorities"],
            verified_operators=published["written"]["fallback"]["verified_operators"]),
        path_fallback=path_pub["fallback"],
        grade=dict(grade_sha256=graded["grade_sha256"],
                   metrics=graded["grade"]["metrics"],
                   results_rows=len(graded["grade"]["results"]),
                   path_shadow_graded=False,
                   executable_odds_verified=False,
                   clv="unavailable"),
        checks=checks,
        check_count=len(checks),
        checks_passed=sum(1 for v in checks.values() if v),
        note=("Synthetic ATS 3.7 operational rehearsal only. No real 2026 "
              "prediction, lock, receipt bundle, grade or bet exists."))

    if persistent:
        (base / "rehearsal_summary.json").write_text(
            json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out")
    a = p.parse_args()
    r = run_rehearsal(Path(a.out) if a.out else None)
    print(json.dumps(r, indent=2, sort_keys=True))
