"""ATS40-01 deadline-crossing and actual publication-time checks."""
from __future__ import annotations

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals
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


def _expect(fn, *args, **kwargs):
    try:
        value = fn(*args, **kwargs)
    except Exception as exc:
        return {"rejected": True, "error_type": type(exc).__name__,
                "error": str(exc), "value": None}
    return {"rejected": False, "error_type": None, "error": None,
            "value": value}


def _archive_has_files(root, week=17):
    return any((Path(root) / "2026" / f"week-{week:02d}").glob("*"))


def run_deadline_crossing_checks():
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="ats40_deadline_") as td:
        base = Path(td)
        with synthetic_tsa.SyntheticTSA(
                "dl40_tsa_a", "Deadline Operator A") as tsa_a, \
             synthetic_tsa.SyntheticTSA(
                "dl40_tsa_b", "Deadline Operator B") as tsa_b:
            tsas = [tsa_a, tsa_b]
            real_now = datetime.now(timezone.utc).replace(microsecond=0)
            now_dt = real_now + timedelta(seconds=10)
            lock_dt = now_dt - timedelta(minutes=5)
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
            t_ok1 = real_now + timedelta(seconds=6)
            t_ok2 = real_now + timedelta(seconds=7)
            t_ok3 = real_now + timedelta(seconds=8)
            t_cross = cutoff_dt
            preferred = [t.authority_id for t in tsas]

            def run_primary(tag, clock, fault_hook=None):
                calls = []
                reg = reservation.LocalFileRegistry(base / f"reg_{tag}")
                archive_root = base / f"archive_{tag}"
                out = _expect(
                    operational.publish_strict, archive_root, payload, manifest,
                    shadow, cut_s, schedule, anchors, reg, f"holder-{tag}",
                    season=2026, week=17, now_utc=now_s, window_open_utc=open_s,
                    official=False, evidence_store=store_root,
                    preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(tsas, calls=calls),
                    clock=clock, fault_hook=fault_hook)
                return out, calls, archive_root, reg

            def run_path(tag, clock):
                calls = []
                reg = reservation.LocalFileRegistry(base / f"preg_{tag}")
                root = base / f"path_{tag}"
                out = _expect(
                    operational.publish_path_strict, root, shadow, payload,
                    manifest, cut_s, anchors, reg, f"pholder-{tag}",
                    season=2026, week=17, now_utc=now_s, window_open_utc=open_s,
                    official=False, evidence_store=store_root,
                    preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(
                        tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE, calls=calls),
                    warning="SYNTHETIC ATS 4.0 PATH DEADLINE PROBE. NO BET.",
                    clock=clock)
                return out, calls, root, reg

            # 1) Trusted clock crosses cutoff immediately after reservation.
            out, calls, root, reg = run_primary(
                "after_res", SequenceClock([t_cross]))
            checks["primary_deadline_crossing_after_reservation_rejected"] = bool(
                out["rejected"] and "cutoff" in (out["error"] or "").lower() and
                calls == [] and not _archive_has_files(root) and
                reg.read(2026, 17) is not None)
            details["primary_after_reservation"] = out

            # 2) Trusted clock crosses cutoff after TSA network work.
            out, calls, root, reg = run_primary(
                "after_net", SequenceClock([t_ok1, t_cross]))
            checks["primary_deadline_crossing_after_network_rejected"] = bool(
                out["rejected"] and "cutoff" in (out["error"] or "").lower() and
                len(calls) >= 2 and not _archive_has_files(root))
            details["primary_after_network"] = out

            # 3) Trusted clock crosses cutoff immediately before immutable write.
            out, calls, root, reg = run_primary(
                "prewrite", SequenceClock([t_ok1, t_ok2, t_cross]))
            checks["primary_deadline_crossing_before_write_rejected"] = bool(
                out["rejected"] and "cutoff" in (out["error"] or "").lower() and
                not _archive_has_files(root))
            details["primary_before_write"] = out

            # 4) Naive trusted clock is rejected.
            out, calls, root, reg = run_primary(
                "naive", SequenceClock([datetime(2026, 12, 23, 12, 0, 0)]))
            checks["naive_trusted_clock_rejected"] = bool(
                out["rejected"] and calls == [] and not _archive_has_files(root))
            details["naive_clock"] = out

            # 5) Valid primary run records actual trusted publication time.
            seq = SequenceClock([t_ok1, t_ok2, t_ok3])
            out, calls, root, reg = run_primary("valid", seq)
            valid = out["rejected"] is False
            res = out.get("value") or {}
            bundle = None
            if valid:
                bundle = _read_json(root / "2026/week-17/timestamps.json")
            checks["primary_valid_actual_publication_time_recorded"] = bool(
                valid and seq.calls == 3 and
                res.get("actual_publication_time_utc") == zulu(t_ok3) and
                res.get("written_at_utc") == zulu(t_ok3) and
                res.get("trusted_time_rechecks", {}).get("trusted_clock_rechecks") == 4 and
                res.get("operational_gate", {}).get("post_receipt_crypto")
                .get("cryptographic_timestamp_proof", {}).get("openssl_rfc3161_verified")
                is True and bundle is not None and
                bundle.get("published_at_utc") == zulu(t_ok3))
            details["primary_valid"] = {
                "error": out.get("error"),
                "actual_publication_time_utc": res.get("actual_publication_time_utc"),
                "trusted_time_rechecks": res.get("trusted_time_rechecks"),
                "bundle_published_at_utc": (
                    bundle.get("published_at_utc") if bundle else None),
                "clock_calls": seq.calls,
            }

            # 6) Path trusted clock crossing after network rejected.
            out, calls, root, reg = run_path(
                "after_net", SequenceClock([t_ok1, t_cross]))
            checks["path_deadline_crossing_after_network_rejected"] = bool(
                out["rejected"] and "cutoff" in (out["error"] or "").lower() and
                len(calls) >= 2 and not _archive_has_files(root))
            details["path_after_network"] = out

            # 7) Path trusted clock crossing before write rejected.
            out, calls, root, reg = run_path(
                "prewrite", SequenceClock([t_ok1, t_ok2, t_cross]))
            checks["path_deadline_crossing_before_write_rejected"] = bool(
                out["rejected"] and not _archive_has_files(root))
            details["path_before_write"] = out

            # 8) Valid Path run records actual trusted publication time.
            seq = SequenceClock([t_ok1, t_ok2, t_ok3])
            out, calls, root, reg = run_path("valid", seq)
            pvalid = out["rejected"] is False
            pres = out.get("value") or {}
            pbundle = None
            if pvalid:
                pbundle = _read_json(root / "2026/week-17/timestamps.json")
            checks["path_valid_actual_publication_time_recorded"] = bool(
                pvalid and seq.calls == 3 and
                pres.get("actual_publication_time_utc") == zulu(t_ok3) and
                pres.get("written_at_utc") == zulu(t_ok3) and
                pres.get("reservation_policy", {}).get("shared_remote_atomic") is False and
                pbundle is not None and
                pbundle.get("written_at_utc") == zulu(t_ok3) and
                pbundle.get("published_at_utc") == zulu(t_ok3))
            details["path_valid"] = {
                "error": out.get("error"),
                "actual_publication_time_utc": pres.get("actual_publication_time_utc"),
                "bundle_written_at_utc": (
                    pbundle.get("written_at_utc") if pbundle else None),
                "clock_calls": seq.calls,
            }
    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-repair-deadline-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks), "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks, "details": details,
    }


def _read_json(path):
    import json
    return json.loads(Path(path).read_text(encoding="utf-8"))
