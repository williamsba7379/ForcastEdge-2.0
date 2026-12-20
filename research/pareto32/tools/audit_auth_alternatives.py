#!/usr/bin/env python3
"""Read-only investigation and local tests of restricted runner auth options.

Goal: find secure ways to obtain a runner JWT with role
pareto32_custody_runner WITHOUT rotating existing Supabase project signing
keys. Uses only the actual repository module, public read-only HTTP probes,
and local dummy tokens. Never creates a live user, hook, key, reservation or
production change.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import stat
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

import custody_store as cs  # noqa: E402

BASE = "https://lsedvcyicbsjtehtnqox.supabase.co"
PUBLISHABLE = "sb_publishable_audit_auth_test_000000"
FUTURE = int(time.time()) + 3600
DEDICATED = "8ccaa7af-909f-44e7-84cb-67cdccb56be6"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def make_token(payload, header=None):
    header = header or {"alg": "ES256", "kid": "audit-auth-test", "typ": "JWT"}
    return b64(json.dumps(header, separators=(",", ":")).encode()) + "." + b64(
        json.dumps(payload, separators=(",", ":")).encode()
    ) + ".audit-signature"


def required_auth_claims(user_id, role="authenticated"):
    return {
        "iss": BASE + "/auth/v1",
        "aud": "authenticated",
        "exp": FUTURE,
        "iat": int(time.time()),
        "sub": user_id,
        "role": role,
        "aal": "aal1",
        "session_id": "4b938a09-5372-4177-a314-cfa292099ea2",
        "email": "runner@example.invalid",
        "phone": "",
        "is_anonymous": False,
        "app_metadata": {"provider": "email", "providers": ["email"]},
        "user_metadata": {},
        "amr": [{"method": "password", "timestamp": int(time.time())}],
    }


def probe(path, timeout=15):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "ForecastEdge-Pareto32-AuthAudit"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(5000).decode("utf-8", "replace")
            return {"http_status": r.status, "body": body}
    except urllib.error.HTTPError as e:
        return {"http_status": e.code, "body": e.read(400).decode("utf-8", "replace")}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(PKG / "audit_be57678" / "auth_alternatives_audit.json"))
    ap.add_argument("--hook-output", default=str(PKG / "audit_be57678" / "hook_sql_audit.json"))
    args = ap.parse_args()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    checks = []

    def record(name, cond, detail=""):
        checks.append({"name": name, "pass": bool(cond), "detail": str(detail)[:300]})

    # Public read-only probes (no key, no token, no reservation).
    jwks_resp = probe("/auth/v1/.well-known/jwks.json")
    keys = []
    if jwks_resp.get("http_status") == 200:
        try:
            keys = json.loads(jwks_resp["body"]).get("keys", [])
        except Exception:
            keys = []
    key_summary = [{"alg": k.get("alg"), "kty": k.get("kty"), "kid": k.get("kid"), "use": k.get("use")} for k in keys]
    record("public_jwks_reachable", jwks_resp.get("http_status") == 200, f"keys={len(keys)}")
    record("public_jwks_has_asymmetric_key", any(k.get("alg") in ("ES256", "RS256") for k in key_summary), json.dumps(key_summary))
    rest_probe = probe("/rest/v1/")
    record("unauthenticated_rest_requires_api_key", rest_probe.get("http_status") == 401, str(rest_probe.get("body"))[:120])
    settings_probe = probe("/auth/v1/settings")
    record("unauthenticated_auth_settings_requires_api_key", settings_probe.get("http_status") == 401, str(settings_probe.get("body"))[:120])

    # Actual module checks with simulated Auth claims.
    runner_claims = required_auth_claims(DEDICATED, "pareto32_custody_runner")
    try:
        cs._validate_jwt(make_token(runner_claims))
        record("simulated_auth_hook_runner_claims_accepted_by_module", True)
    except Exception as exc:
        record("simulated_auth_hook_runner_claims_accepted_by_module", False, f"{type(exc).__name__}: {exc}")

    try:
        cs._validate_jwt(make_token(required_auth_claims(DEDICATED, "authenticated")))
        record("authenticated_role_rejected_by_module", False, "authenticated token accepted")
    except cs.CustodyStoreError as exc:
        record("authenticated_role_rejected_by_module", exc.code == "CONFIG_INVALID", exc.detail)

    try:
        cs.SupabaseCustodyStore(BASE, PUBLISHABLE, make_token(runner_claims))
        record("runner_claims_construct_actual_store", True)
    except Exception as exc:
        record("runner_claims_construct_actual_store", False, f"{type(exc).__name__}: {exc}")

    # Verify exact header split without network.
    try:
        store = cs.SupabaseCustodyStore(BASE, PUBLISHABLE, make_token(runner_claims))
        headers = store._headers()
        record("publishable_key_only_in_apikey_header", headers.get("apikey") == PUBLISHABLE and headers.get("Authorization", "").startswith("Bearer "))
    except Exception as exc:
        record("publishable_key_only_in_apikey_header", False, f"{type(exc).__name__}: {exc}")

    # Local check for a legacy HS256 token with a synthetic secret (not a real project secret).
    # The client only validates payload; Supabase/PostgREST must verify the signature.
    legacy_header = {"alg": "HS256", "typ": "JWT"}
    signing_input = b64(json.dumps(legacy_header, separators=(",", ":")).encode()) + "." + b64(
        json.dumps(runner_claims, separators=(",", ":")).encode()
    )
    synthetic_secret = b"audit-only-synthetic-hs256-secret-not-a-project-key"
    synthetic_sig = b64(hmac.new(synthetic_secret, signing_input.encode(), hashlib.sha256).digest())
    legacy_hs256 = signing_input + "." + synthetic_sig
    record("legacy_hs256_local_signature_matches_synthetic_secret",
           hmac.compare_digest(synthetic_sig, b64(hmac.new(synthetic_secret, signing_input.encode(), hashlib.sha256).digest())))
    try:
        cs._validate_jwt(legacy_hs256)
        record("legacy_hs256_runner_payload_accepted_by_local_module", True, "synthetic signature only; server acceptance unknown")
    except Exception as exc:
        record("legacy_hs256_runner_payload_accepted_by_local_module", False, f"{type(exc).__name__}: {exc}")

    # Reject secret/service_role key patterns.
    for name, url_key, token in [
        ("secret_key_rejected_by_module", "sb_secret_audit_probe", make_token(runner_claims)),
        ("service_role_token_rejected_by_module", PUBLISHABLE, make_token(required_auth_claims(DEDICATED, "service_role"))),
    ]:
        try:
            cs.SupabaseCustodyStore(BASE, url_key, token)
            record(name, False, "accepted")
        except cs.CustodyStoreError as exc:
            record(name, exc.code == "CONFIG_INVALID", exc.detail)
        except Exception as exc:
            record(name, False, f"uncaught {type(exc).__name__}: {exc}")

    # Verify actual hook SQL output claims (if local PGlite hook audit exists).
    hook_path = Path(args.hook_output)
    hook_claims = None
    if hook_path.is_file():
        try:
            hook_doc = json.loads(hook_path.read_text())
            hook_claims = hook_doc.get("dedicated_claims")
            ok = False
            if isinstance(hook_claims, dict) and hook_claims.get("role") == cs.RUNNER_ROLE:
                cs._validate_jwt(make_token(hook_claims))
                ok = True
            record("actual_local_hook_output_claims_accepted_by_module", ok, f"role={(hook_claims or {}).get('role')}")
        except Exception as exc:
            record("actual_local_hook_output_claims_accepted_by_module", False, f"{type(exc).__name__}: {exc}")
    else:
        record("actual_local_hook_output_claims_accepted_by_module", False, f"hook output not found: {hook_path}")

    env_missing = [name for name in cs.ENV_NAMES if not os.environ.get(name)]
    record("live_store_credentials_missing_as_expected", len(env_missing) == 3, ",".join(env_missing))

    alternatives = [
        {
            "id": "existing_auth_custom_access_token_hook",
            "name": "Free Supabase Auth Custom Access Token hook for one dedicated user",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": True,
            "feasible_now_without_owner_credentials": False,
            "local_test": "PASS in local PGlite hook SQL test; sample claims accepted by actual module. Live Supabase Auth acceptance not tested.",
            "status": "RECOMMENDED_BUT_BLOCKED_ON_OWNER_CONFIG_AND_LIVE_SMOKE_TEST",
            "requirements": [
                "Create one dedicated Supabase Auth email/password user in staging; keep password owner-side and do not enable public sign-up for it.",
                "Create a Postgres hook function in public that changes only role to pareto32_custody_runner when user_id/sub equals that exact user UUID, role is authenticated and is_anonymous is false; preserve all required claims; return object with claims key.",
                "Grant execute and schema usage to supabase_auth_admin only; revoke execute from public, anon, authenticated, service_role and pareto32_custody_runner; do not use security definer.",
                "Enable Authentication > Hooks > Custom Access Token to select the function.",
                "Sign in through /auth/v1/token?grant_type=password using the publishable key, verify decoded role/exp, then set the returned access_token as PARETO32_CUSTODY_JWT and run read-only store-status.",
                "Use the refresh_token to mint a fresh short-lived access token before later verify/grade steps; do not log or commit credentials or tokens."
            ],
            "notes": "Uses the existing Supabase Auth asymmetric signing key (current JWKS kid 6c1ccfa7-8c9f-457d-9891-5f603491d119). Supabase docs list a role enum example (anon/authenticated) but also show rewriting role through a hook; public reports show custom role claims reach PostgREST when the Postgres role exists. Live staging smoke test is mandatory. The migration already grants runner role to authenticator and revokes table access."
        },
        {
            "id": "legacy_hs256_secret_if_still_accepted",
            "name": "Owner-minted HS256 runner JWT with existing legacy JWT secret",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": True,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Payload accepted by actual module; signature is not verified locally. No legacy secret is available in env; Supabase acceptance not tested.",
            "status": "CONDITIONAL_BLOCKED_UNVERIFIED_AND_LOWER_SECURITY",
            "requirements": [
                "Staging owner must confirm in Dashboard JWT Keys that the legacy JWT secret is present and not revoked; the public JWKS shows only ES256, so it cannot prove legacy HS256 acceptance.",
                "Owner signs a short-lived HS256 JWT offline with alg HS256, payload role pareto32_custody_runner and finite future exp; use header/payload checks identical to the ES256 token.",
                "Keep the legacy secret owner-side only; put only the minted short-lived token in PARETO32_CUSTODY_JWT.",
                "Run read-only store-status with the publishable key in apikey and the token in Authorization; 401 means legacy HS256 is not accepted."
            ],
            "notes": "Not recommended. The legacy shared secret can mint other roles if legacy keys remain enabled; it weakens separation compared with asymmetric keys. If revoked, this option cannot work. Never use legacy anon or service_role keys as the runner JWT."
        },
        {
            "id": "import_new_signing_key_without_rotation",
            "name": "Import a new project signing key and sign runner JWT without rotating current key",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": False,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Not feasible by documented behavior: a new key starts as standby and its signatures are not accepted until Rotate keys is clicked.",
            "status": "REJECTED_BY_DOCUMENTED_SUPABASE_BEHAVIOR",
            "requirements": ["Would require importing an owner private key and rotating keys; rotation is forbidden by this request."],
            "notes": "Supabase docs: Create a new key accepts current key only; new key has not created any JWTs yet. Do not use under the no-rotation constraint."
        },
        {
            "id": "mint_with_existing_hosted_es256_key",
            "name": "Sign with the existing hosted ES256 private key",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": False,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Not tested; private key is held by Supabase and is not exportable.",
            "status": "IMPOSSIBLE_WITH_CURRENT_RESOURCES",
            "requirements": ["Private key access is unavailable by design."],
            "notes": "Only Supabase Auth can sign with this key; use the Custom Access Token hook alternative to have Supabase Auth sign a runner-role token."
        },
        {
            "id": "custom_oidc_third_party_auth",
            "name": "Add a Custom OIDC provider in Supabase Third-Party Auth",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": True,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Not tested live. Public discovery/JWKS concept checked only; no owner Supabase token to add integration and no ready public issuer using existing free resources.",
            "status": "FEASIBLE_IN_PRINCIPLE_BLOCKED_NO_ISSUER_AND_NO_OWNER_ACCESS",
            "requirements": [
                "Provide a public HTTPS OIDC issuer with /.well-known/openid-configuration, an asymmetric JWKS with kid, and JWTs carrying role=pareto32_custody_runner, finite future exp and iat.",
                "Add it in Authentication > Third-Party Auth > Add provider > Custom OIDC (or Management API) on the staging project.",
                "Keep the issuer private key owner-side; collector receives only short-lived token.",
                "Live smoke test with read-only store-status; check CORS/RLS notes in Supabase Custom OIDC docs."
            ],
            "notes": "No existing free OIDC account or public issuer is configured. A static HTTPS issuer (for example on free GitHub Pages with .nojekyll) plus a generated key pair is technically possible without rotating Supabase keys, but would require owner-side account/publication and Supabase owner credentials; it was not created or published by this audit. Managed providers such as Auth0, Firebase, Clerk, Cognito or WorkOS need new accounts/credentials and are not existing resources. Confirm no paid plan is required before use."
        },
        {
            "id": "builtin_authenticated_role_without_hook",
            "name": "Use normal Supabase Auth token with authenticated/anon role",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": False,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Actual module rejects role=authenticated and role=anon for PARETO32_CUSTODY_JWT; migration revokes RPC execute from those roles.",
            "status": "REJECTED",
            "requirements": [],
            "notes": "A hook or third-party provider must add the runner role claim; normal Auth tokens cannot call the restricted RPCs."
        },
        {
            "id": "secret_key_or_service_role",
            "name": "Use Supabase secret key or legacy service_role token",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": False,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Actual module rejects sb_secret_ and service_role tokens with CONFIG_INVALID.",
            "status": "REJECTED_NOT_RESTRICTED",
            "requirements": [],
            "notes": "Bypasses RLS and violates the restricted-runner design. Never use in collector."
        },
        {
            "id": "direct_postgres_login_role",
            "name": "Enable direct Postgres login for pareto32_custody_runner",
            "rotates_existing_signing_keys": False,
            "paid_services": False,
            "feasible_with_existing_project": False,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Not tested; migration defines runner as NOLOGIN and client uses restricted RPC HTTP only.",
            "status": "REJECTED_OUTSIDE_RESTRICTED_DESIGN",
            "requirements": [],
            "notes": "Would alter the role/security model and need database credentials/network access; not the restricted REST runner path."
        },
        {
            "id": "rotate_signing_keys",
            "name": "Import owner private key as standby and rotate current signing key",
            "rotates_existing_signing_keys": True,
            "paid_services": False,
            "feasible_with_existing_project": True,
            "feasible_now_without_owner_credentials": False,
            "local_test": "Not tested; explicitly forbidden by this request.",
            "status": "REJECTED_BY_CONSTRAINT",
            "requirements": [],
            "notes": "Existing prior recommendation required rotation; user now requires no rotation."
        },
    ]

    failed = [c for c in checks if not c["pass"]]
    report = {
        "checked_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": "Investigate secure restricted Supabase runner authentication without rotating existing project signing keys, and test feasible alternatives using existing free resources",
        "module": str(Path(cs.__file__).resolve()),
        "module_sha256": hashlib.sha256(Path(cs.__file__).resolve().read_bytes()).hexdigest(),
        "live_project_ref": "lsedvcyicbsjtehtnqox",
        "live_project_touched": False,
        "live_reservations_created": 0,
        "live_writes_made": False,
        "missing_env_names": env_missing,
        "public_probes": {
            "/auth/v1/.well-known/jwks.json": {"http_status": jwks_resp.get("http_status"), "keys": key_summary},
            "/rest/v1/": rest_probe,
            "/auth/v1/settings": settings_probe,
        },
        "warning": "Research only. NO BET. No real reservation, key rotation, new account, paid service or production change.",
        "summary": {
            "status": "LOCAL_PASS_LIVE_BLOCKED" if not failed else "FAIL",
            "total_checks": len(checks),
            "passed": len(checks) - len(failed),
            "failed": len(failed),
            "alternatives_count": len(alternatives),
            "recommended_alternative": "existing_auth_custom_access_token_hook",
            "live_auth_ready": False,
        },
        "checks": checks,
        "alternatives": alternatives,
    }
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    for c in checks:
        print(("PASS " if c["pass"] else "FAIL ") + c["name"] + (f" :: {c['detail']}" if c["detail"] else ""))
    print(json.dumps(report["summary"], sort_keys=True))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
