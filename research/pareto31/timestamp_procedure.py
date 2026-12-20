#!/usr/bin/env python3
"""Command line procedure for Pareto 3.1 timestamp custody.

Research only. NO BET. No ATS logic, paid services or production writes.

Commands:
  bind             Build canonical binding from a Pareto 3.0 lock + handoff.
  request-rfc3161  Request live free RFC 3161 timestamps and verify them.
  stamp-ots        Submit the binding SHA-256 to OpenTimestamps calendars.
  upgrade-ots      Ask approved calendars to upgrade a pending OTS proof.
  verify           Verify the complete timestamp custody bundle.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import timestamp_custody as tc


def _print(payload: Any, code: int = 0) -> int:
    print(json.dumps(payload, sort_keys=True, indent=2))
    return code


def _parse_receipt(spec: str) -> Dict[str, Any]:
    parts = spec.split(":")
    if len(parts) not in (2, 3) or not parts[0] or not parts[1]:
        raise tc.CustodyError("INVALID_ARGUMENT", "use authority:response[:request]")
    return {
        "authority": parts[0],
        "response": parts[1],
        "request": parts[2] if len(parts) == 3 and parts[2] else None,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_bind = sub.add_parser("bind")
    p_bind.add_argument("--handoff", type=Path, required=True)
    p_bind.add_argument("--lock", type=Path, required=True)
    p_bind.add_argument("--model-b", type=Path, required=True)
    p_bind.add_argument("--model-b-commit", required=True)
    p_bind.add_argument("--out", type=Path, required=True)
    p_bind.add_argument("--rehearsal", action="store_true", help="Mark a synthetic rehearsal binding")

    p_req = sub.add_parser("request-rfc3161")
    p_req.add_argument("--binding", type=Path, required=True)
    p_req.add_argument("--authority", action="append", choices=["freetsa", "open-tsa", "sigstore", "all"])
    p_req.add_argument("--out-dir", type=Path, required=True)
    p_req.add_argument("--timeout", type=int, default=30)

    p_stamp = sub.add_parser("stamp-ots")
    p_stamp.add_argument("--binding", type=Path, required=True)
    p_stamp.add_argument("--out", type=Path, required=True)
    p_stamp.add_argument("--timeout", type=int, default=20)
    p_stamp.add_argument("--min-success", type=int, default=2)

    p_upgrade = sub.add_parser("upgrade-ots")
    p_upgrade.add_argument("--proof", type=Path, required=True)
    p_upgrade.add_argument("--out", type=Path, required=True)
    p_upgrade.add_argument("--timeout", type=int, default=20)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--binding", type=Path, required=True)
    p_verify.add_argument("--rfc3161", action="append", default=[], metavar="AUTHORITY:RESPONSE[:REQUEST]")
    p_verify.add_argument("--ots", type=Path)
    p_verify.add_argument("--require-rfc3161", type=int, default=1)
    p_verify.add_argument("--require-ots", action="store_true")
    p_verify.add_argument("--allow-rehearsal", action="store_true", help="Allow a rehearsal=True synthetic binding")
    p_verify.add_argument("--handoff", type=Path)
    p_verify.add_argument("--lock", type=Path)
    p_verify.add_argument("--model-b", type=Path)
    p_verify.add_argument("--source-manifest", type=Path, help="Pareto 3.0 source_snapshot_manifest.csv")
    p_verify.add_argument("--snapshot-dir", type=Path, help="Pareto 3.0 source_snapshots directory")
    p_verify.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "bind":
            handoff = tc.load_json_unique(args.handoff, "handoff")
            if not isinstance(handoff, dict):
                raise tc.CustodyError("BINDING_INVALID", "handoff must be an object")
            binding = tc.make_binding(
                handoff,
                lock_path=args.lock,
                model_b_path=args.model_b,
                model_b_commit=args.model_b_commit,
                rehearsal=bool(args.rehearsal),
            )
            tc.write_once(args.out, tc.binding_bytes(binding))
            return _print({
                "status": "BINDING_WRITTEN",
                "path": str(args.out),
                "binding_sha256": tc.sha256_file(args.out),
                "rehearsal": binding["rehearsal"],
                "week": binding["week"],
                "locked": binding["locked"],
                "cutoff": binding["cutoff"],
            })
        if args.command == "request-rfc3161":
            binding = tc.load_binding(args.binding)
            authorities: List[str] = []
            for name in (args.authority or ["all"]):
                if name == "all":
                    authorities.extend(["freetsa", "open-tsa", "sigstore"])
                elif name not in authorities:
                    authorities.append(name)
            out_dir = args.out_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            planned = []
            for name in authorities:
                req = out_dir / f"rfc3161_{name}.tsq"
                resp = out_dir / f"rfc3161_{name}.tsr"
                meta_path = out_dir / f"rfc3161_{name}.json"
                for path in (req, resp, meta_path):
                    if path.exists():
                        raise tc.CustodyError("FILE_EXISTS", f"refusing to overwrite {path}")
                planned.append((name, req, resp, meta_path))
            now = tc.utc_now()
            results = []
            errors = []
            for name, req, resp, meta_path in planned:
                try:
                    request_info = tc.create_rfc3161_request(args.binding, req, timeout=args.timeout)
                    fetched = tc.request_rfc3161_timestamp(name, req, resp, timeout=args.timeout)
                    verified = tc.verify_rfc3161_receipt(
                        name, resp, args.binding, req, now=now
                    )
                    record = {
                        "authority": name,
                        "request": request_info,
                        "fetch": fetched,
                        "verified": verified,
                        "binding_sha256": verified["binding_sha256"],
                    }
                    tc.write_once(meta_path, (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8"))
                    results.append(record)
                except tc.CustodyError as exc:
                    errors.append({"authority": name, "code": exc.code, "error": str(exc)})
            payload = {
                "status": "RFC3161_OK" if not errors else "RFC3161_PARTIAL",
                "binding_sha256": tc.sha256_file(args.binding),
                "rehearsal": binding["rehearsal"],
                "week": binding["week"],
                "cutoff": binding["cutoff"],
                "authorities": results,
                "errors": errors,
            }
            return _print(payload, 0 if not errors else 1)
        if args.command == "stamp-ots":
            result = tc.stamp_ots_binding(
                args.binding, args.out, timeout=args.timeout, min_success=args.min_success
            )
            return _print(result)
        if args.command == "upgrade-ots":
            result = tc.upgrade_ots_file(args.proof, args.out, timeout=args.timeout)
            return _print(result)
        if args.command == "verify":
            receipts = [_parse_receipt(spec) for spec in args.rfc3161]
            handoff = tc.load_json_unique(args.handoff, "handoff") if args.handoff else None
            result = tc.verify_timestamp_bundle(
                args.binding,
                rfc3161=receipts,
                ots_path=args.ots,
                require_rfc3161=args.require_rfc3161,
                require_ots=args.require_ots,
                allow_rehearsal=args.allow_rehearsal,
                handoff=handoff,
                lock_path=args.lock,
                model_b_path=args.model_b,
                manifest_path=args.source_manifest,
                snapshot_dir=args.snapshot_dir,
            )
            text = json.dumps(result, sort_keys=True, indent=2) + "\n"
            if args.out:
                tc.write_once(args.out, text.encode("utf-8"))
            print(text, end="")
            return 0
        raise tc.CustodyError("UNKNOWN_COMMAND", str(args.command))
    except tc.CustodyError as exc:
        return _print({"status": "REJECTED", "command": args.command, "code": exc.code, "reason": str(exc)}, 1)
    except Exception as exc:  # never hide an unexpected failure
        return _print({"status": "ERROR", "command": args.command, "reason": f"{type(exc).__name__}: {exc}"}, 2)


if __name__ == "__main__":
    raise SystemExit(main())
