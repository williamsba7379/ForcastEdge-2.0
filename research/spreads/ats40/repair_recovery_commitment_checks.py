"""Targeted recovery commitment, deadline and SIGKILL repair checks.

Covers mandatory official recovery journals, independently verifiable
pre-cutoff commitment evidence, consistent journal/bundle publication bytes,
pinned shared remote destination, fresh recovery trusted clock and closed
post-cutoff late-lock recovery bypass for primary and Path.
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ats35 import synthetic_tsa
from ats36 import reservation
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import (
    crypto,
    operational,
    rehearsals,
    recovery,
    repair_recovery_checks,
    reservations,
)
from ats40 import protocol as p40
from ats40.timeparse import parse_utc, zulu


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


def _expect(fn, *args, **kwargs):
    try:
        value = fn(*args, **kwargs)
        return {"rejected": False, "error_type": None, "error": None, "value": value}
    except Exception as exc:
        return {"rejected": True, "error_type": type(exc).__name__,
                "error": str(exc), "value": None}


def _read_json(path):
    path = Path(path)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _has_archive_files(root):
    root = Path(root)
    return root.exists() and any(p.is_file() for p in root.rglob("*"))


def _refs(bare):
    p = subprocess.run(["git", "--git-dir", str(bare), "for-each-ref",
                        "--format=%(refname)"], capture_output=True, text=True)
    return sorted(x for x in p.stdout.splitlines() if x.strip())


def _sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _make_remote(path):
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return str(path)


def _commit_clock(base_dt, cutoff_dt):
    # Leave enough synthetic clock headroom for the additional independent
    # RFC3161 recovery proof receipts issued at each publication boundary.
    return [base_dt + timedelta(seconds=596), base_dt + timedelta(seconds=597),
            base_dt + timedelta(seconds=598), base_dt + timedelta(seconds=599),
            cutoff_dt]


def run_recovery_commitment_checks():
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="ats40_rec_commit_") as td:
        base = Path(td)
        with synthetic_tsa.SyntheticTSA(
                "rec40_tsa_a", "Recovery Commit Operator A") as tsa_a, \
             synthetic_tsa.SyntheticTSA(
                "rec40_tsa_b", "Recovery Commit Operator B") as tsa_b:
            tsas = [tsa_a, tsa_b]
            preferred = [t.authority_id for t in tsas]
            real_now = datetime.now(timezone.utc).replace(microsecond=0)
            now_dt = real_now + timedelta(seconds=600)
            lock_dt = now_dt - timedelta(minutes=20)
            open_dt = lock_dt - timedelta(hours=2)
            cutoff_dt = now_dt + timedelta(hours=6)
            inputs = rehearsals.make_week_inputs(
                base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
            payload = inputs["payload"]
            manifest = inputs["manifest"]
            shadow = inputs["path_shadow"]
            schedule = inputs["schedule"]
            anchors = inputs["anchors"]
            store_root = inputs["store_root"]
            now_s, open_s, cut_s = inputs["now_s"], inputs["open_s"], inputs["cutoff_s"]
            t1, t2, t3, t4, t_cross = _commit_clock(real_now, cutoff_dt)
            t3_s = zulu(t3)
            t4_s = zulu(t4)
            late_dt = cutoff_dt + timedelta(hours=1)
            late_s = zulu(late_dt)

            # ---- A. Closed deadline bypass: no journal before final check ----
            for mode in ("primary", "path"):
                root = base / f"bypass_{mode}_archive"
                journal = base / f"bypass_{mode}_journal.json"
                reg = reservation.LocalFileRegistry(base / f"bypass_{mode}_reg")
                c = SequenceClock([t1, t2, t_cross])
                if mode == "primary":
                    out = _expect(
                        operational.publish_strict, root, payload, manifest,
                        shadow, cut_s, schedule, anchors, reg,
                        "bypass-primary", season=2026, week=17,
                        now_utc=now_s, window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1, issuer=rehearsals.make_synthetic_issuer(tsas),
                        clock=c, recovery_journal=str(journal))
                else:
                    out = _expect(
                        operational.publish_path_strict, root, shadow, payload,
                        manifest, cut_s, anchors, reg, "bypass-path",
                        season=2026, week=17, now_utc=now_s,
                        window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1,
                        issuer=rehearsals.make_synthetic_issuer(
                            tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                        warning="SYNTHETIC RECOVERY BYPASS CHECK. NO BET.",
                        clock=c, recovery_journal=str(journal))
                rec = _expect(recovery.recover_from_journal, journal,
                              evidence_store=store_root, now_utc=late_s)
                checks[f"{mode}_cutoff_before_final_check_rejected"] = bool(
                    out["rejected"] and "cutoff" in (out["error"] or "").lower() and
                    c.calls == 3)
                checks[f"{mode}_no_journal_created_at_cutoff_rejection"] = bool(
                    not journal.exists())
                checks[f"{mode}_post_cutoff_recovery_of_rejected_publish_rejected"] = bool(
                    rec["rejected"] and not _has_archive_files(root))
                checks[f"{mode}_no_late_immutable_files_created"] = bool(
                    not _has_archive_files(root))
                details[f"bypass_{mode}"] = {
                    "publish_error": out["error"], "clock_calls": c.calls,
                    "journal_exists": journal.exists(),
                    "recovery_error": rec["error"],
                    "archive_files": _has_archive_files(root),
                }

            # ---- B. Committed pre-cutoff publication recovered after cutoff ----
            for mode in ("primary", "path"):
                root = base / f"committed_{mode}_archive"
                journal = base / f"committed_{mode}_journal.json"
                reg = reservation.LocalFileRegistry(base / f"committed_{mode}_reg")
                crash_stage = "before_shadow" if mode == "primary" else "path_before_archive"
                def crash_hook(stage, target=crash_stage):
                    if stage == target:
                        raise SimulatedCrash("simulated crash after committed journal")
                c = SequenceClock([t1, t2, t3])
                if mode == "primary":
                    interrupted = _expect(
                        operational.publish_strict, root, payload, manifest,
                        shadow, cut_s, schedule, anchors, reg,
                        "committed-primary", season=2026, week=17,
                        now_utc=now_s, window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1, issuer=rehearsals.make_synthetic_issuer(tsas),
                        clock=c, recovery_journal=str(journal),
                        fault_hook=crash_hook)
                    lock_path = root / "2026/week-17/lock.json"
                    shadow_path = root / "2026/week-17/path_shadow.json"
                    ts_path = root / "2026/week-17/timestamps.json"
                    frozen_paths = (lock_path, shadow_path, ts_path)
                else:
                    interrupted = _expect(
                        operational.publish_path_strict, root, shadow, payload,
                        manifest, cut_s, anchors, reg, "committed-path",
                        season=2026, week=17, now_utc=now_s,
                        window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1,
                        issuer=rehearsals.make_synthetic_issuer(
                            tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                        warning="SYNTHETIC COMMITTED PATH CHECK. NO BET.",
                        clock=c, recovery_journal=str(journal),
                        fault_hook=crash_hook)
                    mark_path = root / "2026/week-17/path_archive.json"
                    ts_path = root / "2026/week-17/timestamps.json"
                    frozen_paths = (mark_path, ts_path)
                rec = _expect(recovery.recover_from_journal, journal,
                              evidence_store=store_root, now_utc=late_s)
                rv = rec["value"] if isinstance(rec["value"], dict) else {}
                bundle = _read_json(root / "2026/week-17/timestamps.json")
                lock_doc = _read_json(root / "2026/week-17/lock.json") if mode == "primary" else None
                checks[f"{mode}_committed_journal_written_before_crash"] = bool(
                    interrupted["rejected"] and journal.exists())
                checks[f"{mode}_recovery_after_cutoff_completed"] = bool(
                    not rec["rejected"] and rv.get("status") == "recovered" and
                    rv.get("verification", {}).get("verified") is True)
                checks[f"{mode}_recovery_after_cutoff_used_fresh_clock"] = bool(
                    rv.get("fresh_trusted_time_utc") == late_s and
                    rv.get("fresh_clock_after_cutoff") is True and
                    rv.get("new_late_lock_created") is False)
                checks[f"{mode}_recovered_bundle_keeps_committed_precutoff_time"] = bool(
                    bundle is not None and
                    rv.get("actual_publication_time_utc") == t3_s and
                    bundle.get("published_at_utc") == t3_s and
                    parse_utc(bundle.get("published_at_utc")) < cutoff_dt)
                checks[f"{mode}_recovery_commitment_verification_reported"] = bool(
                    rv.get("commitment_verification", {}).get("pre_cutoff_evidence", {})
                    .get("verified") is True and
                    rv.get("commitment_verification", {}).get("pre_cutoff_evidence", {})
                    .get("openssl_rfc3161_verified") is True and
                    rv.get("commitment_verification", {}).get("pre_cutoff_evidence", {})
                    .get("distinct_authorities") == 2 and
                    rv.get("commitment_verification", {}).get("pre_cutoff_evidence", {})
                    .get("all_receipts_before_cutoff") is True and
                    rv.get("commitment_verification", {})
                    .get("committed_publication_time_before_cutoff") is True)
                details[f"committed_{mode}"] = {
                    "interrupted": interrupted["error"],
                    "recovery_error": rec["error"],
                    "status": rv.get("status"),
                    "actual_publication_time_utc": rv.get("actual_publication_time_utc"),
                    "fresh_trusted_time_utc": rv.get("fresh_trusted_time_utc"),
                    "fresh_clock_after_cutoff": rv.get("fresh_clock_after_cutoff"),
                    "new_late_lock_created": rv.get("new_late_lock_created"),
                    "bundle_published_at_utc": bundle.get("published_at_utc") if bundle else None,
                    "bundle_written_at_utc": bundle.get("written_at_utc") if bundle else None,
                    "lock_exists": (root / "2026/week-17/lock.json").exists(),
                    "commitment_verification": rv.get("commitment_verification"),
                }

            # ---- Fresh clock rejected: naive and time before publication ----
            for tag, kwargs, fragment in (
                    ("naive", {"clock": lambda: datetime(2026, 12, 23, 12, 0, 0)},
                     "timezone-naive"),
                    ("before_pub", {"now_utc": zulu(t1)},
                     "predates committed publication time")):
                root = base / f"fresh_{tag}_archive"
                journal = base / f"fresh_{tag}_journal.json"
                reg = reservation.LocalFileRegistry(base / f"fresh_{tag}_reg")
                def crash_hook(stage):
                    if stage == "after_shadow":
                        raise SimulatedCrash("interrupt after shadow")
                _expect(
                    operational.publish_strict, root, payload, manifest, shadow,
                    cut_s, schedule, anchors, reg, "fresh-" + tag,
                    season=2026, week=17, now_utc=now_s, window_open_utc=open_s,
                    official=False, evidence_store=store_root,
                    preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(tsas),
                    clock=SequenceClock([t1, t2, t3]),
                    recovery_journal=str(journal), fault_hook=crash_hook)
                rec = _expect(recovery.recover_from_journal, journal,
                              evidence_store=store_root, **kwargs)
                checks[f"recovery_{tag}_trusted_clock_rejected_before_write"] = bool(
                    rec["rejected"] and fragment in (rec["error"] or "") and
                    not (root / "2026/week-17/lock.json").exists())
                details[f"fresh_{tag}"] = {
                    "error": rec["error"],
                    "lock_exists": (root / "2026/week-17/lock.json").exists(),
                }

            # ---- C. Journal publication time equals actual frozen bundle bytes ----
            for mode in ("primary", "path"):
                root = base / f"consistent_{mode}_archive"
                journal = base / f"consistent_{mode}_journal.json"
                reg = reservation.LocalFileRegistry(base / f"consistent_{mode}_reg")
                stage_target = "after_timestamps" if mode == "primary" else "path_after_bundle"
                def crash_after(stage, target=stage_target):
                    if stage == target:
                        raise SimulatedCrash("interrupt after frozen bundle write")
                if mode == "primary":
                    _expect(
                        operational.publish_strict, root, payload, manifest,
                        shadow, cut_s, schedule, anchors, reg,
                        "consistent-primary", season=2026, week=17,
                        now_utc=now_s, window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1, issuer=rehearsals.make_synthetic_issuer(tsas),
                        clock=SequenceClock([t1, t2, t3]),
                        recovery_journal=str(journal), fault_hook=crash_after)
                else:
                    _expect(
                        operational.publish_path_strict, root, shadow, payload,
                        manifest, cut_s, anchors, reg, "consistent-path",
                        season=2026, week=17, now_utc=now_s,
                        window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1,
                        issuer=rehearsals.make_synthetic_issuer(
                            tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                        warning="SYNTHETIC CONSISTENCY CHECK. NO BET.",
                        clock=SequenceClock([t1, t2, t3]),
                        recovery_journal=str(journal), fault_hook=crash_after)
                doc = _read_json(journal)
                bundle_path = root / "2026/week-17/timestamps.json"
                bundle_bytes = bundle_path.read_bytes()
                bundle = _read_json(bundle_path)
                checks[f"{mode}_journal_publication_time_matches_frozen_bundle"] = bool(
                    doc is not None and bundle is not None and
                    doc.get("publication_time_utc") == t3_s and
                    bundle.get("published_at_utc") == t3_s and
                    (bundle.get("written_at_utc") in (None, t3_s)))
                rec = _expect(recovery.recover_from_journal, journal,
                              evidence_store=store_root, now_utc=zulu(t4))
                rv = rec["value"] if isinstance(rec["value"], dict) else {}
                checks[f"{mode}_complete_consistent_recovery_already_complete"] = bool(
                    not rec["rejected"] and rv.get("status") == "already_complete" and
                    rv.get("actions") == [] and rv.get("verification", {}).get("verified") is True)
                checks[f"{mode}_complete_recovery_bundle_bytes_unchanged"] = bool(
                    bundle_path.read_bytes() == bundle_bytes)
                # Tampered frozen timestamp bundle must fail before rewrite.
                tampered = copy.deepcopy(bundle)
                tampered["published_at_utc"] = zulu(t3 + timedelta(seconds=1))
                if "written_at_utc" in tampered:
                    tampered["written_at_utc"] = tampered["published_at_utc"]
                if mode == "primary":
                    body = {k: v for k, v in tampered.items() if k != "bundle_sha256"}
                    tampered["bundle_sha256"] = h38.sha256_bytes(
                        h38.canonical_json_bytes(body))
                    tampered_bytes = h38.canonical_json_bytes(tampered) + b"\n"
                else:
                    tampered["bundle_sha256"] = pa._bundle_digest(tampered)
                    tampered_bytes = json.dumps(
                        tampered, indent=2, sort_keys=True).encode() + b"\n"
                bundle_path.write_bytes(tampered_bytes)
                other_path = (root / "2026/week-17/lock.json" if mode == "primary"
                              else root / "2026/week-17/path_archive.json")
                other_before = _sha_file(other_path)
                trec = _expect(recovery.recover_from_journal, journal,
                               evidence_store=store_root, now_utc=late_s)
                checks[f"{mode}_tampered_frozen_bundle_rejected_without_rewrite"] = bool(
                    trec["rejected"] and
                    "differs from expected bytes" in (trec["error"] or "") and
                    bundle_path.read_bytes() == tampered_bytes and
                    _sha_file(other_path) == other_before)
                details[f"consistent_{mode}"] = {
                    "journal_publication_time_utc": doc.get("publication_time_utc") if doc else None,
                    "bundle_published_at_utc": bundle.get("published_at_utc") if bundle else None,
                    "bundle_written_at_utc": bundle.get("written_at_utc") if bundle else None,
                    "recovery_status": rv.get("status"),
                    "tamper_error": trec["error"],
                }

            # ---- Journal tamper and uncommitted local journal rejected ----
            for mode in ("primary", "path"):
                root = base / f"tamper_{mode}_archive"
                journal = base / f"tamper_{mode}_journal.json"
                reg = reservation.LocalFileRegistry(base / f"tamper_{mode}_reg")
                stage_target = "after_shadow" if mode == "primary" else "path_after_archive_before_bundle"
                def crash_tamper(stage, target=stage_target):
                    if stage == target:
                        raise SimulatedCrash("interrupt for tamper checks")
                if mode == "primary":
                    _expect(
                        operational.publish_strict, root, payload, manifest,
                        shadow, cut_s, schedule, anchors, reg,
                        "tamper-primary", season=2026, week=17, now_utc=now_s,
                        window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1, issuer=rehearsals.make_synthetic_issuer(tsas),
                        clock=SequenceClock([t1, t2, t3]),
                        recovery_journal=str(journal), fault_hook=crash_tamper)
                else:
                    _expect(
                        operational.publish_path_strict, root, shadow, payload,
                        manifest, cut_s, anchors, reg, "tamper-path",
                        season=2026, week=17, now_utc=now_s,
                        window_open_utc=open_s, official=False,
                        evidence_store=store_root, preferred=preferred,
                        retries=1,
                        issuer=rehearsals.make_synthetic_issuer(
                            tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                        warning="SYNTHETIC TAMPER CHECK. NO BET.",
                        clock=SequenceClock([t1, t2, t3]),
                        recovery_journal=str(journal), fault_hook=crash_tamper)
                doc = _read_json(journal)
                # Tampered journal field without rehash.
                bad_journal = base / f"tampered_{mode}_journal.json"
                bad_doc = copy.deepcopy(doc)
                bad_doc["publication_time_utc"] = zulu(t3 + timedelta(seconds=1))
                bad_doc["commitment"]["publication_time_utc"] = bad_doc["publication_time_utc"]
                bad_journal.write_text(json.dumps(bad_doc, indent=2, sort_keys=True) + "\n")
                trec = _expect(recovery.recover_from_journal, bad_journal,
                               evidence_store=store_root, now_utc=late_s)
                checks[f"{mode}_tampered_journal_rejected_before_write"] = bool(
                    trec["rejected"] and "tampered" in (trec["error"] or "").lower())
                # Uncommitted: remove the commitment record from the local store.
                lock_path = root / "2026/week-17/lock.json"
                ts_path = root / "2026/week-17/timestamps.json"
                archive_path = root / "2026/week-17/path_archive.json"
                existing_before = {
                    str(p): _sha_file(p)
                    for p in (lock_path, ts_path, archive_path) if p.exists()
                }
                rec_path = (Path(doc["commitment_store"]["root"]) / "2026" /
                            "week-17" / f"{mode}.json")
                rec_path.unlink()
                urec = _expect(recovery.recover_from_journal, journal,
                               evidence_store=store_root, now_utc=late_s)
                no_new = not lock_path.exists() and not ts_path.exists()
                existing_unchanged = all(
                    _sha_file(Path(path)) == digest
                    for path, digest in existing_before.items())
                checks[f"{mode}_uncommitted_journal_rejected_before_write"] = bool(
                    urec["rejected"] and "uncommitted" in (urec["error"] or "").lower() and
                    no_new and existing_unchanged)
                details[f"tamper_{mode}"] = {
                    "tamper_error": trec["error"],
                    "uncommitted_error": urec["error"],
                }

            # ---- D. Pinned shared remote commitment destination ----
            remote_cases = {}
            for tag, stages, clock_values in (
                    ("committed", None, [t1, t2, t3, t4]),
                    ("unsent", None, [t1, t2, t3, t4]),
                    ("late_abort", None, [t1, t2, t3, t_cross])):
                rbase = base / f"remote_{tag}"
                bare = _make_remote(rbase / "registry.git")
                rinputs = rehearsals.make_week_inputs(
                    rbase / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
                rroot = rbase / "archive"
                rjournal = rbase / "journal.json"
                rreg = reservation.GitRefReservationRegistry(
                    bare, ref_prefix="refs/ats40-test-reservations")

                def crash_hook(stage):
                    if stage == "before_shadow":
                        raise SimulatedCrash("interrupt remote committed publication")

                out = _expect(
                    operational.publish_strict, rroot, rinputs["payload"],
                    rinputs["manifest"], rinputs["path_shadow"], rinputs["cutoff_s"],
                    rinputs["schedule"], rinputs["anchors"], rreg,
                    "remote-" + tag, season=2026, week=17,
                    now_utc=rinputs["now_s"], window_open_utc=rinputs["open_s"],
                    official=False, evidence_store=rinputs["store_root"],
                    preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(tsas),
                    clock=SequenceClock(clock_values), recovery_journal=str(rjournal),
                    fault_hook=crash_hook if tag != "late_abort" else None)
                remote_cases[tag] = {
                    "bare": bare, "root": rroot, "journal": rjournal,
                    "inputs": rinputs, "out": out, "refs": _refs(bare),
                }

            # Exact post-commit cutoff crossing: remote commitment + abort marker.
            abort_case = remote_cases["late_abort"]
            checks["remote_post_commit_cutoff_rejected"] = bool(
                abort_case["out"]["rejected"] and
                "cutoff" in (abort_case["out"]["error"] or "").lower())
            checks["remote_post_commit_local_journal_removed"] = bool(
                not abort_case["journal"].exists())
            checks["remote_post_commit_abort_ref_written"] = bool(
                any("/primary-abort" in ref for ref in abort_case["refs"]) and
                not _has_archive_files(abort_case["root"]))
            details["remote_late_abort"] = {
                "error": abort_case["out"]["error"],
                "refs": abort_case["refs"],
                "journal_exists": abort_case["journal"].exists(),
                "archive_files": _has_archive_files(abort_case["root"]),
            }

            # Normal committed remote journal: pinned remote enforcement.
            case = remote_cases["committed"]
            doc = _read_json(case["journal"])
            other_bare = _make_remote(base / "other_registry.git")
            wrong = _expect(
                recovery.recover_from_journal, case["journal"],
                evidence_store=case["inputs"]["store_root"], now_utc=late_s,
                pinned_remote=other_bare)
            nopin = _expect(
                recovery.recover_from_journal, case["journal"],
                evidence_store=case["inputs"]["store_root"], now_utc=late_s)
            checks["remote_recovery_rejects_wrong_pinned_remote"] = bool(
                wrong["rejected"] and "pinned remote" in (wrong["error"] or "") and
                not (case["root"] / "2026/week-17/lock.json").exists())
            checks["remote_recovery_requires_pinned_shared_remote"] = bool(
                nopin["rejected"] and "pinned shared remote" in (nopin["error"] or "") and
                not (case["root"] / "2026/week-17/lock.json").exists())
            rrec = _expect(
                recovery.recover_from_journal, case["journal"],
                evidence_store=case["inputs"]["store_root"], now_utc=late_s,
                pinned_remote=case["bare"])
            rrv = rrec["value"] if isinstance(rrec["value"], dict) else {}
            rbundle = _read_json(case["root"] / "2026/week-17/timestamps.json")
            checks["remote_pinned_commitment_recovery_after_cutoff_completed"] = bool(
                not rrec["rejected"] and rrv.get("status") == "recovered" and
                rrv.get("verification", {}).get("verified") is True)
            checks["remote_commitment_evidence_verified_precutoff"] = bool(
                rrv.get("commitment_verification", {}).get("commitment_store_type") ==
                "git-ref-remote" and
                rrv.get("commitment_verification", {}).get("pinned_shared_remote_verified") is True and
                rrv.get("commitment_verification", {}).get("shared_remote_reservation_verified") is True and
                rrv.get("commitment_verification", {}).get("synthetic_only_exemption") is False and
                rrv.get("commitment_verification", {}).get("pre_cutoff_evidence", {}).get("verified") is True)
            checks["remote_recovered_bundle_keeps_committed_precutoff_time"] = bool(
                rrv.get("actual_publication_time_utc") == t3_s and
                rbundle.get("published_at_utc") == t3_s and
                rrv.get("fresh_clock_after_cutoff") is True and
                rrv.get("new_late_lock_created") is False)

            # Aborted committed journal rejected before writes.
            store = reservations.GitRefCommitmentRegistry(case["bare"])
            store.abort("primary", 2026, 17, doc["journal_sha256"],
                        "targeted abort check", late_s)
            arec = _expect(
                recovery.recover_from_journal, case["journal"],
                evidence_store=case["inputs"]["store_root"], now_utc=late_s,
                pinned_remote=case["bare"])
            checks["remote_aborted_journal_rejected"] = bool(
                arec["rejected"] and
                "expired or aborted" in (arec["error"] or "").lower())

            # Missing remote commitment ref: uncommitted journal rejected.
            un = remote_cases["unsent"]
            commit_ref = ("refs/ats40-recovery-commitments/2026/week-17/primary")
            subprocess.run(["git", "--git-dir", un["bare"], "update-ref", "-d",
                            commit_ref], check=True)
            urec = _expect(
                recovery.recover_from_journal, un["journal"],
                evidence_store=un["inputs"]["store_root"], now_utc=late_s,
                pinned_remote=un["bare"])
            checks["remote_uncommitted_journal_rejected_before_write"] = bool(
                urec["rejected"] and
                "uncommitted recovery journal" in (urec["error"] or "") and
                not (un["root"] / "2026/week-17/lock.json").exists())
            details["remote_cases"] = {
                "refs_committed": case["refs"],
                "refs_unsent": un["refs"],
                "committed_recovery_status": rrv.get("status"),
                "committed_recovery_error": rrec["error"],
                "committed_bundle_published_at_utc": rbundle.get("published_at_utc") if rbundle else None,
                "abort_error": arec["error"],
                "uncommitted_error": urec["error"],
                "commitment_verification": rrv.get("commitment_verification"),
            }

            # ---- E. Mandatory official recovery journals ----
            cfg = p40.week_config(2026, 17)
            o_open = parse_utc(cfg["window_open_utc"])
            o_lock = o_open + timedelta(minutes=30)
            o_cut = parse_utc(cfg["cutoff_utc"])
            o_now = o_open + timedelta(hours=1)
            o_inputs = rehearsals.make_week_inputs(
                base / "official_mandatory_inputs", 17, tsas, o_now, o_lock,
                o_open, o_cut)
            o_payload = copy.deepcopy(o_inputs["payload"])
            o_payload["synthetic_rehearsal"] = False
            o_payload["synthetic_only"] = False
            production = copy.deepcopy(o_inputs["anchors"])
            no_remote = base / "unused_official_registry.git"
            for mode in ("primary", "path"):
                calls = []
                with mock.patch.object(operational.custody, "load_anchors",
                                       side_effect=lambda: production):
                    if mode == "primary":
                        out = _expect(
                            operational.publish_strict, base / "official_nojournal_primary",
                            o_payload, o_inputs["manifest"], o_inputs["path_shadow"],
                            o_inputs["cutoff_s"], o_inputs["schedule"],
                            production,
                            reservation.GitRefReservationRegistry(
                                str(no_remote), ref_prefix="refs/ats40-test-official"),
                            "official-nojournal", season=2026, week=17,
                            now_utc=o_inputs["now_s"],
                            window_open_utc=o_inputs["open_s"], official=True,
                            evidence_store=o_inputs["store_root"],
                            preferred=preferred, retries=1,
                            issuer=lambda *a, **k: calls.append(1))
                    else:
                        out = _expect(
                            operational.publish_path_strict,
                            base / "official_nojournal_path",
                            o_inputs["path_shadow"], o_payload,
                            o_inputs["manifest"], o_inputs["cutoff_s"],
                            production,
                            reservation.GitRefReservationRegistry(
                                str(no_remote), ref_prefix="refs/ats40-test-official"),
                            "official-nojournal-path", season=2026, week=17,
                            now_utc=o_inputs["now_s"],
                            window_open_utc=o_inputs["open_s"], official=True,
                            evidence_store=o_inputs["store_root"],
                            preferred=preferred, retries=1,
                            issuer=lambda *a, **k: calls.append(1),
                            warning="OFFICIAL NO JOURNAL PROBE. NO BET.")
                checks[f"official_{mode}_requires_mandatory_recovery_journal"] = bool(
                    out["rejected"] and
                    "mandatory recovery journal" in (out["error"] or "") and
                    calls == [] and
                    not _has_archive_files(base / f"official_nojournal_{mode}") and
                    not no_remote.exists())
                details[f"official_nojournal_{mode}"] = {
                    "error": out["error"], "issuer_calls": len(calls),
                    "remote_exists": no_remote.exists(),
                    "archive_files": _has_archive_files(base / f"official_nojournal_{mode}"),
                }

            # ---- F. Actual SIGKILL recovery with committed journal after cutoff ----
            for mode, stage in (("primary", "before_shadow"),
                                ("path", "path_before_archive")):
                sbase = base / f"sigkill_{mode}"
                proc = repair_recovery_checks._run_child(stage, sbase, mode)
                journal = sbase / "journal.json"
                doc = _read_json(journal) if journal.exists() else None
                cutoff_j = parse_utc(doc["cutoff_utc"]) if doc else cutoff_dt
                late_j = zulu(cutoff_j + timedelta(hours=1))
                root = sbase / ("archive" if mode == "primary" else "path_archive")
                rec = _expect(
                    recovery.recover_from_journal, journal,
                    evidence_store=sbase / "inputs/store", now_utc=late_j)
                rv = rec["value"] if isinstance(rec["value"], dict) else {}
                bundle = _read_json(root / "2026/week-17/timestamps.json")
                checks[f"{mode}_actual_sigkill_child_killed"] = bool(
                    proc.returncode == -9)
                checks[f"{mode}_actual_sigkill_committed_journal_exists"] = bool(
                    doc is not None and doc.get("version") == "ats40-recovery-journal-2.0" and
                    isinstance(doc.get("commitment"), dict) and
                    isinstance(doc.get("commitment_store"), dict))
                checks[f"{mode}_actual_sigkill_recovered_after_cutoff"] = bool(
                    not rec["rejected"] and rv.get("status") == "recovered" and
                    rv.get("verification", {}).get("verified") is True and
                    rv.get("fresh_trusted_time_utc") == late_j and
                    rv.get("fresh_clock_after_cutoff") is True and
                    rv.get("new_late_lock_created") is False)
                checks[f"{mode}_actual_sigkill_bundle_keeps_committed_precutoff_time"] = bool(
                    doc is not None and bundle is not None and
                    rv.get("actual_publication_time_utc") == doc["publication_time_utc"] and
                    bundle.get("published_at_utc") == doc["publication_time_utc"] and
                    parse_utc(bundle["published_at_utc"]) < cutoff_j)
                details[f"sigkill_{mode}"] = {
                    "returncode": proc.returncode,
                    "journal_exists": journal.exists(),
                    "recovery_error": rec["error"],
                    "status": rv.get("status"),
                    "fresh_trusted_time_utc": rv.get("fresh_trusted_time_utc"),
                    "fresh_clock_after_cutoff": rv.get("fresh_clock_after_cutoff"),
                    "new_late_lock_created": rv.get("new_late_lock_created"),
                    "journal_publication_time_utc": doc.get("publication_time_utc") if doc else None,
                    "bundle_published_at_utc": bundle.get("published_at_utc") if bundle else None,
                }

    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-recovery-commitment-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks),
        "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks,
        "details": details,
    }
