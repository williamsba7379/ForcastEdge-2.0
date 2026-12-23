"""Synthetic Week 17 and Week 18 operational rehearsals (research only).

Ephemeral offline test TSAs and synthetic evidence only. No real 2026 lock,
receipt, grade, bet or production change is created. Runs the actual ATS 4.0
publication, separate Path archive and grading execution paths for Week 17 and
Week 18, including missing evidence, expired deadlines, duplicate reservations,
false timestamp claims, unauthorized Path grading and premature grading.
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34 import collector, evidence, grade as grade_mod
from ats34.protocol import EVIDENCE_CLASSES
from ats35 import synthetic_tsa, tsa
from ats36 import custody, reservation
from ats36 import binding as b36
from ats36 import protocol as p36
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import crypto, operational, runtime
from ats40 import protocol as p40
from ats40.timeparse import parse_utc, zulu

WARNING = ("SYNTHETIC ATS 4.0 REHEARSAL ONLY. EPHEMERAL TEST TSA KEYS. "
           "NOT A REAL 2026 PREDICTION, LOCK, RECEIPT, GRADE OR BET. NO BET.")
TEAMS = (
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE",
    "DAL", "DEN", "DET", "GB", "HOU", "IND", "JAX", "KC",
    "LA", "LAC", "LV", "MIA", "MIN", "NE", "NO", "NYG",
    "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN", "WAS",
)
POLICY = {
    "independent_human_evidence_review": False,
    "human_evidence_review_status": "NOT_PERFORMED",
}


class RehearsalError(ValueError):
    pass


def _expect(exc_types, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_types as exc:
        return {"rejected": True, "error_type": type(exc).__name__,
                "error": str(exc)}
    return {"rejected": False, "error_type": None, "error": None}


def _sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _synthetic_week_games(week):
    cfg = p40.week_config(2026, week)
    first = parse_utc(cfg["first_kickoff_utc"])
    last = parse_utc(cfg["last_kickoff_utc"])
    total_seconds = (last - first).total_seconds()
    games = []
    lines = (-7.0, 3.0, -3.5, 1.0, 6.5, -1.0, 4.0, -10.5,
             2.5, 7.0, -2.5, 1.5, 13.5, -6.0, 10.0, -4.0)
    for i in range(16):
        away, home = TEAMS[i], TEAMS[i + 16]
        if week == 18:
            kick = first
        elif i == 0:
            kick = first
        elif i == 15:
            kick = last
        else:
            kick = first + timedelta(seconds=round(total_seconds * i / 15 / 3600) * 3600)
        games.append({
            "game_id": f"2026_{week:02d}_{away}_{home}",
            "home": home, "away": away,
            "kickoff_utc": zulu(kick),
            "market_line": float(lines[i]),
            "home_price": -110, "away_price": -110,
        })
    # Ensure the final game exactly equals the verified week last kickoff.
    games[-1]["kickoff_utc"] = cfg["last_kickoff_utc"]
    return games


def _synthetic_scores(games):
    scores = {}
    for i, g in enumerate(games):
        away_score = 17 + (i % 5)
        home_score = away_score + (-14, 7, -3, 1, 14, -6, 4, -7, 9, 11, 2, 3, 17, 8, 15, 5)[i]
        scores[g["game_id"]] = {"home": int(home_score), "away": int(away_score)}
    return scores


def make_week_inputs(base, week, tsas, now_dt, lock_dt, open_dt, cutoff_dt):
    """Build complete synthetic evidence, lock payload and Path shadow."""
    base = Path(base)
    store_root = base / "store"
    store = collector.CaptureStore(store_root)

    def fetcher(url):
        return {
            "status": 200,
            "body": json.dumps({"synthetic": "ats40", "week": week,
                                "warning": WARNING}).encode(),
            "headers": {"Content-Type": "application/json"},
            "final_url": url,
        }

    first_req = open_dt + timedelta(minutes=5)
    for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
        req = first_req + timedelta(seconds=15 * i)
        if not (open_dt <= req < lock_dt):
            raise RehearsalError("synthetic evidence window too short")
        store.capture(sid, fetcher=fetcher, requested_at=req,
                      retrieved_at=req + timedelta(seconds=2),
                      cutoff=cutoff_dt)
    manifest = evidence.build_manifest(
        store_root, zulu(cutoff_dt), as_of_utc=zulu(lock_dt))
    evidence.validate_manifest(
        manifest, cutoff_utc=zulu(cutoff_dt), lock_time_utc=zulu(lock_dt),
        required=("market",), expected_classes=EVIDENCE_CLASSES,
        require_all_available=True)
    evidence.verify_manifest_against_store(
        store_root, manifest, cutoff_utc=zulu(cutoff_dt))
    games = _synthetic_week_games(week)
    schedule = [{
        "game_id": g["game_id"], "home": g["home"], "away": g["away"],
        "kickoff_utc": g["kickoff_utc"],
    } for g in games]
    schedule_sha = _sha(schedule)
    predictions = []
    for model in p40.SECONDARY_MODELS:
        for mode in p40.MODES:
            for g in games:
                predictions.append({
                    "model": model, "mode": mode, "game_id": g["game_id"],
                    "p": 0.55, "side": "HOME" if mode == "full" else "PASS",
                })
    payload = {
        "version": p40.EXPECTED_LOCK_VERSION,
        "season": 2026, "week": week,
        "cutoff_utc": zulu(cutoff_dt),
        "locked_at_utc": zulu(lock_dt),
        "status": p40.NO_BET,
        "research_only": True,
        "synthetic_rehearsal": True,
        "primary_validation_untouched": True,
        "no_2027": True,
        "models": list(p40.SECONDARY_MODELS),
        "evidence_manifest_sha256": manifest["manifest_sha256"],
        "feature_snapshot_sha256": "a" * 64,
        "schedule_sha256": schedule_sha,
        "games": games,
        "predictions": predictions,
    }
    path_shadow = {
        "version": p36.PATH_SHADOW_VERSION,
        "warning": WARNING,
        "season": 2026, "week": week,
        "model": p36.PATH_MODEL,
        "status": p40.NO_BET,
        "research_only": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "predictions": [{
            "model": p36.PATH_MODEL, "mode": mode, "game_id": g["game_id"],
            "p": 0.52, "side": "HOME" if mode == "full" else "PASS",
        } for mode in p40.MODES for g in games],
    }
    anchors = {}
    for t in tsas:
        anchors.update(t.anchors())
    return {
        "store_root": store_root,
        "manifest": manifest,
        "payload": payload,
        "path_shadow": path_shadow,
        "schedule": schedule,
        "anchors": anchors,
        "scores": _synthetic_scores(games),
        "now_s": zulu(now_dt), "lock_s": zulu(lock_dt),
        "open_s": zulu(open_dt), "cutoff_s": zulu(cutoff_dt),
        "now_dt": now_dt, "lock_dt": lock_dt,
        "open_dt": open_dt, "cutoff_dt": cutoff_dt,
    }


def make_synthetic_issuer(tsas, purpose=p40.PRIMARY_TIMESTAMP_PURPOSE,
                          calls=None, tamper_time=False):
    by_id = {t.authority_id: t for t in tsas}

    def issuer(aid, binding_sha, not_before, cutoff, anchors_arg,
               purpose_arg=None, now_utc=None, timeout=30, endpoints=None,
               **kwargs):
        purpose_s = kwargs.get("purpose", purpose_arg or purpose)
        if calls is not None:
            calls.append({"authority_id": aid, "purpose": purpose_s,
                          "now_utc": now_utc})
        if aid not in by_id:
            raise tsa.TSAError("synthetic issuer does not know authority " + str(aid))
        rec = synthetic_tsa.fresh_receipt(
            by_id[aid], binding_sha, purpose=purpose_s,
            not_before_utc=not_before, cutoff_utc=cutoff, now_utc=now_utc)
        if tamper_time:
            dt = parse_utc(rec["gen_time_utc"]) - timedelta(hours=2)
            rec["gen_time_utc"] = zulu(dt)
            body = {k: v for k, v in rec.items() if k != "receipt_sha256"}
            rec["receipt_sha256"] = h38.sha256_bytes(
                h38.canonical_json_bytes(body))
        return rec
    return issuer


def capture_scores(store_root, week, scores, capture_time, tag, omit=None):
    body_scores = {gid: val for gid, val in scores.items() if gid != omit}
    body = json.dumps({
        "warning": WARNING,
        "scores": body_scores,
    }).encode()

    def fetcher(url):
        return {"status": 200, "body": body,
                "headers": {"Content-Type": "application/json"},
                "final_url": url}
    return collector.CaptureStore(store_root).capture(
        f"synthetic_final_scores_week{week}_{tag}",
        url=f"https://example.test/ats40/week{week}/{tag}.json",
        fetcher=fetcher, requested_at=capture_time, retrieved_at=capture_time)


def _run_week(base, week):
    cfg = p40.week_config(2026, week)
    deadline = parse_utc(cfg["earliest_score_capture_utc"])
    checks = {}
    details = {}
    with synthetic_tsa.SyntheticTSA(
            f"reh40_w{week}_tsa_a", f"Rehearsal W{week} Operator A") as tsa_a, \
         synthetic_tsa.SyntheticTSA(
            f"reh40_w{week}_tsa_b", f"Rehearsal W{week} Operator B") as tsa_b:
        tsas = [tsa_a, tsa_b]
        # Synthetic publication window is near the real current clock because
        # ephemeral OpenSSL TSAs can only sign the real current time. Synthetic
        # timestamps are clearly marked; official Week 17/18 boundaries are
        # tested separately with the fixed protocol config below.
        real_now = datetime.now(timezone.utc)
        now_dt = (real_now + timedelta(seconds=10)).replace(microsecond=0)
        lock_dt = now_dt - timedelta(minutes=5)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + timedelta(hours=6)
        inputs = make_week_inputs(
            base / "inputs", week, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
        payload = inputs["payload"]
        manifest = inputs["manifest"]
        path_shadow = inputs["path_shadow"]
        schedule = inputs["schedule"]
        anchors = inputs["anchors"]
        store_root = inputs["store_root"]
        now_s, lock_s = inputs["now_s"], inputs["lock_s"]
        open_s, cut_s = inputs["open_s"], inputs["cutoff_s"]

        official_doc = {
            "season": 2026, "week": week,
            "status": p40.NO_BET, "research_only": True, "no_2027": True,
            "retrospective_policy_application": False,
            "deadline_extension": False, **POLICY,
        }

        # ---- official Week 17/18 timing and complete parameters ----
        checks["official_week_config_present"] = bool(
            cfg["earliest_score_capture_utc"] == zulu(deadline) and
            cfg["last_kickoff_utc"] == p40.WEEK_CONFIGS[week]["last_kickoff_utc"])
        checks["official_before_window_rejected"] = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_preflight_gate, official_doc,
            season=2026, week=week,
            now_utc=zulu(parse_utc(cfg["window_open_utc"]) - timedelta(seconds=1)),
            locked_at_utc=cfg["window_open_utc"],
            window_open_utc=cfg["window_open_utc"],
            cutoff_utc=cfg["cutoff_utc"], official=True)["rejected"]
        checks["official_expired_deadline_rejected"] = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_preflight_gate, official_doc,
            season=2026, week=week, now_utc=cfg["cutoff_utc"],
            locked_at_utc=zulu(parse_utc(cfg["cutoff_utc"]) - timedelta(hours=1)),
            window_open_utc=cfg["window_open_utc"],
            cutoff_utc=cfg["cutoff_utc"], official=True)["rejected"]
        try:
            official_ok = runtime.publication_preflight_gate(
                official_doc, season=2026, week=week,
                now_utc=zulu(parse_utc(cfg["window_open_utc"]) + timedelta(hours=1)),
                locked_at_utc=zulu(parse_utc(cfg["window_open_utc"]) + timedelta(minutes=30)),
                window_open_utc=cfg["window_open_utc"],
                cutoff_utc=cfg["cutoff_utc"], official=True)
            checks["official_inside_window_accepted"] = bool(
                official_ok["week_config"]["earliest_score_capture_utc"] ==
                cfg["earliest_score_capture_utc"] and
                official_ok["official"] is True)
        except Exception as exc:
            official_ok = {"error": str(exc)}
            checks["official_inside_window_accepted"] = False
        details["official_window_probe"] = official_ok
        checks["missing_timing_rejected"] = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_preflight_gate, official_doc,
            season=2026, week=week, now_utc=None, locked_at_utc=lock_s,
            window_open_utc=cfg["window_open_utc"],
            cutoff_utc=cfg["cutoff_utc"], official=False)["rejected"]
        checks["missing_season_week_rejected"] = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_preflight_gate, official_doc,
            season=None, week=None, now_utc=now_s, locked_at_utc=lock_s,
            window_open_utc=open_s, cutoff_utc=cut_s, official=False)["rejected"]
        naive_now = "2026-12-23T12:00:00"
        checks["naive_publication_time_rejected"] = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_preflight_gate, official_doc,
            season=2026, week=week, now_utc=naive_now, locked_at_utc=lock_s,
            window_open_utc=open_s, cutoff_utc=cut_s, official=False)["rejected"]

        # ---- missing evidence before reservation/network/write ----
        missing_manifest = copy.deepcopy(manifest)
        missing_manifest["entries"] = [
            e for e in missing_manifest["entries"]
            if "weather" not in e.get("evidence_classes", [])]
        missing_manifest["missing_classes"] = ["weather"]
        missing_manifest["manifest_sha256"] = evidence.manifest_digest(missing_manifest)
        missing_payload = copy.deepcopy(payload)
        missing_payload["evidence_manifest_sha256"] = missing_manifest["manifest_sha256"]
        missing_calls = []
        missing_reg = reservation.LocalFileRegistry(base / "missing_registry")
        missing_archive = base / "missing_archive"
        out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError),
            operational.publish_strict, missing_archive, missing_payload,
            missing_manifest, path_shadow, cut_s, schedule, anchors,
            missing_reg, "rehearsal-missing-evidence",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(tsas, calls=missing_calls))
        checks["missing_evidence_rejected"] = bool(
            out["rejected"] and missing_calls == [] and
            missing_reg.list_records() == [] and
            not (missing_archive / "2026" / f"week-{week:02d}").exists())
        details["missing_evidence_result"] = out

        # ---- expired synthetic publication deadline ----
        expired_calls = []
        expired_reg = reservation.LocalFileRegistry(base / "expired_registry")
        expired_archive = base / "expired_archive"
        out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError),
            operational.publish_strict, expired_archive, payload, manifest,
            path_shadow, cut_s, schedule, anchors, expired_reg,
            "rehearsal-expired", season=2026, week=week, now_utc=cut_s,
            window_open_utc=open_s, official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(tsas, calls=expired_calls))
        checks["expired_publication_deadline_rejected"] = bool(
            out["rejected"] and expired_calls == [] and
            expired_reg.list_records() == [] and
            not (expired_archive / "2026" / f"week-{week:02d}").exists())
        details["expired_publication_result"] = out

        # ---- false timestamp claims: Boolean-only and tampered genTime ----
        bool_doc = {
            "season": 2026, "week": week,
            "status": p40.NO_BET, "research_only": True, "no_2027": True,
            "retrospective_policy_application": False,
            "deadline_extension": False,
            "synthetic_rehearsal": True,
            "independent_timestamp_proof": True, **POLICY,
        }
        bool_gate = _expect(
            (runtime.RuntimeGateError,),
            runtime.publication_gate, bool_doc, season=2026, week=week,
            now_utc=now_s, locked_at_utc=lock_s, window_open_utc=open_s,
            cutoff_utc=cut_s, receipts=None, binding_sha256=None,
            anchors=None, purpose=None, official=False)
        bool_verify = _expect(
            (runtime.RuntimeGateError,),
            runtime.verification_gate, bool_doc, label="boolean_probe",
            require_timestamp_proof=True)
        checks["boolean_timestamp_proof_rejected_publication"] = bool(
            bool_gate["rejected"] and "Boolean" in (bool_gate["error"] or ""))
        checks["boolean_timestamp_proof_rejected_verification"] = bool(
            bool_verify["rejected"])
        details["boolean_timestamp_probe"] = {
            "publication": bool_gate, "verification": bool_verify}

        false_calls = []
        false_reg = reservation.LocalFileRegistry(base / "false_ts_registry")
        false_archive = base / "false_ts_archive"
        out = _expect(
            (Exception,),
            operational.publish_strict, false_archive, payload, manifest,
            path_shadow, cut_s, schedule, anchors, false_reg,
            "rehearsal-false-ts", season=2026, week=week, now_utc=now_s,
            window_open_utc=open_s, official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(
                tsas, calls=false_calls, tamper_time=True))
        # A reservation may remain after failed custody, but no immutable file
        # or timestamp bundle may be written.
        checks["false_timestamp_claim_rejected_before_write"] = bool(
            out["rejected"] and bool(false_calls) and
            false_reg.read(2026, week) is not None and
            not (false_archive / "2026" / f"week-{week:02d}" / "lock.json").exists() and
            not (false_archive / "2026" / f"week-{week:02d}" / "timestamps.json").exists() and
            not (false_archive / "2026" / f"week-{week:02d}" / "path_shadow.json").exists())
        details["false_timestamp_publish_result"] = out

        # ---- duplicate reservation before any network/write ----
        dup_reg = reservation.LocalFileRegistry(base / "dup_reserved_registry")
        dup_reg.reserve(2026, week, "f" * 64, "other-holder", now_utc=now_s)
        dup_calls = []
        dup_archive = base / "dup_reserved_archive"
        out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError,
             reservation.ReservationConflict),
            operational.publish_strict, dup_archive, payload, manifest,
            path_shadow, cut_s, schedule, anchors, dup_reg,
            "rehearsal-dup-holder", season=2026, week=week, now_utc=now_s,
            window_open_utc=open_s, official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(tsas, calls=dup_calls))
        dup_rec = dup_reg.read(2026, week)
        checks["duplicate_reservation_conflict_rejected"] = bool(
            out["rejected"] and dup_calls == [] and
            dup_rec is not None and dup_rec["holder"] == "other-holder" and
            dup_rec["lock_sha256"] == "f" * 64 and
            not (dup_archive / "2026" / f"week-{week:02d}").exists())
        details["duplicate_reservation_result"] = out

        # ---- successful actual publication ----
        archive_root = base / "archive"
        registry = reservation.LocalFileRegistry(base / "registry")
        pub_calls = []
        published = operational.publish_strict(
            archive_root, payload, manifest, path_shadow, cut_s, schedule,
            anchors, registry, f"rehearsal-week-{week}-holder",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(tsas, calls=pub_calls))
        lock_sha = published["lock_sha256"]
        lock_bytes = (archive_root / "2026" / f"week-{week:02d}" / "lock.json").read_bytes()
        lock_payload = json.loads(lock_bytes.decode())
        bundle = json.loads(
            (archive_root / "2026" / f"week-{week:02d}" / "timestamps.json").read_text())
        # Actual verification gate accepts complete cryptographic receipts.
        try:
            verify_gate = runtime.verification_gate(
                bundle, label=f"week{week}_bundle", require_timestamp_proof=True,
                binding_sha256=published["binding_sha256"],
                receipts=bundle["receipts"], anchors=anchors,
                purpose=p40.PRIMARY_TIMESTAMP_PURPOSE,
                locked_at_utc=lock_payload["locked_at_utc"],
                cutoff_utc=lock_payload["cutoff_utc"])
            verify_gate_ok = bool(verify_gate.get("timestamp_proof_verified") is True and
                                  verify_gate["cryptographic_timestamp_proof"]["openssl_rfc3161_verified"])
        except Exception:
            verify_gate_ok = False
        checks["actual_publication_verified"] = bool(
            published["verification"]["verified"] is True and
            published["cryptographic_receipt_verification"] is True and
            published["verification"]["lock"]["cryptographic_receipt_verification"]
            ["openssl_rfc3161_verified"] is True and
            verify_gate_ok)
        checks["publication_has_two_independent_operators"] = bool(
            published["verification"]["lock"]["distinct_authorities"] >= 2 and
            published["verification"]["lock"]["distinct_operators"] >= 2 and
            len(published["verification"]["lock"]["gen_times"]) >= 2)
        pgate = published["operational_gate"]
        checks["actual_publication_path_invoked_complete_ats40_gates"] = bool(
            pgate["preflight"]["season"] == 2026 and
            pgate["preflight"]["week"] == week and
            pgate["preflight"]["official"] is False and
            pgate["preflight"]["synthetic"] is True and
            pgate["preflight"]["deadline_extension_allowed"] is False and
            pgate["evidence"]["evidence_in_window_verified"] is True and
            pgate["post_receipt_crypto"]["boolean_only_rejected"] is True and
            pgate["post_receipt_crypto"]["cryptographic_timestamp_proof"]
            ["openssl_rfc3161_verified"] is True)
        checks["publication_payload_no_path_and_no_2027"] = bool(
            lock_payload["season"] == 2026 and lock_payload["week"] == week and
            lock_payload["models"] == list(p40.SECONDARY_MODELS) and
            p40.PATH_MODEL not in {x["model"] for x in lock_payload["predictions"]} and
            lock_payload["no_2027"] is True and lock_payload["status"] == p40.NO_BET and
            lock_payload["synthetic_rehearsal"] is True and
            lock_payload["synthetic_window_open_utc"] == open_s and
            lock_payload["synthetic_window_cutoff_utc"] == cut_s)
        checks["publication_reservation_created"] = bool(
            registry.read(2026, week)["lock_sha256"] == lock_sha and
            published["reservation_outcome"]["created"] is True)
        # Duplicate archive publication does not replace immutable files.
        dup_lock_reg = reservation.LocalFileRegistry(base / "dup_lock_registry")
        out = _expect(
            (custody.DuplicateCustodiedLockError, operational.OperationalGateError),
            operational.publish_strict, archive_root, payload, manifest,
            path_shadow, cut_s, schedule, anchors, dup_lock_reg,
            "duplicate-lock-holder", season=2026, week=week, now_utc=now_s,
            window_open_utc=open_s, official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(tsas))
        checks["duplicate_archive_lock_rejected_unchanged"] = bool(
            out["rejected"] and
            (archive_root / "2026" / f"week-{week:02d}" / "lock.json").read_bytes() ==
            lock_bytes and dup_lock_reg.list_records() == [])
        # Tampered receipt bundle copy is rejected by actual crypto verification.
        tamper_root = base / "archive_tamper"
        shutil.copytree(archive_root, tamper_root)
        ts_path = tamper_root / "2026" / f"week-{week:02d}" / "timestamps.json"
        tampered = json.loads(ts_path.read_text())
        tampered["receipts"][0]["response_b64"] = "AAAA"
        body = {k: v for k, v in tampered.items() if k != "bundle_sha256"}
        tampered["bundle_sha256"] = _sha(body)
        ts_path.write_text(json.dumps(tampered, indent=2, sort_keys=True) + "\n")
        tamper_out = _expect(
            (archive40.ArchiveVerificationError, ValueError),
            archive40.verify_archive_root, tamper_root, anchors,
            season=2026, week=week, evidence_store=store_root,
            allow_synthetic=True, now_utc=now_s)
        checks["tampered_receipt_bundle_rejected"] = bool(tamper_out["rejected"])
        wrong_week = 18 if week == 17 else 17
        wrong_week_out = _expect(
            (archive40.ArchiveVerificationError, ValueError),
            archive40.verify_archive_root, archive_root, anchors,
            season=2026, week=wrong_week, evidence_store=store_root,
            allow_synthetic=True, now_utc=now_s)
        checks["archive_wrong_week_rejected"] = bool(wrong_week_out["rejected"])

        # ---- separate Path archive, explicit no-grading rejection ----
        path_root = base / "path_archive"
        path_registry = reservation.LocalFileRegistry(base / "path_registry")
        path_calls = []
        path_pub = operational.publish_path_strict(
            path_root, path_shadow, payload, manifest, cut_s, anchors,
            path_registry, f"rehearsal-path-{week}",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE, calls=path_calls),
            warning="SYNTHETIC ATS 4.0 PATH REHEARSAL ONLY. NO BET.")
        checks["path_archive_verified_separately"] = bool(
            path_pub["verification"]["verified"] is True and
            path_pub["verification"]["graded"] is False and
            path_pub["verification"]["included_in_grading"] is False and
            path_pub["verification"]["path_predictions"] == 32 and
            path_pub["verification"]["timestamp_custody"]
            ["cryptographic_receipt_verification"]["distinct_operators"] == 2 and
            path_pub["path_shadow_graded"] is False)
        path_gate = path_pub["operational_gate"]
        checks["actual_path_publication_path_invoked_complete_ats40_gates"] = bool(
            path_gate["preflight"]["season"] == 2026 and
            path_gate["preflight"]["week"] == week and
            path_gate["evidence"]["evidence_in_window_verified"] is True and
            path_gate["post_receipt_crypto"]["boolean_only_rejected"] is True and
            path_gate["post_receipt_crypto"]["cryptographic_timestamp_proof"]
            ["openssl_rfc3161_verified"] is True)
        # Duplicate Path reservation conflict before receipt/write.
        pdup_reg = reservation.LocalFileRegistry(base / "path_dup_reserved_registry")
        pdup_reg.reserve(2026, week, "1" * 64, "other-path-holder", now_utc=now_s)
        pdup_calls = []
        pdup_root = base / "path_dup_reserved_archive"
        pdup_out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError,
             reservation.ReservationConflict),
            operational.publish_path_strict, pdup_root, path_shadow, payload,
            manifest, cut_s, anchors, pdup_reg, "our-path-holder",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE, calls=pdup_calls),
            warning="SYNTHETIC ATS 4.0 PATH REHEARSAL ONLY. NO BET.")
        checks["duplicate_path_reservation_rejected"] = bool(
            pdup_out["rejected"] and pdup_calls == [] and
            pdup_reg.read(2026, week)["holder"] == "other-path-holder" and
            not (pdup_root / "2026" / f"week-{week:02d}").exists())
        # Explicit graded=true Path tamper (all digests recomputed) is rejected.
        bad_path_root = base / "path_graded_tamper"
        shutil.copytree(path_root, bad_path_root)
        prec_path = bad_path_root / "2026" / f"week-{week:02d}" / "path_archive.json"
        prec = json.loads(prec_path.read_text())
        prec["archive"]["graded"] = True
        prec["binding"]["graded"] = True
        prec["archive_sha256"] = _sha(prec["archive"])
        prec["binding"]["archive_sha256"] = prec["archive_sha256"]
        prec["binding_sha256"] = _sha(prec["binding"])
        prec_path.write_text(json.dumps(prec, indent=2, sort_keys=True) + "\n")
        graded_out = _expect(
            (archive40.ArchiveVerificationError, ValueError),
            archive40.verify_path_archive_root, bad_path_root, anchors,
            season=2026, week=week, source_payload=lock_payload,
            store_root=store_root, now_utc=now_s)
        checks["path_graded_true_rejected_explicitly"] = bool(
            graded_out["rejected"] and
            ("grad" in (graded_out["error"] or "").lower()))
        gate_graded = _expect(
            (runtime.RuntimeGateError,),
            runtime.verification_gate,
            {"graded": True, "included_in_grading": False, **POLICY},
            label="path_graded_runtime")
        checks["runtime_gate_rejects_graded_true"] = bool(gate_graded["rejected"])
        bad_shadow = copy.deepcopy(path_shadow)
        bad_shadow["graded"] = True
        bad_shadow_reg = reservation.LocalFileRegistry(base / "bad_shadow_registry")
        bad_shadow_root = base / "bad_shadow_archive"
        bad_shadow_out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError),
            operational.publish_path_strict, bad_shadow_root, bad_shadow,
            payload, manifest, cut_s, anchors, bad_shadow_reg, "bad-shadow",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            issuer=make_synthetic_issuer(tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE))
        checks["path_shadow_graded_true_publication_rejected"] = bool(
            bad_shadow_out["rejected"] and bad_shadow_reg.list_records() == [] and
            not (bad_shadow_root / "2026" / f"week-{week:02d}").exists())
        details["path_graded_tamper_result"] = graded_out

        # ---- grading: week-specific deadline, completion, missing, premature ----
        # Wrong-old-week deadline (Week 16 deadline for both weeks, or Week 17
        # deadline for Week 18) must not permit premature grading.
        if week == 17:
            premature_time = parse_utc("2026-12-29T04:29:59.000Z")
            old_deadline_time = parse_utc("2026-12-29T04:30:00.000Z")
        else:
            premature_time = parse_utc("2027-01-05T04:30:00.000Z")
            old_deadline_time = parse_utc("2027-01-05T04:30:01.000Z")
        for tag, when in (("premature", premature_time),
                          ("old_week_deadline", old_deadline_time)):
            rec = capture_scores(
                store_root, week, inputs["scores"], when, tag)
            out = _expect(
                (operational.OperationalGateError, runtime.RuntimeGateError),
                operational.grade_strict, archive_root, store_root, rec,
                lock_sha, anchors, season=2026, week=week,
                graded_at_utc=zulu(when + timedelta(minutes=5)),
                official=False, evidence_store=store_root)
            checks[f"grading_{tag}_rejected"] = bool(
                out["rejected"] and
                not (archive_root / "2026" / f"week-{week:02d}" / "grade.json").exists())
            details[f"grading_{tag}_result"] = out
        # Missing final score is rejected.
        missing_score_time = deadline + timedelta(minutes=10)
        missing_gid = sorted(inputs["scores"])[0]
        rec_missing = capture_scores(
            store_root, week, inputs["scores"], missing_score_time,
            "missing_one", omit=missing_gid)
        out = _expect(
            (operational.OperationalGateError, runtime.RuntimeGateError),
            operational.grade_strict, archive_root, store_root, rec_missing,
            lock_sha, anchors, season=2026, week=week,
            graded_at_utc=zulu(missing_score_time + timedelta(minutes=5)),
            official=False, evidence_store=store_root)
        checks["grading_missing_final_score_rejected"] = bool(out["rejected"])
        details["grading_missing_score_result"] = out
        # Valid score capture after week-specific deadline and completion buffer.
        valid_capture_time = deadline + timedelta(minutes=1)
        rec_valid = capture_scores(
            store_root, week, inputs["scores"], valid_capture_time, "valid_all")
        graded_at = valid_capture_time + timedelta(minutes=5)
        graded = operational.grade_strict(
            archive_root, store_root, rec_valid, lock_sha, anchors,
            season=2026, week=week, graded_at_utc=zulu(graded_at),
            official=False, evidence_store=store_root)
        grade_doc = graded["grade"]
        checks["grading_week_deadline_and_completion_verified"] = bool(
            graded["verified_final_game_completion"] is True and
            graded["operational_gate"]["week"] == week and
            graded["operational_gate"]["earliest_score_capture_utc"] ==
            cfg["earliest_score_capture_utc"] and
            graded["operational_gate"]["verified_final_game_completion"] is True and
            graded["operational_gate"]["total_games"] == 16 and
            graded["operational_gate"]["final_scores_present"] == 16 and
            graded["operational_gate"]["week_deadline_used"] is True)
        checks["grade_has_no_path_and_no_bet"] = bool(
            len(grade_doc["results"]) == 128 and
            {r["model"] for r in grade_doc["results"]} == set(p40.SECONDARY_MODELS) and
            p40.PATH_MODEL not in {r["model"] for r in grade_doc["results"]} and
            graded["path_shadow_graded"] is False and
            graded["graded"] is False and graded["included_in_grading"] is False and
            grade_doc["status"] == p40.NO_BET and grade_doc["no_2027"] is True and
            grade_doc["executable_odds_verified"] is False and
            grade_doc["clv"] == "unavailable" and
            len(grade_doc["metrics"]) == 8)
        checks["grade_verify_recomputes"] = bool(grade_mod.verify_grade(
            archive_root, 2026, week, store_root, rec_valid))
        dup_grade = _expect(
            (operational.OperationalGateError, ValueError),
            operational.grade_strict, archive_root, store_root, rec_valid,
            lock_sha, anchors, season=2026, week=week,
            graded_at_utc=zulu(graded_at + timedelta(minutes=1)),
            official=False, evidence_store=store_root)
        checks["duplicate_grade_rejected"] = bool(dup_grade["rejected"])
        # Direct gate boundary and timezone-naive rejection.
        boundary_ok = runtime.grade_gate(
            2026, week, zulu(deadline + timedelta(minutes=1)),
            scores_retrieved_at_utc=zulu(deadline),
            last_kickoff_utc=cfg["last_kickoff_utc"],
            total_games=16, final_scores_present=16, official=False)
        checks["deadline_boundary_accepts_exact_completion"] = bool(
            boundary_ok["earliest_score_capture_utc"] ==
            cfg["earliest_score_capture_utc"] and
            boundary_ok["verified_final_game_completion"] is True)
        # Separate week-specific deadline from the completion floor: with an
        # earlier synthetic last kickoff the 195-minute floor is already met,
        # but scores are still before the fixed Week 17/18 grading deadline.
        earlier_last = deadline - timedelta(minutes=210)
        floor_met_time = deadline - timedelta(minutes=5)
        week_deadline_probe = _expect(
            (runtime.RuntimeGateError,),
            runtime.grade_gate, 2026, week, zulu(floor_met_time + timedelta(minutes=1)),
            scores_retrieved_at_utc=zulu(floor_met_time),
            last_kickoff_utc=zulu(earlier_last),
            total_games=16, final_scores_present=16, official=False)
        checks["week_deadline_rejects_when_completion_floor_met"] = bool(
            week_deadline_probe["rejected"] and
            "week deadline" in (week_deadline_probe["error"] or "").lower())
        details["week_deadline_vs_completion_probe"] = {
            "synthetic_last_kickoff_utc": zulu(earlier_last),
            "completion_floor_utc": zulu(earlier_last + timedelta(minutes=195)),
            "scores_retrieved_at_utc": zulu(floor_met_time),
            "week_deadline_utc": cfg["earliest_score_capture_utc"],
            "result": week_deadline_probe,
        }
        naive_grade = _expect(
            (runtime.RuntimeGateError,),
            runtime.grade_gate, 2026, week, zulu(deadline + timedelta(minutes=1)),
            scores_retrieved_at_utc="2027-01-05T04:30:00",
            last_kickoff_utc=cfg["last_kickoff_utc"],
            total_games=16, final_scores_present=16, official=False)
        checks["naive_grading_timestamp_rejected"] = bool(naive_grade["rejected"])
        early_grade = _expect(
            (runtime.RuntimeGateError,),
            runtime.grade_gate, 2026, week, zulu(deadline),
            scores_retrieved_at_utc=zulu(deadline + timedelta(minutes=1)),
            last_kickoff_utc=cfg["last_kickoff_utc"],
            total_games=16, final_scores_present=16, official=False)
        checks["grading_time_before_capture_rejected"] = bool(early_grade["rejected"])
        details["valid_grade"] = {
            "grade_sha256": graded["grade_sha256"],
            "operational_gate": graded["operational_gate"],
            "results_rows": len(grade_doc["results"]),
            "metrics_rows": len(grade_doc["metrics"]),
        }
        details["publication"] = {
            "lock_sha256": lock_sha,
            "binding_sha256": published["binding_sha256"],
            "bundle_sha256": published["bundle_sha256"],
            "path_shadow_sha256": published["path_shadow_sha256"],
            "receipt_authorities": published["verification"]["lock"]
            ["cryptographic_receipt_verification"]["receipts"] and
            [r["authority_id"] for r in published["verification"]["lock"]
             ["cryptographic_receipt_verification"]["receipts"]],
            "receipt_operators": [r["operator"] for r in published["verification"]
                                  ["lock"]["cryptographic_receipt_verification"]
                                  ["receipts"]],
            "archive_verified": published["verification"]["verified"],
        }
        details["path_archive"] = {
            "archive_sha256": path_pub["archive_sha256"],
            "binding_sha256": path_pub["binding_sha256"],
            "bundle_sha256": path_pub["bundle_sha256"],
            "graded": path_pub["graded"],
            "included_in_grading": path_pub["included_in_grading"],
            "path_predictions": path_pub["path_predictions"],
        }
        details["synthetic_window"] = {
            "window_open_utc": open_s, "locked_at_utc": lock_s,
            "now_utc": now_s, "cutoff_utc": cut_s,
            "note": "Synthetic near-current window; official Week 17/18 bounds tested separately.",
        }
        details["week_config"] = p40.week_deadlines(2026, week)
    return {
        "version": "ats40-week-rehearsal-1.0",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "warning": WARNING,
        "synthetic_only": True,
        "no_real_lock_created": True,
        "no_real_prediction_or_grade_created": True,
        "no_bet": p40.NO_BET,
        "no_2027_outcomes": True,
        "season": 2026, "week": week,
        "checks": checks,
        "check_count": len(checks),
        "checks_passed": sum(1 for v in checks.values() if v),
        "failed_checks": [k for k, v in checks.items() if not v],
        "details": details,
    }


def run_week_rehearsal(week):
    if week not in (17, 18):
        raise RehearsalError("synthetic rehearsal supports Week 17 and Week 18 only")
    with tempfile.TemporaryDirectory(prefix=f"ats40_week{week}_rehearsal_") as td:
        return _run_week(Path(td), week)


def run_all_rehearsals():
    weeks = {f"week{wk}": run_week_rehearsal(wk) for wk in (17, 18)}
    n = sum(w["check_count"] for w in weeks.values())
    p = sum(w["checks_passed"] for w in weeks.values())
    return {
        "version": "ats40-operational-rehearsals-1.0",
        "status": "PASS" if all(w["status"] == "PASS" for w in weeks.values()) else "FAIL",
        "warning": WARNING,
        "synthetic_only": True,
        "no_real_lock_created": True,
        "no_bet": p40.NO_BET,
        "no_2027_outcomes": True,
        "checks_total": n,
        "checks_passed": p,
        "weeks": weeks,
    }
