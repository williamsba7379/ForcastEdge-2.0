"""Synthetic ATS 3.5 end-to-end rehearsal with two independent test TSAs.

SYNTHETIC ONLY. The TSA roots are ephemeral test keys, not real independent
authorities. No real 2026 prediction, lock, receipt or grade is created.
"""
import argparse
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34 import archive, collector, evidence, grade, models, rehearse as r34
from ats34.protocol import (
    EVIDENCE_CLASSES,
    MODES,
    SECONDARY_MODELS,
    freeze_utc,
    parse_utc,
    zulu,
)
from ats35 import custodied_archive, ots, synthetic_tsa, tsa

SEASON = 2026
WEEK = 16
WARNING = ("SYNTHETIC REHEARSAL ONLY. TEST TSA KEYS ARE EPHEMERAL. "
           "NOT A REAL 2026 PREDICTION, LOCK, RECEIPT OR GRADE. NO BET.")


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
    cutoff_dt = freeze_utc(SEASON, WEEK)
    # Fixed synthetic lock time on 2026-12-20 (before the real freeze) so
    # ephemeral test TSA genTimes (current wall clock) fall after the lock and
    # strictly before the fixed cutoff. The lock is synthetic.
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

    test_rows = r34.synthetic_test_rows(games)
    train = [r for r in models.load_historical()
             if r["season"] < SEASON or (r["season"] == SEASON and int(r["game"][5:7]) < WEEK)]
    preds = models.fit_predict(train, test_rows)
    predictions = []
    for model in SECONDARY_MODELS:
        for mode in MODES:
            for g in games:
                p = preds[model].get(g["game_id"])
                q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
                predictions.append(dict(model=model, mode=mode, game_id=g["game_id"],
                                        p=p, side=models.choose_side(p, mode, q)))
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
        cutoff_utc=cutoff_s, locked_at_utc=lock_s, status="NO BET",
        research_only=True, synthetic_rehearsal=True,
        primary_validation_untouched=True, no_2027=True,
        models=list(SECONDARY_MODELS),
        evidence_manifest_sha256=manifest["manifest_sha256"],
        feature_snapshot_sha256=feature_sha,
        schedule_sha256=schedule_sha,
        games=games,
        predictions=predictions,
    )

    with synthetic_tsa.SyntheticTSA("synth_tsa_a", "Synthetic TSA Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA("synth_tsa_b", "Synthetic TSA Operator B") as tsa_b:
        anchors = {}
        anchors.update(tsa_a.anchors())
        anchors.update(tsa_b.anchors())
        lock_rel = f"{SEASON}/week-{WEEK:02d}/lock.json"
        lock_sha_pre = tsa.sha256_bytes(archive.canonical_json_bytes(payload) + b"\n")
        binding = tsa.binding_for_lock(
            lock_sha_pre, manifest["manifest_sha256"], SEASON, WEEK, lock_s, cutoff_s)
        binding_sha = tsa.binding_digest(binding)
        receipts = []
        for synth, t in ((tsa_a, tsa_b),):
            pass
        now_floor = now.replace(microsecond=0)
        # Ensure test TSA genTime >= lock time; test TSA uses current clock.
        not_before = max(lock_dt, now_floor - timedelta(seconds=1))
        cutoff_probe = min(cutoff_dt, now_floor + timedelta(minutes=10))
        for synth in (tsa_a, tsa_b):
            receipts.append(synthetic_tsa.fresh_receipt(
                synth, binding_sha, purpose="PROSPECTIVE_PREDICTION_LOCK",
                not_before_utc=not_before, cutoff_utc=cutoff_probe, now_utc=now_floor))
        written = custodied_archive.write_custodied_lock(
            archive_root, payload, manifest, receipts, cutoff_s, schedule, anchors,
            evidence_store=store_root, now_utc=now_floor, require_two=True)
        lock_sha = written["lock_sha256"]
        summary = custodied_archive.verify_custodied_archive(
            archive_root, anchors, evidence_store=store_root,
            expected_digests={(SEASON, WEEK): lock_sha}, now_utc=now_floor)
        checks = dict(custody_verified=bool(summary["independent_timestamp_proof"]),
                      archive_verified=bool(summary["records"] == 1),
                      two_authorities=summary["verified_locks"][0]["distinct_authorities"] == 2,
                      two_operators=summary["verified_locks"][0]["distinct_operators"] == 2,
                      human_review_not_claimed=summary["independent_human_evidence_review"] is False)
        # Duplicate lock and duplicate bundle must be rejected.
        dup_rejected = False
        try:
            custodied_archive.write_custodied_lock(
                archive_root, payload, manifest, receipts, cutoff_s, schedule, anchors,
                evidence_store=store_root, now_utc=now_floor)
        except custodied_archive.DuplicateCustodiedLockError:
            dup_rejected = True
        checks["duplicate_lock_rejected"] = dup_rejected
        # Late lock rejected (at cutoff).
        late_rejected = False
        try:
            late_payload = dict(payload, locked_at_utc=cutoff_s)
            custodied_archive.write_custodied_lock(
                archive_root, late_payload, manifest, receipts, cutoff_s, schedule, anchors,
                now_utc=now_floor)
        except (custodied_archive.CustodyError, archive.ArchiveError):
            late_rejected = True
        checks["late_lock_rejected"] = late_rejected
        # Missing receipt rejected.
        missing_rejected = False
        try:
            tsa.verify_custody(receipts[:1], binding_sha, lock_s, cutoff_s, anchors,
                               now_utc=now_floor)
        except tsa.TSAError:
            missing_rejected = True
        checks["missing_receipt_rejected"] = missing_rejected
        # Duplicate authority rejected.
        dup_authority_rejected = False
        try:
            extra = synthetic_tsa.fresh_receipt(
                tsa_a, binding_sha, not_before_utc=not_before,
                cutoff_utc=cutoff_probe, now_utc=now_floor)
            tsa.verify_custody([receipts[0], extra], binding_sha, lock_s, cutoff_s,
                               anchors, now_utc=now_floor)
        except tsa.TSAError:
            dup_authority_rejected = True
        checks["duplicate_authority_rejected"] = dup_authority_rejected
        # Forged response rejected.
        forged_rejected = False
        try:
            import base64
            forged = json.loads(json.dumps(receipts[0]))
            raw = bytearray(base64.b64decode(forged["response_b64"]))
            # Tamper the CMS signature region (signed data), not an unused cert.
            raw[len(raw) - 30] ^= 0x01
            forged["response_b64"] = base64.b64encode(bytes(raw)).decode("ascii")
            forged["response_sha256"] = tsa.sha256_bytes(bytes(raw))
            body = {k: v for k, v in forged.items() if k != "receipt_sha256"}
            forged["receipt_sha256"] = tsa.sha256_bytes(tsa.canonical_json(body))
            tsa.verify_custody([forged, receipts[1]], binding_sha, lock_s, cutoff_s,
                               anchors, now_utc=now_floor)
        except tsa.TSAError:
            forged_rejected = True
        checks["forged_receipt_rejected"] = forged_rejected
        # Replaced receipt (wrong binding digest) rejected.
        replaced_rejected = False
        try:
            tsa.verify_custody(receipts, "0" * 64, lock_s, cutoff_s, anchors,
                               now_utc=now_floor)
        except tsa.TSAError:
            replaced_rejected = True
        checks["replaced_receipt_rejected"] = replaced_rejected
        # Late receipt (cutoff at/before genTime) rejected.
        late_receipt_rejected = False
        try:
            gtime = parse_utc(receipts[0]["gen_time_utc"])
            tsa.verify_custody(receipts, binding_sha, lock_s, gtime, anchors,
                               now_utc=now_floor)
        except tsa.TSAError:
            late_receipt_rejected = True
        checks["late_receipt_rejected"] = late_receipt_rejected
        # Mandatory evidence manifest digest mismatch rejected.
        manifest_bad_rejected = False
        try:
            bad_manifest = json.loads(json.dumps(manifest))
            bad_manifest["manifest_sha256"] = "0" * 64
            custodied_archive._check_manifest(bad_manifest, payload)
        except custodied_archive.CustodyError:
            manifest_bad_rejected = True
        checks["bad_manifest_rejected"] = manifest_bad_rejected
        # Pending OTS proof is not completed independent timestamp proof.
        sample_pending = bytes.fromhex(
            "f0089230481f0059a4e808f010d2934a7c7ce52671a553c79dc982d01a08f1204d"
            "a6b85b85d4bcc8116d6aaaf04fa7487871e2b9b5db3913fd138aedc7483464"
            "08f1046b27a894f0083d1fdbc125be32460083dfe30d2ef90c8e2e2d68747470"
            "733a2f2f616c6963652e6274632e63616c656e6461722e6f70656e74696d65"
            "7374616d70732e6f7267")
        pending = ots.classify_proof(sample_pending)
        checks["pending_ots_not_completed"] = (
            pending["completed_independent_timestamp"] is False and
            pending["status"] == "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED")
        # Post-cutoff evidence rejected by collector.
        post_cutoff_rejected = False
        try:
            store.capture("open_meteo_forecast", fetcher=ev_fetcher,
                          requested_at=cutoff_dt + timedelta(seconds=1),
                          retrieved_at=cutoff_dt + timedelta(seconds=2),
                          cutoff=cutoff_dt)
        except ValueError:
            post_cutoff_rejected = True
        checks["post_cutoff_capture_rejected"] = post_cutoff_rejected
        # Clock manipulation: TSA genTime in the future vs supplied now.
        future_clock_rejected = False
        try:
            tsa.verify_custody(receipts, binding_sha, lock_s, cutoff_s, anchors,
                               now_utc=parse_utc(receipts[0]["gen_time_utc"]) - timedelta(hours=1))
        except tsa.TSAError:
            future_clock_rejected = True
        checks["future_clock_rejected"] = future_clock_rejected

        # Grading from verified synthetic final scores.
        score_body = json.dumps(dict(
            warning=WARNING,
            scores={g: dict(home=s["home"], away=s["away"])
                    for g, s in synthetic_scores.items()})).encode()
        def score_fetcher(url):
            return dict(status=200, body=score_body,
                        headers={"Content-Type": "application/json"}, final_url=url)
        scores_record = store.capture(
            "synthetic_final_scores",
            url="https://example.test/ats35/synthetic_final_scores.json",
            fetcher=score_fetcher, requested_at=score_dt, retrieved_at=score_dt)
        graded = grade.grade_archive(
            archive_root, SEASON, WEEK, store_root, scores_record,
            graded_at_utc=zulu(graded_dt), expected_lock_sha256=lock_sha)
        dup_grade_rejected = False
        try:
            grade.grade_archive(
                archive_root, SEASON, WEEK, store_root, scores_record,
                graded_at_utc=zulu(graded_dt), expected_lock_sha256=lock_sha)
        except grade.DuplicateGradeError:
            dup_grade_rejected = True
        checks["duplicate_grade_rejected"] = dup_grade_rejected
        checks["grade_verified"] = bool(grade.verify_grade(
            archive_root, SEASON, WEEK, store_root, scores_record))
        checks["evidence_manifest_verified"] = bool(
            evidence.verify_manifest_against_store(
                store_root, manifest, cutoff_utc=cutoff_s))

        out = dict(
            status="PASS" if all(checks.values()) else "FAIL",
            warning=WARNING,
            season=SEASON, week=WEEK,
            synthetic_clock=dict(cutoff_utc=cutoff_s, lock_utc=lock_s,
                                 scores_capture_utc=zulu(score_dt),
                                 graded_at_utc=zulu(graded_dt),
                                 synthetic_tsa_note="Ephemeral test TSA genTimes use real wall clock."),
            lock=dict(lock_path=written["lock_path"], lock_sha256=lock_sha,
                      bundle_sha256=written["bundle_sha256"]),
            evidence=dict(manifest_sha256=manifest["manifest_sha256"],
                          captured_classes=manifest["captured_classes"],
                          missing_classes=manifest["missing_classes"],
                          records=len(manifest["entries"]),
                          collector_owned_timestamps=True,
                          independent_custody=False),
            timestamp_custody=dict(
                independent_timestamp_proof=True,
                distinct_authorities=2, distinct_operators=2,
                authorities=[r["authority_id"] for r in receipts],
                operators=[r["operator"] for r in receipts],
                independent_human_evidence_review=False,
                human_evidence_review_status="NOT_PERFORMED",
                note="Synthetic test TSAs only; live real receipts are in live_tsa_receipts.json."),
            grade=dict(grade_sha256=graded["grade_sha256"],
                       metrics=graded["grade"]["metrics"],
                       comparative=graded["grade"]["comparative"],
                       executable_odds_verified=False, clv="unavailable"),
            checks=checks,
            status_note=("Synthetic directory only; no real archive, evidence, receipt or grade."
                         if persistent else "Temporary synthetic directory cleaned up."),
        )
        if persistent:
            (base / "evidence_manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            (base / "synthetic_feature_snapshot.json").write_text(
                json.dumps(feature_snapshot, indent=2, sort_keys=True) + "\n")
            (base / "synthetic_tsa_receipts.json").write_text(
                json.dumps(dict(warning=WARNING, receipts=receipts,
                                binding=binding, binding_sha256=binding_sha),
                           indent=2, sort_keys=True) + "\n")
            (base / "synthetic_tsa_anchors.json").write_text(
                json.dumps(dict(warning=WARNING, anchors=[
                    dict(authority_id=s.authority_id, operator=s.operator,
                         endpoint=s.endpoint, ca_file=str(s.ca_cert))
                    for s in (tsa_a, tsa_b)]),
                    indent=2, sort_keys=True) + "\n")
            for s in (tsa_a, tsa_b):
                (base / (s.authority_id + "_ca.pem")).write_bytes(s.ca_cert.read_bytes())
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
    print(json.dumps(run_rehearsal(Path(a.out) if a.out else None), indent=2, sort_keys=True))
