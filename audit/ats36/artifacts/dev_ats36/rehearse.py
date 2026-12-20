"""Synthetic ATS 3.6 end-to-end rehearsal.

SYNTHETIC ONLY. Uses ephemeral test TSAs, synthetic evidence, synthetic games,
synthetic scores, a local reservation registry and simulated primary TSA outage.
No real 2026 prediction, lock, receipt or grade is created.
"""
import argparse
import base64
import copy
import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats3 import models as models3
from ats31 import models as models31
from ats34 import archive, collector, evidence, grade, models, rehearse as r34
from ats34.protocol import EVIDENCE_CLASSES, freeze_utc, parse_utc, zulu
from ats35 import ots, synthetic_tsa, tsa
from ats36 import binding, custody, protocol, publish
from ats36 import fallback, reservation

SEASON = 2026
WEEK = 16
WARNING = ("SYNTHETIC REHEARSAL ONLY. TEST TSA KEYS ARE EPHEMERAL. "
           "NOT A REAL 2026 PREDICTION, LOCK, RECEIPT, GRADE OR BET. NO BET.")


def _expect(exc_types, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_types:
        return True
    return False


def sha256_file(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _receipt_rehash(rec, field="receipt_sha256"):
    body = {k: v for k, v in rec.items() if k != field}
    rec[field] = tsa.sha256_bytes(tsa.canonical_json(body))
    return rec


def _add_path_block(rows):
    for i, r in enumerate(rows):
        r["x"]["path"] = [round(0.20 + (i % 4) * 0.11, 4),
                          round(-0.15 + (i % 5) * 0.07, 4)]
    return rows


def run_rehearsal(out_dir=None, now_utc=None):
    tempdir = None
    if out_dir is None:
        tempdir = tempfile.TemporaryDirectory()
        base = Path(tempdir.name)
    else:
        base = Path(out_dir)
        base.mkdir(parents=True, exist_ok=True)
        if (base / "archive").exists() or (base / "collector_store").exists():
            raise ValueError("rehearsal output directory is not empty")
    try:
        return _run(base, out_dir is not None, now_utc)
    finally:
        if tempdir is not None:
            tempdir.cleanup()


def _run(base, persistent=False, now_utc=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    now_floor = now.replace(microsecond=0)
    cutoff_dt = freeze_utc(SEASON, WEEK)
    lock_dt = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    if now < lock_dt:
        lock_dt = now - timedelta(minutes=5)
    cutoff_s, lock_s = zulu(cutoff_dt), zulu(lock_dt)
    games, synthetic_scores = r34.synthetic_games()
    max_kick = max(parse_utc(g["kickoff_utc"]) for g in games)
    score_dt = max_kick + timedelta(days=1)
    graded_dt = score_dt + timedelta(minutes=5)
    store_root = base / "collector_store"
    archive_root = base / "archive"
    registry_root = base / "reservation_registry"

    # Synthetic evidence collector chain.
    store = collector.CaptureStore(store_root)
    payload_by_url = {
        collector.SOURCES[sid]["url"]:
            json.dumps({"synthetic_rehearsal": sid, "warning": WARNING}).encode()
        for sid in collector.DEFAULT_CAPTURE_ORDER
    }
    def ev_fetcher(url):
        body = payload_by_url.get(url, b'{"synthetic_rehearsal":"custom"}')
        return dict(status=200, body=body,
                    headers={"Content-Type": "application/json", "ETag": '"synthetic"'},
                    final_url=url)
    first_req = lock_dt - timedelta(hours=1)
    for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
        req = first_req + timedelta(seconds=30 * i)
        store.capture(sid, fetcher=ev_fetcher, requested_at=req,
                      retrieved_at=req + timedelta(seconds=5), cutoff=cutoff_dt)
    manifest = evidence.build_manifest(store_root, cutoff_s, as_of_utc=lock_s)
    evidence.validate_manifest(manifest, cutoff_utc=cutoff_s, lock_time_utc=lock_s,
                               required=("market",), expected_classes=EVIDENCE_CLASSES,
                               require_all_available=True)
    evidence.verify_manifest_against_store(store_root, manifest, cutoff_utc=cutoff_s)

    # Synthetic test rows for 4 locked secondary models + separate Path shadow.
    test_rows = _add_path_block(r34.synthetic_test_rows(games))
    # Locked secondary predictions (unchanged ATS 3.4 models).
    train4 = [r for r in models.load_historical()
              if r["season"] < SEASON or
              (r["season"] == SEASON and int(r["game"][5:7]) < WEEK)]
    preds4 = models.fit_predict(train4, test_rows)
    predictions = []
    for model in protocol.SECONDARY_MODELS:
        for mode in protocol.MODES:
            for g in games:
                p = preds4[model].get(g["game_id"])
                q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
                predictions.append(dict(
                    model=model, mode=mode, game_id=g["game_id"], p=p,
                    side=models.choose_side(p, mode, q)))
    # Path research shadow (locked ATS 3.1 Path feature blocks, research only).
    train_path = []
    for r in models31.build():
        if r.get("season", 2026) > SEASON:
            continue
        if r.get("season") == SEASON and int(r["game"][5:7]) >= WEEK:
            continue
        x = r.get("x")
        if x and all(k in x for k in ("core", "movement", "path")):
            train_path.append(r)
    path_vals = models3.fit(train_path, test_rows, ("movement", "path"))
    path_preds = {r["game"]: float(p) for r, p in zip(test_rows, path_vals)}
    path_shadow = dict(
        version=protocol.PATH_SHADOW_VERSION,
        warning=WARNING,
        season=SEASON, week=WEEK, model=protocol.PATH_MODEL,
        status=protocol.NO_BET, research_only=True,
        primary_validation_untouched=True,
        original_2027_protocol_preserved=True,
        note=("Path research shadow only. Not added to the locked ATS 3.4 "
              "archive model set or grade; original 2027 validation protocol preserved."),
        predictions=[],
    )
    for mode in protocol.MODES:
        for g in games:
            p = path_preds.get(g["game_id"])
            q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
            path_shadow["predictions"].append(dict(
                model=protocol.PATH_MODEL, mode=mode, game_id=g["game_id"],
                p=p, side=models.choose_side(p, mode, q)))
    custody.validate_path_shadow(path_shadow, dict(
        season=SEASON, week=WEEK, games=games))

    schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in games]
    schedule_sha = archive.sha256_bytes(archive.canonical_json_bytes(schedule))
    feature_snapshot = dict(
        warning=WARNING, season=SEASON, week=WEEK,
        evidence_manifest_sha256=manifest["manifest_sha256"],
        rows=[dict(game=r["game"], q=list(r["q"]), x=r["x"]) for r in test_rows],
    )
    feature_sha = archive.sha256_bytes(archive.canonical_json_bytes(feature_snapshot))
    payload = dict(
        version=archive.VERSION, season=SEASON, week=WEEK,
        cutoff_utc=cutoff_s, locked_at_utc=lock_s, status=protocol.NO_BET,
        research_only=True, synthetic_rehearsal=True,
        primary_validation_untouched=True, no_2027=True,
        models=list(protocol.SECONDARY_MODELS),
        evidence_manifest_sha256=manifest["manifest_sha256"],
        feature_snapshot_sha256=feature_sha,
        schedule_sha256=schedule_sha,
        games=games,
        predictions=predictions,
    )

    with synthetic_tsa.SyntheticTSA("synth_tsa_a", "Synthetic TSA Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA("synth_tsa_b", "Synthetic TSA Operator B") as tsa_b, \
            synthetic_tsa.SyntheticTSA("synth_tsa_c", "Synthetic TSA Operator C") as tsa_c:
        anchors = {}
        for synth in (tsa_a, tsa_b, tsa_c):
            anchors.update(synth.anchors())
        preferred = ["synth_tsa_a", "synth_tsa_b", "synth_tsa_c"]
        synth_by_id = {"synth_tsa_a": tsa_a, "synth_tsa_b": tsa_b, "synth_tsa_c": tsa_c}
        def synth_issuer(aid, binding_sha, not_before, cutoff, anchors_arg,
                         purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                         timeout=30, endpoints=None, **kw):
            if aid == "synth_tsa_a":
                raise tsa.TSAError("simulated primary TSA network outage")
            return synthetic_tsa.fresh_receipt(
                synth_by_id[aid], binding_sha, purpose=purpose,
                not_before_utc=not_before, cutoff_utc=cutoff, now_utc=now_utc)
        registry = reservation.LocalFileRegistry(registry_root)
        holder = "ats36-rehearsal-worker"
        published = publish.publish_ats36(
            archive_root, payload, manifest, path_shadow, cutoff_s, schedule,
            anchors, registry=registry, holder=holder, now_utc=zulu(now_floor),
            evidence_store=store_root, preferred=preferred, retries=2,
            issuer=synth_issuer, minimum_authorities=2, minimum_operators=2)
        lock_sha = published["lock_sha256"]
        summary = custody.verify_ats36_archive(
            archive_root, anchors, evidence_store=store_root,
            expected_digests={(SEASON, WEEK): lock_sha}, now_utc=zulu(now_floor))
        loaded = custody.load_ats36_lock(
            archive_root, SEASON, WEEK, anchors, evidence_store=store_root,
            expected_lock_sha=lock_sha, now_utc=zulu(now_floor))
        bundle = loaded["bundle"]
        receipts = bundle["receipts"]
        created = loaded["lock"]
        checks = {}
        checks["custody_verified"] = bool(summary["independent_timestamp_proof"])
        checks["archive_verified"] = bool(
            summary["records"] == 1 and summary["timestamp_bundles"] == 1 and
            summary["path_shadows"] == 1)
        checks["complete_binding_verified"] = bool(
            summary["complete_binding_verified"] and
            bundle["binding"]["lock_sha256"] == lock_sha and
            bundle["binding"]["evidence_manifest_sha256"] == manifest["manifest_sha256"] and
            bundle["binding"]["game_ids"] == sorted(g["game_id"] for g in games) and
            bundle["binding"]["game_count"] == 16 and
            bundle["binding"]["market_snapshot_sha256"] ==
            binding.sha256_bytes(binding.canonical_json_bytes(bundle["binding"]["market_snapshot"])) and
            bundle["binding"]["model_versions_sha256"] ==
            binding.sha256_bytes(binding.canonical_json_bytes(bundle["binding"]["model_versions"])) and
            bundle["binding"]["path_shadow_sha256"] == loaded["path_shadow_sha256"])
        checks["five_model_execution_package"] = bool(
            len(path_shadow["predictions"]) == 32 and len(created["predictions"]) == 128 and
            [m["model"] for m in bundle["binding"]["model_versions"]] ==
            list(protocol.RESEARCH_MODELS) and
            bundle["binding"]["path_shadow_sha256"] ==
            binding.sha256_bytes(binding.path_shadow_bytes(path_shadow)))
        checks["fallback_used"] = bool(
            published["fallback"]["used"] and
            published["fallback"]["failed_authorities"] == ["synth_tsa_a"] and
            published["fallback"]["verified_authorities"] == ["synth_tsa_b", "synth_tsa_c"] and
            len(published["fallback"]["attempts"]) >= 4 and
            all(a["attempt"] == 1 or a["status"] != "verified"
                for a in published["fallback"]["attempts"]))
        checks["two_authorities"] = summary["verified_locks"][0]["distinct_authorities"] == 2
        checks["two_operators"] = summary["verified_locks"][0]["distinct_operators"] == 2
        checks["reservation_created"] = bool(
            bundle["reservation"] and bundle["reservation"]["lock_sha256"] == lock_sha and
            bundle["reservation"]["holder"] == holder and
            published["reservation_outcome"]["created"] is True)
        checks["reservation_conflict_rejected"] = _expect(
            reservation.ReservationConflict, registry.reserve, SEASON, WEEK,
            "0" * 64, "conflicting-holder", now_utc=zulu(now_floor))
        checks["duplicate_lock_rejected"] = _expect(
            custody.DuplicateCustodiedLockError, custody.write_ats36_lock,
            archive_root, payload, manifest, receipts, path_shadow, cutoff_s,
            schedule, anchors, evidence_store=store_root, now_utc=zulu(now_floor),
            reservation=bundle["reservation"])
        # Negative receipt and trust-chain checks.
        first, second = receipts[0], receipts[1]
        forged = copy.deepcopy(first)
        raw = bytearray(base64.b64decode(forged["response_b64"]))
        raw[-30] ^= 0x01
        forged["response_b64"] = base64.b64encode(bytes(raw)).decode("ascii")
        forged["response_sha256"] = tsa.sha256_bytes(bytes(raw))
        _receipt_rehash(forged)
        checks["forged_receipt_rejected"] = _expect(
            tsa.TSAError, tsa.verify_custody, [forged, second],
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        checks["duplicate_authority_rejected"] = _expect(
            tsa.TSADuplicateError, tsa.verify_custody, [first, copy.deepcopy(first)],
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        checks["missing_receipt_rejected"] = _expect(
            tsa.TSAError, tsa.verify_custody, [first],
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        replaced = copy.deepcopy(first)
        replaced["response_b64"] = second["response_b64"]
        replaced["response_sha256"] = second["response_sha256"]
        _receipt_rehash(replaced)
        checks["replaced_receipt_rejected"] = _expect(
            tsa.TSAError, tsa.verify_custody, [replaced, second],
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        delayed = copy.deepcopy(first)
        delayed["retrieved_at_utc"] = cutoff_s
        _receipt_rehash(delayed)
        checks["delayed_receipt_rejected"] = _expect(
            tsa.TSATimeError, tsa.verify_receipt, delayed,
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        checks["clock_manipulation_rejected"] = _expect(
            tsa.TSATimeError, tsa.verify_custody, receipts,
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(parse_utc(first["gen_time_utc"]) - timedelta(hours=1)),
            purpose="PROSPECTIVE_PREDICTION_LOCK")
        bad_chain = copy.deepcopy(first)
        bad_chain["anchor_root_der_sha256"] = "f" * 64
        _receipt_rehash(bad_chain)
        checks["invalid_trust_chain_rejected"] = _expect(
            tsa.TSAError, tsa.verify_custody, [bad_chain, second],
            bundle["binding_sha256"], lock_s, cutoff_s, anchors,
            now_utc=zulu(now_floor), purpose="PROSPECTIVE_PREDICTION_LOCK")
        # Binding tamper checks (model version, game ID, market snapshot).
        bad_bind = copy.deepcopy(bundle["binding"])
        bad_bind["model_versions"][0]["version"] = "tampered-model-version"
        checks["model_version_tamper_rejected"] = _expect(
            binding.BindingError, binding.verify_binding, bad_bind,
            bundle["binding_sha256"], created, manifest, loaded["path_shadow_sha256"])
        bad_bind = copy.deepcopy(bundle["binding"])
        bad_bind["game_ids"][0] = "2026_16_XXX_YYY"
        checks["game_id_tamper_rejected"] = _expect(
            binding.BindingError, binding.verify_binding, bad_bind,
            bundle["binding_sha256"], created, manifest, loaded["path_shadow_sha256"])
        bad_bind = copy.deepcopy(bundle["binding"])
        bad_bind["market_snapshot"][0]["market_line"] = 999.0
        checks["market_snapshot_tamper_rejected"] = _expect(
            binding.BindingError, binding.verify_binding, bad_bind,
            bundle["binding_sha256"], created, manifest, loaded["path_shadow_sha256"])
        bad_manifest = copy.deepcopy(manifest)
        bad_manifest["manifest_sha256"] = "0" * 64
        checks["bad_manifest_rejected"] = _expect(
            custody.CustodyError, custody.prepare_ats36_lock, payload,
            bad_manifest, path_shadow, evidence_store=store_root)
        # Partial publication, interrupted execution and late lock.
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            partial = tdp / "partial"
            shutil.copytree(archive_root, partial)
            (partial / "2026/week-16/timestamps.json").unlink()
            checks["partial_publication_detected"] = _expect(
                (custody.CustodyError, ValueError), custody.verify_ats36_archive,
                partial, anchors, evidence_store=store_root)
            interrupted = tdp / "interrupted"
            (interrupted / "2026/week-16").mkdir(parents=True)
            shutil.copy2(archive_root / "2026/week-16/path_shadow.json",
                         interrupted / "2026/week-16/path_shadow.json")
            checks["interrupted_execution_detected"] = _expect(
                (custody.CustodyError, ValueError), custody.verify_ats36_archive,
                interrupted, anchors, evidence_store=store_root)
            late_archive = tdp / "late"
            checks["late_lock_rejected"] = _expect(
                custody.CustodyError, custody.write_ats36_lock, late_archive,
                payload, manifest, receipts, path_shadow, cutoff_s, schedule,
                anchors, evidence_store=store_root, now_utc=cutoff_s)
            full_manifest = copy.deepcopy(manifest)
            full_manifest["as_of_utc"] = cutoff_s
            full_manifest["manifest_sha256"] = evidence.manifest_digest(full_manifest)
            bad_payload = dict(payload, evidence_manifest_sha256=full_manifest["manifest_sha256"])
            checks["post_cutoff_evidence_rejected"] = _expect(
                custody.CustodyError, custody._check_manifest, full_manifest, bad_payload)
        # Network outage with all authorities failing must fail closed.
        def down_issuer(*args, **kwargs):
            raise tsa.TSAError("simulated total network outage")
        prep = custody.prepare_ats36_lock(payload, manifest, path_shadow,
                                          evidence_store=store_root)
        checks["network_outage_fail_closed"] = _expect(
            tsa.TSAError, fallback.issue_with_fallback, prep["binding_sha256"],
            anchors, lock_s, cutoff_s, now_utc=zulu(now_floor), preferred=preferred,
            retries=2, issuer=down_issuer, purpose="PROSPECTIVE_PREDICTION_LOCK")
        # Pending OTS is not completed certification.
        sample = ots.classify_proof(bytes.fromhex(
            "f0089230481f0059a4e808f010d2934a7c7ce52671a553c79dc982d01a08f1204d"
            "a6b85b85d4bcc8116d6aaaf04fa7487871e2b9b5db3913fd138aedc7483464"
            "08f1046b27a894f0083d1fdbc125be32460083dfe30d2ef90c8e2e2d68747470"
            "733a2f2f616c6963652e6274632e63616c656e6461722e6f70656e74696d65"
            "7374616d70732e6f7267"))
        checks["pending_ots_not_completed"] = bool(
            sample["completed_independent_timestamp"] is False and
            sample["status"] == "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED")
        checks["human_review_not_claimed"] = bool(
            bundle["independent_timestamp_proof"] is True and
            bundle["independent_human_evidence_review"] is False and
            bundle["human_evidence_review_status"] == "NOT_PERFORMED")
        checks["post_cutoff_capture_rejected"] = _expect(
            ValueError, store.capture, "open_meteo_forecast",
            fetcher=ev_fetcher, requested_at=cutoff_dt + timedelta(seconds=1),
            retrieved_at=cutoff_dt + timedelta(seconds=2), cutoff=cutoff_dt)

        # Synthetic final scores and locked ATS 3.4 grading.
        score_body = json.dumps(dict(
            warning=WARNING,
            scores={g: dict(home=s["home"], away=s["away"])
                    for g, s in synthetic_scores.items()})).encode()
        def score_fetcher(url):
            return dict(status=200, body=score_body,
                        headers={"Content-Type": "application/json"}, final_url=url)
        scores_record = store.capture(
            "synthetic_final_scores",
            url="https://example.test/ats36/synthetic_final_scores.json",
            fetcher=score_fetcher, requested_at=score_dt, retrieved_at=score_dt)
        graded = grade.grade_archive(
            archive_root, SEASON, WEEK, store_root, scores_record,
            graded_at_utc=zulu(graded_dt), expected_lock_sha256=lock_sha)
        checks["grade_verified"] = bool(grade.verify_grade(
            archive_root, SEASON, WEEK, store_root, scores_record))
        checks["duplicate_grade_rejected"] = _expect(
            grade.DuplicateGradeError, grade.grade_archive, archive_root,
            SEASON, WEEK, store_root, scores_record,
            graded_at_utc=zulu(graded_dt), expected_lock_sha256=lock_sha)
        checks["locked_benchmarks_unchanged"] = bool(
            sha256_file(Path(__file__).resolve().parents[1] / "ats31/protocol_2027.md") ==
            "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26" and
            sha256_file(Path(__file__).resolve().parents[1] / "ats3/inputs.csv") ==
            "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37" and
            manifest["independent_custody"] is False)

        out = dict(
            version="ats36-rehearsal-summary-1.0",
            status="PASS" if all(checks.values()) else "FAIL",
            warning=WARNING,
            season=SEASON, week=WEEK,
            lock=dict(lock_path="archive/2026/week-16/lock.json",
                      lock_sha256=lock_sha,
                      path_shadow_sha256=loaded["path_shadow_sha256"],
                      bundle_sha256=loaded["bundle_sha256"]),
            fallback=dict(used=published["fallback"]["used"],
                          failed_authorities=published["fallback"]["failed_authorities"],
                          verified_authorities=published["fallback"]["verified_authorities"],
                          verified_operators=published["fallback"]["verified_operators"],
                          attempts=published["fallback"]["attempts"]),
            reservation=published["reservation"],
            timestamp_custody=dict(
                independent_timestamp_proof=True,
                distinct_authorities=2, distinct_operators=2,
                authorities=[r["authority_id"] for r in receipts],
                operators=[r["operator"] for r in receipts],
                independent_human_evidence_review=False,
                human_evidence_review_status="NOT_PERFORMED",
                binding_components=summary["verified_locks"][0]["binding_components"],
                note="Synthetic test TSAs only; live real receipts are in live_tsa_receipts.json."),
            evidence=dict(manifest_sha256=manifest["manifest_sha256"],
                          captured_classes=manifest["captured_classes"],
                          missing_classes=manifest["missing_classes"],
                          records=len(manifest["entries"]),
                          collector_owned_timestamps=True,
                          independent_custody=False),
            grade=dict(grade_sha256=graded["grade_sha256"],
                       metrics=graded["grade"]["metrics"],
                       comparative=graded["grade"]["comparative"],
                       executable_odds_verified=False, clv="unavailable",
                       path_shadow_predictions=len(path_shadow["predictions"]),
                       path_shadow_graded=False),
            synthetic_clock=dict(cutoff_utc=cutoff_s, lock_utc=lock_s,
                                 scores_capture_utc=zulu(score_dt),
                                 graded_at_utc=zulu(graded_dt),
                                 synthetic_tsa_note="Ephemeral test TSA genTimes use real wall clock."),
            checks=checks,
            check_count=len(checks),
            checks_passed=sum(1 for v in checks.values() if v),
            status_note=("Synthetic only; no real archive, evidence, receipt or grade."
                         if persistent else "Temporary synthetic directory cleaned up."),
        )
        if persistent:
            (base / "evidence_manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            (base / "synthetic_feature_snapshot.json").write_text(
                json.dumps(feature_snapshot, indent=2, sort_keys=True) + "\n")
            (base / "synthetic_path_shadow.json").write_text(
                json.dumps(path_shadow, indent=2, sort_keys=True) + "\n")
            (base / "synthetic_tsa_receipts.json").write_text(
                json.dumps(dict(warning=WARNING, receipts=receipts,
                                binding=bundle["binding"],
                                binding_sha256=bundle["binding_sha256"]),
                           indent=2, sort_keys=True) + "\n")
            (base / "synthetic_fallback_result.json").write_text(
                json.dumps(dict(warning=WARNING, fallback=published["fallback"],
                                reservation=published["reservation"],
                                reservation_outcome=published["reservation_outcome"]),
                           indent=2, sort_keys=True) + "\n")
            anchor_rows = []
            for s in (tsa_a, tsa_b, tsa_c):
                ca_name = s.authority_id + "_ca.pem"
                (base / ca_name).write_bytes(s.ca_cert.read_bytes())
                anchor_rows.append(dict(
                    authority_id=s.authority_id, operator=s.operator,
                    endpoint=s.endpoint, ca_file=ca_name,
                    ca_path=ca_name,
                    ca_file_sha256=s.anchor["ca_file_sha256"],
                    root_der_sha256=s.anchor["root_der_sha256"]))
            (base / "synthetic_tsa_anchors.json").write_text(
                json.dumps(dict(version="ats35-anchors-1.0", warning=WARNING,
                                anchors=anchor_rows),
                           indent=2, sort_keys=True) + "\n")
            (base / "synthetic_scores_snapshot.json").write_text(
                json.dumps(dict(warning=WARNING, scores=synthetic_scores),
                           indent=2, sort_keys=True) + "\n")
            (base / "rehearsal_summary.json").write_text(
                json.dumps(out, indent=2, sort_keys=True) + "\n")
            out["artifacts_dir"] = str(base)
        return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out")
    a = p.parse_args()
    r = run_rehearsal(Path(a.out) if a.out else None)
    print(json.dumps(r, indent=2, sort_keys=True))
