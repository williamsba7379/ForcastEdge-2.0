#!/usr/bin/env python3
"""Command line procedure for Pareto 3.2 integrated pilot custody.

Research only. NO BET. No ATS work, paid services or production writes.

Commands:
  store-status      Check staging store configuration and server time (read only).
  lock              Reserve first lock in Supabase, then write local artifacts.
  request-timestamps Request and verify live RFC 3161 timestamps for binding.json.
  verify            Verify reservation, source bundle, dual timestamps and reviewer.
  grade             Repeat verification after cutoff, then grade once.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import timestamp_custody as tc  # noqa: E402
import pilot_procedure as pilot  # noqa: E402
import integration  # noqa: E402
from custody_store import CustodyStoreError, SupabaseCustodyStore, ENV_NAMES  # noqa: E402

TSA_CHOICES = ("freetsa", "open-tsa", "sigstore")


def _print(payload: Any, code: int = 0) -> int:
    print(json.dumps(payload, sort_keys=True, indent=2, allow_nan=False))
    return code


def _error_payload(command: str, exc: Exception) -> tuple[Dict[str, Any], int]:
    if isinstance(exc, (CustodyStoreError, tc.CustodyError, pilot.CustodyError)):
        code = getattr(exc, "code", None) or "REJECTED"
        return {"status": "REJECTED", "command": command, "code": code, "reason": str(exc)}, 1
    if isinstance(exc, ValueError):
        return {"status": "REJECTED", "command": command, "code": "REJECTED", "reason": str(exc)}, 1
    return {"status": "ERROR", "command": command, "reason": f"{type(exc).__name__}: {exc}"}, 2


def _parse_receipt(spec: str) -> Dict[str, str]:
    parts = spec.split(":", 2)
    if len(parts) != 3 or not all(p.strip() for p in parts):
        raise tc.CustodyError("INVALID_ARGUMENT", "use AUTHORITY:RESPONSE_PATH:REQUEST_PATH")
    return {"authority": parts[0].strip(), "response": parts[1].strip(), "request": parts[2].strip()}


def _cmd_store_status(args: argparse.Namespace) -> Dict[str, Any]:
    presence = {name: bool(str(os.environ.get(name, "") or "").strip()) for name in ENV_NAMES}
    store = SupabaseCustodyStore.from_env()
    server_time = store.server_time()
    now = tc.parse_utc(server_time, "server_time")
    window_start, cutoff = tc.pilot_window(args.week)
    reservation = store.get_reservation(season=2026, week=args.week)
    return {
        "status": "STORE_OK",
        "project_ref": "lsedvcyicbsjtehtnqox",
        "env_present": presence,
        "server_now": server_time,
        "season": 2026,
        "week": args.week,
        "window_start": tc.iso_z(window_start),
        "cutoff": tc.iso_z(cutoff),
        "window_open": window_start <= now < cutoff,
        "after_cutoff": now >= cutoff,
        "reservation_present": reservation is not None,
        "reservation": reservation,
    }


def _cmd_lock(args: argparse.Namespace) -> Dict[str, Any]:
    return integration.lock(
        args.dir, args.repo, args.execution_commit, args.collector, args.reviewer,
        args.model_b, args.model_b_commit, week=args.week,
    )


def _cmd_verify(args: argparse.Namespace) -> Dict[str, Any]:
    receipts = [_parse_receipt(spec) for spec in args.receipt]
    return integration.verify(
        args.dir, args.repo, args.execution_commit, args.model_b, receipts,
        args.reviewer_repo, args.reviewer_commit, args.reviewer_path, args.reviewer,
        week=args.week, token=os.environ.get("GH_RECEIPT_TOKEN") or None,
    )


def _cmd_grade(args: argparse.Namespace) -> Dict[str, Any]:
    receipts = [_parse_receipt(spec) for spec in args.receipt]
    return integration.grade(
        args.dir, args.repo, args.execution_commit, args.model_b, receipts,
        args.reviewer_repo, args.reviewer_commit, args.reviewer_path, args.reviewer,
        args.finals, week=args.week, token=os.environ.get("GH_RECEIPT_TOKEN") or None,
    )


def _cmd_request_timestamps(args: argparse.Namespace) -> Dict[str, Any]:
    binding_path = Path(args.dir) / "binding.json"
    binding = tc.load_binding(binding_path)
    if binding["rehearsal"]:
        raise tc.CustodyError("REHEARSAL_BINDING", "refusing official timestamp request for a rehearsal binding")
    authorities: List[str] = []
    for name in args.authority:
        if name not in authorities:
            authorities.append(name)
    if len(authorities) < 2:
        raise tc.CustodyError("INVALID_ARGUMENT", "at least two distinct RFC 3161 authorities are required")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    planned = []
    for name in authorities:
        request = out_dir / f"rfc3161_{name}.tsq"
        response = out_dir / f"rfc3161_{name}.tsr"
        meta = out_dir / f"rfc3161_{name}.json"
        for path in (request, response, meta):
            if path.exists():
                raise tc.CustodyError("FILE_EXISTS", f"refusing to overwrite {path}")
        planned.append((name, request, response, meta))
    now = tc.parse_utc(SupabaseCustodyStore.from_env().server_time(), "server_time")
    results = []
    errors = []
    for name, request, response, meta in planned:
        try:
            request_info = tc.create_rfc3161_request(binding_path, request, timeout=args.timeout)
            fetched = tc.request_rfc3161_timestamp(name, request, response, timeout=args.timeout)
            verified = tc.verify_rfc3161_receipt(name, response, binding_path, request, now=now)
            record = {
                "authority": name,
                "request": request_info,
                "fetch": fetched,
                "verified": verified,
            }
            tc.write_once(meta, (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8"))
            results.append(record)
        except tc.CustodyError as exc:
            errors.append({"authority": name, "code": exc.code, "error": str(exc)})
    return {
        "status": "RFC3161_OK" if not errors else "RFC3161_PARTIAL",
        "binding_sha256": tc.sha256_file(binding_path),
        "week": binding["week"],
        "cutoff": binding["cutoff"],
        "authorities": results,
        "errors": errors,
        "receipt_specs": [
            f"{name}:{response}:{request}"
            for name, request, response, _meta in planned
            if not any(e["authority"] == name for e in errors)
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("store-status")
    p_status.add_argument("--week", type=int, default=16)

    p_lock = sub.add_parser("lock")
    p_lock.add_argument("--dir", type=Path, required=True)
    p_lock.add_argument("--repo", type=Path, default=pilot.REPO_ROOT)
    p_lock.add_argument("--execution-commit", required=True)
    p_lock.add_argument("--collector", required=True)
    p_lock.add_argument("--reviewer", required=True)
    p_lock.add_argument("--model-b", type=Path, required=True)
    p_lock.add_argument("--model-b-commit", required=True)
    p_lock.add_argument("--week", type=int, default=16)

    p_ts = sub.add_parser("request-timestamps")
    p_ts.add_argument("--dir", type=Path, required=True)
    p_ts.add_argument("--authority", action="append", choices=TSA_CHOICES, required=True)
    p_ts.add_argument("--out-dir", type=Path, required=True)
    p_ts.add_argument("--timeout", type=int, default=30)

    for name in ("verify", "grade"):
        p = sub.add_parser(name)
        p.add_argument("--dir", type=Path, required=True)
        p.add_argument("--repo", type=Path, default=pilot.REPO_ROOT)
        p.add_argument("--execution-commit", required=True)
        p.add_argument("--model-b", type=Path, required=True)
        p.add_argument("--receipt", action="append", required=True, metavar="AUTHORITY:RESPONSE:REQUEST")
        p.add_argument("--reviewer-repo", required=True)
        p.add_argument("--reviewer-commit", required=True)
        p.add_argument("--reviewer-path", required=True)
        p.add_argument("--reviewer", required=True)
        p.add_argument("--week", type=int, default=16)
        if name == "grade":
            p.add_argument("--finals", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "store-status":
            return _print(_cmd_store_status(args))
        if args.command == "lock":
            result = _cmd_lock(args)
            return _print(result, 0 if result.get("status") == "LOCKED" else 1)
        if args.command == "request-timestamps":
            result = _cmd_request_timestamps(args)
            return _print(result, 0 if result.get("status") == "RFC3161_OK" else 1)
        if args.command == "verify":
            return _print(_cmd_verify(args))
        if args.command == "grade":
            return _print(_cmd_grade(args))
        raise ValueError("unknown command")
    except Exception as exc:
        payload, code = _error_payload(args.command, exc)
        return _print(payload, code)


if __name__ == "__main__":
    raise SystemExit(main())
