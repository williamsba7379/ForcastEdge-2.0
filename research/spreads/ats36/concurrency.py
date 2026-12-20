"""ATS 3.6 concurrency and first-lock protection audit.

Tests simultaneous processes from separate worktrees, local and Git-ref atomic
reservation registries, duplicate/conflicting submissions, replacement attempts,
retries and network outages. Uses synthetic data and ephemeral test TSAs only.
"""
import argparse
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34 import archive, collector, evidence
from ats34.protocol import EVIDENCE_CLASSES, parse_utc, zulu
from ats35 import synthetic_tsa, tsa
from ats36 import binding, custody, fallback, protocol, publish, reservation
from ats36 import rehearse as rehearse_mod

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
CHAT_ROOT = SPREADS.parents[2]
CWD_PRIMARY = SPREADS.parent
CWD_PACKAGE = CHAT_ROOT / "forecastedge-ats36-package"
WARNING = ("SYNTHETIC CONCURRENCY AUDIT ONLY. EPHEMERAL TEST TSAs. "
           "NOT A REAL LOCK, RECEIPT, GRADE OR BET. NO BET.")


def _import_context():
    from ats34 import collector as c
    return c


def make_synthetic_inputs(base, tsa_by_id, now, lock_dt, cutoff_dt):
    """Build minimal valid synthetic archive inputs and receipts for each TSA pair."""
    base = Path(base).resolve()
    store_root = base / "store"
    store = collector.CaptureStore(store_root)
    def fetcher(url):
        return dict(status=200, body=json.dumps({"synthetic": "concurrency",
                                                 "warning": WARNING}).encode(),
                    headers={"Content-Type": "application/json"}, final_url=url)
    for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
        req = lock_dt - timedelta(hours=1) + timedelta(seconds=10 * i)
        store.capture(sid, fetcher=fetcher, requested_at=req,
                      retrieved_at=req + timedelta(seconds=2), cutoff=cutoff_dt)
    manifest = evidence.build_manifest(store_root, zulu(cutoff_dt), as_of_utc=zulu(lock_dt))
    evidence.validate_manifest(manifest, cutoff_utc=zulu(cutoff_dt),
                               lock_time_utc=zulu(lock_dt), required=("market",),
                               expected_classes=EVIDENCE_CLASSES,
                               require_all_available=True)
    evidence.verify_manifest_against_store(store_root, manifest,
                                           cutoff_utc=zulu(cutoff_dt))
    from ats34 import rehearse as r34
    games, _ = r34.synthetic_games()
    # Make market lines deterministic and valid half-point values.
    for i, g in enumerate(games):
        g["market_line"] = float((-7, -3.5, -3, 3, 3.5, 7)[i % 6])
    schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in games]
    schedule_sha = binding.sha256_bytes(binding.canonical_json_bytes(schedule))
    predictions = []
    for model in protocol.SECONDARY_MODELS:
        for mode in protocol.MODES:
            for g in games:
                p = 0.55 if (g["game_id"] + model + mode).__hash__() % 2 == 0 else 0.45
                predictions.append(dict(model=model, mode=mode,
                                        game_id=g["game_id"], p=0.55,
                                        side="HOME" if mode == "full" else "PASS"))
    payload = dict(
        version=archive.VERSION, season=2026, week=16,
        cutoff_utc=zulu(cutoff_dt), locked_at_utc=zulu(lock_dt),
        status=protocol.NO_BET, research_only=True, synthetic_rehearsal=True,
        primary_validation_untouched=True, no_2027=True,
        models=list(protocol.SECONDARY_MODELS),
        evidence_manifest_sha256=manifest["manifest_sha256"],
        feature_snapshot_sha256="a" * 64,
        schedule_sha256=schedule_sha,
        games=games, predictions=predictions,
    )
    path_shadow = dict(
        version=protocol.PATH_SHADOW_VERSION, warning=WARNING,
        season=2026, week=16, model=protocol.PATH_MODEL,
        status=protocol.NO_BET, research_only=True,
        primary_validation_untouched=True, original_2027_protocol_preserved=True,
        predictions=[dict(model=protocol.PATH_MODEL, mode=mode,
                          game_id=g["game_id"], p=0.52,
                          side="HOME" if mode == "full" else "PASS")
                     for mode in protocol.MODES for g in games],
    )
    prep = custody.prepare_ats36_lock(payload, manifest, path_shadow,
                                      evidence_store=store_root)
    anchors = {}
    for t in tsa_by_id.values():
        anchors.update(t.anchors())
    now_s = zulu(now.replace(microsecond=0))
    receipts = []
    for aid, t in tsa_by_id.items():
        receipts.append(synthetic_tsa.fresh_receipt(
            t, prep["binding_sha256"], purpose="PROSPECTIVE_PREDICTION_LOCK",
            not_before_utc=payload["locked_at_utc"], cutoff_utc=zulu(cutoff_dt),
            now_utc=now_s))
    return dict(payload=payload, manifest=manifest, path_shadow=path_shadow,
                receipts=receipts, schedule=schedule, anchors=anchors,
                store_root=str(store_root), cutoff=zulu(cutoff_dt),
                now=now_s, lock_sha256=prep["lock_sha256"],
                binding_sha256=prep["binding_sha256"])


