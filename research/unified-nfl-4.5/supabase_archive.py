#!/usr/bin/env python3
"""Restricted Supabase bfo_research26 archive client (PostgREST RPC only).

Uses Python standard library only. No direct table access: every call is a
security-definer RPC in schema bfo_research26.

4.5 security hardening: the client does NOT accept a Supabase service_role
key, anon key, authenticated key, or secret key. It requires a restricted
research JWT whose `role` claim is the least-privilege database role:

  * bfo_research_worker   - worker JWT (no enqueue, no direct table grants)
  * bfo_research_enqueuer - enqueue-only JWT (enqueue + server time)

The JWT signature is checked by the Supabase API gateway with the project JWT
secret. The gateway `apikey` header must hold the project public key
(`SUPABASE_PUBLISHABLE_KEY`, either `sb_publishable_...` or a legacy anon
JWT), never a minted restricted JWT. Restricted JWTs go only in
`Authorization: Bearer`. The worker key, enqueuer key, and receipt HMAC key
never appear in logs or error messages.
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Sequence

from archive_base import (
    ArchiveError,
    canonical_json,
    iso_us,
    verify_signature,
)

SCHEMA_DEFAULT = "bfo_research26"
WORKER_ROLE_DEFAULT = "bfo_research_worker"
ENQUEUER_ROLE_DEFAULT = "bfo_research_enqueuer"
FORBIDDEN_ROLES = (
    "service_role", "anon", "authenticated", "postgres", "supabase_admin",
    "authenticator", "supabase_read_only_user",
)


def decode_jwt_role(token: str) -> str:
    """Return the role claim from a compact JWT. Does not verify the signature."""
    if not isinstance(token, str) or token.count(".") != 2:
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "restricted research JWT required (a Supabase secret key or service_role key is not accepted)",
        )
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8"))
    except Exception:
        raise ArchiveError("ARCHIVE_CONFIG", "restricted research JWT is not decodable") from None
    role = payload.get("role") if isinstance(payload, dict) else None
    if not isinstance(role, str) or not role:
        raise ArchiveError("ARCHIVE_CONFIG", "restricted research JWT has no role claim")
    return role


def validate_research_jwt(token: str, expected_role: str) -> str:
    """Require a JWT whose role claim is the exact restricted research role."""
    role = decode_jwt_role(token)
    if role in FORBIDDEN_ROLES:
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            f"role {role} is not allowed; use a restricted research JWT (role {expected_role})",
        )
    if role != expected_role:
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            f"JWT role {role} is not allowed; use role {expected_role}",
        )
    return role


def validate_publishable_key(key: str, *, restricted_keys: Sequence[str] = ()) -> str:
    """Require a public Supabase API key for the gateway `apikey` header.

    Accepts a new `sb_publishable_...` key or a legacy anon JWT. Rejects
    secret keys, service_role JWTs, JWTs with a role other than `anon`, and
    restricted research JWTs (including equality with the worker or enqueuer
    key). The rejected value is never echoed in the error message.
    """
    if not isinstance(key, str) or not key.strip():
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY required (public sb_publishable_... key or legacy anon JWT)",
        )
    value = key.strip()
    for restricted in restricted_keys:
        if restricted and value == restricted:
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                "SUPABASE_PUBLISHABLE_KEY must not equal RESEARCH45_WORKER_KEY or RESEARCH45_ENQUEUER_KEY",
            )
    if value.lower().startswith("sb_secret_"):
        raise ArchiveError(
            "ARCHIVE_CONFIG",
            "SUPABASE_PUBLISHABLE_KEY must be a public key; sb_secret_... keys are not allowed",
        )
    if value.startswith("sb_publishable_"):
        if len(value) <= len("sb_publishable_"):
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_PUBLISHABLE_KEY is empty or too short")
        return value
    if value.count(".") == 2:
        try:
            role = decode_jwt_role(value)
        except ArchiveError:
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_PUBLISHABLE_KEY is not a decodable anon JWT") from None
        if role != "anon":
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                f"SUPABASE_PUBLISHABLE_KEY JWT role must be anon, not {role}",
            )
        return value
    raise ArchiveError(
        "ARCHIVE_CONFIG",
        "SUPABASE_PUBLISHABLE_KEY must be an sb_publishable_... key or a legacy anon JWT",
    )


class SupabaseArchive:
    """Minimal PostgREST client for the restricted bfo_research26 schema."""

    def __init__(self, base_url: str, worker_key: str, *,
                 publishable_key: str,
                 enqueuer_key: Optional[str] = None,
                 schema: str = SCHEMA_DEFAULT,
                 receipt_key: Optional[str] = None,
                 key_id: Optional[str] = None,
                 worker_role: str = WORKER_ROLE_DEFAULT,
                 enqueuer_role: str = ENQUEUER_ROLE_DEFAULT,
                 timeout: int = 30,
                 transport=None):
        if not isinstance(base_url, str) or not base_url.strip():
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL required")
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        loopback = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if not (parsed.scheme == "https" or (parsed.scheme == "http" and loopback)):
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL must use https (loopback http allowed only for tests)")
        if not isinstance(worker_key, str) or len(worker_key) < 8:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH45_WORKER_KEY required (restricted worker JWT)")
        validate_research_jwt(worker_key, worker_role)
        if enqueuer_key is not None:
            if not isinstance(enqueuer_key, str) or len(enqueuer_key) < 8:
                raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH45_ENQUEUER_KEY is empty or too short")
            validate_research_jwt(enqueuer_key, enqueuer_role)
        public_key = validate_publishable_key(
            publishable_key, restricted_keys=(worker_key, enqueuer_key or ""))
        if not isinstance(schema, str) or schema != SCHEMA_DEFAULT:
            raise ArchiveError("ARCHIVE_CONFIG", f"archive schema must be {SCHEMA_DEFAULT}")
        self.base_url = base_url.rstrip("/")
        self._publishable_key = public_key
        self._worker_key = worker_key
        self._enqueuer_key = enqueuer_key or worker_key
        self.worker_role = worker_role
        self.enqueuer_role = enqueuer_role
        self.schema = schema
        self.receipt_key = receipt_key
        self.key_id = key_id
        self.timeout = timeout
        self._transport = transport or urllib.request.urlopen

    def _sanitize(self, text: str) -> str:
        out = str(text)
        for secret in (self._worker_key, self._enqueuer_key):
            if secret:
                out = out.replace(secret, "[REDACTED]")
        if self.receipt_key:
            out = out.replace(self.receipt_key, "[REDACTED]")
        return out

    def _rpc(self, name: str, payload: Dict[str, Any], *, key: Optional[str] = None):
        token = key or self._worker_key
        url = f"{self.base_url}/rest/v1/rpc/{urllib.parse.quote(name)}"
        body = canonical_json(payload).encode("utf-8")
        headers = {
            "apikey": self._publishable_key,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Accept-Profile": self.schema,
            "Content-Profile": self.schema,
            "User-Agent": "ForecastEdge-Unified-Research-4.5",
        }
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with self._transport(request, timeout=self.timeout) as response:
                raw = response.read()
                status = getattr(response, "status", 200)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(600).decode("utf-8", "replace")
            except Exception:
                pass
            raise ArchiveError("SUPABASE_RPC_HTTP", self._sanitize(f"{exc.code} {detail}")) from None
        except Exception as exc:
            raise ArchiveError("SUPABASE_UNAVAILABLE", self._sanitize(type(exc).__name__)) from None
        if status != 200:
            raise ArchiveError("SUPABASE_RPC_HTTP", f"unexpected status {status}")
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "RPC returned invalid JSON") from None

    @staticmethod
    def _first(result):
        if isinstance(result, list):
            return result[0] if result else None
        return result

    def _job(self, row: Any) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        if not isinstance(row, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "job row must be an object")
        if "spec" in row and isinstance(row["spec"], str):
            row = dict(row)
            row["spec"] = json.loads(row["spec"])
        return row

    def enqueue_job(self, idempotency_key: str, season: int, week: int, slot: str,
                    freeze_at: Any, deadline_at: Any, earliest_kickoff_at: Any,
                    spec: Dict[str, Any]) -> Dict[str, Any]:
        result = self._first(self._rpc("enqueue_research_job", {
            "p_idempotency_key": idempotency_key,
            "p_season": season,
            "p_week": week,
            "p_slot": slot,
            "p_freeze_at": iso_us(freeze_at),
            "p_deadline_at": iso_us(deadline_at),
            "p_earliest_kickoff_at": iso_us(earliest_kickoff_at),
            "p_spec": spec,
        }, key=self._enqueuer_key))
        job = self._job(result)
        if job is None:
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "enqueue returned no job")
        return job

    def claim_job(self, worker_id: str, lease_seconds: int = 300) -> Optional[Dict[str, Any]]:
        result = self._first(self._rpc("claim_research_job", {
            "p_worker_id": worker_id,
            "p_lease_seconds": lease_seconds,
        }))
        return self._job(result)

    def claim_job_by_id(self, job_id: str, worker_id: str, lease_seconds: int = 300) -> Optional[Dict[str, Any]]:
        result = self._first(self._rpc("claim_research_job_by_id", {
            "p_job_id": job_id,
            "p_worker_id": worker_id,
            "p_lease_seconds": lease_seconds,
        }))
        return self._job(result)

    def get_receipt(self, job_id: str) -> Optional[Dict[str, Any]]:
        result = self._first(self._rpc("get_research_receipt", {"p_job_id": job_id}))
        return result if isinstance(result, dict) else None

    def selfcheck(self) -> Dict[str, Any]:
        result = self._first(self._rpc("staging_selfcheck", {}))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "selfcheck result must be an object")
        return result

    def scheduler_selfcheck(self) -> Dict[str, Any]:
        result = self._first(self._rpc("scheduler_selfcheck", {}))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "scheduler selfcheck result must be an object")
        return result

    def record_evidence(self, job_id: str, evidence_key: str, source: str, url: str,
                        kind: str, retrieved_at: Any, published_at: Any, sha256: str,
                        size_bytes: int, status: str, pre_freeze: bool,
                        raw_text: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        result = self._rpc("record_research_evidence", {
            "p_job_id": job_id,
            "p_evidence_key": evidence_key,
            "p_source": source,
            "p_url": url,
            "p_kind": kind,
            "p_retrieved_at": iso_us(retrieved_at),
            "p_published_at": iso_us(published_at) if published_at else None,
            "p_sha256": sha256,
            "p_bytes": int(size_bytes),
            "p_status": status,
            "p_pre_freeze": bool(pre_freeze),
            "p_raw_text": raw_text,
            "p_metadata": metadata or {},
        })
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "evidence result must be an object")
        return result

    def archive_card(self, job_id: str, worker_id: str, idempotency_key: str,
                     card_text: str, card_sha256: str, freeze_at: Any, deadline_at: Any) -> Dict[str, Any]:
        result = self._first(self._rpc("archive_research_card", {
            "p_job_id": job_id,
            "p_worker_id": worker_id,
            "p_idempotency_key": idempotency_key,
            "p_card_text": card_text,
            "p_card_sha256": card_sha256,
            "p_freeze_at": iso_us(freeze_at),
            "p_deadline_at": iso_us(deadline_at),
            "p_key_id": self.key_id or "",
        }))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "archive receipt must be an object")
        return result

    def block_job(self, job_id: str, worker_id: str, error: str) -> None:
        self._rpc("block_research_job", {
            "p_job_id": job_id,
            "p_worker_id": worker_id,
            "p_error": str(error)[:1000],
        })

    def record_supplement(self, job_id: str, kind: str, payload: Any) -> Dict[str, Any]:
        result = self._first(self._rpc("record_research_supplement", {
            "p_job_id": job_id,
            "p_kind": kind,
            "p_payload": payload,
        }))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "supplement result must be an object")
        return result

    def now(self) -> str:
        result = self._first(self._rpc("research_server_time", {}))
        if not isinstance(result, dict) or not result.get("now"):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "server time missing")
        return iso_us(result["now"])

    def verify_receipt(self, receipt: Dict[str, Any]) -> Dict[str, Any]:
        if not self.receipt_key:
            raise ArchiveError("RECEIPT_KEY_INVALID", "receipt_key is required to verify receipts")
        return verify_signature(receipt, self.receipt_key, self.key_id)
