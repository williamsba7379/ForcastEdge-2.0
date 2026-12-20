#!/usr/bin/env python3
"""Independent audit of the runner JWT expiration repair at commit be57678.

Imports the ACTUAL repository module research/pareto32/custody_store.py and
calls its real _validate_jwt, SupabaseCustodyStore constructor, from_env and
CLI store-status validation. No network call and no live staging write.

Research only. NO BET. No real reservation, key rotation or production change.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

import custody_store as cs  # noqa: E402

URL = "https://lsedvcyicbsjtehtnqox.supabase.co"
PUBLISHABLE = "sb_publishable_audit_expiration_test_000000"
FUTURE = int(time.time()) + 3600


def b64(obj):
    return base64.urlsafe_b64encode(obj).decode().rstrip("=")


def make_token(payload, *, raw_payload=None, header=None):
    header = header or {"alg": "ES256", "kid": "audit-expiration-test", "typ": "JWT"}
    body = raw_payload if raw_payload is not None else json.dumps(payload, separators=(",", ":"), allow_nan=True).encode()
    return b64(json.dumps(header, separators=(",", ":")).encode()) + "." + b64(body) + ".audit-signature"


def expect_rejected(name, token, checks):
    try:
        cs._validate_jwt(token)
        checks.append({"name": name, "pass": False, "detail": "no error was raised"})
    except cs.CustodyStoreError as exc:
        checks.append({"name": name, "pass": exc.code == "CONFIG_INVALID", "detail": f"{exc.code}: {exc.detail}"})
    except Exception as exc:
        checks.append({"name": name, "pass": False, "detail": f"uncaught {type(exc).__name__}: {exc}"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(PKG / "audit_be57678" / "jwt_expiration_audit.json"))
    args = ap.parse_args()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    module_path = Path(cs.__file__).resolve()
    module_sha = hashlib.sha256(module_path.read_bytes()).hexdigest()
    checks = []

    def record(name, cond, detail=""):
        checks.append({"name": name, "pass": bool(cond), "detail": str(detail)[:300]})

    valid_payload = {"role": cs.RUNNER_ROLE, "exp": FUTURE, "iat": int(time.time())}
    try:
        got = cs._validate_jwt(make_token(valid_payload))
        record("valid_future_int_exp_accepted", got.get("exp") == FUTURE)
    except Exception as exc:
        record("valid_future_int_exp_accepted", False, f"{type(exc).__name__}: {exc}")

    try:
        got = cs._validate_jwt(make_token({"role": cs.RUNNER_ROLE, "exp": time.time() + 0.5}))
        record("valid_future_float_exp_accepted", isinstance(got.get("exp"), float))
    except Exception as exc:
        record("valid_future_float_exp_accepted", False, f"{type(exc).__name__}: {exc}")

    expect_rejected("missing_exp_rejected", make_token({"role": cs.RUNNER_ROLE}), checks)
    expect_rejected("null_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": None}), checks)
    expect_rejected("bool_true_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": True}), checks)
    expect_rejected("bool_false_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": False}), checks)
    expect_rejected("string_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": str(FUTURE)}), checks)
    expect_rejected("list_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": [FUTURE]}), checks)
    expect_rejected("object_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": {"v": FUTURE}}), checks)
    expect_rejected("nan_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": float("nan")}), checks)
    expect_rejected("positive_infinity_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": float("inf")}), checks)
    expect_rejected("negative_infinity_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": float("-inf")}), checks)
    expect_rejected("expired_past_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": time.time() - 1}), checks)
    expect_rejected("zero_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": 0}), checks)
    expect_rejected("negative_exp_rejected", make_token({"role": cs.RUNNER_ROLE, "exp": -1}), checks)
    expect_rejected("wrong_role_rejected", make_token({"role": "service_role", "exp": FUTURE}), checks)

    # Actual constructor path.
    try:
        cs.SupabaseCustodyStore(URL, PUBLISHABLE, make_token({"role": cs.RUNNER_ROLE}))
        record("constructor_rejects_missing_exp", False, "constructor accepted token without exp")
    except cs.CustodyStoreError as exc:
        record("constructor_rejects_missing_exp", exc.code == "CONFIG_INVALID", f"{exc.code}: {exc.detail}")
    except Exception as exc:
        record("constructor_rejects_missing_exp", False, f"uncaught {type(exc).__name__}: {exc}")

    try:
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, make_token(valid_payload))
        record("constructor_accepts_finite_future_exp", store.url == URL)
    except Exception as exc:
        record("constructor_accepts_finite_future_exp", False, f"{type(exc).__name__}: {exc}")

    # Actual from_env path.
    env = {
        "SUPABASE_URL": URL,
        "SUPABASE_PUBLISHABLE_KEY": PUBLISHABLE,
        "PARETO32_CUSTODY_JWT": make_token({"role": cs.RUNNER_ROLE}),
    }
    try:
        cs.SupabaseCustodyStore.from_env(env)
        record("from_env_rejects_missing_exp", False, "from_env accepted token without exp")
    except cs.CustodyStoreError as exc:
        record("from_env_rejects_missing_exp", exc.code == "CONFIG_INVALID", f"{exc.code}: {exc.detail}")
    except Exception as exc:
        record("from_env_rejects_missing_exp", False, f"uncaught {type(exc).__name__}: {exc}")

    # Actual CLI store-status validation before any network call.
    sub_env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPABASE_", "PARETO32_CUSTODY_"))}
    sub_env.update({
        "SUPABASE_URL": URL,
        "SUPABASE_PUBLISHABLE_KEY": PUBLISHABLE,
        "PARETO32_CUSTODY_JWT": make_token({"role": cs.RUNNER_ROLE}),
    })
    try:
        proc = subprocess.run(
            [sys.executable, str(PKG / "pareto32_cli.py"), "store-status"],
            capture_output=True, text=True, env=sub_env, cwd=str(PKG), timeout=30,
        )
    except Exception as exc:
        record("cli_store_status_rejects_missing_exp_before_network", False, f"{type(exc).__name__}: {exc}")
        proc = None
    if proc is not None:
        try:
            payload = json.loads(proc.stdout)
            ok = proc.returncode == 1 and payload.get("status") == "REJECTED" and payload.get("code") == "CONFIG_INVALID"
            record("cli_store_status_rejects_missing_exp_before_network", ok,
                   f"exit={proc.returncode} status={payload.get('status')} code={payload.get('code')}")
        except Exception as exc:
            record("cli_store_status_rejects_missing_exp_before_network", False, f"bad CLI output: {exc}; stderr={proc.stderr[:120]}")

    # Non-blocking edge probe: 400-digit integer exp.
    findings = []
    huge_token = make_token({"role": cs.RUNNER_ROLE, "exp": 10**400})
    try:
        cs._validate_jwt(huge_token)
        huge_result = {"behavior": "accepted", "typed_error": False}
        findings.append({"id": "F2", "severity": "low", "summary": "Huge integer exp is accepted", "exception": None})
    except cs.CustodyStoreError as exc:
        huge_result = {"behavior": f"CustodyStoreError {exc.code}", "typed_error": True}
    except Exception as exc:
        huge_result = {"behavior": f"uncaught {type(exc).__name__}", "typed_error": False, "detail": str(exc)[:160]}
        findings.append({
            "id": "F2",
            "severity": "low",
            "summary": "A 400-digit integer exp raises uncaught OverflowError instead of CustodyStoreError CONFIG_INVALID; constructor still fails closed and no store is created.",
            "exception": type(exc).__name__,
            "detail": str(exc)[:160],
        })

    failed = [c for c in checks if not c["pass"]]
    summary = {
        "status": "PASS_WITH_NONBLOCKING_FINDING" if not failed and findings else ("PASS" if not failed else "FAIL"),
        "total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed),
        "findings": len(findings),
    }
    report = {
        "checked_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": "Independent verification of runner JWT expiration repair against the actual repository module",
        "module": str(module_path),
        "module_sha256": module_sha,
        "module_imported_by_audit": True,
        "network_calls_made": False,
        "live_reservations_created": 0,
        "warning": "Local audit only. Research only. NO BET. No key rotation, paid services or production changes.",
        "summary": summary,
        "checks": checks,
        "findings": findings,
        "huge_integer_exp_probe": huge_result,
    }
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    for c in checks:
        print(("PASS " if c["pass"] else "FAIL ") + c["name"] + (f" :: {c['detail']}" if c["detail"] else ""))
    for f in findings:
        print(f"FINDING {f['id']} ({f['severity']}): {f['summary']}")
    print(json.dumps(summary, sort_keys=True))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