def _worker_entry(cwd, barrier, queue, kind, args):
    try:
        os.chdir(cwd)
        barrier.wait(timeout=20)
        if kind == "local_reserve":
            registry_root, digest, holder = args
            reg = reservation.LocalFileRegistry(registry_root)
            try:
                out = reg.reserve(2026, 16, digest, holder)
                queue.put(dict(kind=kind, cwd=str(cwd), status="created" if out["created"] else "retry",
                               created=out["created"], retry=out["retry"],
                               digest=digest, holder=holder, record=out["record"]))
            except reservation.ReservationConflict as exc:
                queue.put(dict(kind=kind, cwd=str(cwd), status="conflict",
                               created=False, digest=digest, holder=holder, error=str(exc)))
        elif kind == "git_reserve":
            remote, digest, holder = args
            reg = reservation.GitRefReservationRegistry(remote)
            try:
                out = reg.reserve(2026, 16, digest, holder)
                queue.put(dict(kind=kind, cwd=str(cwd), status="created" if out["created"] else "retry",
                               created=out["created"], retry=out["retry"],
                               digest=digest, holder=holder, record=out["record"]))
            except reservation.ReservationConflict as exc:
                queue.put(dict(kind=kind, cwd=str(cwd), status="conflict",
                               created=False, digest=digest, holder=holder, error=str(exc)))
        elif kind == "write_lock":
            archive_root, data, reservation_record = args
            from ats36 import custody as c36
            try:
                out = c36.write_ats36_lock(
                    archive_root, data["payload"], data["manifest"], data["receipts"],
                    data["path_shadow"], data["cutoff"], data["schedule"],
                    data["anchors"], evidence_store=data["store_root"],
                    now_utc=data["now"], reservation=reservation_record)
                queue.put(dict(kind=kind, cwd=str(cwd), status="ok",
                               lock_sha256=out["lock_sha256"],
                               bundle_sha256=out["bundle_sha256"]))
            except c36.DuplicateCustodiedLockError as exc:
                queue.put(dict(kind=kind, cwd=str(cwd), status="duplicate", error=str(exc)))
            except Exception as exc:
                queue.put(dict(kind=kind, cwd=str(cwd), status="error",
                               error=type(exc).__name__ + ": " + str(exc)))
    except Exception as exc:
        try:
            queue.put(dict(kind=kind, cwd=str(cwd), status="worker_error",
                           error=type(exc).__name__ + ": " + str(exc)))
        except Exception:
            pass


