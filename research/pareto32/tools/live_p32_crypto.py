#!/usr/bin/env python3
"""Live Pareto 3.2 cryptographic evidence run.

Uses only free public RFC 3161 timestamp authorities and clearly marked
rehearsal/current-time synthetic fixtures (NOT a real Week 16 lock). It
exercises the exact Pareto 3.2 timestamp policy: at least two distinct trusted
RFC 3161 receipts with original requests, real OpenSSL signature/chain
verification against pinned roots, and real source manifest + snapshot bundle
verification. NO BET. No production writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3", HERE.parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import timestamp_custody as tc  # noqa: E402
import integration  # noqa: E402

UTC = timezone.utc
AUTHORITIES = ("freetsa", "open-tsa", "sigstore")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def make_fixture(out_dir: Path, now: datetime):
    directory = out_dir / "fixture"
    directory.mkdir(parents=True, exist_ok=False)
    snap_dir = directory / "source_snapshots"
    snap_dir.mkdir()
    snapshot = snap_dir / "p32_synthetic_source.txt"
    snapshot.write_text("Pareto 3.2 live crypto synthetic source snapshot - NOT REAL EVIDENCE\n", encoding="utf-8")
    digest = tc.sha256_file(snapshot)
    captured = tc.iso_z(now - timedelta(minutes=1))
    manifest = directory / "source_snapshot_manifest.csv"
    manifest.write_text(
        "source_id,team,game,evidence_type,source_url,source_published_utc,captured_utc,"
        "snapshot_file,sha256,reviewer_id,reviewed_official,notes\n"
        f"p32-live-crypto,,,raw,https://example.invalid/p32-live-crypto,,{captured},"
        f"{snapshot.name},{digest},tester,false,SYNTHETIC REHEARSAL ONLY NOT REAL EVIDENCE\n",
        encoding="utf-8",
    )
    bundle_digest = hashlib.sha256(f"{snapshot.name}:{digest}".encode("utf-8")).hexdigest()
    locked = (now - timedelta(minutes=30)).replace(microsecond=0)
    cutoff = (now + timedelta(minutes=30)).replace(microsecond=0)
    lock = {
        "week": 16, "locked": tc.iso_z(locked), "cut": tc.iso_z(cutoff),
        "fixture": "SYNTHETIC_P32_LIVE_CRYPTO_NOT_A_REAL_LOCK", "games": [],
    }
    lock_path = directory / "pilot-16.json"
    lock_path.write_text(json.dumps(lock, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    model_b = directory / "model_b_synthetic.json"
    model_b.write_text(json.dumps({"synthetic": "NOT_REAL_MODEL_B", "purpose": "p32-live-crypto"}) + "\n", encoding="utf-8")
    handoff = {
        "version": "1", "status": "SYNTHETIC_P32_LIVE_CRYPTO_NOT_A_REAL_HANDOFF",
        "week": 16, "locked": lock["locked"], "cutoff": lock["cut"],
        "lock_file": lock_path.name, "lock_sha256": tc.sha256_file(lock_path),
        "canonical_digest": tc.canonical_lock_digest(lock), "execution_commit": "a" * 40,
        "source_manifest_file": manifest.name,
        "source_manifest_sha256": tc.sha256_file(manifest),
        "snapshot_dir": snap_dir.name, "snapshot_bundle_sha256": bundle_digest,
        "collector": "collector-live-crypto-test", "reviewer": "reviewer-live-crypto-test",
    }
    handoff_path = directory / "handoff.json"
    handoff_path.write_text(json.dumps(handoff, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    binding = tc.make_binding(handoff, lock_path=lock_path, model_b_path=model_b,
                              model_b_commit="d" * 40, rehearsal=True)
    binding_path = directory / "binding.json"
    tc.write_once(binding_path, tc.binding_bytes(binding))
    return {
        "directory": directory, "binding_path": binding_path, "handoff": handoff,
        "lock_path": lock_path, "model_b_path": model_b, "manifest_path": manifest,
        "snapshot_dir": snap_dir, "snapshot": snapshot, "binding": binding,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--timeout", type=int, default=25)
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC).replace(microsecond=0)
    fx = make_fixture(out_dir, now)
    report = {
        "purpose": "Pareto 3.2 live dual RFC 3161 + source manifest cryptographic test (synthetic, NOT real lock)",
        "started_utc": tc.iso_z(now),
        "binding_sha256": tc.sha256_file(fx["binding_path"]),
        "authorities": {},
        "checks": [],
        "failures": [],
    }

    def check(name: str, ok: bool, detail):
        report["checks"].append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            report["failures"].append(f"{name}: {detail}")

    receipts = []
    for authority in AUTHORITIES:
        req = out_dir / f"{authority}.tsq"
        resp = out_dir / f"{authority}.tsr"
        entry = {"authority": authority}
        try:
            tc.create_rfc3161_request(fx["binding_path"], req, timeout=args.timeout)
            fetch = tc.request_rfc3161_timestamp(authority, req, resp, timeout=args.timeout)
            verified = tc.verify_rfc3161_receipt(
                authority, resp, fx["binding_path"], req, now=tc.utc_now(),
            )
            entry.update({"ok": True, "fetch": fetch, "verified": verified})
            receipts.append({"authority": authority, "response": str(resp), "request": str(req)})
        except Exception as exc:
            entry.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        report["authorities"][authority] = entry

    report["verified_authorities"] = [r["authority"] for r in receipts]
    check("at_least_two_live_rfc3161_verified", len(receipts) >= 2,
          [r["authority"] for r in receipts])
    check("original_requests_retained", all(Path(r["request"]).is_file() and Path(r["request"]).stat().st_size > 50 for r in receipts),
          [r["request"] for r in receipts])

    if len(receipts) >= 2:
        bundle = tc.verify_timestamp_bundle(
            fx["binding_path"], rfc3161=receipts, require_rfc3161=2, require_ots=False,
            allow_rehearsal=True, now=tc.utc_now(), handoff=fx["handoff"],
            lock_path=fx["lock_path"], model_b_path=fx["model_b_path"],
            manifest_path=fx["manifest_path"], snapshot_dir=fx["snapshot_dir"],
        )
        report["bundle"] = {
            "status": bundle["status"], "binding_sha256": bundle["binding_sha256"],
            "rfc3161": bundle["rfc3161"], "materials": bundle["materials"],
            "policy": bundle["policy"],
        }
        check("dual_policy_bundle_verified",
              bundle["status"] == "TIMESTAMP_CUSTODY_VERIFIED" and len(bundle["rfc3161"]) >= 2,
              {"status": bundle["status"], "count": len(bundle["rfc3161"])})
        check("source_manifest_and_bundle_match",
              bundle["materials"].get("source_manifest_match") is True and bundle["materials"].get("snapshot_bundle_match") is True,
              bundle["materials"])
        check("pinned_trust_roots_used", bundle["policy"]["trusted_authorities"] == sorted(tc.PINNED_TSAS),
              bundle["policy"]["trusted_authorities"])

        # Negative: rehearsal binding is still refused by official policy.
        try:
            tc.verify_timestamp_bundle(
                fx["binding_path"], rfc3161=receipts, require_rfc3161=2,
                allow_rehearsal=False, now=tc.utc_now(),
            )
            check("official_policy_rejects_rehearsal", False, "was allowed")
        except tc.CustodyError as exc:
            check("official_policy_rejects_rehearsal", exc.code == "REHEARSAL_BINDING", exc.code)

        # Negative: single receipt cannot meet require_rfc3161=2.
        try:
            tc.verify_timestamp_bundle(
                fx["binding_path"], rfc3161=receipts[:1], require_rfc3161=2,
                allow_rehearsal=True, now=tc.utc_now(),
            )
            check("single_receipt_rejected", False, "was allowed")
        except tc.CustodyError as exc:
            check("single_receipt_rejected", exc.code == "RECEIPT_MISSING", exc.code)

        # Negative: missing original request is rejected by the integrated validator.
        try:
            integration._validate_receipts([{"authority": r["authority"], "response": r["response"]} for r in receipts])
            check("missing_original_request_rejected", False, "was allowed")
        except tc.CustodyError as exc:
            check("missing_original_request_rejected", exc.code == "RECEIPT_INVALID", exc.code)

        # Negative: tampered source snapshot is rejected even with real receipts.
        snapshot = fx["snapshot"]
        original = snapshot.read_bytes()
        snapshot.write_bytes(original + b"tampered\n")
        try:
            tc.verify_timestamp_bundle(
                fx["binding_path"], rfc3161=receipts, require_rfc3161=2,
                allow_rehearsal=True, now=tc.utc_now(), manifest_path=fx["manifest_path"],
                snapshot_dir=fx["snapshot_dir"],
            )
            check("tampered_source_snapshot_rejected", False, "was allowed")
        except tc.CustodyError as exc:
            check("tampered_source_snapshot_rejected", exc.code == "SOURCE_BUNDLE_MISMATCH", exc.code)
        finally:
            snapshot.write_bytes(original)

    report["finished_utc"] = tc.iso_z(tc.utc_now())
    report["overall"] = "PASS" if not report["failures"] else "FAIL"
    write_json(out_dir / "live_p32_crypto_report.json", report)
    print(json.dumps({
        "overall": report["overall"],
        "verified_authorities": report["verified_authorities"],
        "checks": [(c["name"], c["pass"]) for c in report["checks"]],
        "failures": report["failures"],
    }, indent=2))
    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
