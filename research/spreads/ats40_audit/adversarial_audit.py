"""Independent adversarial audit checks for frozen ATS 4.0 commit 88c0348.

This is an audit-only test harness. It does not modify the frozen implementation.
Every test uses ephemeral synthetic TSA keys, synthetic manuscripts and temporary
directories. No real prediction, lock, receipt, grade, bet or 2027 outcome is made.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest.mock as mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import synthetic_tsa
from ats36 import custody, fallback, reservation
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import (
    crypto,
    operational,
    protocol as p40,
    readiness,
    rehearsals,
    recovery,
    reservations,
    trusted_time,
)
from ats40.timeparse import parse_utc, zulu

WARNING = "SYNTHETIC AUDIT ADVERSARIAL TEST ONLY. NO BET. NOT A REAL 2026 PREDICTION, LOCK, RECEIPT OR GRADE."
CLAIMS = {
    "independent_human_evidence_review": False,
    "human_evidence_review_status": "NOT_PERFORMED",
}
SPREADS = Path(__file__).resolve().parent.parent


def _expect(fn, *args, **kwargs):
    try:
        value = fn(*args, **kwargs)
        return {"rejected": False, "error_type": None, "error": None, "value": value}
    except Exception as exc:
        return {"rejected": True, "error_type": type(exc).__name__,
                "error": str(exc), "value": None}


def _sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(str(p.relative_to(root)).replace("\\", "/")
                  for p in root.rglob("*") if p.is_file())


def _refs(bare):
    p = subprocess.run(["git", "--git-dir", str(bare), "for-each-ref",
                        "--format=%(refname)"], capture_output=True, text=True)
    return sorted(x for x in p.stdout.splitlines() if x.strip())


def _git_commit_time(bare, ref):
    p = subprocess.run(["git", "--git-dir", str(bare), "log", "-1",
                        "--format=%cI", ref], capture_output=True, text=True)
    text = p.stdout.strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _make_remote(path):
    path = Path(path)
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return str(path)


def _base_inputs(tsas, base, *, cutoff_seconds=6 * 3600, week=17):
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=8)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = real_now + timedelta(seconds=cutoff_seconds)
    inputs = rehearsals.make_week_inputs(
        Path(base) / "inputs", week, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    payload = dict(inputs["payload"],
                   synthetic_window_open_utc=inputs["open_s"],
                   synthetic_window_cutoff_utc=inputs["cutoff_s"])
    return {
        "real_now_dt": real_now,
        "now_dt": now_dt,
        "lock_dt": lock_dt,
        "open_dt": open_dt,
        "cutoff_dt": cutoff_dt,
        "inputs": inputs,
        "payload": payload,
        "manifest": inputs["manifest"],
        "shadow": inputs["path_shadow"],
        "schedule": inputs["schedule"],
        "anchors": inputs["anchors"],
        "store_root": inputs["store_root"],
        "now_s": inputs["now_s"],
        "open_s": inputs["open_s"],
        "cut_s": inputs["cutoff_s"],
    }


class SequenceClock:
    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def __call__(self):
        value = self.values[min(self.calls, len(self.values) - 1)]
        self.calls += 1
        return value


class SimulatedCrash(Exception):
    pass


def _primary_material(tsas, base, *, cutoff_seconds=6 * 3600, pub_s=None,
                      remote_prefix="refs/audit-reservations-primary"):
    ctx = _base_inputs(tsas, base, cutoff_seconds=cutoff_seconds)
    bare = _make_remote(Path(base) / "registry.git")
    reg = reservation.GitRefReservationRegistry(
        bare, ref_prefix=remote_prefix)
    prepared = custody.prepare_ats36_lock(
        ctx["payload"], ctx["manifest"], ctx["shadow"],
        evidence_store=ctx["store_root"])
    reserved = reg.reserve(
        2026, 17, prepared["lock_sha256"], "audit-holder",
        metadata={}, now_utc=ctx["now_s"])
    fb = fallback.issue_with_fallback(
        prepared["binding_sha256"], ctx["anchors"],
        ctx["payload"]["locked_at_utc"], ctx["cut_s"],
        now_utc=ctx["now_s"],
        preferred=[t.authority_id for t in tsas],
        minimum_authorities=2, minimum_operators=2, retries=1,
        issuer=rehearsals.make_synthetic_issuer(tsas),
        purpose=p40.PRIMARY_TIMESTAMP_PURPOSE)
    pub_s = pub_s or zulu(ctx["now_dt"])
    artifacts = recovery.build_primary_artifacts(
        ctx["payload"], ctx["manifest"], ctx["shadow"], fb["receipts"],
        ctx["anchors"], reserved["record"], fb["custody"], CLAIMS,
        pub_s, ctx["cut_s"], ctx["schedule"])
    store_spec = reservations.git_commitment_store_spec(bare)
    reg_spec = {"kind": "git-ref-remote-atomic",
                "remote": reservations.normalize_remote(bare),
                "ref_prefix": reg.ref_prefix}
    return ctx, bare, reg, reserved["record"], fb, pub_s, artifacts, store_spec, reg_spec


def _path_material(tsas, base, *, cutoff_seconds=6 * 3600, pub_s=None,
                   remote_prefix="refs/audit-reservations-path"):
    ctx = _base_inputs(tsas, base, cutoff_seconds=cutoff_seconds)
    bare = _make_remote(Path(base) / "registry.git")
    reg = reservation.GitRefReservationRegistry(
        bare, ref_prefix=remote_prefix)
    record = pa.build_path_record(
        ctx["shadow"], ctx["payload"], ctx["manifest"], synthetic_only=True,
        warning=WARNING)
    reserved = reg.reserve(
        2026, 17, record["binding_sha256"], "audit-path-holder",
        metadata={"archive_sha256": record["archive_sha256"],
                  "path_shadow_sha256": record["archive"]["path_shadow_sha256"],
                  "purpose": p40.PATH_TIMESTAMP_PURPOSE,
                  "separate_research_archive": True,
                  "synthetic_only": True},
        now_utc=ctx["now_s"])
    pfb = pa.issue_path_with_fallback(
        record["binding_sha256"], ctx["anchors"],
        ctx["payload"]["locked_at_utc"], ctx["cut_s"],
        now_utc=ctx["now_s"], preferred=[t.authority_id for t in tsas],
        retries=1, issuer=rehearsals.make_synthetic_issuer(
            tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE))
    pub_s = pub_s or zulu(ctx["now_dt"])
    pclaims = dict(CLAIMS, attempts=pfb["attempts"],
                   failed_authorities=pfb["failed_authorities"])
    artifacts = recovery.build_path_artifacts(
        ctx["shadow"], ctx["payload"], ctx["manifest"], pfb["receipts"],
        ctx["anchors"], reserved["record"], pfb["custody"], pclaims,
        pub_s, ctx["cut_s"], warning=WARNING)
    store_spec = reservations.git_commitment_store_spec(bare)
    reg_spec = {"kind": "git-ref-remote-atomic",
                "remote": reservations.normalize_remote(bare),
                "ref_prefix": reg.ref_prefix}
    return ctx, bare, reg, reserved["record"], pfb, pub_s, artifacts, store_spec, reg_spec


def _write_journal_and_record(base, mode, ctx, pub_s, commitment, store_spec,
                              reg_spec, reservation_record=None, receipts=None,
                              custody_summary=None, claims=None, artifacts=None):
    root = Path(base) / ("archive" if mode == "primary" else "path_archive")
    if mode == "primary":
        data = dict(
            archive_root=str(root), payload=ctx["payload"],
            manifest=ctx["manifest"], path_shadow=ctx["shadow"],
            receipts=receipts, anchors=ctx["anchors"],
            reservation=reservation_record, custody=custody_summary,
            claims=claims, cutoff_utc=ctx["cut_s"],
            schedule_games=ctx["schedule"], publication_time_utc=pub_s,
            official=False, evidence_store=str(ctx["store_root"]),
            commitment=commitment, commitment_store=store_spec,
            reservation_registry=reg_spec)
    else:
        data = dict(
            path_archive_root=str(root), payload=ctx["payload"],
            manifest=ctx["manifest"], path_shadow=ctx["shadow"],
            receipts=receipts, anchors=ctx["anchors"],
            reservation=reservation_record, custody=custody_summary,
            claims=claims, cutoff_utc=ctx["cut_s"],
            publication_time_utc=pub_s, official=False,
            evidence_store=str(ctx["store_root"]), warning=WARNING,
            commitment=commitment, commitment_store=store_spec,
            reservation_registry=reg_spec)
    journal = Path(base) / "journal.json"
    doc = recovery.write_journal(journal, mode, data)
    store = reservations.commitment_registry_for_spec(store_spec)
    record = store.record(mode, 2026, 17, doc["journal_sha256"],
                          doc["commitment"])
    return journal, doc, store, record, root


def _build_commitment(mode, ctx, root, pub_s, artifacts, reservation_record,
                      receipts, store_spec, reg_spec):
    return recovery.build_commitment(
        mode, destination_root=root, artifacts=artifacts,
        reservation=reservation_record, receipts=receipts,
        anchors=ctx["anchors"], payload=ctx["payload"],
        publication_time_utc=pub_s, cutoff_utc=ctx["cut_s"],
        commitment_store=store_spec, reservation_registry=reg_spec)


# ---------------------------------------------------------------------------
# F1: late commitment creation using earlier prediction-binding receipts
# ---------------------------------------------------------------------------
def test_late_commitment(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f1_late_commit_") as td:
        base = Path(td)
        # Primary material prepared before cutoff.
        pbase = base / "primary"
        pctx, pbare, preg, pres, pfb, ppub, part, pstore, preg_spec = \
            _primary_material(tsas, pbase, cutoff_seconds=25)
        pcommit = _build_commitment(
            "primary", pctx, pbase / "archive", ppub, part, pres,
            pfb["receipts"], pstore, preg_spec)
        # Path material prepared before cutoff.
        pth = base / "path"
        thctx, thbare, threg, thres, thfb, thpub, thart, thstore, threg_spec = \
            _path_material(tsas, pth, cutoff_seconds=25)
        thcommit = _build_commitment(
            "path", thctx, pth / "path_archive", thpub, thart, thres,
            thfb["receipts"], thstore, threg_spec)
        # Wait until the real wall clock strictly crosses the cutoff.
        while datetime.now(timezone.utc) <= pctx["cutoff_dt"] + timedelta(seconds=2):
            time.sleep(0.2)
        for mode, ctx, bare, pub_s, commit, store_spec, reg_spec, res, fb, art, pthbase in (
                ("primary", pctx, pbare, ppub, pcommit, pstore, preg_spec,
                 pres, pfb, part, pbase),
                ("path", thctx, thbare, thpub, thcommit, thstore, threg_spec,
                 thres, thfb, thart, pth)):
            store = reservations.commitment_registry_for_spec(store_spec)
            journal = pthbase / "journal.json"
            root = pthbase / ("archive" if mode == "primary" else "path_archive")
            # Journal and remote commitment are created AFTER cutoff using
            # receipts issued before cutoff.
            if mode == "primary":
                data = dict(
                    archive_root=str(root), payload=ctx["payload"],
                    manifest=ctx["manifest"], path_shadow=ctx["shadow"],
                    receipts=fb["receipts"], anchors=ctx["anchors"],
                    reservation=res, custody=fb["custody"], claims=CLAIMS,
                    cutoff_utc=ctx["cut_s"], schedule_games=ctx["schedule"],
                    publication_time_utc=pub_s, official=False,
                    evidence_store=str(ctx["store_root"]),
                    commitment=commit, commitment_store=store_spec,
                    reservation_registry=reg_spec)
            else:
                data = dict(
                    path_archive_root=str(root), payload=ctx["payload"],
                    manifest=ctx["manifest"], path_shadow=ctx["shadow"],
                    receipts=fb["receipts"], anchors=ctx["anchors"],
                    reservation=res, custody=fb["custody"],
                    claims=dict(CLAIMS, attempts=fb["attempts"],
                                failed_authorities=fb["failed_authorities"]),
                    cutoff_utc=ctx["cut_s"], publication_time_utc=pub_s,
                    official=False, evidence_store=str(ctx["store_root"]),
                    warning=WARNING, commitment=commit,
                    commitment_store=store_spec,
                    reservation_registry=reg_spec)
            doc = recovery.write_journal(journal, mode, data)
            store.record(mode, 2026, 17, doc["journal_sha256"], commit)
            commit_dt = _git_commit_time(bare, store.ref(mode, 2026, 17))
            rec = _expect(recovery.recover_from_journal, journal,
                          evidence_store=ctx["store_root"],
                          pinned_remote=bare)
            rv = rec["value"] if isinstance(rec["value"], dict) else {}
            files = _files(root)
            bundle_path = root / "2026/week-17/timestamps.json"
            bundle = (json.loads(bundle_path.read_text(encoding="utf-8"))
                      if bundle_path.exists() else None)
            gen_times = sorted(r["gen_time_utc"] for r in fb["receipts"])
            checks[f"late_commit_{mode}_remote_commit_after_cutoff"] = bool(
                commit_dt is not None and commit_dt >= ctx["cutoff_dt"])
            checks[f"late_commit_{mode}_recovery_rejected_after_cutoff_commit"] = bool(
                rec["rejected"] and not files)
            checks[f"late_commit_{mode}_no_late_archive_files"] = bool(not files)
            details[f"late_commit_{mode}"] = {
                "cutoff_utc": ctx["cut_s"],
                "claimed_publication_time_utc": pub_s,
                "wall_clock_after_cutoff_utc": zulu(datetime.now(timezone.utc)),
                "remote_commit_time_utc": commit_dt.isoformat() if commit_dt else None,
                "receipt_gen_times_utc": gen_times,
                "recovery_error": rec["error"],
                "recovery_status": rv.get("status"),
                "fresh_trusted_time_utc": rv.get("fresh_trusted_time_utc"),
                "fresh_clock_after_cutoff": rv.get("fresh_clock_after_cutoff"),
                "new_late_lock_created_reported": rv.get("new_late_lock_created"),
                "bundle_exists": bundle is not None,
                "bundle_published_at_utc": (bundle or {}).get("published_at_utc"),
                "bundle_written_at_utc": (bundle or {}).get("written_at_utc"),
                "archive_files": files,
                "lock_exists": (root / "2026/week-17/lock.json").exists(),
                "path_archive_exists": (root / "2026/week-17/path_archive.json").exists(),
                "commitment_sha256": commit["commitment_sha256"],
            }
    return checks, details


# ---------------------------------------------------------------------------
# F2: actual SIGKILL between remote commitment and post-commit abort handling
# ---------------------------------------------------------------------------
CHILD_SCRIPT = r'''
import os, signal, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals, reservations, protocol as p40
from ats40.timeparse import zulu

base = Path(sys.argv[1]); mode = sys.argv[2]
base.mkdir(parents=True, exist_ok=True)
with synthetic_tsa.SyntheticTSA("gap_audit_tsa_a", "Gap Audit Op A",
                                directory=base / "tsa_a") as a, \
     synthetic_tsa.SyntheticTSA("gap_audit_tsa_b", "Gap Audit Op B",
                                directory=base / "tsa_b") as b:
    tsas = [a, b]
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=8)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = real_now + timedelta(seconds=18)
    inputs = rehearsals.make_week_inputs(
        base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    payload = dict(inputs["payload"],
                   synthetic_window_open_utc=inputs["open_s"],
                   synthetic_window_cutoff_utc=inputs["cutoff_s"])
    manifest = inputs["manifest"]; shadow = inputs["path_shadow"]
    schedule = inputs["schedule"]; anchors = inputs["anchors"]
    store_root = inputs["store_root"]; now_s = inputs["now_s"]
    open_s = inputs["open_s"]; cut_s = inputs["cutoff_s"]
    bare = base / "registry.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    reg = reservation.GitRefReservationRegistry(
        str(bare), ref_prefix="refs/audit-reservations")
    preferred = [t.authority_id for t in tsas]
    journal = base / "journal.json"

    class Clock:
        def __init__(self): self.n = 0
        def __call__(self):
            vals = [zulu(now_dt + timedelta(seconds=1)),
                    zulu(now_dt + timedelta(seconds=2)),
                    zulu(now_dt + timedelta(seconds=3))]
            v = vals[min(self.n, len(vals) - 1)]
            self.n += 1
            return v

    orig_record = reservations.GitRefCommitmentRegistry.record
    def killing_record(self, *args, **kwargs):
        # Let the real wall clock cross the cutoff, then create the remote
        # commitment; SIGKILL immediately after commit, before the operational
        # post-commitment trusted-clock check and abort handling.
        while datetime.now(timezone.utc) <= cutoff_dt + timedelta(seconds=1):
            time.sleep(0.2)
        result = orig_record(self, *args, **kwargs)
        os.kill(os.getpid(), signal.SIGKILL)
        return result
    reservations.GitRefCommitmentRegistry.record = killing_record
    if mode == "primary":
        operational.publish_strict(
            base / "archive", payload, manifest, shadow, cut_s, schedule,
            anchors, reg, "audit-sigkill-gap-primary", season=2026, week=17,
            now_utc=now_s, window_open_utc=open_s, official=False,
            evidence_store=store_root, preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas), clock=Clock(),
            recovery_journal=str(journal))
    else:
        operational.publish_path_strict(
            base / "path_archive", shadow, payload, manifest, cut_s, anchors,
            reg, "audit-sigkill-gap-path", season=2026, week=17,
            now_utc=now_s, window_open_utc=open_s, official=False,
            evidence_store=store_root, preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC AUDIT SIGKILL GAP PROBE. NO BET.",
            clock=Clock(), recovery_journal=str(journal))
'''


def test_sigkill_gap(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f2_sigkill_gap_") as td:
        base = Path(td)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SPREADS)
        children = {}
        for mode in ("primary", "path"):
            mbase = base / mode
            proc = subprocess.Popen(
                [sys.executable, "-c", CHILD_SCRIPT, str(mbase), mode],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=env, text=True)
            children[mode] = (mbase, proc)
        for mode, (mbase, proc) in children.items():
            out, err = proc.communicate(timeout=120)
            journal = mbase / "journal.json"
            doc = (json.loads(journal.read_text()) if journal.exists() else None)
            bare = str(mbase / "registry.git")
            root = mbase / ("archive" if mode == "primary" else "path_archive")
            refs = _refs(bare)
            commit_dt = _git_commit_time(
                bare, f"refs/ats40-recovery-commitments/2026/week-17/{mode}")
            cutoff_dt = parse_utc(doc["cutoff_utc"]) if doc else None
            rec = ({"rejected": True, "error": "journal missing", "value": None}
                   if doc is None else
                   _expect(recovery.recover_from_journal, journal,
                           evidence_store=mbase / "inputs/store",
                           pinned_remote=bare))
            rv = rec["value"] if isinstance(rec["value"], dict) else {}
            files = _files(root)
            bundle_path = root / "2026/week-17/timestamps.json"
            bundle = (json.loads(bundle_path.read_text(encoding="utf-8"))
                      if bundle_path.exists() else None)
            abort_present = any(r.endswith("-abort") for r in refs)
            checks[f"sigkill_gap_{mode}_child_actually_killed_by_sigkill"] = bool(
                proc.returncode == -9)
            checks[f"sigkill_gap_{mode}_journal_and_remote_commit_exist_without_abort"] = bool(
                doc is not None and abort_present is False and
                any(f"/{mode}" == r[-len(mode)-1:] and not r.endswith("-abort")
                    for r in refs))
            checks[f"sigkill_gap_{mode}_remote_commit_after_cutoff"] = bool(
                commit_dt is not None and cutoff_dt is not None and
                commit_dt >= cutoff_dt)
            checks[f"sigkill_gap_{mode}_recovery_rejected_before_write"] = bool(
                rec["rejected"] and not files)
            checks[f"sigkill_gap_{mode}_no_late_archive_files"] = bool(not files)
            details[f"sigkill_gap_{mode}"] = {
                "returncode": proc.returncode,
                "stderr_tail": err[-300:],
                "journal_exists": journal.exists(),
                "cutoff_utc": doc.get("cutoff_utc") if doc else None,
                "claimed_publication_time_utc": doc.get("publication_time_utc") if doc else None,
                "remote_commit_time_utc": commit_dt.isoformat() if commit_dt else None,
                "refs": refs,
                "abort_ref_present": abort_present,
                "recovery_error": rec["error"],
                "recovery_status": rv.get("status"),
                "fresh_trusted_time_utc": rv.get("fresh_trusted_time_utc"),
                "fresh_clock_after_cutoff": rv.get("fresh_clock_after_cutoff"),
                "new_late_lock_created_reported": rv.get("new_late_lock_created"),
                "bundle_published_at_utc": (bundle or {}).get("published_at_utc"),
                "archive_files": files,
                "lock_exists": (root / "2026/week-17/lock.json").exists(),
                "path_archive_exists": (root / "2026/week-17/path_archive.json").exists(),
            }
    return checks, details


# ---------------------------------------------------------------------------
# F3: commitment timestamp authenticity (publication before receipt issuance)
# ---------------------------------------------------------------------------
def test_timestamp_authenticity(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f3_timestamp_") as td:
        base = Path(td)
        ctx = _base_inputs(tsas, base, cutoff_seconds=6 * 3600)
        reg = reservation.LocalFileRegistry(base / "local_registry")
        prepared = custody.prepare_ats36_lock(
            ctx["payload"], ctx["manifest"], ctx["shadow"],
            evidence_store=ctx["store_root"])
        reserved = reg.reserve(
            2026, 17, prepared["lock_sha256"], "audit-ts-holder",
            metadata={}, now_utc=ctx["now_s"])
        fb = fallback.issue_with_fallback(
            prepared["binding_sha256"], ctx["anchors"],
            ctx["payload"]["locked_at_utc"], ctx["cut_s"],
            now_utc=ctx["now_s"],
            preferred=[t.authority_id for t in tsas],
            minimum_authorities=2, minimum_operators=2, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas),
            purpose=p40.PRIMARY_TIMESTAMP_PURPOSE)
        # Claim publication happened shortly after locked_at_utc, minutes
        # BEFORE the RFC3161 receipts were actually issued.
        forged_pub = zulu(ctx["lock_dt"] + timedelta(minutes=1))
        store_spec = reservations.local_commitment_store_spec(
            base / "local_registry/recovery-commitments")
        reg_spec = {"kind": "local-file-not-remote-synthetic",
                    "root": reservations.normalize_destination(reg.root),
                    "ref_prefix": None}
        artifacts = recovery.build_primary_artifacts(
            ctx["payload"], ctx["manifest"], ctx["shadow"], fb["receipts"],
            ctx["anchors"], reserved["record"], fb["custody"], CLAIMS,
            forged_pub, ctx["cut_s"], ctx["schedule"])
        commit = _build_commitment(
            "primary", ctx, base / "archive", forged_pub, artifacts,
            reserved["record"], fb["receipts"], store_spec, reg_spec)
        journal, doc, _store, _rec, root = _write_journal_and_record(
            base, "primary", ctx, forged_pub, commit, store_spec, reg_spec,
            reservation_record=reserved["record"], receipts=fb["receipts"],
            custody_summary=fb["custody"], claims=CLAIMS, artifacts=artifacts)
        late_s = zulu(ctx["cutoff_dt"] + timedelta(hours=1))
        rec = _expect(recovery.recover_from_journal, journal,
                      evidence_store=ctx["store_root"], now_utc=late_s)
        rv = rec["value"] if isinstance(rec["value"], dict) else {}
        gen_times = sorted(r["gen_time_utc"] for r in fb["receipts"])
        min_gen = parse_utc(gen_times[0])
        forged_dt = parse_utc(forged_pub)
        bundle_path = root / "2026/week-17/timestamps.json"
        bundle = (json.loads(bundle_path.read_text(encoding="utf-8"))
                  if bundle_path.exists() else None)
        # Contract-aware check: the repaired contract does not require the
        # attacker-chosen forged time to be valid. It requires that a backdated
        # publication time is never accepted: either the claimed time is not
        # before receipt issuance, or recovery rejects it and writes no bundle.
        checks["timestamp_publication_time_not_before_receipt_gen_time"] = bool(
            forged_dt >= min_gen or
            (rec["rejected"] and not _files(root) and bundle is None))
        checks["timestamp_backdated_publication_before_receipts_rejected"] = bool(
            rec["rejected"] and not _files(root))
        details["timestamp_authenticity"] = {
            "forged_publication_time_utc": forged_pub,
            "receipt_gen_times_utc": gen_times,
            "receipt_requested_times_utc": [r.get("requested_at_utc") for r in fb["receipts"]],
            "publication_is_minutes_before_first_receipt": bool(forged_dt < min_gen),
            "recovery_error": rec["error"],
            "recovery_status": rv.get("status"),
            "bundle_published_at_utc": (bundle or {}).get("published_at_utc"),
            "new_late_lock_created_reported": rv.get("new_late_lock_created"),
            "archive_files": _files(root),
        }
    return checks, details


# ---------------------------------------------------------------------------
# F4: remote abort protection
# ---------------------------------------------------------------------------
def _committed_remote(tsas, base, *, cutoff_seconds=6 * 3600, mode="primary",
                      prefix="refs/audit-abort-reservations"):
    ctx = _base_inputs(tsas, base, cutoff_seconds=cutoff_seconds)
    bare = _make_remote(Path(base) / "registry.git")
    reg = reservation.GitRefReservationRegistry(bare, ref_prefix=prefix)
    def crash(stage):
        if stage == "before_shadow" or stage == "path_before_archive":
            raise SimulatedCrash("audit committed remote journal crash")
    pref = [t.authority_id for t in tsas]
    clock = SequenceClock([zulu(ctx["now_dt"] + timedelta(seconds=i))
                           for i in (1, 2, 3, 4)])
    journal = Path(base) / "journal.json"
    if mode == "primary":
        out = _expect(
            operational.publish_strict, Path(base) / "archive",
            ctx["payload"], ctx["manifest"], ctx["shadow"], ctx["cut_s"],
            ctx["schedule"], ctx["anchors"], reg, "audit-committed-remote",
            season=2026, week=17, now_utc=ctx["now_s"],
            window_open_utc=ctx["open_s"], official=False,
            evidence_store=ctx["store_root"], preferred=pref, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas), clock=clock,
            recovery_journal=str(journal), fault_hook=crash)
    else:
        out = _expect(
            operational.publish_path_strict, Path(base) / "path_archive",
            ctx["shadow"], ctx["payload"], ctx["manifest"], ctx["cut_s"],
            ctx["anchors"], reg, "audit-committed-remote-path",
            season=2026, week=17, now_utc=ctx["now_s"],
            window_open_utc=ctx["open_s"], official=False,
            evidence_store=ctx["store_root"], preferred=pref, retries=1,
            issuer=rehearsals.make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC AUDIT COMMITTED REMOTE PROBE. NO BET.",
            clock=clock, recovery_journal=str(journal), fault_hook=crash)
    return ctx, bare, journal, out


def test_remote_abort(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f4_abort_") as td:
        base = Path(td)
        # (a) Abort marker present: recovery must reject.
        ctx, bare, journal, out = _committed_remote(tsas, base / "normal")
        doc = json.loads(journal.read_text())
        store = reservations.commitment_registry_for_spec(
            reservations.git_commitment_store_spec(bare))
        late_s = zulu(ctx["cutoff_dt"] + timedelta(hours=1))
        store.abort("primary", 2026, 17, doc["journal_sha256"],
                    "audit abort marker check", late_s)
        rec = _expect(recovery.recover_from_journal, journal,
                      evidence_store=ctx["store_root"], pinned_remote=bare,
                      now_utc=late_s)
        checks["abort_present_recovery_rejected_before_write"] = bool(
            rec["rejected"] and not _files(base / "normal/archive"))
        details["abort_present"] = {
            "publish_crash_error": out["error"],
            "journal_exists": journal.exists(),
            "recovery_error": rec["error"],
            "archive_files": _files(base / "normal/archive"),
        }
        # (b) Abort write failure is swallowed and a saved journal can still
        # recover after cutoff, leaving no remote abort marker.
        fbase = base / "abort_failure"
        fctx = _base_inputs(tsas, fbase, cutoff_seconds=6 * 3600)
        fbare = _make_remote(fbase / "registry.git")
        freg = reservation.GitRefReservationRegistry(
            fbare, ref_prefix="refs/audit-abort-failure-reservations")
        fjournal = fbase / "journal.json"
        fsaved = fbase / "journal_saved.json"
        crossing = zulu(fctx["cutoff_dt"] + timedelta(seconds=1))
        fclock = SequenceClock([zulu(fctx["now_dt"] + timedelta(seconds=i))
                                for i in (1, 2, 3)] + [crossing])
        orig_write = recovery.write_journal
        def save_journal(path, kind, data):
            doc_out = orig_write(path, kind, data)
            Path(fsaved).write_bytes(Path(path).read_bytes())
            return doc_out
        def fail_abort(*args, **kwargs):
            raise reservations.CommitmentUnavailable(
                "audit simulated remote abort failure")
        with mock.patch.object(recovery, "write_journal", new=save_journal), \
             mock.patch.object(reservations.GitRefCommitmentRegistry,
                               "abort", new=fail_abort):
            fout = _expect(
                operational.publish_strict, fbase / "archive",
                fctx["payload"], fctx["manifest"], fctx["shadow"], fctx["cut_s"],
                fctx["schedule"], fctx["anchors"], freg,
                "audit-abort-failure", season=2026, week=17,
                now_utc=fctx["now_s"], window_open_utc=fctx["open_s"],
                official=False, evidence_store=fctx["store_root"],
                preferred=[t.authority_id for t in tsas], retries=1,
                issuer=rehearsals.make_synthetic_issuer(tsas),
                clock=fclock, recovery_journal=str(fjournal))
        frefs = _refs(fbare)
        abort_refs = [r for r in frefs if r.endswith("-abort")]
        frec = ({"rejected": True, "error": "no saved journal", "value": None}
                if not fsaved.exists() else
                _expect(recovery.recover_from_journal, fsaved,
                        evidence_store=fctx["store_root"],
                        pinned_remote=fbare, now_utc=late_s))
        frv = frec["value"] if isinstance(frec["value"], dict) else {}
        checks["abort_write_failure_publication_rejected"] = bool(fout["rejected"])
        checks["abort_write_failure_recovery_rejected_before_write"] = bool(
            frec["rejected"] and not _files(fbase / "archive"))
        checks["abort_write_failure_preserved_journal_has_no_abort_marker"] = bool(
            fsaved.exists() and not abort_refs)
        details["abort_write_failure"] = {
            "publication_error": fout["error"],
            "journal_deleted_locally": not fjournal.exists(),
            "saved_journal_exists": fsaved.exists(),
            "remote_refs": frefs,
            "abort_refs": abort_refs,
            "recovery_error": frec["error"],
            "recovery_status": frv.get("status"),
            "fresh_clock_after_cutoff": frv.get("fresh_clock_after_cutoff"),
            "new_late_lock_created_reported": frv.get("new_late_lock_created"),
            "archive_files": _files(fbase / "archive"),
            "lock_exists": (fbase / "archive/2026/week-17/lock.json").exists(),
        }
    return checks, details


# ---------------------------------------------------------------------------
# F5: journal tampering and frozen bundle tampering
# ---------------------------------------------------------------------------
def test_journal_tampering(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f5_tamper_") as td:
        base = Path(td)
        ctx = _base_inputs(tsas, base, cutoff_seconds=6 * 3600)
        reg = reservation.LocalFileRegistry(base / "local_registry")
        journal = base / "journal.json"
        def crash(stage):
            if stage == "before_shadow":
                raise SimulatedCrash("audit journal tamper crash")
        clock = SequenceClock([zulu(ctx["now_dt"] + timedelta(seconds=i))
                               for i in (1, 2, 3)])
        out = _expect(
            operational.publish_strict, base / "archive", ctx["payload"],
            ctx["manifest"], ctx["shadow"], ctx["cut_s"], ctx["schedule"],
            ctx["anchors"], reg, "audit-tamper-holder", season=2026, week=17,
            now_utc=ctx["now_s"], window_open_utc=ctx["open_s"],
            official=False, evidence_store=ctx["store_root"],
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas), clock=clock,
            recovery_journal=str(journal), fault_hook=crash)
        doc = json.loads(journal.read_text())
        late_s = zulu(ctx["cutoff_dt"] + timedelta(hours=1))
        root = base / "archive"
        # 1. Tampered field without rehash.
        bad1 = base / "tampered_no_rehash.json"
        d1 = copy.deepcopy(doc)
        d1["publication_time_utc"] = zulu(parse_utc(d1["publication_time_utc"]) +
                                          timedelta(seconds=1))
        bad1.write_text(json.dumps(d1, indent=2, sort_keys=True) + "\n")
        r1 = _expect(recovery.recover_from_journal, bad1,
                     evidence_store=ctx["store_root"], now_utc=late_s)
        checks["tamper_journal_without_rehash_rejected"] = bool(
            r1["rejected"] and "tampered" in (r1["error"] or "").lower() and
            not _files(root))
        # 2. Tampered unsigned field with recomputed journal self-hash; old
        # commitment record still binds old journal hash.
        bad2 = base / "tampered_rehashed.json"
        d2 = copy.deepcopy(doc)
        d2["schedule_games"][0]["home"] = "ZZZ"
        body2 = {k: v for k, v in d2.items() if k != "journal_sha256"}
        d2["journal_sha256"] = recovery._canon_sha(body2)
        bad2.write_text(json.dumps(d2, indent=2, sort_keys=True) + "\n")
        r2 = _expect(recovery.recover_from_journal, bad2,
                     evidence_store=ctx["store_root"], now_utc=late_s)
        checks["tamper_journal_rehashed_against_old_record_rejected"] = bool(
            r2["rejected"] and not _files(root))
        # 3. Tampered local commitment record.
        store_spec = doc["commitment_store"]
        rec_path = (Path(store_spec["root"]) / "2026" / "week-17" / "primary.json")
        original_record = rec_path.read_bytes()
        torn = json.loads(original_record)
        torn["journal_sha256"] = "0" * 64
        rec_path.write_text(json.dumps(torn, indent=2, sort_keys=True) + "\n")
        r3 = _expect(recovery.recover_from_journal, journal,
                     evidence_store=ctx["store_root"], now_utc=late_s)
        rec_path.write_bytes(original_record)
        checks["tamper_commitment_record_rejected"] = bool(
            r3["rejected"] and not _files(root))
        # 4. Tampered frozen timestamp bundle after a complete crash must fail
        # closed without overwriting frozen files.
        fbase = base / "frozen"
        fctx = _base_inputs(tsas, fbase, cutoff_seconds=6 * 3600)
        freg = reservation.LocalFileRegistry(fbase / "local_registry")
        fjournal = fbase / "journal.json"
        def crash_after_ts(stage):
            if stage == "after_timestamps":
                raise SimulatedCrash("audit frozen bundle tamper crash")
        _expect(
            operational.publish_strict, fbase / "archive", fctx["payload"],
            fctx["manifest"], fctx["shadow"], fctx["cut_s"], fctx["schedule"],
            fctx["anchors"], freg, "audit-frozen-holder", season=2026, week=17,
            now_utc=fctx["now_s"], window_open_utc=fctx["open_s"],
            official=False, evidence_store=fctx["store_root"],
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas),
            clock=SequenceClock([zulu(fctx["now_dt"] + timedelta(seconds=i))
                                 for i in (1, 2, 3)]),
            recovery_journal=str(fjournal), fault_hook=crash_after_ts)
        froot = fbase / "archive"
        bundle_path = froot / "2026/week-17/timestamps.json"
        lock_path = froot / "2026/week-17/lock.json"
        original_bundle = bundle_path.read_bytes()
        lock_before = _sha_file(lock_path) if lock_path.exists() else None
        tampered_bundle = original_bundle + b" \n"
        bundle_path.write_bytes(tampered_bundle)
        r4 = _expect(recovery.recover_from_journal, fjournal,
                     evidence_store=fctx["store_root"], now_utc=late_s)
        checks["tamper_frozen_bundle_rejected_without_rewrite"] = bool(
            r4["rejected"] and bundle_path.read_bytes() == tampered_bundle and
            (_sha_file(lock_path) if lock_path.exists() else None) == lock_before)
        details["journal_tamper"] = {
            "publish_crash_error": out["error"],
            "journal_created": journal.exists(),
            "no_rehash_error": r1["error"],
            "rehashed_error": r2["error"],
            "commitment_record_error": r3["error"],
            "frozen_bundle_error": r4["error"],
            "frozen_bundle_unchanged_after_rejection": bundle_path.read_bytes() == tampered_bundle,
            "archive_files": _files(root),
        }
    return checks, details


# ---------------------------------------------------------------------------
# F6: pinned remote identity
# ---------------------------------------------------------------------------
def test_pinned_remote(tsas):
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="audit_f6_pinned_") as td:
        base = Path(td)
        ctx, bare, journal, out = _committed_remote(
            tsas, base / "case", prefix="refs/audit-pinned-reservations")
        late_s = zulu(ctx["cutoff_dt"] + timedelta(hours=1))
        root = base / "case/archive"
        other = _make_remote(base / "other_registry.git")
        wrong = _expect(recovery.recover_from_journal, journal,
                        evidence_store=ctx["store_root"], pinned_remote=other,
                        now_utc=late_s)
        missing = _expect(recovery.recover_from_journal, journal,
                          evidence_store=ctx["store_root"], now_utc=late_s)
        checks["pinned_wrong_remote_rejected"] = bool(
            wrong["rejected"] and "pinned remote" in (wrong["error"] or "") and
            not _files(root))
        checks["pinned_missing_pin_rejected"] = bool(
            missing["rejected"] and "pinned shared remote" in (missing["error"] or "") and
            not _files(root))
        # Relative-path pin to the same remote normalizes to the same identity.
        rel = os.path.relpath(bare, os.getcwd())
        alias = _expect(recovery.recover_from_journal, journal,
                        evidence_store=ctx["store_root"], pinned_remote=rel,
                        now_utc=late_s)
        alv = alias["value"] if isinstance(alias["value"], dict) else {}
        checks["pinned_relative_alias_same_identity_accepted"] = bool(
            not alias["rejected"] and alv.get("status") == "recovered")
        # Journal with changed remote field (rehashed) must fail commitment
        # match before any write, on a fresh committed journal.
        ctx2, bare2, journal2, _out2 = _committed_remote(
            tsas, base / "case2", prefix="refs/audit-pinned2-reservations")
        d2 = json.loads(journal2.read_text())
        tampered = base / "case2" / "tampered_remote.json"
        d2["commitment_store"]["remote"] = reservations.normalize_remote(other)
        d2["reservation_registry"]["remote"] = reservations.normalize_remote(other)
        body = {k: v for k, v in d2.items() if k != "journal_sha256"}
        d2["journal_sha256"] = recovery._canon_sha(body)
        tampered.write_text(json.dumps(d2, indent=2, sort_keys=True) + "\n")
        tr = _expect(recovery.recover_from_journal, tampered,
                     evidence_store=ctx2["store_root"], pinned_remote=other,
                     now_utc=late_s)
        checks["pinned_journal_remote_tamper_rejected"] = bool(
            tr["rejected"] and not _files(base / "case2/archive"))
        details["pinned_remote"] = {
            "journal_remote": json.loads(journal.read_text())["commitment_store"]["remote"],
            "wrong_remote_error": wrong["error"],
            "missing_pin_error": missing["error"],
            "relative_alias": rel,
            "relative_alias_status": alv.get("status"),
            "relative_alias_error": alias["error"],
            "tamper_remote_error": tr["error"],
        }
    return checks, details


# ---------------------------------------------------------------------------
# F7: clock-shim isolation
# ---------------------------------------------------------------------------
def test_clock_shim_isolation(tsas):
    checks = {}
    details = {}
    # Static scan of ATS 4.0 implementation for shim environment hooks.
    impl = SPREADS / "ats40"
    patterns = ("LD_PRELOAD", "faketime", "ats37_clock_shim",
                "libaudit_ats37_faketime", "FAKETIME")
    hits = []
    for path in sorted(impl.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if pattern in text:
                hits.append({"file": path.name, "pattern": pattern})
    checks["clock_no_shim_hooks_in_ats40_implementation"] = bool(not hits)
    # Parent wall clock and trusted_time.system_clock agree; env vars do not
    # alter system_clock.
    wall = datetime.now(timezone.utc)
    trusted = trusted_time.system_clock()
    checks["clock_parent_system_clock_matches_real_utc"] = bool(
        abs((trusted - wall).total_seconds()) < 5)
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)
    env["FAKETIME"] = "2000-01-01 00:00:00"
    env["ATS40_NOW_UTC"] = "2000-01-01T00:00:00.000Z"
    p = subprocess.run(
        [sys.executable, "-c",
         "from datetime import datetime, timezone; "
         "from ats40 import trusted_time; "
         "print(datetime.now(timezone.utc).isoformat()); "
         "print(trusted_time.system_clock().isoformat())"],
        cwd=str(SPREADS), env={**env, "PYTHONPATH": str(SPREADS)},
        capture_output=True, text=True, timeout=60)
    lines = p.stdout.strip().splitlines()
    env_ok = False
    if p.returncode == 0 and len(lines) >= 2:
        d0 = datetime.fromisoformat(lines[0].replace("Z", "+00:00"))
        d1 = datetime.fromisoformat(lines[1].replace("Z", "+00:00"))
        env_ok = (abs((d0 - wall).total_seconds()) < 15 and
                  abs((d1 - wall).total_seconds()) < 15)
    checks["clock_faketime_env_ignored_under_normal_clock"] = bool(env_ok)
    # The ATS37 shim changes only the child process that loads it.
    shim_c = SPREADS / "ats40_audit/evidence/reproduced/ats37_clock_shim.c"
    shim_so = Path(tempfile.gettempdir()) / "libaudit_ats37_faketime_audit.so"
    compile_ok = False
    if shim_c.exists():
        c = subprocess.run(
            ["gcc", "-shared", "-fPIC", "-O2", "-o", str(shim_so), str(shim_c)],
            capture_output=True, text=True, timeout=60)
        compile_ok = c.returncode == 0 and shim_so.exists()
    child_time = None
    parent_after = None
    if compile_ok:
        cenv = dict(os.environ)
        cenv["LD_PRELOAD"] = str(shim_so)
        cp = subprocess.run(
            [sys.executable, "-c",
             "from datetime import datetime, timezone; "
             "print(datetime.now(timezone.utc).isoformat())"],
            env=cenv, capture_output=True, text=True, timeout=60)
        parent_after = datetime.now(timezone.utc)
        if cp.returncode == 0 and cp.stdout.strip():
            child_time = cp.stdout.strip()
    child_fixed = bool(child_time is not None and
                       child_time.startswith("2026-12-23T14:00:00"))
    parent_real = bool(parent_after is not None and
                       abs((parent_after - datetime.now(timezone.utc)).total_seconds()) < 5 and
                       not parent_after.isoformat().startswith("2026-12-23T14:00:00"))
    checks["clock_shim_changes_only_child_process"] = bool(
        compile_ok and child_fixed and parent_real)
    details["clock_shim_isolation"] = {
        "static_pattern_hits": hits,
        "parent_wall_utc": wall.isoformat(),
        "parent_system_clock_utc": trusted.isoformat(),
        "env_probe_returncode": p.returncode,
        "env_probe_lines": lines,
        "shim_compiled": compile_ok,
        "shim_child_time_utc": child_time,
        "parent_time_after_shim_child_utc": (
            parent_after.isoformat() if parent_after else None),
        "note": "A real wall-clock cutoff crossing in F1/F2 also used system time, not the legacy shim.",
    }
    return checks, details


# ---------------------------------------------------------------------------
# F8: Week 17-18 operational readiness
# ---------------------------------------------------------------------------
def test_readiness(tsas):
    checks = {}
    details = {}
    cfg17 = p40.week_config(2026, 17)
    cfg18 = p40.week_config(2026, 18)
    checks["readiness_fixed_week17_18_configs_exact"] = bool(
        cfg17["window_open_utc"] == "2026-12-29T04:30:00.000Z" and
        cfg17["cutoff_utc"] == "2026-12-30T16:00:00.000Z" and
        cfg17["last_kickoff_utc"] == "2027-01-05T01:15:00.000Z" and
        cfg17["earliest_score_capture_utc"] == "2027-01-05T04:30:00.000Z" and
        cfg18["window_open_utc"] == "2027-01-05T04:30:00.000Z" and
        cfg18["cutoff_utc"] == "2027-01-06T16:00:00.000Z" and
        cfg18["last_kickoff_utc"] == "2027-01-10T18:00:00.000Z" and
        cfg18["earliest_score_capture_utc"] == "2027-01-10T21:15:00.000Z")
    checks["readiness_2027_season_rejected"] = bool(
        _expect(p40.week_config, 2027, 17)["rejected"])
    plan_ok = True
    plan_names = {}
    for wk in (17, 18):
        plan = readiness.execution_plan(2026, wk)
        plan_names[wk] = [s["name"] for s in plan["stages"]]
        plan_ok = plan_ok and bool(
            plan["season"] == 2026 and plan["week"] == wk and
            plan["premature_lock_created"] is False and
            plan["no_bet"] == p40.NO_BET and
            plan["no_2027_season_outcomes"] is True and
            plan["stages"][0]["name"] == "prior_week_completion" and
            plan["stages"][4]["name"] == "publication" and
            plan["stages"][4]["recovery_journal_required"] is True and
            plan["stages"][6]["name"] == "grading")
    checks["readiness_execution_plans_complete_no_lock"] = bool(plan_ok)
    with tempfile.TemporaryDirectory(prefix="audit_f8_readiness_") as td:
        empty = Path(td) / "empty_archive"
        empty.mkdir()
        r17 = readiness.week_readiness_check(
            17, now_utc="2026-12-23T18:00:00.000Z", archive_root=empty)
        r18 = readiness.week_readiness_check(
            18, now_utc="2026-12-23T18:00:00.000Z", archive_root=empty)
        checks["readiness_before_window_waiting_no_premature_lock"] = bool(
            r17["phase"] == "WAITING_FOR_PUBLICATION_WINDOW" and
            r18["phase"] == "WAITING_FOR_PUBLICATION_WINDOW" and
            r17["ready_to_publish_now"] is False and
            r18["ready_to_publish_now"] is False and
            r17["premature_lock_created"] is False and
            r18["premature_lock_created"] is False and
            r17["files_created"] == [] and r18["files_created"] == [] and
            not _files(empty))
        # Boundary phases and evidence eligibility.
        cfg = {17: cfg17, 18: cfg18}
        elig = {}
        elig_ok = True
        for wk in (17, 18):
            c = cfg[wk]
            open_dt = parse_utc(c["window_open_utc"])
            cut_dt = parse_utc(c["cutoff_utc"])
            lock_dt = open_dt + timedelta(minutes=30)
            good = _expect(
                readiness.validate_evidence_capture_eligibility,
                2026, wk, zulu(open_dt + timedelta(minutes=1)),
                zulu(open_dt + timedelta(minutes=2)), zulu(lock_dt))
            before = _expect(
                readiness.validate_evidence_capture_eligibility,
                2026, wk, zulu(open_dt - timedelta(seconds=1)),
                zulu(open_dt + timedelta(seconds=1)), zulu(lock_dt))
            at_lock = _expect(
                readiness.validate_evidence_capture_eligibility,
                2026, wk, zulu(lock_dt),
                zulu(lock_dt), zulu(lock_dt))
            at_cut = _expect(
                readiness.validate_evidence_capture_eligibility,
                2026, wk, zulu(open_dt + timedelta(minutes=1)),
                zulu(open_dt + timedelta(minutes=2)), zulu(cut_dt))
            elig[str(wk)] = {
                "good_rejected": good["rejected"], "before_rejected": before["rejected"],
                "at_lock_rejected": at_lock["rejected"], "at_cutoff_rejected": at_cut["rejected"],
            }
            elig_ok = elig_ok and (not good["rejected"] and before["rejected"] and
                                   at_lock["rejected"] and at_cut["rejected"])
            # Phase at cutoff is AWAITING_FINAL_SCORES, never ready.
            ph = readiness.week_readiness_check(
                wk, now_utc=c["cutoff_utc"], archive_root=empty)
            elig_ok = elig_ok and bool(
                ph["phase"] == "AWAITING_FINAL_SCORES" and
                ph["ready_to_publish_now"] is False and
                ph["premature_lock_created"] is False)
        checks["readiness_evidence_boundaries_and_cutoff_phases"] = bool(elig_ok)
        prior_bad = _expect(
            readiness.prior_week_completion_gate, empty, 2026, 17,
            now_utc="2026-12-29T05:30:00.000Z",
            anchors={"dummy": {"authority_id": "dummy"}})
        checks["readiness_empty_prior_week_fails_closed"] = bool(prior_bad["rejected"])
        # Read-only live readiness check with the real frozen Week 16 archive
        # and real pinned anchors. It must not create files or a lock.
        W = Path(os.environ.get(
            "AUDIT_WORKSPACE",
            "/workspace/chats/7ea56122bc2648ad4a96f3a9"))
        live = W / "forecastedge-ats37-week16-live/audit/ats37_week16_live"
        live_readiness = {}
        live_ok = True
        try:
            live_anchors = custody.load_anchors(
                live / "artifacts/anchors/anchors.json")
            for wk in (17, 18):
                lr = readiness.week_readiness_check(
                    wk, now_utc="2026-12-23T18:00:00.000Z",
                    archive_root=live / "artifacts/archive",
                    anchors=live_anchors,
                    evidence_store=live / "artifacts/store",
                    allow_synthetic=False)
                live_readiness[str(wk)] = {
                    k: lr.get(k) for k in (
                        "phase", "ready_to_publish_now", "premature_lock_created",
                        "files_created", "lock_present", "prior_week")}
                live_ok = live_ok and bool(
                    lr["phase"] == "WAITING_FOR_PUBLICATION_WINDOW" and
                    lr["ready_to_publish_now"] is False and
                    lr["premature_lock_created"] is False and
                    lr["files_created"] == [] and
                    lr["lock_present"] is False and
                    lr["prior_week"].get("checked") is True and
                    lr["prior_week"].get("completed") is False and
                    bool(lr["prior_week"].get("reason")))
        except Exception as exc:
            live_readiness["error"] = type(exc).__name__ + ": " + str(exc)
        checks["readiness_live_archive_waiting_prior_gate_blocks"] = bool(live_ok)
        details["readiness"] = {
            "week17": cfg17, "week18": cfg18, "plan_stages": plan_names,
            "readiness_waiting_17": {k: r17[k] for k in (
                "phase", "ready_to_publish_now", "premature_lock_created",
                "files_created")},
            "readiness_waiting_18": {k: r18[k] for k in (
                "phase", "ready_to_publish_now", "premature_lock_created",
                "files_created")},
            "eligibility": elig,
            "prior_week_empty_error": prior_bad["error"],
            "live_readiness": live_readiness,
        }
    return checks, details


# ---------------------------------------------------------------------------
# F9: frozen Week 16 preservation and 2027 blind validation
# ---------------------------------------------------------------------------
def test_preservation(tsas):
    checks = {}
    details = {}
    W = Path(os.environ.get("AUDIT_WORKSPACE", "/workspace/chats/7ea56122bc2648ad4a96f3a9"))
    live = W / "forecastedge-ats37-week16-live/audit/ats37_week16_live"
    manifest = live / "results/package_sha256.txt"
    manifest_ok = manifest.is_file()
    manifest_checked = 0
    manifest_bad = []
    if manifest_ok:
        for line in manifest.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) != 2:
                manifest_bad.append(line)
                continue
            expected, rel = parts[0], parts[1].lstrip("*")
            path = live / rel
            manifest_checked += 1
            if not path.is_file() or _sha_file(path) != expected:
                manifest_bad.append(rel)
    checks["preservation_live_week16_manifest_verified"] = bool(
        manifest_ok and not manifest_bad and manifest_checked > 0)
    expected_lock = "c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9"
    expected_path = "3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5"
    live_lock = live / "artifacts/archive/2026/week-16/lock.json"
    live_path = live / "artifacts/path_archive/2026/week-16/path_archive.json"
    checks["preservation_live_week16_frozen_lock_hash"] = bool(
        live_lock.is_file() and _sha_file(live_lock) == expected_lock)
    checks["preservation_live_week16_frozen_path_hash"] = bool(
        live_path.is_file() and _sha_file(live_path) == expected_path)
    schedules = {
        "forecastedge-ats36": W / "forecastedge-ats36/data/nfl-schedule.json",
        "forecastedge-ats37": W / "forecastedge-ats37/data/nfl-schedule.json",
        "forecastedge-ats37-week16-live": W / "forecastedge-ats37-week16-live/data/nfl-schedule.json",
        "forecastedge-ats38": W / "forecastedge-ats38/data/nfl-schedule.json",
        "forecastedge-ats39": W / "forecastedge-ats39/data/nfl-schedule.json",
        "forecastedge-ats40-recovery-repair": W / "forecastedge-ats40-recovery-repair/data/nfl-schedule.json",
    }
    schedule_hashes = {k: (_sha_file(p) if p.is_file() else None)
                       for k, p in schedules.items()}
    expected_schedule = "cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351"
    checks["preservation_all_five_schedules_identical"] = bool(
        len(set(schedule_hashes.values())) == 1 and
        all(v == expected_schedule for v in schedule_hashes.values()))
    protocol_2027 = SPREADS / "ats31/protocol_2027.md"
    expected_2027 = "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26"
    checks["preservation_2027_blind_protocol_unchanged"] = bool(
        protocol_2027.is_file() and _sha_file(protocol_2027) == expected_2027)
    checks["preservation_no_2027_season_outcomes_constants"] = bool(
        p40.NO_2027 is True and p40.NO_2027_SEASON_OUTCOMES is True and
        p40.ORIGINAL_2027_PROTOCOL_PRESERVED is True and
        p40.week_config(2026, 17)["week"] == 17 and
        _expect(p40.week_config, 2027, 17)["rejected"])
    live_artifacts = live / "artifacts"
    week17_18_live = []
    if live_artifacts.exists():
        for p in sorted(live_artifacts.rglob("*")):
            rel = str(p.relative_to(live_artifacts)).replace("\\", "/")
            if ("week-17" in rel or "week-18" in rel or
                    "/2027/" in "/" + rel):
                week17_18_live.append(rel)
    checks["preservation_no_live_week17_18_or_2027_artifacts"] = bool(
        not week17_18_live)
    # Audit checkout implementation must be unchanged at commit 88c0348.
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", "research/spreads/ats40"],
        cwd=str(SPREADS.parent.parent), capture_output=True, text=True)
    modified_impl = [
        line for line in status.stdout.splitlines()
        if line.strip() and "__pycache__" not in line and not line.strip().endswith(".pyc")
    ]
    checks["preservation_audit_did_not_modify_implementation"] = bool(
        status.returncode == 0 and not modified_impl)
    details["preservation"] = {
        "live_package": str(live),
        "manifest_files_checked": manifest_checked,
        "manifest_bad": manifest_bad,
        "live_lock_sha256": _sha_file(live_lock) if live_lock.is_file() else None,
        "live_path_sha256": _sha_file(live_path) if live_path.is_file() else None,
        "schedule_hashes": schedule_hashes,
        "protocol_2027_sha256": _sha_file(protocol_2027) if protocol_2027.is_file() else None,
        "live_week17_18_or_2027_files": week17_18_live,
        "audit_implementation_modified_files": modified_impl,
    }
    return checks, details


def run_all(tsas):
    checks = {}
    details = {}
    all_tests = [
        ("F1_late_commitment", test_late_commitment),
        ("F2_sigkill_gap", test_sigkill_gap),
        ("F3_timestamp_authenticity", test_timestamp_authenticity),
        ("F4_remote_abort", test_remote_abort),
        ("F5_journal_tampering", test_journal_tampering),
        ("F6_pinned_remote", test_pinned_remote),
        ("F7_clock_shim_isolation", test_clock_shim_isolation),
        ("F8_readiness", test_readiness),
        ("F9_preservation", test_preservation),
    ]
    for name, fn in all_tests:
        c, d = fn(tsas)
        checks.update({f"{name}.{k}": v for k, v in c.items()})
        details[name] = d
    return checks, details


def main():
    started = datetime.now(timezone.utc)
    with synthetic_tsa.SyntheticTSA(
            "audit40_tsa_a", "Audit Operator A", directory=None) as tsa_a, \
         synthetic_tsa.SyntheticTSA(
            "audit40_tsa_b", "Audit Operator B", directory=None) as tsa_b:
        checks, details = run_all([tsa_a, tsa_b])
    failed = sorted(k for k, v in checks.items() if not v)
    result = {
        "version": "ats40-certification-audit-adversarial-1.0",
        "generated_at_utc": zulu(datetime.now(timezone.utc)),
        "started_at_utc": zulu(started),
        "audited_commit": "88c03483caa2846db6c55791335163b93ddce3a3",
        "auditor_independence": (
            "Same AI provider performed development and auditing; "
            "no organizational independence is claimed."),
        "research_only": True,
        "no_bet": "NO BET",
        "synthetic_only": True,
        "no_real_lock_or_grade_created": True,
        "status": "PASS" if not failed else "FAIL",
        "check_count": len(checks),
        "checks_passed": sum(1 for v in checks.values() if v),
        "failed_checks": failed,
        "checks": checks,
        "details": details,
    }
    print(json.dumps(result, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