def _race(specs, timeout=60):
    ctx = mp.get_context("fork")
    barrier = ctx.Barrier(len(specs))
    queue = ctx.Queue()
    procs = []
    for cwd, kind, args in specs:
        p = ctx.Process(target=_worker_entry, args=(str(cwd), barrier, queue, kind, args))
        p.start()
        procs.append(p)
    for p in procs:
        p.join(timeout)
    results = []
    while not queue.empty():
        try:
            results.append(queue.get_nowait())
        except Exception:
            break
    alive = [p.pid for p in procs if p.is_alive()]
    for p in procs:
        if p.is_alive():
            p.terminate()
            p.join()
    return results, alive


def run_concurrency_audit(base_dir=None, out_path=None, now_utc=None, cwd_pair=None):
    tempdir = None
    if base_dir is None:
        tempdir = tempfile.TemporaryDirectory()
        base = Path(tempdir.name)
    else:
        base = Path(base_dir).resolve()
        base.mkdir(parents=True, exist_ok=True)
    try:
        return _run(base, out_path, now_utc, cwd_pair)
    finally:
        if tempdir is not None:
            tempdir.cleanup()


def _run(base, out_path, now_utc, cwd_pair):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    now = now.replace(microsecond=0)
    lock_dt = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    if now < lock_dt:
        lock_dt = now - timedelta(minutes=5)
    cutoff_dt = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
    cwd1, cwd2 = cwd_pair or (CWD_PRIMARY, CWD_PACKAGE)
    if not Path(cwd1).exists():
        cwd1 = base
    if not Path(cwd2).exists():
        cwd2 = base
    checks = {}
    detail = {}
    with synthetic_tsa.SyntheticTSA("conc_tsa_a", "Concurrency Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA("conc_tsa_b", "Concurrency Operator B") as tsa_b:
        tsa_by_id = {"conc_tsa_a": tsa_a, "conc_tsa_b": tsa_b}
        data = make_synthetic_inputs(base / "inputs", tsa_by_id, now, lock_dt, cutoff_dt)
        payload_b = json.loads(json.dumps(data["payload"]))
        payload_b["games"][0]["market_line"] += 1.0
        path_shadow_b = data["path_shadow"]
        prep_b = custody.prepare_ats36_lock(payload_b, data["manifest"], path_shadow_b,
                                            evidence_store=data["store_root"])
        receipts_b = [synthetic_tsa.fresh_receipt(
            t, prep_b["binding_sha256"], purpose="PROSPECTIVE_PREDICTION_LOCK",
            not_before_utc=payload_b["locked_at_utc"], cutoff_utc=zulu(cutoff_dt),
            now_utc=data["now"]) for t in tsa_by_id.values()]
        data_b = dict(data, payload=payload_b, receipts=receipts_b,
                      lock_sha256=prep_b["lock_sha256"],
                      binding_sha256=prep_b["binding_sha256"])

        # 1. Local file registry concurrent process race (separate worktree cwds).
        reg_root = base / "local_registry"
        results, alive = _race([
            (cwd1, "local_reserve", (str(reg_root), "a" * 64, "worker-a")),
            (cwd2, "local_reserve", (str(reg_root), "b" * 64, "worker-b")),
        ])
        detail["local_registry_race"] = dict(results=results, alive=alive)
        checks["local_registry_one_winner"] = (
            not alive and len(results) == 2 and
            sum(1 for r in results if r["status"] == "created") == 1 and
            sum(1 for r in results if r["status"] == "conflict") == 1 and
            len({r["cwd"] for r in results}) == 2)
        reg = reservation.LocalFileRegistry(reg_root)
        winner = reg.read(2026, 16)
        winner_digest = winner["lock_sha256"]
        winner_holder = winner["holder"]
        checks["local_registry_retry_idempotent"] = bool(
            reg.reserve(2026, 16, winner_digest, winner_holder)["retry"] is True)
        same_digest_new_holder = False
        try:
            reg.reserve(2026, 16, winner_digest, "different-holder")
        except reservation.ReservationConflict:
            same_digest_new_holder = True
        checks["local_registry_same_digest_different_holder_conflict"] = same_digest_new_holder

        # 2. Git ref registry concurrent process race across worktree cwds.
        remote = base / "registry_remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        results, alive = _race([
            (cwd1, "git_reserve", (str(remote), "c" * 64, "git-worker-a")),
            (cwd2, "git_reserve", (str(remote), "d" * 64, "git-worker-b")),
        ])
        detail["git_registry_race"] = dict(results=results, alive=alive)
        git_reg = reservation.GitRefReservationRegistry(remote)
        git_rec = git_reg.read(2026, 16)
        checks["git_registry_one_winner"] = (
            not alive and len(results) == 2 and
            sum(1 for r in results if r["status"] == "created") == 1 and
            sum(1 for r in results if r["status"] == "conflict") == 1 and
            len({r["cwd"] for r in results}) == 2 and
            git_rec is not None and len(git_reg.list_records()) == 1)
        refs = subprocess.run(["git", "--git-dir", str(remote), "for-each-ref",
                               "--format=%(refname)"], capture_output=True,
                              text=True).stdout.splitlines()
        checks["git_registry_single_remote_ref"] = (
            len(refs) == 1 and refs[0].startswith("refs/ats36-reservations/2026/week-16"))
        checks["git_registry_retry_idempotent"] = bool(
            git_reg.reserve(2026, 16, git_rec["lock_sha256"],
                            git_rec["holder"])["retry"] is True)
        outage_ok = False
        try:
            reservation.GitRefReservationRegistry(
                str(base / "does_not_exist" / "remote.git")).reserve(
                    2026, 16, "e" * 64, "holder")
        except reservation.ReservationUnavailable:
            outage_ok = True
        checks["git_registry_network_outage_fails_closed"] = outage_ok

        # 3. Concurrent submissions, same digest, same archive.
        archive_same = base / "archive_same"
        results, alive = _race([
            (cwd1, "write_lock", (str(archive_same), data, None)),
            (cwd2, "write_lock", (str(archive_same), data, None)),
        ])
        detail["same_archive_same_payload_race"] = dict(results=results, alive=alive)
        checks["concurrent_same_submission_one_winner"] = (
            not alive and len(results) == 2 and
            sum(1 for r in results if r["status"] == "ok") == 1 and
            sum(1 for r in results if r["status"] == "duplicate") == 1)
        same_summary = custody.verify_ats36_archive(
            archive_same, data["anchors"], evidence_store=data["store_root"],
            expected_digests={(2026, 16): data["lock_sha256"]}, now_utc=data["now"])
        checks["concurrent_same_archive_verifies"] = bool(
            same_summary["records"] == 1 and same_summary["timestamp_bundles"] == 1 and
            len(list(archive_same.rglob("lock.json"))) == 1)
        # 4. Concurrent conflicting digests on a fresh archive.
        archive_conflict = base / "archive_conflict"
        results, alive = _race([
            (cwd1, "write_lock", (str(archive_conflict), data, None)),
            (cwd2, "write_lock", (str(archive_conflict), data_b, None)),
        ])
        detail["conflicting_digest_same_archive_race"] = dict(results=results, alive=alive)
        winner_sha = next((r["lock_sha256"] for r in results if r["status"] == "ok"), None)
        checks["concurrent_conflicting_submission_one_winner"] = (
            not alive and len(results) == 2 and
            sum(1 for r in results if r["status"] == "ok") == 1 and
            sum(1 for r in results if r["status"] == "duplicate") == 1 and
            winner_sha in (data["lock_sha256"], data_b["lock_sha256"]))
        summary = custody.verify_ats36_archive(
            archive_conflict, data["anchors"], evidence_store=data["store_root"],
            expected_digests={(2026, 16): winner_sha}, now_utc=data["now"])
        checks["conflicting_archive_verifies_winner_only"] = bool(
            summary["verified_locks"][0]["lock_sha256"] == winner_sha and
            len(list(archive_conflict.rglob("lock.json"))) == 1)

        # 5. Duplicate archive copy verification and tamper detection.
        duplicate = base / "archive_duplicate_copy"
        shutil.copytree(archive_same, duplicate)
        dup_summary = custody.verify_ats36_archive(
            duplicate, data["anchors"], evidence_store=data["store_root"],
            now_utc=data["now"])
        checks["duplicate_archive_copy_verifies_identically"] = bool(
            dup_summary["verified_locks"][0]["lock_sha256"] == data["lock_sha256"] and
            dup_summary["verified_locks"][0] == same_summary["verified_locks"][0])
        tamper_ok = False
        tamper_root = base / "archive_tamper_copy"
        shutil.copytree(archive_same, tamper_root)
        p = tamper_root / "2026/week-16/path_shadow.json"
        p.write_text(p.read_text() + " ")
        try:
            custody.verify_ats36_archive(tamper_root, data["anchors"],
                                         evidence_store=data["store_root"])
        except (custody.CustodyError, ValueError):
            tamper_ok = True
        checks["duplicate_archive_tamper_rejected"] = tamper_ok

        # 6. Replacement attempts and conflicting reservation.
        lock_path = archive_same / "2026/week-16/lock.json"
        original_lock = lock_path.read_bytes()
        original_sha = binding.sha256_bytes(original_lock)
        replacement_ok = False
        try:
            custody.write_ats36_lock(
                archive_same, data_b["payload"], data_b["manifest"],
                data_b["receipts"], data_b["path_shadow"], data_b["cutoff"],
                data_b["schedule"], data_b["anchors"],
                evidence_store=data_b["store_root"], now_utc=data["now"])
        except custody.DuplicateCustodiedLockError:
            replacement_ok = True
        checks["replacement_attempt_rejected"] = bool(
            replacement_ok and lock_path.read_bytes() == original_lock and
            binding.sha256_bytes(lock_path.read_bytes()) == original_sha and
            original_sha == data["lock_sha256"])
        conflict_reg = reservation.LocalFileRegistry(base / "conflict_registry")
        conflict_reg.reserve(2026, 16, "f" * 64, "first-holder", now_utc=data["now"])
        conflict_ok = False
        try:
            conflict_reg.reserve(2026, 16, "1" * 64, "second-holder", now_utc=data["now"])
        except reservation.ReservationConflict:
            conflict_ok = True
        checks["conflicting_digest_reservation_rejected"] = conflict_ok

        # 7. Retry after network outage, with reservation preserved.
        outage_archive = base / "archive_outage_retry"
        outage_reg = reservation.LocalFileRegistry(base / "outage_registry")
        def down_issuer(*args, **kwargs):
            raise tsa.TSAError("simulated network outage")
        first_failed = False
        try:
            publish.publish_ats36(
                outage_archive, data["payload"], data["manifest"],
                data["path_shadow"], data["cutoff"], data["schedule"],
                data["anchors"], registry=outage_reg, holder="retry-holder",
                now_utc=data["now"], evidence_store=data["store_root"],
                preferred=["conc_tsa_a", "conc_tsa_b"], retries=2,
                issuer=down_issuer)
        except tsa.TSAError:
            first_failed = True
        reservation_after_fail = outage_reg.read(2026, 16)
        checks["network_outage_preserves_reservation_no_lock"] = bool(
            first_failed and reservation_after_fail is not None and
            reservation_after_fail["lock_sha256"] == data["lock_sha256"] and
            not (outage_archive / "2026/week-16/lock.json").exists() and
            not (outage_archive / "2026/week-16/path_shadow.json").exists())
        # Conflicting digest is blocked after the failed first attempt.
        conflict_after_outage = False
        try:
            outage_reg.reserve(2026, 16, data_b["lock_sha256"], "other-holder",
                               now_utc=data["now"])
        except reservation.ReservationConflict:
            conflict_after_outage = True
        checks["conflict_blocked_after_failed_attempt"] = conflict_after_outage
        def good_issuer(aid, bsha, not_before, cutoff, anchors_arg,
                        purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                        timeout=30, endpoints=None, **kw):
            return synthetic_tsa.fresh_receipt(
                tsa_by_id[aid], bsha, purpose=purpose, not_before_utc=not_before,
                cutoff_utc=cutoff, now_utc=now_utc)
        retry_result = publish.publish_ats36(
            outage_archive, data["payload"], data["manifest"],
            data["path_shadow"], data["cutoff"], data["schedule"],
            data["anchors"], registry=outage_reg, holder="retry-holder",
            now_utc=data["now"], evidence_store=data["store_root"],
            preferred=["conc_tsa_a", "conc_tsa_b"], retries=2,
            issuer=good_issuer)
        checks["retry_after_outage_succeeds_same_reservation"] = bool(
            retry_result["reservation_outcome"]["retry"] is True and
            retry_result["lock_sha256"] == data["lock_sha256"] and
            custody.verify_ats36_archive(
                outage_archive, data["anchors"],
                evidence_store=data["store_root"], now_utc=data["now"])["records"] == 1)

        # 8. Transient issuer failure retried by fallback before switching.
        calls = {"conc_tsa_a": 0}
        def transient_issuer(aid, bsha, not_before, cutoff, anchors_arg,
                             purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                             timeout=30, endpoints=None, **kw):
            if aid == "conc_tsa_a":
                calls["conc_tsa_a"] += 1
                if calls["conc_tsa_a"] == 1:
                    raise tsa.TSAError("simulated transient timeout")
            return synthetic_tsa.fresh_receipt(
                tsa_by_id[aid], bsha, purpose=purpose, not_before_utc=not_before,
                cutoff_utc=cutoff, now_utc=now_utc)
        fb = fallback.issue_with_fallback(
            data["binding_sha256"], data["anchors"],
            data["payload"]["locked_at_utc"], data["cutoff"],
            now_utc=data["now"], preferred=["conc_tsa_a", "conc_tsa_b"],
            retries=2, issuer=transient_issuer,
            purpose="PROSPECTIVE_PREDICTION_LOCK")
        checks["transient_failure_retry_recovers"] = bool(
            fb["retried_after_failure"] is True and
            [r["authority_id"] for r in fb["receipts"]] == ["conc_tsa_a", "conc_tsa_b"] and
            any(a["attempt"] == 1 and a["status"] == "failed" for a in fb["attempts"]) and
            any(a["attempt"] == 2 and a["status"] == "verified" for a in fb["attempts"]))

    out = dict(
        version="ats36-concurrency-audit-1.0",
        status="PASS" if all(checks.values()) else "FAIL",
        warning=WARNING,
        generated_at_utc=zulu(datetime.now(timezone.utc)),
        no_bet=protocol.NO_BET,
        no_real_lock_created=True,
        check_count=len(checks),
        checks_passed=sum(1 for v in checks.values() if v),
        checks=checks,
        details=detail,
        worktree_cwds=[str(cwd1), str(cwd2)],
        separate_worktree_processes_tested=bool(str(cwd1) != str(cwd2)),
        separate_processes_tested=True,
        physical_two_host_test_possible=False,
        cross_host_design=("GitRefReservationRegistry uses atomic create-only "
                           "Git ref push to an existing free remote. Two-process "
                           "atomic ref creation is tested against a local bare Git "
                           "remote as a stand-in for a remote; no real repository "
                           "production refs were modified."),
        local_registry_scope=("LocalFileRegistry coordinates processes/worktrees "
                              "on a shared filesystem; it is not cross-host."),
        note=("Synthetic concurrency and outage audit only. No real 2026 lock, "
              "receipt bundle, grade or production change."),
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="ATS 3.6 concurrency audit (synthetic only)")
    p.add_argument("--base")
    p.add_argument("--out")
    p.add_argument("--now")
    a = p.parse_args()
    r = run_concurrency_audit(a.base, a.out, a.now)
    print(json.dumps(dict(status=r["status"], check_count=r["check_count"],
                          checks_passed=r["checks_passed"],
                          failed=[k for k, v in r["checks"].items() if not v]),
                     indent=2, sort_keys=True))
