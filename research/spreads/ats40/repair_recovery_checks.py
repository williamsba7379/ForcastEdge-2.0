"""ATS40-02 SIGKILL interrupted multi-file recovery checks."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from ats40 import recovery

PACKAGE_DIR = Path(__file__).resolve().parent
SPREADS = PACKAGE_DIR.parent

CHILD_SCRIPT = r'''
import os, signal, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals
from ats40 import protocol as p40

stage, base_s, mode, week_s = sys.argv[1:5]
base = Path(base_s)
week = int(week_s)
with synthetic_tsa.SyntheticTSA("kill40_tsa_a", "Kill Operator A",
                                directory=base / "tsa_a") as tsa_a, \
     synthetic_tsa.SyntheticTSA("kill40_tsa_b", "Kill Operator B",
                                directory=base / "tsa_b") as tsa_b:
    tsas = [tsa_a, tsa_b]
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=10)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = now_dt + timedelta(hours=6)
    inputs = rehearsals.make_week_inputs(
        base / "inputs", week, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    journal = base / "journal.json"

    def hook(name):
        if name == stage:
            os.kill(os.getpid(), signal.SIGKILL)

    preferred = [t.authority_id for t in tsas]
    if mode == "primary":
        operational.publish_strict(
            base / "archive", inputs["payload"], inputs["manifest"],
            inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"],
            inputs["anchors"], reservation.LocalFileRegistry(base / "registry"),
            "sigkill-primary", season=2026, week=week, now_utc=inputs["now_s"],
            window_open_utc=inputs["open_s"], official=False,
            evidence_store=inputs["store_root"], preferred=preferred,
            retries=1, issuer=rehearsals.make_synthetic_issuer(tsas),
            fault_hook=hook, recovery_journal=str(journal))
    else:
        operational.publish_path_strict(
            base / "path_archive", inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
            reservation.LocalFileRegistry(base / "path_registry"),
            "sigkill-path", season=2026, week=week, now_utc=inputs["now_s"],
            window_open_utc=inputs["open_s"], official=False,
            evidence_store=inputs["store_root"], preferred=preferred,
            retries=1, issuer=rehearsals.make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC ATS 4.0 PATH SIGKILL PROBE. NO BET.",
            fault_hook=hook, recovery_journal=str(journal))
'''


def _run_child(stage, base, mode, week=17):
    code = "import sys\n" + CHILD_SCRIPT
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SPREADS)
    proc = subprocess.run(
        [sys.executable, "-c", code, stage, str(base), mode, str(week)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True,
        timeout=120)
    return proc


def _hash_files(root):
    root = Path(root)
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "timestamps.json":
            rel = str(p.relative_to(root))
            if p.name in ("lock.json", "path_shadow.json",
                          "archive_manifest.jsonl", "path_archive.json"):
                out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _run_stage(base, stage, mode, week=17):
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    proc = _run_child(stage, base, mode, week)
    journal = base / "journal.json"
    info = {
        "stage": stage, "mode": mode, "returncode": proc.returncode,
        "killed_by_sigkill": proc.returncode == -9,
        "journal_exists": journal.is_file(),
        "stderr_tail": proc.stderr[-400:],
    }
    result = {
        "stage": stage, "mode": mode, "checks": {}, "details": info,
    }
    if not journal.is_file():
        result["checks"]["keyword_journal_written_before_kill"] = False
        return result
    doc = recovery.load_journal(journal)
    root = base / ("archive" if mode == "primary" else "path_archive")
    if mode == "primary":
        shadow = root / "2026/week-17/path_shadow.json"
        lock = root / "2026/week-17/lock.json"
        ts = root / "2026/week-17/timestamps.json"
        man = root / "archive_manifest.jsonl"
        if stage == "before_shadow":
            expected = not shadow.exists() and not lock.exists() and not ts.exists()
        elif stage == "after_shadow":
            expected = shadow.exists() and not lock.exists() and not ts.exists()
        elif stage == "after_lock_before_manifest":
            expected = (shadow.exists() and lock.exists() and not ts.exists() and
                        (not man.exists() or "week-17" not in man.read_text()))
        else:
            expected = (shadow.exists() and lock.exists() and not ts.exists() and
                        man.exists() and man.read_text().strip() != "")
        info["partial_state_matches_expected"] = bool(expected)
        result["checks"].update({
            "keyword_sigkill_interrupted_child": proc.returncode == -9,
            "keyword_journal_written_before_kill": True,
            "keyword_expected_partial_state": bool(expected),
        })
        before = _hash_files(root)
        manifest_prefix = (man.read_bytes() if man.exists() else b"")
        rec = recovery.recover_from_journal(
            journal, evidence_store=base / "inputs/store")
        after = _hash_files(root)
        frozen_unchanged = all(after.get(k) == v for k, v in before.items())
        manifest_ok = True
        if man.exists():
            manifest_ok = man.read_bytes().startswith(manifest_prefix)
        # Second recovery must be idempotent and must not rewrite files.
        ts_hash = hashlib.sha256(ts.read_bytes()).hexdigest() if ts.exists() else None
        rec2 = recovery.recover_from_journal(
            journal, evidence_store=base / "inputs/store")
        ts_hash2 = hashlib.sha256(ts.read_bytes()).hexdigest() if ts.exists() else None
        result["checks"].update({
            "recovered_complete_verified": bool(
                rec.get("status") == "recovered" and
                rec.get("verification", {}).get("verified") is True),
            "existing_frozen_files_unchanged": bool(frozen_unchanged),
            "existing_manifest_prefix_unchanged": bool(manifest_ok),
            "recovery_actions": rec.get("actions"),
            "second_recovery_already_complete": bool(
                rec2.get("status") == "already_complete" and
                rec2.get("actions") == [] and ts_hash == ts_hash2),
        })
        info["actions"] = rec.get("actions")
        info["frozen_before"] = before
        info["frozen_after"] = after
        info["lock_sha256"] = rec.get("lock_sha256")
        info["bundle_sha256"] = rec.get("bundle_sha256")
        info["second_status"] = rec2.get("status")
    else:
        archive_path = root / "2026/week-17/path_archive.json"
        ts = root / "2026/week-17/timestamps.json"
        if stage == "path_before_archive":
            expected = not archive_path.exists() and not ts.exists()
        else:
            expected = archive_path.exists() and not ts.exists()
        info["partial_state_matches_expected"] = bool(expected)
        result["checks"].update({
            "keyword_sigkill_interrupted_child": proc.returncode == -9,
            "keyword_journal_written_before_kill": True,
            "keyword_expected_partial_state": bool(expected),
        })
        before = _hash_files(root)
        rec = recovery.recover_from_journal(
            journal, evidence_store=base / "inputs/store")
        after = _hash_files(root)
        frozen_unchanged = all(after.get(k) == v for k, v in before.items())
        ts_hash = hashlib.sha256(ts.read_bytes()).hexdigest() if ts.exists() else None
        rec2 = recovery.recover_from_journal(
            journal, evidence_store=base / "inputs/store")
        ts_hash2 = hashlib.sha256(ts.read_bytes()).hexdigest() if ts.exists() else None
        result["checks"].update({
            "recovered_complete_verified": bool(
                rec.get("status") == "recovered" and
                rec.get("verification", {}).get("verified") is True),
            "existing_frozen_files_unchanged": bool(frozen_unchanged),
            "second_recovery_already_complete": bool(
                rec2.get("status") == "already_complete" and
                rec2.get("actions") == [] and ts_hash == ts_hash2),
        })
        info["actions"] = rec.get("actions")
        info["frozen_before"] = before
        info["frozen_after"] = after
        info["archive_sha256"] = rec.get("archive_sha256")
        info["bundle_sha256"] = rec.get("bundle_sha256")
        info["second_status"] = rec2.get("status")
    result["checks"] = {k: v for k, v in result["checks"].items()
                        if isinstance(v, bool)}
    result["status"] = "PASS" if all(result["checks"].values()) else "FAIL"
    return result


def run_sigkill_recovery_checks():
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="ats40_sigkill_") as td:
        base = Path(td)
        primary_stages = ["before_shadow", "after_shadow",
                          "after_lock_before_manifest", "after_manifest"]
        for stage in primary_stages:
            res = _run_stage(base / f"primary_{stage}", stage, "primary")
            details[f"primary_{stage}"] = res["details"]
            for k, v in res["checks"].items():
                checks[f"primary_{stage}.{k}"] = v
        for stage in ["path_before_archive", "path_after_archive_before_bundle"]:
            res = _run_stage(base / f"path_{stage}", stage, "path")
            details[f"path_{stage}"] = res["details"]
            for k, v in res["checks"].items():
                checks[f"path_{stage}.{k}"] = v

        # Tampered existing frozen shadow must fail closed and stay untouched.
        tamper_base = base / "tamper_shadow"
        proc = _run_child("after_shadow", tamper_base, "primary")
        checks["tamper_child_sigkilled"] = proc.returncode == -9
        shadow = tamper_base / "archive/2026/week-17/path_shadow.json"
        original = shadow.read_bytes()
        tampered = original + b" \n"
        shadow.write_bytes(tampered)
        try:
            recovery.recover_from_journal(
                tamper_base / "journal.json",
                evidence_store=tamper_base / "inputs/store")
            rejected = False
            err = None
        except Exception as exc:
            rejected = True
            err = type(exc).__name__ + ": " + str(exc)
        lock_path = tamper_base / "archive/2026/week-17/lock.json"
        checks["tampered_frozen_shadow_recovery_rejected"] = bool(
            rejected and "differs from expected" in (err or "") and
            shadow.read_bytes() == tampered and not lock_path.exists())
        details["tampered_shadow"] = {
            "rejected": rejected, "error": err,
            "tampered_bytes_unchanged": shadow.read_bytes() == tampered,
            "lock_absent": not lock_path.exists(),
        }
    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-repair-sigkill-recovery-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks), "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks, "details": details,
    }
