#!/usr/bin/env python3
"""HTTP, gateway and RPC permission isolation for Unified NFL Research 4.7.

Research only. NO BET. Local policy module: it makes no network call and reads
no live credential. It defines the exact least-privilege matrix used by the
worker, enqueuer, scheduler and Render service:

  * bfo_research_worker   -> worker RPCs only
  * bfo_research_enqueuer -> enqueue_research_job and research_server_time only
  * every broad role      -> no RPC and no fallback
  * REST gateway          -> POST /rest/v1/rpc/<allowed> with apikey set to the
                             public SUPABASE_PUBLISHABLE_KEY (sb_publishable_*)
                             and Authorization set to Bearer <restricted JWT>
  * Render service        -> GET /health and HMAC-signed POST /tick only

The publishable key check is strict in 4.7: secret keys and every JWT value
(anon, authenticated, service_role, minted restricted JWTs) are rejected in
the apikey header.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from archive_base import ArchiveError, parse_utc

SCHEMA_DEFAULT = "bfo_research26"
WORKER_ROLE = "bfo_research_worker"
ENQUEUER_ROLE = "bfo_research_enqueuer"
FORBIDDEN_ROLES = (
    "service_role", "anon", "authenticated", "postgres", "supabase_admin",
    "authenticator", "supabase_read_only_user",
)
WORKER_RPCS = frozenset({
    "claim_research_job",
    "claim_research_job_by_id",
    "record_research_evidence",
    "record_research_supplement",
    "archive_research_card",
    "block_research_job",
    "research_server_time",
    "get_research_receipt",
    "staging_selfcheck",
    "scheduler_selfcheck",
    "get_research_evidence",
})
ENQUEUER_RPCS = frozenset({"enqueue_research_job", "research_server_time"})
RPC_MATRIX: Dict[str, frozenset] = {
    WORKER_ROLE: WORKER_RPCS,
    ENQUEUER_ROLE: ENQUEUER_RPCS,
}
ALL_RPCS = WORKER_RPCS | ENQUEUER_RPCS
REST_PATH_PREFIX = "/rest/v1/rpc/"
TICK_TOLERANCE_SECONDS = 150


class HTTPBoundaryError(ArchiveError):
    """Fail-closed HTTP boundary error with an HTTP status code."""

    def __init__(self, status: int, code: str, detail: str = ""):
        self.status = int(status)
        self.code_name = code
        super().__init__(code, detail)


def decode_jwt_payload(token: str) -> Dict[str, Any]:
    if not isinstance(token, str) or token.count(".") != 2:
        raise ArchiveError("HTTP_AUTH_INVALID", "restricted research JWT required")
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8"))
    except Exception:
        raise ArchiveError("HTTP_AUTH_INVALID", "restricted research JWT is not decodable") from None
    if not isinstance(payload, dict):
        raise ArchiveError("HTTP_AUTH_INVALID", "restricted research JWT payload must be an object")
    return payload


def decode_jwt_role(token: str) -> str:
    role = decode_jwt_payload(token).get("role")
    if not isinstance(role, str) or not role:
        raise ArchiveError("HTTP_AUTH_INVALID", "restricted research JWT has no role claim")
    return role


def validate_research_jwt(token: str, expected_role: str) -> str:
    """Require a JWT with exactly the expected restricted role. No fallback."""
    if expected_role not in RPC_MATRIX:
        raise ArchiveError("HTTP_ROLE_UNKNOWN", f"unknown research role {expected_role}")
    role = decode_jwt_role(token)
    if role in FORBIDDEN_ROLES:
        raise ArchiveError(
            "HTTP_ROLE_FORBIDDEN",
            f"role {role} is not allowed; restricted role {expected_role} required",
        )
    if role != expected_role:
        raise ArchiveError(
            "HTTP_ROLE_FORBIDDEN",
            f"JWT role {role} cannot act as {expected_role}",
        )
    return role


def validate_publishable_key(key: str, *, restricted_keys: Sequence[str] = ()) -> str:
    """Strict 4.7 public key check for the gateway `apikey` header.

    Only an `sb_publishable_...` public key is accepted. Secret keys and every
    JWT (anon, authenticated, service_role, minted restricted JWTs) are
    rejected. The rejected value is never echoed.
    """
    if not isinstance(key, str) or not key.strip():
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY required (public sb_publishable_... key only)",
        )
    value = key.strip()
    if value != key or any(ch.isspace() for ch in value):
        raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_PUBLISHABLE_KEY must not contain whitespace")
    for restricted in restricted_keys:
        if restricted and value == restricted:
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                "SUPABASE_PUBLISHABLE_KEY must not equal a restricted research JWT",
            )
    lower = value.lower()
    if lower.startswith("sb_secret_"):
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY must be a public key; sb_secret_... is not allowed",
        )
    if value.count(".") == 2:
        # Any JWT, including legacy anon, is rejected in the apikey header in 4.7.
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY must be an sb_publishable_... key; JWT values are not allowed in apikey",
        )
    if not value.startswith("sb_publishable_") or len(value) <= len("sb_publishable_"):
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY must be an sb_publishable_... public key",
        )
    return value


def rpc_allowed(role: str, rpc: str) -> bool:
    return rpc in RPC_MATRIX.get(role, frozenset())


def check_rpc_allowed(role: str, rpc: str) -> None:
    if role not in RPC_MATRIX:
        raise ArchiveError("HTTP_ROLE_FORBIDDEN", f"role {role} has no archive access")
    if not rpc_allowed(role, rpc):
        raise ArchiveError("HTTP_ROLE_FORBIDDEN", f"role {role} cannot call {rpc}")


def build_archive_headers(publishable_key: str, token: str, expected_role: str, *,
                          restricted_keys: Sequence[str] = (),
                          schema: str = SCHEMA_DEFAULT) -> Dict[str, str]:
    if schema != SCHEMA_DEFAULT:
        raise ArchiveError("ARCHIVE_CONFIG", f"archive schema must be {SCHEMA_DEFAULT}")
    validate_research_jwt(token, expected_role)
    public_key = validate_publishable_key(publishable_key, restricted_keys=tuple(restricted_keys) + (token,))
    return {
        "apikey": public_key,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Profile": schema,
        "Content-Profile": schema,
        "User-Agent": "ForecastEdge-Unified-Research-4.7",
    }


class GatewayPolicy:
    """In-process emulation of the PostgREST gateway permission boundary.

    Used by tests (and offline contract checks) to prove wrong roles and wrong
    headers are rejected at the HTTP layer before any RPC executes. It makes
    no network call.
    """

    def __init__(self, publishable_key: str, worker_key: str, enqueuer_key: str,
                 *, restricted_keys: Sequence[str] = ()):
        self.publishable_key = validate_publishable_key(
            publishable_key, restricted_keys=tuple(restricted_keys) + (worker_key, enqueuer_key))
        self.worker_key = worker_key
        self.enqueuer_key = enqueuer_key
        validate_research_jwt(worker_key, WORKER_ROLE)
        validate_research_jwt(enqueuer_key, ENQUEUER_ROLE)

    def authorize(self, method: str, path: str, headers: Dict[str, str]) -> Dict[str, Any]:
        lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        if method != "POST":
            raise HTTPBoundaryError(405, "METHOD_NOT_ALLOWED", "RPC route accepts POST only")
        if not path.startswith(REST_PATH_PREFIX):
            raise HTTPBoundaryError(404, "NOT_FOUND", "unknown gateway path")
        rpc = urllib.parse.unquote(path[len(REST_PATH_PREFIX):])
        if "/" in rpc or not rpc:
            raise HTTPBoundaryError(404, "NOT_FOUND", "unknown gateway path")
        if rpc not in ALL_RPCS:
            raise HTTPBoundaryError(404, "RPC_UNKNOWN", "RPC is not in the research archive")
        if "transfer-encoding" in lower:
            raise HTTPBoundaryError(400, "INVALID_REQUEST", "chunked encoding is not accepted")
        try:
            api_key = validate_publishable_key(lower.get("apikey", ""),
                                               restricted_keys=(self.worker_key, self.enqueuer_key))
        except ArchiveError as exc:
            raise HTTPBoundaryError(401, "APIKEY_INVALID", str(exc)) from None
        auth = lower.get("authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPBoundaryError(401, "AUTH_REQUIRED", "Bearer restricted JWT required")
        token = auth[len("Bearer "):].strip()
        if token != self.worker_key and token != self.enqueuer_key:
            raise HTTPBoundaryError(401, "AUTH_INVALID", "unknown restricted JWT")
        role = validate_research_jwt(token, WORKER_ROLE if token == self.worker_key else ENQUEUER_ROLE)
        if not rpc_allowed(role, rpc):
            raise HTTPBoundaryError(403, "RPC_FORBIDDEN", f"role {role} cannot call {rpc}")
        if api_key != self.publishable_key:
            raise HTTPBoundaryError(401, "APIKEY_INVALID", "apikey does not match project public key")
        return {"rpc": rpc, "role": role, "token": token}


def route_policy(method: str, path: str) -> Tuple[int, str, str]:
    """Return (status_if_not_normal, action, allow) for the Render worker.

    Only GET /health and POST /tick exist. No other public route or verb works.
    The returned status is 0 for an allowed route.
    """
    known = {"/health": "GET", "/tick": "POST"}
    if path in known:
        if method == known[path]:
            return 0, ("health" if path == "/health" else "tick"), ""
        return 405, "method_not_allowed", known[path]
    return 404, "not_found", ""


def verify_tick_request(headers: Dict[str, str], raw_body: bytes, *,
                        tick_key: Optional[str], clock: dt.datetime,
                        tolerance: int = TICK_TOLERANCE_SECONDS) -> Dict[str, Any]:
    """Verify one signed POST /tick request. Fail closed with HTTPBoundaryError."""
    lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    if "transfer-encoding" in lower:
        raise HTTPBoundaryError(400, "INVALID_REQUEST", "chunked encoding is not accepted")
    if not isinstance(tick_key, str) or len(tick_key) < 32:
        raise HTTPBoundaryError(503, "TICK_NOT_CONFIGURED", "tick authentication not configured")
    try:
        length = int(lower.get("content-length", "0"))
    except Exception:
        length = 0
    if not 0 < length <= 4096 or length != len(raw_body):
        raise HTTPBoundaryError(413, "INVALID_REQUEST", "invalid body length")
    signature = lower.get("x-research42-signature", "")
    expected = hmac.new(tick_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, expected):
        raise HTTPBoundaryError(403, "FORBIDDEN", "missing or invalid signature")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        issued = int(payload.get("issued", 0))
        if abs(parse_utc(clock).timestamp() - issued) > tolerance:
            raise HTTPBoundaryError(400, "STALE_REQUEST", "stale request")
    except HTTPBoundaryError:
        raise
    except Exception:
        raise HTTPBoundaryError(400, "INVALID_REQUEST", "invalid request") from None
    return payload


def health_payload(*, service: str = "forecastedge-research-47-worker",
                   version: str, revision: str, worker_id: str,
                   rehearsal_mode: bool, staging_mode: bool, live_acquisition: bool,
                   pins: Dict[str, Any], tick_configured: bool) -> Dict[str, Any]:
    """Build the public /health body. Contains no credential or environment value."""
    return {
        "service": service,
        "version": version,
        "status": "ok",
        "research_only": True,
        "wager": "NO BET",
        "bet": "NO BET",
        "revision": revision,
        "worker_id": worker_id,
        "rehearsal_mode": bool(rehearsal_mode),
        "staging_mode": bool(staging_mode),
        "live_acquisition": bool(live_acquisition),
        "calibration_pin_sha256": pins.get("calibration_pin_sha256"),
        "select_2_4_sha256": pins.get("select_2_4_sha256"),
        "tick_configured": bool(tick_configured),
        "production_deployed": False,
    }


def assert_health_safe(payload: Dict[str, Any], secrets: Iterable[str]) -> None:
    """Fail if /health contains a secret value or credential-looking key."""
    text = json.dumps(payload, sort_keys=True, allow_nan=False)
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 6 and secret in text:
            raise ArchiveError("HEALTH_LEAK", "credential value found in /health payload")
    lowered = text.lower()
    for token in ("authorization", "bearer ", "apikey", "receipt_key", "worker_key", "hmac"):
        if token in lowered:
            raise ArchiveError("HEALTH_LEAK", f"credential field found in /health payload: {token}")
