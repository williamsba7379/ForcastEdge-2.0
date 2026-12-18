#!/usr/bin/env python3
"""Archive adapters for Unified NFL Research 4.7.

Research only. NO BET. Wraps the unchanged 4.5 archive clients with the 4.7
HTTP/gateway policy, strict publishable-key header check, pre-freeze evidence
gate and a durable evidence read RPC. No live credential or network call is
used by tests.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Sequence

from archive_base import ArchiveError, canonical_json, iso_us
from local_archive import LocalArchive
from supabase_archive import SupabaseArchive
import http_policy
import prefreeze


class LocalArchive47(LocalArchive):
    """Rehearsal archive plus evidence read and pre-freeze gate support."""

    def get_evidence(self, job_id: str) -> list:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, job_id, evidence_key, source, url, kind, retrieved_at, published_at, "
                "sha256, bytes, status, pre_freeze, raw_text, metadata_text, created_at "
                "FROM evidence WHERE job_id=? ORDER BY created_at, id",
                (job_id,),
            ).fetchall()
            out = []
            for row in rows:
                try:
                    metadata = json.loads(row["metadata_text"] or "{}")
                except Exception:
                    metadata = {}
                out.append({
                    "id": row["id"],
                    "job_id": row["job_id"],
                    "evidence_key": row["evidence_key"],
                    "source": row["source"],
                    "url": row["url"],
                    "kind": row["kind"],
                    "retrieved_at": row["retrieved_at"],
                    "published_at": row["published_at"],
                    "sha256": row["sha256"],
                    "bytes": row["bytes"],
                    "status": row["status"],
                    "pre_freeze": bool(row["pre_freeze"]),
                    "raw_text": row["raw_text"],
                    "metadata": metadata,
                    "created_at": row["created_at"],
                })
            return out
        finally:
            conn.close()


class SupabaseArchive47(SupabaseArchive):
    """Restricted PostgREST client with 4.7 strict headers and RPC matrix."""

    def __init__(self, base_url: str, worker_key: str, *,
                 publishable_key: str, enqueuer_key: Optional[str] = None,
                 schema: str = http_policy.SCHEMA_DEFAULT,
                 receipt_key: Optional[str] = None,
                 key_id: Optional[str] = None,
                 worker_role: str = http_policy.WORKER_ROLE,
                 enqueuer_role: str = http_policy.ENQUEUER_ROLE,
                 timeout: int = 30, transport=None):
        if not isinstance(base_url, str) or not base_url.strip():
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL required")
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        loopback = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if not (parsed.scheme == "https" or (parsed.scheme == "http" and loopback)):
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL must use https (loopback http allowed only for tests)")
        if worker_role != http_policy.WORKER_ROLE or enqueuer_role != http_policy.ENQUEUER_ROLE:
            raise ArchiveError("ARCHIVE_CONFIG", "research roles are fixed")
        http_policy.validate_research_jwt(worker_key, http_policy.WORKER_ROLE)
        if enqueuer_key is not None:
            http_policy.validate_research_jwt(enqueuer_key, http_policy.ENQUEUER_ROLE)
        public_key = http_policy.validate_publishable_key(
            publishable_key, restricted_keys=(worker_key, enqueuer_key or ""))
        if schema != http_policy.SCHEMA_DEFAULT:
            raise ArchiveError("ARCHIVE_CONFIG", f"archive schema must be {http_policy.SCHEMA_DEFAULT}")
        self.base_url = base_url.rstrip("/")
        self._publishable_key = public_key
        self._worker_key = worker_key
        self._has_enqueuer_key = enqueuer_key is not None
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
        for secret in (self._worker_key, self._enqueuer_key, self._publishable_key):
            if secret:
                out = out.replace(secret, "[REDACTED]")
        if self.receipt_key:
            out = out.replace(self.receipt_key, "[REDACTED]")
        return out

    def _rpc(self, name: str, payload: Dict[str, Any], *, key: Optional[str] = None):
        if key is None:
            token = self._worker_key
            role = http_policy.WORKER_ROLE
            http_policy.validate_research_jwt(token, role)
        else:
            if not self._has_enqueuer_key or key != self._enqueuer_key:
                raise ArchiveError("HTTP_ROLE_FORBIDDEN", "enqueue requires the restricted enqueuer JWT")
            token = key
            role = http_policy.ENQUEUER_ROLE
            http_policy.validate_research_jwt(token, role)
        http_policy.check_rpc_allowed(role, name)
        headers = http_policy.build_archive_headers(
            self._publishable_key, token, role,
            restricted_keys=(self._worker_key, self._enqueuer_key),
            schema=self.schema,
        )
        url = f"{self.base_url}/rest/v1/rpc/{urllib.parse.quote(name)}"
        body = canonical_json(payload).encode("utf-8")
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

    def get_evidence(self, job_id: str) -> list:
        result = self._rpc("get_research_evidence", {"p_job_id": job_id})
        if isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict) and "get_research_evidence" in result[0]:
            result = result[0]["get_research_evidence"]
        if result is None:
            return []
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except Exception:
                raise ArchiveError("SUPABASE_RESPONSE_INVALID", "evidence result must be a JSON list") from None
        if not isinstance(result, list):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "evidence result must be a list")
        return result


class GuardedArchive47:
    """Wrap an archive so prospective jobs cannot write evidence after freeze.

    Publication may only replay evidence that was already committed before
    freeze_at with pre_freeze=true and authenticated source metadata. The card
    gate runs before archive_card. The Week 15 staging envelope is kept
    separate.
    """

    def __init__(self, backend: Any, *, now_fn=None, prospective: bool = True,
                 enforce_card_gate: bool = True):
        self.backend = backend
        self.receipt_key = getattr(backend, "receipt_key", None)
        self.key_id = getattr(backend, "key_id", None)
        self.prospective = bool(prospective)
        self.enforce_card_gate = bool(enforce_card_gate)
        self._now_fn = now_fn

    def now(self) -> str:
        if self._now_fn is not None:
            return iso_us(self._now_fn())
        return self.backend.now()

    def _clock(self) -> dt.datetime:
        if self._now_fn is not None:
            return self._now_fn()
        from archive_base import parse_utc
        return parse_utc(self.backend.now())

    def get_evidence(self, job_id: str) -> list:
        return self.backend.get_evidence(job_id)

    def claim_job(self, *args, **kwargs):
        return self.backend.claim_job(*args, **kwargs)

    def claim_job_by_id(self, *args, **kwargs):
        return self.backend.claim_job_by_id(*args, **kwargs)

    def record_supplement(self, *args, **kwargs):
        return self.backend.record_supplement(*args, **kwargs)

    def block_job(self, *args, **kwargs):
        return self.backend.block_job(*args, **kwargs)

    def verify_receipt(self, receipt):
        return self.backend.verify_receipt(receipt)

    def enqueue_job(self, *args, **kwargs):
        return self.backend.enqueue_job(*args, **kwargs)

    def _job(self, job_id: str) -> Dict[str, Any]:
        getter = getattr(self.backend, "get_job", None)
        if getter is None:
            raise ArchiveError("EVIDENCE_GATE_FAILED", "job lookup unavailable")
        return getter(job_id)

    def record_evidence(self, *, job_id: str, evidence_key: str, source: str, url: str,
                        kind: str, retrieved_at: Any, published_at: Any, sha256: str,
                        size_bytes: int, status: str, pre_freeze: bool,
                        raw_text: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.prospective:
            return self.backend.record_evidence(
                job_id=job_id, evidence_key=evidence_key, source=source, url=url, kind=kind,
                retrieved_at=retrieved_at, published_at=published_at, sha256=sha256,
                size_bytes=size_bytes, status=status, pre_freeze=pre_freeze,
                raw_text=raw_text, metadata=metadata,
            )
        job = self._job(job_id)
        if prefreeze.is_staging_job(job):
            return self.backend.record_evidence(
                job_id=job_id, evidence_key=evidence_key, source=source, url=url, kind=kind,
                retrieved_at=retrieved_at, published_at=published_at, sha256=sha256,
                size_bytes=size_bytes, status=status, pre_freeze=pre_freeze,
                raw_text=raw_text, metadata=metadata,
            )
        if status != "VERIFIED" or pre_freeze is not True:
            raise ArchiveError("EVIDENCE_POST_FREEZE", "publication cannot record non-verified or post-freeze evidence")
        cutoff = prefreeze.evidence_cutoff(job)
        now = self._clock()
        if now >= cutoff:
            raise ArchiveError("EVIDENCE_POST_FREEZE", "evidence must be committed before freeze_at")
        row = next((r for r in self.backend.get_evidence(job_id)
                    if r.get("evidence_key") == evidence_key), None)
        if row is None:
            raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", f"{evidence_key}: not committed by intake")
        usable = prefreeze.usable_evidence(row, cutoff, staging=False)
        same = (
            row.get("sha256") == sha256
            and int(row.get("bytes", -1)) == int(size_bytes)
            and row.get("url") == url
            and row.get("status") == "VERIFIED"
        )
        if not usable or not same:
            raise ArchiveError("EVIDENCE_GATE_FAILED", f"{evidence_key}: committed evidence differs or is not pre-freeze verified")
        return {"id": row.get("id"), "duplicate": True, "sha256": sha256}

    def archive_card(self, *, job_id: str, worker_id: str, idempotency_key: str,
                     card_text: str, card_sha256: str, freeze_at: Any, deadline_at: Any) -> Dict[str, Any]:
        if self.prospective and self.enforce_card_gate:
            job = self._job(job_id)
            if not prefreeze.is_staging_job(job):
                rows = self.backend.get_evidence(job_id)
                gate = prefreeze.gate_card_evidence(rows, job, self._clock)
                try:
                    card = json.loads(card_text)
                except Exception:
                    raise ArchiveError("CARD_INVALID", "card_text must be JSON")
                ev = card.get("evidence") if isinstance(card, dict) else None
                if isinstance(ev, dict):
                    if ev.get("pre_freeze_verified_count") is not None and int(ev["pre_freeze_verified_count"]) != gate["count"]:
                        raise ArchiveError("EVIDENCE_GATE_FAILED", "card evidence count differs from verified pre-freeze rows")
                    if ev.get("source_authenticated") is False:
                        raise ArchiveError("EVIDENCE_GATE_FAILED", "card does not use authenticated sources")
        return self.backend.archive_card(
            job_id=job_id, worker_id=worker_id, idempotency_key=idempotency_key,
            card_text=card_text, card_sha256=card_sha256, freeze_at=freeze_at, deadline_at=deadline_at,
        )
