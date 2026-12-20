#!/usr/bin/env python3
"""Live synthetic timestamp-custody test for Pareto 3.1.

Calls the real free RFC 3161 timestamp authorities and the real public
OpenTimestamps calendars using a clearly marked synthetic rehearsal binding.
It never creates a real Week 16 lock, never touches production, and never uses
a paid service. NO BET.

Artifacts and logs are written under --out-dir for audit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import timestamp_custody as tc

UTC = timezone.utc
REAL_DEADLINE = datetime(2026, 12, 23, 16, 0, tzinfo=UTC)
PUBLIC_OTS_BASE = "https://raw.githubusercontent.com/opentimestamps/opentimestamps-client/master/examples/"


def log(message: str) -> None:
    stamp = tc.iso_z(tc.utc_now())
    print(f"[{stamp}] {message}", flush=True)


def write_json(path: Path, obj: Any) -> None:
    tc.write_once(path, (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode("utf-8"))


def _openssl(args: List[str], cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    proc = subprocess.run(["openssl", *args], cwd=cwd, capture_output=True, text=True, env=env, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"openssl {' '.join(args)} failed: {proc.stdout} {proc.stderr}")
    return proc


def create_fixture(
    out_dir: Path,
    name: str,
    *,
    locked: datetime,
    cutoff: datetime,
    tag: str,
) -> Dict[str, Any]:
    directory = out_dir / name
    directory.mkdir(parents=True, exist_ok=False)
    lock = {
        "week": 16,
        "locked": tc.iso_z(locked),
        "cut": tc.iso_z(cutoff),
        "fixture": f"SYNTHETIC_P31_LIVE_TEST_{tag}_NOT_A_REAL_LOCK",
        "games": [],
    }
    lock_path = directory / "pilot-16.json"
    lock_path.write_text(json.dumps(lock, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    model_b_path = directory / "model_b_synthetic.json"
    model_b_path.write_text(
        json.dumps({"synthetic": "NOT_A_REAL_MODEL_B", "tag": tag}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    handoff = {
        "version": "1",
        "status": "AWAITING_INDEPENDENT_RECEIPT",
        "week": 16,
        "locked": tc.iso_z(locked),
        "cutoff": tc.iso_z(cutoff),
        "lock_file": lock_path.name,
        "lock_sha256": tc.sha256_file(lock_path),
        "canonical_digest": tc.canonical_lock_digest(lock),
        "execution_commit": "a" * 40,
        "source_manifest_file": "source_snapshot_manifest.csv",
        "source_manifest_sha256": hashlib.sha256(f"synthetic-source-manifest-{tag}".encode()).hexdigest(),
        "snapshot_dir": "source_snapshots",
        "snapshot_bundle_sha256": hashlib.sha256(f"synthetic-snapshot-bundle-{tag}".encode()).hexdigest(),
        "collector": "collector-test",
        "reviewer": "reviewer-test",
    }
    handoff_path = directory / "handoff.json"
    handoff_path.write_text(json.dumps(handoff, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    binding = tc.make_binding(
        handoff,
        lock_path=lock_path,
        model_b_path=model_b_path,
        model_b_commit="d" * 40,
        rehearsal=True,
    )
    binding_path = directory / "binding.json"
    tc.write_once(binding_path, tc.binding_bytes(binding))
    return {
        "directory": directory,
        "lock_path": lock_path,
        "model_b_path": model_b_path,
        "handoff_path": handoff_path,
        "handoff": handoff,
        "binding_path": binding_path,
        "binding": binding,
    }


def make_rogue_tsa(directory: Path) -> Dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=False)
    root_key = directory / "root.key"
    root_cert = directory / "root.pem"
    tsa_key = directory / "tsa.key"
    tsa_cert = directory / "tsa.pem"
    _openssl([
        "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(root_key),
        "-out", str(root_cert), "-days", "2", "-subj", "/CN=P31 Synthetic Rogue Root",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
    ])
    ext = directory / "tsa.ext"
    ext.write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature\n"
        "extendedKeyUsage=critical,timeStamping\n"
        "subjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid,issuer\n",
        encoding="utf-8",
    )
    csr = directory / "tsa.csr"
    _openssl([
        "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tsa_key),
        "-out", str(csr), "-subj", "/CN=P31 Synthetic Rogue TSA",
    ])
    _openssl([
        "x509", "-req", "-in", str(csr), "-CA", str(root_cert), "-CAkey", str(root_key),
        "-CAcreateserial", "-out", str(tsa_cert), "-days", "2", "-extfile", str(ext),
    ])
    serial = directory / "tsaserial"
    config = directory / "tsa.cnf"
    config.write_text(
        "[ tsa ]\n"
        "default_tsa = tsa_config1\n"
        "[ tsa_config1 ]\n"
        f"dir = {directory}\n"
        "serial = $dir/tsaserial\n"
        "crypto_device = builtin\n"
        "signer_cert = $dir/tsa.pem\n"
        "certs = $dir/root.pem\n"
        "signer_key = $dir/tsa.key\n"
        "signer_digest = sha256\n"
        "default_policy = 1.2.3.4.1\n"
        "other_policies = 1.2.3.4.5.6\n"
        "digests = sha256, sha384, sha512\n"
        "accuracy = secs:1, millisecs:500, microsecs:100\n"
        "clock_precision_digits = 0\n"
        "ordering = yes\n"
        "tsa_name = yes\n"
        "ess_cert_id_chain = yes\n"
        "ess_cert_id_alg = sha256\n",
        encoding="utf-8",
    )

    def respond(request: Path, response: Path) -> None:
        serial.write_text("01\n", encoding="ascii")
        _openssl([
            "ts", "-reply", "-config", str(config), "-queryfile", str(request), "-out", str(response),
        ], cwd=directory)

    return {"root": root_cert, "tsa": tsa_cert, "respond": respond}


def expect_rejection(code_expected: Any, factory) -> Dict[str, Any]:
    allowed = {code_expected} if isinstance(code_expected, str) else set(code_expected)
    try:
        factory()
    except tc.CustodyError as exc:
        return {
            "expected_codes": sorted(allowed),
            "rejected": True,
            "code": exc.code,
            "detail": exc.detail,
            "matched": exc.code in allowed,
        }
    except Exception as exc:  # unexpected crash is a failed test, not a rejection
        return {
            "expected_codes": sorted(allowed),
            "rejected": False,
            "error": f"{type(exc).__name__}: {exc}",
            "matched": False,
        }
    return {
        "expected_codes": sorted(allowed),
        "rejected": False,
        "matched": False,
        "detail": "operation unexpectedly succeeded",
    }


def verify_public_confirmed_ots(timeout: int) -> Dict[str, Any]:
    """Fetch the public OpenTimestamps hello-world example and verify its real proof."""
    with tempfile.TemporaryDirectory(prefix="p31-public-ots-") as tmp:
        tmpdir = Path(tmp)
        file_path = tmpdir / "hello-world.txt"
        proof_path = tmpdir / "hello-world.txt.ots"
        for name, target in (("hello-world.txt", file_path), ("hello-world.txt.ots", proof_path)):
            url = PUBLIC_OTS_BASE + name
            request = urllib.request.Request(url, headers={"User-Agent": "ForecastEdge-Pareto31-TimestampCustody"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(1_000_000)
            target.write_bytes(data)
        file_digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
        proof = tc.load_ots_proof(proof_path)
        if proof.file_digest.hex() != file_digest:
            return {"status": "FAILED", "reason": "public example file digest differs from proof digest"}
        locked = datetime(2015, 1, 1, tzinfo=UTC)
        cutoff = datetime(2016, 1, 1, tzinfo=UTC)
        result = tc.verify_ots_digest(
            proof_path,
            bytes.fromhex(file_digest),
            locked=locked,
            cutoff=cutoff,
            now=tc.utc_now(),
            header_provider=None,
        )
        return {
            "status": "PASS",
            "note": "External public OpenTimestamps example, not Week 16 evidence. Used only to test confirmed proof verification against live Bitcoin block explorers.",
            "sources": [PUBLIC_OTS_BASE + "hello-world.txt", PUBLIC_OTS_BASE + "hello-world.txt.ots"],
            "file_sha256": file_digest,
            "proof_sha256": tc.sha256_file(proof_path),
            "expected_window": {"locked": tc.iso_z(locked), "cutoff": tc.iso_z(cutoff)},
            "verification": result,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()

    out_dir: Path = args.out_dir.resolve()
    if out_dir.exists() and any(out_dir.iterdir()):
        print(f"refusing to reuse non-empty output directory: {out_dir}", file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    start = tc.utc_now().replace(microsecond=0)
    log(f"live synthetic test start {tc.iso_z(start)}; openssl={subprocess.run(['openssl', 'version'], capture_output=True, text=True).stdout.strip()}")
    report: Dict[str, Any] = {
        "test": "pareto31-live-synthetic",
        "started_utc": tc.iso_z(start),
        "python": platform.python_version(),
        "openssl": subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.strip(),
        "note": "SYNTHETIC REHEARSAL ONLY. Not a real Week 16 lock, receipt or prediction.",
        "positive": {},
        "negative": [],
        "overall": "FAIL",
    }
    failures: List[str] = []

    locked = start - timedelta(minutes=5)
    cutoff = REAL_DEADLINE
    if not (locked < start < cutoff):
        log("refusing: current time is outside the synthetic fixture deadline")
        return 2
    main_fx = create_fixture(
        out_dir, "fixture", locked=locked, cutoff=cutoff, tag="MAIN",
    )
    binding_path = main_fx["binding_path"]
    binding = main_fx["binding"]
    report["fixture"] = {
        "binding_path": str(binding_path),
        "binding_sha256": tc.sha256_file(binding_path),
        "binding": binding,
        "rehearsal": binding["rehearsal"],
        "note": "Synthetic fixture. Locked time is synthetic; cutoff is the real 2026-12-23T16:00:00Z deadline.",
    }
    log(f"binding sha256={report['fixture']['binding_sha256']} locked={binding['locked']} cutoff={binding['cutoff']} rehearsal={binding['rehearsal']}")

    # --- Live RFC 3161 requests and verification -----------------------
    rfc_results: List[Dict[str, Any]] = []
    receipt_items: List[Dict[str, Any]] = []
    for authority in ("freetsa", "open-tsa", "sigstore"):
        log(f"RFC3161 live request: {authority}")
        entry: Dict[str, Any] = {"authority": authority, "ok": False}
        req = out_dir / f"rfc3161_{authority}.tsq"
        resp = out_dir / f"rfc3161_{authority}.tsr"
        try:
            request_info = tc.create_rfc3161_request(binding_path, req)
            fetched = tc.request_rfc3161_timestamp(authority, req, resp, timeout=args.timeout)
            verified = tc.verify_rfc3161_receipt(
                authority, resp, binding_path, req, now=tc.utc_now()
            )
            entry.update({
                "ok": True, "request": request_info, "fetch": fetched, "verified": verified,
            })
            write_json(out_dir / f"rfc3161_{authority}.json", entry)
            receipt_items.append({"authority": authority, "response": resp, "request": req})
            log(f"  verified {authority}: gen_time={verified['gen_time']} imprint={verified['message_imprint'][:12]}...")
        except tc.CustodyError as exc:
            entry["error"] = str(exc)
            entry["code"] = exc.code
            write_json(out_dir / f"rfc3161_{authority}.json", entry)
            failures.append(f"RFC3161 {authority}: {exc}")
            log(f"  FAILED {authority}: {exc}")
        rfc_results.append(entry)
    report["positive"]["rfc3161"] = rfc_results

    if receipt_items:
        try:
            bundle = tc.verify_timestamp_bundle(
                binding_path,
                rfc3161=receipt_items,
                require_rfc3161=1,
                allow_rehearsal=True,
                now=tc.utc_now(),
                handoff=main_fx["handoff"],
                lock_path=main_fx["lock_path"],
                model_b_path=main_fx["model_b_path"],
            )
            write_json(out_dir / "bundle_verification.json", bundle)
            report["positive"]["bundle"] = {
                "status": bundle["status"],
                "binding_sha256": bundle["binding_sha256"],
                "rfc3161_count": len(bundle["rfc3161"]),
                "ots": bundle["ots"],
                "materials": bundle["materials"],
            }
            log(f"bundle verified with {len(bundle['rfc3161'])} RFC3161 receipts")
            if len(bundle["rfc3161"]) != 3:
                failures.append(f"bundle had only {len(bundle['rfc3161'])}/3 RFC3161 receipts")
        except tc.CustodyError as exc:
            report["positive"]["bundle"] = {"status": "REJECTED", "code": exc.code, "error": str(exc)}
            failures.append(f"bundle verification: {exc}")
            log(f"  bundle FAILED: {exc}")
    else:
        report["positive"]["bundle"] = {"status": "SKIPPED", "reason": "no live RFC3161 receipts"}
        failures.append("no live RFC3161 receipts were verified")

    # --- Live negative tests -------------------------------------------
    negative_dir = out_dir / "negative"
    negative_dir.mkdir()
    if rfc_results and rfc_results[0].get("ok"):
        altered = dict(binding, collector="altered-collector")
        altered_path = negative_dir / "altered_binding.json"
        altered_path.write_bytes(tc.binding_bytes(altered))
        neg = expect_rejection(
            "TSA_IMPRINT_MISMATCH",
            lambda: tc.verify_rfc3161_receipt(
                "freetsa", out_dir / "rfc3161_freetsa.tsr", altered_path,
                out_dir / "rfc3161_freetsa.tsq", now=tc.utc_now(),
            ),
        )
        neg["test"] = "altered_binding_with_live_freetsa_token"
        report["negative"].append(neg)
        log(f"negative altered binding: {neg}")
        if not neg["matched"]:
            failures.append("altered binding live rejection test did not match")

        forged = negative_dir / "forged_freetsa.tsr"
        data = bytearray((out_dir / "rfc3161_freetsa.tsr").read_bytes())
        data[-1] ^= 0x01
        forged.write_bytes(bytes(data))
        neg = expect_rejection(
            {"TSA_SIGNATURE_INVALID", "TSA_TOKEN_INVALID", "TSA_RESPONSE_INVALID"},
            lambda: tc.verify_rfc3161_receipt(
                "freetsa", forged, binding_path, out_dir / "rfc3161_freetsa.tsq", now=tc.utc_now(),
            ),
        )
        neg["test"] = "forged_live_freetsa_token_signature"
        report["negative"].append(neg)
        log(f"negative forged token: {neg}")
        if not neg["matched"]:
            failures.append("forged token live rejection test did not match")

    # Untrusted locally generated TSA response against the pinned FreeTSA root.
    log("negative test: local untrusted TSA response against pinned FreeTSA trust")
    rogue = make_rogue_tsa(negative_dir / "rogue_tsa")
    rogue_req = negative_dir / "rogue_req.tsq"
    rogue_resp = negative_dir / "rogue_resp.tsr"
    tc.create_rfc3161_request(binding_path, rogue_req)
    rogue["respond"](rogue_req, rogue_resp)
    neg = expect_rejection(
        "TSA_CERT_INVALID",
        lambda: tc.verify_rfc3161_receipt(
            "freetsa", rogue_resp, binding_path, rogue_req, now=tc.utc_now(),
        ),
    )
    neg["test"] = "untrusted_local_tsa_certificate"
    report["negative"].append(neg)
    log(f"negative untrusted cert: {neg}")
    if not neg["matched"]:
        failures.append("untrusted certificate rejection test did not match")

    # Live late receipt: FreeTSA timestamp now, binding cutoff in the past.
    log("negative test: live late receipt (cutoff before TSA time)")
    late_fx = create_fixture(
        negative_dir, "late_fixture",
        locked=start - timedelta(hours=2), cutoff=start - timedelta(minutes=30), tag="LATE",
    )
    late_req = late_fx["directory"] / "late_req.tsq"
    late_resp = late_fx["directory"] / "late_resp.tsr"
    try:
        tc.create_rfc3161_request(late_fx["binding_path"], late_req)
        tc.request_rfc3161_timestamp("freetsa", late_req, late_resp, timeout=args.timeout)
        neg = expect_rejection(
            "LATE_RECEIPT",
            lambda: tc.verify_rfc3161_receipt(
                "freetsa", late_resp, late_fx["binding_path"], late_req, now=tc.utc_now(),
            ),
        )
    except tc.CustodyError as exc:
        neg = {"rejected": False, "matched": False, "error": str(exc), "expected_codes": ["LATE_RECEIPT"]}
    neg["test"] = "live_late_freetsa_receipt_past_cutoff"
    report["negative"].append(neg)
    log(f"negative late receipt: {neg}")
    if not neg["matched"]:
        failures.append("live late receipt rejection test did not match")

    # Live before-lock receipt: FreeTSA timestamp now, binding lock in the future.
    log("negative test: live receipt before lock")
    early_fx = create_fixture(
        negative_dir, "early_fixture",
        locked=start + timedelta(minutes=30), cutoff=start + timedelta(hours=2), tag="EARLY",
    )
    early_req = early_fx["directory"] / "early_req.tsq"
    early_resp = early_fx["directory"] / "early_resp.tsr"
    try:
        tc.create_rfc3161_request(early_fx["binding_path"], early_req)
        tc.request_rfc3161_timestamp("freetsa", early_req, early_resp, timeout=args.timeout)
        neg = expect_rejection(
            "RECEIPT_BEFORE_LOCK",
            lambda: tc.verify_rfc3161_receipt(
                "freetsa", early_resp, early_fx["binding_path"], early_req, now=tc.utc_now(),
            ),
        )
    except tc.CustodyError as exc:
        neg = {"rejected": False, "matched": False, "error": str(exc), "expected_codes": ["RECEIPT_BEFORE_LOCK"]}
    neg["test"] = "live_freetsa_receipt_before_lock"
    report["negative"].append(neg)
    log(f"negative before-lock receipt: {neg}")
    if not neg["matched"]:
        failures.append("live before-lock receipt rejection test did not match")

    # --- Live OpenTimestamps submission, pending rejection, upgrade -----
    log("OpenTimestamps live submission to public calendars")
    ots_path = out_dir / "binding.ots"
    ots_report: Dict[str, Any] = {"status": "NOT_RUN"}
    try:
        submission = tc.stamp_ots_binding(
            binding_path, ots_path, timeout=args.timeout, min_success=2,
        )
        write_json(out_dir / "ots_submission.json", submission)
        ots_report = {
            "submission": {
                "status": submission["status"],
                "proof_path": submission["proof_path"],
                "proof_sha256": submission["proof_sha256"],
                "binding_sha256": submission["binding_sha256"],
                "calendars": submission["calendars"],
                "confirmed": False,
            },
            "immediate_verification": None,
            "after_upgrade": None,
        }
        log(f"  submitted to {sum(1 for c in submission['calendars'] if c['ok'])}/4 calendars; pending proof saved")
        pending_neg = expect_rejection(
            "OTS_UNCONFIRMED",
            lambda: tc.verify_ots_receipt(ots_path, binding_path, now=tc.utc_now()),
        )
        pending_neg["test"] = "live_pending_ots_proof_rejected_as_unconfirmed"
        ots_report["immediate_verification"] = pending_neg
        report["negative"].append(pending_neg)
        log(f"  immediate verification: {pending_neg}")
        if not pending_neg["matched"]:
            failures.append("pending OTS proof rejection test did not match")

        proof = tc.load_ots_proof(ots_path)
        upgraded_proof, changed, attempts = tc.upgrade_ots_proof(proof, timeout=args.timeout)
        upgrade_info = {
            "changed": changed,
            "attempts": attempts,
        }
        if changed:
            upgraded_path = out_dir / "binding.upgraded.ots"
            tc.write_ots_proof(upgraded_path, upgraded_proof)
            upgrade_info["proof_path"] = str(upgraded_path)
            upgrade_info["proof_sha256"] = tc.sha256_file(upgraded_path)
            try:
                ots_report["after_upgrade"] = tc.verify_ots_receipt(
                    upgraded_path, binding_path, now=tc.utc_now(),
                )
                log("  OTS confirmed after upgrade and verified")
            except tc.CustodyError as exc:
                ots_report["after_upgrade"] = {"status": "REJECTED", "code": exc.code, "error": str(exc)}
                log(f"  OTS upgrade not yet confirmed: {exc}")
        else:
            log("  OTS proof is still pending; no upgrade available yet")
        ots_report["upgrade"] = upgrade_info
    except tc.CustodyError as exc:
        ots_report = {"status": "FAILED", "code": exc.code, "error": str(exc)}
        failures.append(f"OpenTimestamps live submission: {exc}")
        log(f"  OTS live submission FAILED: {exc}")
    report["positive"]["ots"] = ots_report

    # --- Public confirmed OTS example against live block explorers ------
    log("public confirmed OpenTimestamps example verification against live block explorers")
    try:
        example = verify_public_confirmed_ots(args.timeout)
        report["positive"]["public_ots_example"] = example
        log(f"  public example: {example.get('status')} height={((example.get('verification') or {}).get('attestations') or [{}])[0].get('height')}")
        if example.get("status") != "PASS":
            failures.append("public confirmed OTS example failed")
    except Exception as exc:
        report["positive"]["public_ots_example"] = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
        failures.append(f"public confirmed OTS example: {exc}")
        log(f"  public example FAILED: {exc}")

    report["failures"] = failures
    report["finished_utc"] = tc.iso_z(tc.utc_now())
    report["overall"] = "PASS" if not failures else "FAIL"
    write_json(out_dir / "live_report.json", report)
    log(f"overall={report['overall']} failures={len(failures)}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
