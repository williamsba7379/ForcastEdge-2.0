#!/usr/bin/env python3
"""Archive adapters for Unified NFL Research 4.8.

Research only. NO BET. Wraps the unchanged 4.5/4.7 clients with:
  * idempotent replay of pre-freeze evidence at and after freeze,
  * immutable pre-freeze input rows and a sealed input bundle,
  * server-verifiable attestations and complete evidence coverage,
  * card binding to input hashes and a publication binding record.
No live call is made by this module.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
for _p in (str(BASE45), str(BASE47), str(PKG)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from archive47 import LocalArchive47, SupabaseArchive47, GuardedArchive47  # noqa: E402
from supabase_archive import SupabaseArchive  # noqa: E402
import http_policy48  # noqa: E402
import prefreeze48  # noqa: E402
import attestation as att48  # noqa: E402
from attestation import (  # noqa: E402
    SourceAttestor,
    evidence_set_sha256,
    input_keys_sha256,
    prediction_input_sha256,
    verify_attestation,
    verify_content_digest,
)
from source_auth import SourceAuthenticator  # noqa: E402

EXTRA_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS research48_prefreeze_inputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    input_key TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256)=64),
    bytes INTEGER NOT NULL CHECK (bytes > 0),
    raw_text TEXT,
    content_b64 TEXT,
    source_id TEXT NOT NULL,
    publisher TEXT NOT NULL,
    prediction_input_sha256 TEXT NOT NULL CHECK (length(prediction_input_sha256)=64),
    attestation_text TEXT NOT NULL,
    metadata_text TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (job_id, input_key),
    CHECK (raw_text IS NOT NULL OR content_b64 IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS research48_prefreeze_bundles (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    bundle_text TEXT NOT NULL,
    bundle_sha256 TEXT NOT NULL CHECK (length(bundle_sha256)=64),
    snapshots_sha256 TEXT NOT NULL CHECK (length(snapshots_sha256)=64),
    input_keys_sha256 TEXT NOT NULL CHECK (length(input_keys_sha256)=64),
    evidence_set_sha256 TEXT NOT NULL CHECK (length(evidence_set_sha256)=64),
    prediction_input_sha256 TEXT NOT NULL CHECK (length(prediction_input_sha256)=64),
    document_hash_version TEXT NOT NULL DEFAULT 'bfo_research48.document.v1',
    document_sha256 TEXT NOT NULL CHECK (length(document_sha256)=64),
    document_canonical_text TEXT NOT NULL,
    slate_sha256 TEXT NOT NULL CHECK (length(slate_sha256)=64),
    engine_revision TEXT NOT NULL,
    source_manifest_sha256 TEXT NOT NULL CHECK (length(source_manifest_sha256)=64),
    input_count INTEGER NOT NULL CHECK (input_count > 0),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS research48_publication_bindings (
    card_id TEXT PRIMARY KEY REFERENCES archive_cards(id),
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),
    card_sha256 TEXT NOT NULL,
    bundle_sha256 TEXT NOT NULL,
    input_keys_sha256 TEXT NOT NULL,
    evidence_set_sha256 TEXT NOT NULL,
    prediction_input_sha256 TEXT NOT NULL,
    document_sha256 TEXT NOT NULL,
    document_hash_version TEXT NOT NULL,
    slate_sha256 TEXT NOT NULL,
    input_count INTEGER NOT NULL,
    attestation_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS forbid_r48_inputs_update BEFORE UPDATE ON research48_prefreeze_inputs
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_r48_inputs_delete BEFORE DELETE ON research48_prefreeze_inputs
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_r48_bundles_update BEFORE UPDATE ON research48_prefreeze_bundles
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_r48_bundles_delete BEFORE DELETE ON research48_prefreeze_bundles
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_r48_bindings_update BEFORE UPDATE ON research48_publication_bindings
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_r48_bindings_delete BEFORE DELETE ON research48_publication_bindings
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
"""


class LocalArchive48(LocalArchive47):
    """SQLite rehearsal archive with persisted inputs, bundles and bindings."""

    def __init__(self, db_path: Path | str, receipt_key: str, *,
                 key_id: str = "bfo_research26-v1", clock=None,
                 attestation_key: Optional[str] = None,
                 role: Optional[str] = None):
        super().__init__(db_path, receipt_key, key_id=key_id, clock=clock)
        self.attestation_key = attestation_key
        self.role = http_policy48.normalize_role(role) if role else None
        conn = self._connect()
        try:
            conn.executescript(EXTRA_SCHEMA_SQL)
        finally:
            conn.close()

    def _require(self, rpc: str) -> None:
        if self.role:
            http_policy48.check_rpc_allowed(self.role, rpc)

    def claim_job(self, worker_id: str, lease_seconds: int = 300):
        self._require("claim_research_job")
        role = self.role
        if role not in (http_policy48.INTAKE_ROLE, http_policy48.PUBLISHER_ROLE,
                        http_policy48.LEGACY_WORKER_ROLE):
            return super().claim_job(worker_id, lease_seconds)
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ArchiveError("INVALID_WORKER", "worker_id required")
        if not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ArchiveError("INVALID_LEASE", "lease_seconds must be positive")
        conn = self._tx()
        try:
            now_dt = self._clock()
            now = iso_us(now_dt)
            conn.execute(
                "UPDATE jobs SET status='EXPIRED', last_error='DEADLINE_EXCEEDED', updated_at=? "
                "WHERE status IN ('QUEUED','CLAIMED') AND ? >= deadline_at",
                (now, now),
            )
            if role == http_policy48.INTAKE_ROLE:
                phase = "intake"
                row = conn.execute(
                    "SELECT * FROM jobs WHERE ? < freeze_at AND ? < deadline_at AND "
                    "(status='QUEUED' OR (status='CLAIMED' AND claim_expires_at <= ?)) "
                    "ORDER BY created_at, id LIMIT 1",
                    (now, now, now),
                ).fetchone()
            else:
                phase = "publication"
                row = conn.execute(
                    "SELECT * FROM jobs WHERE ? >= freeze_at AND ? < deadline_at AND "
                    "(status='QUEUED' OR (status='CLAIMED' AND "
                    "(claim_expires_at <= ? OR claimed_at < freeze_at))) "
                    "ORDER BY created_at, id LIMIT 1",
                    (now, now, now),
                ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None
            lease_until = iso_us(now_dt + dt.timedelta(seconds=lease_seconds))
            conn.execute(
                "UPDATE jobs SET status='CLAIMED', claimed_by=?, claimed_at=?, claim_expires_at=?, "
                "attempts=attempts+1, updated_at=? WHERE id=?",
                (worker_id, now, lease_until, now, row["id"]),
            )
            self._audit(conn, row["id"], "JOB_CLAIMED", {
                "worker_id": worker_id, "attempt": row["attempts"] + 1,
                "phase": phase, "role": role,
            })
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
            out = self._job_dict(row)
            conn.execute("COMMIT")
            return out
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def archive_card(self, job_id: str, worker_id: str, idempotency_key: str,
                     card_text: str, card_sha256: str, freeze_at: Any, deadline_at: Any):
        self._require("archive_research_card")
        return super().archive_card(
            job_id, worker_id, idempotency_key, card_text, card_sha256, freeze_at, deadline_at,
        )

    def block_job(self, job_id: str, worker_id: str, error: str):
        self._require("block_research_job")
        return super().block_job(job_id, worker_id, error)

    def record_supplement(self, job_id: str, kind: str, payload: Any):
        self._require("record_research_supplement")
        return super().record_supplement(job_id, kind, payload)

    def get_evidence(self, job_id: str):
        self._require("get_research_evidence")
        return super().get_evidence(job_id)

    def record_evidence(self, *args, **kwargs):
        self._require("record_research_evidence")
        return super().record_evidence(*args, **kwargs)

    def _expected_cutoff(self, job_id: str) -> dt.datetime:
        job = self.get_job(job_id)
        return prefreeze48.evidence_cutoff(job)

    def _validate_input_common(self, *, job_id: str, input_key: str, source: str, url: str,
                               kind: str, sha256: str, size_bytes: int,
                               raw_text: Optional[str], content_bytes: Optional[bytes],
                               source_id: str, publisher: str,
                               prediction_input_sha256_value: str,
                               attestation: Dict[str, Any],
                               metadata: Optional[Dict[str, Any]] = None) -> bytes:
        now = parse_utc(self.now())
        cutoff = self._expected_cutoff(job_id)
        if now >= cutoff:
            raise ArchiveError("EVIDENCE_POST_FREEZE", "pre-freeze input must be stored before freeze_at")
        data = verify_content_digest(
            raw_text=raw_text, content_bytes=content_bytes,
            sha256=sha256, size_bytes=int(size_bytes),
        )
        entry = SourceAuthenticator()._match_source(url)[1]
        if publisher != entry["publisher"] or source_id != entry["source_id"]:
            raise ArchiveError("SOURCE_PUBLISHER_MISMATCH", "publisher or source_id does not match manifest")
        if not self.attestation_key:
            raise ArchiveError("ATTESTATION_KEY_REQUIRED", "attestation key required to verify inputs")
        meta = metadata if isinstance(metadata, dict) else {}
        verify_attestation(
            attestation, self.attestation_key, job_id=job_id, evidence_key=input_key,
            kind=kind, url=url, sha256=sha256, size_bytes=int(size_bytes),
            source_id=source_id, publisher=publisher,
            prediction_input_sha256_value=prediction_input_sha256_value,
            document_sha256_value=meta.get("document_sha256"),
            document_hash_version=meta.get("document_hash_version"),
            slate_sha256_value=meta.get("slate_sha256"),
            engine_revision=meta.get("engine_revision"),
            source_manifest_sha256=meta.get("source_manifest_sha256"),
        )
        return data

    def record_prefreeze_input(self, *, job_id: str, input_key: str, source: str, url: str,
                               kind: str, sha256: str, size_bytes: int,
                               raw_text: Optional[str], content_bytes: Optional[bytes],
                               source_id: str, publisher: str,
                               prediction_input_sha256: str,
                               attestation: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None,
                               content_base64: Optional[str] = None) -> Dict[str, Any]:
        self._require("record_research_input")
        self._validate_input_common(
            job_id=job_id, input_key=input_key, source=source, url=url, kind=kind,
            sha256=sha256, size_bytes=size_bytes, raw_text=raw_text,
            content_bytes=content_bytes, source_id=source_id, publisher=publisher,
            prediction_input_sha256_value=prediction_input_sha256, attestation=attestation,
            metadata=metadata,
        )
        content_b64 = content_base64
        if raw_text is None and content_bytes is not None:
            content_b64 = base64.b64encode(bytes(content_bytes)).decode("ascii")
        att_text = canonical_json(attestation)
        meta_text = canonical_json(metadata or {})
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM research48_prefreeze_inputs WHERE job_id=? AND input_key=?",
                (job_id, input_key),
            ).fetchone()
            if existing is not None:
                same = (
                    existing["source"] == source and existing["url"] == url
                    and existing["kind"] == kind and existing["sha256"] == sha256
                    and int(existing["bytes"]) == int(size_bytes)
                    and existing["raw_text"] == raw_text and existing["content_b64"] == content_b64
                    and existing["source_id"] == source_id and existing["publisher"] == publisher
                    and existing["prediction_input_sha256"] == prediction_input_sha256
                    and existing["attestation_text"] == att_text
                )
                conn.execute("COMMIT")
                if not same:
                    raise ArchiveError("DUPLICATE_CONFLICT", f"pre-freeze input conflict: {input_key}")
                return {"id": existing["id"], "duplicate": True, "sha256": sha256}
            cur = conn.execute(
                "INSERT INTO research48_prefreeze_inputs(job_id,input_key,source,url,kind,sha256,"
                "bytes,raw_text,content_b64,source_id,publisher,prediction_input_sha256,"
                "attestation_text,metadata_text,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, input_key, source, url, kind, sha256, int(size_bytes), raw_text,
                 content_b64, source_id, publisher, prediction_input_sha256, att_text,
                 meta_text, self.now()),
            )
            self._audit(conn, job_id, "PREFREEZE_INPUT_RECORDED",
                        {"input_key": input_key, "sha256": sha256})
            conn.execute("COMMIT")
            return {"id": cur.lastrowid, "duplicate": False, "sha256": sha256}
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def get_prefreeze_inputs(self, job_id: str) -> list:
        self._require("get_research_bundle")
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM research48_prefreeze_inputs WHERE job_id=? ORDER BY input_key",
                (job_id,),
            ).fetchall()
            out = []
            for row in rows:
                raw_text = row["raw_text"]
                content_bytes = base64.b64decode(row["content_b64"]) if row["content_b64"] else None
                out.append({
                    "id": row["id"],
                    "job_id": row["job_id"],
                    "input_key": row["input_key"],
                    "source": row["source"],
                    "url": row["url"],
                    "kind": row["kind"],
                    "sha256": row["sha256"],
                    "bytes": row["bytes"],
                    "raw_text": raw_text,
                    "content_bytes": None if raw_text is not None else content_bytes,
                    "source_id": row["source_id"],
                    "publisher": row["publisher"],
                    "prediction_input_sha256": row["prediction_input_sha256"],
                    "attestation": json.loads(row["attestation_text"]),
                    "metadata": json.loads(row["metadata_text"] or "{}"),
                    "created_at": row["created_at"],
                })
            return out
        finally:
            conn.close()

    def seal_prefreeze_bundle(self, *, job_id: str, bundle_text: str, bundle_sha256: str,
                              snapshots_sha256: str, input_keys_sha256: str,
                              evidence_set_sha256: str, prediction_input_sha256: str,
                              input_count: int) -> Dict[str, Any]:
        self._require("seal_research_bundle")
        now = parse_utc(self.now())
        if now >= self._expected_cutoff(job_id):
            raise ArchiveError("EVIDENCE_POST_FREEZE", "bundle must be sealed before freeze_at")
        if sha256_text(bundle_text) != bundle_sha256:
            raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", "bundle digest mismatch")
        inputs = self.get_prefreeze_inputs(job_id)
        if not inputs or len(inputs) != int(input_count):
            raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "bundle input count differs")
        manifest = [{"evidence_key": r["input_key"], "sha256": r["sha256"],
                     "bytes": int(r["bytes"]), "source_id": r["source_id"]} for r in inputs]
        if input_keys_sha256 != att48.input_keys_sha256([r["input_key"] for r in inputs]):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "input keys digest differs")
        if evidence_set_sha256 != att48.evidence_set_sha256(manifest):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "evidence set digest differs")
        try:
            bundle = json.loads(bundle_text)
        except Exception:
            raise ArchiveError("EVIDENCE_BUNDLE_INVALID", "bundle is not JSON") from None
        if not isinstance(bundle, dict) or not isinstance(bundle.get("research48"), dict):
            raise ArchiveError("EVIDENCE_BUNDLE_INVALID", "bundle envelope missing")
        meta = bundle["research48"]
        if meta.get("version") != "bfo_research48.bundle.v2":
            raise ArchiveError("EVIDENCE_BUNDLE_INVALID", "canonical bundle v2 required")
        job = self.get_job(job_id)
        derived = prefreeze48.canonical_document_fields(job, bundle)
        doc_sha = derived["document_sha256"]
        if doc_sha != snapshots_sha256:
            raise ArchiveError("EVIDENCE_DOCUMENT_HASH_MISMATCH", "bundle snapshots digest is not canonical document hash")
        if meta.get("document_sha256") != doc_sha or meta.get("document_hash_version") != att48.DOCUMENT_HASH_VERSION:
            raise ArchiveError("EVIDENCE_DOCUMENT_HASH_MISMATCH", "bundle document binding differs")
        if meta.get("document_canonical_text") != derived["document_canonical_text"]:
            raise ArchiveError("EVIDENCE_DOCUMENT_HASH_MISMATCH", "bundle canonical document text differs")
        if (meta.get("slate_sha256") != derived["slate_sha256"]
                or meta.get("slate_game_ids") != derived["slate_game_ids"]
                or meta.get("slate_count") != derived["slate_count"]):
            raise ArchiveError("SLATE_COVERAGE_MISMATCH", "bundle slate coverage differs")
        if (meta.get("engine_revision") != derived["engine_revision"]
                or meta.get("source_manifest_sha256") != derived["source_manifest_sha256"]):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "bundle engine/manifest binding differs")
        expected_pred = att48.prediction_input_sha256_v2(
            document_sha256_value=doc_sha,
            slate_sha256_value=derived["slate_sha256"],
            engine_revision=derived["engine_revision"],
            source_manifest_sha256=derived["source_manifest_sha256"],
            input_keys_sha=input_keys_sha256, evidence_set_sha=evidence_set_sha256,
        )
        if prediction_input_sha256 != expected_pred:
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "prediction input digest differs")
        if any(r["prediction_input_sha256"] != expected_pred for r in inputs):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "input attestation binding differs")
        for r in inputs:
            meta_r = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
            for field, want in (
                ("document_sha256", doc_sha),
                ("document_hash_version", att48.DOCUMENT_HASH_VERSION),
                ("slate_sha256", derived["slate_sha256"]),
                ("engine_revision", derived["engine_revision"]),
                ("source_manifest_sha256", derived["source_manifest_sha256"]),
            ):
                if str(meta_r.get(field)) != str(want) or str((r.get("attestation") or {}).get(field)) != str(want):
                    raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"input {field} differs from bundle")
            att = r.get("attestation")
            if not isinstance(att, dict) or att.get("version") != att48.VERSION_V2:
                raise ArchiveError("ATTESTATION_V2_REQUIRED", "input lacks canonical v2 attestation")
            if self.attestation_key:
                verify_attestation(
                    att, self.attestation_key, job_id=job_id, evidence_key=r["input_key"],
                    kind=r["kind"], url=r["url"], sha256=r["sha256"],
                    size_bytes=int(r["bytes"]), source_id=r["source_id"],
                    publisher=r["publisher"], prediction_input_sha256_value=expected_pred,
                    document_sha256_value=doc_sha,
                    document_hash_version=att48.DOCUMENT_HASH_VERSION,
                    slate_sha256_value=derived["slate_sha256"],
                    engine_revision=derived["engine_revision"],
                    source_manifest_sha256=derived["source_manifest_sha256"],
                )
        doc_att = meta.get("document_attestation")
        if self.attestation_key:
            att48.verify_document_attestation(
                doc_att, self.attestation_key, job_id=job_id,
                document_sha256_value=doc_sha,
                document_hash_version=att48.DOCUMENT_HASH_VERSION,
                slate_sha256_value=derived["slate_sha256"],
                game_count=derived["slate_count"],
                freeze_utc=derived["freeze_utc"], deadline_utc=derived["deadline_utc"],
                engine_revision=derived["engine_revision"],
                source_manifest_sha256=derived["source_manifest_sha256"],
            )
        elif not isinstance(doc_att, dict) or doc_att.get("version") != att48.DOCUMENT_ATTESTATION_VERSION:
            raise ArchiveError("DOCUMENT_ATTESTATION_MISSING", "document attestation missing")
        declared = meta.get("inputs") if isinstance(meta.get("inputs"), list) else []
        declared_norm = sorted(
            [{"evidence_key": str(r.get("evidence_key")), "sha256": str(r.get("sha256")),
              "bytes": int(r.get("bytes", -1)), "source_id": str(r.get("source_id"))}
             for r in declared if isinstance(r, dict)],
            key=lambda r: r["evidence_key"],
        )
        if declared_norm != manifest or meta.get("prediction_input_sha256") != expected_pred:
            raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "bundle manifest differs from inputs")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM research48_prefreeze_bundles WHERE job_id=?", (job_id,)
            ).fetchone()
            if existing is not None:
                same = (
                    existing["bundle_sha256"] == bundle_sha256
                    and existing["snapshots_sha256"] == snapshots_sha256
                    and existing["input_keys_sha256"] == input_keys_sha256
                    and existing["evidence_set_sha256"] == evidence_set_sha256
                    and existing["prediction_input_sha256"] == prediction_input_sha256
                    and int(existing["input_count"]) == int(input_count)
                )
                conn.execute("COMMIT")
                if not same:
                    raise ArchiveError("DUPLICATE_CONFLICT", "pre-freeze bundle conflict")
                return {"job_id": job_id, "duplicate": True, "bundle_sha256": bundle_sha256}
            conn.execute(
                "INSERT INTO research48_prefreeze_bundles(job_id,bundle_text,bundle_sha256,"
                "snapshots_sha256,input_keys_sha256,evidence_set_sha256,prediction_input_sha256,"
                "document_hash_version,document_sha256,document_canonical_text,slate_sha256,"
                "engine_revision,source_manifest_sha256,input_count,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, bundle_text, bundle_sha256, snapshots_sha256, input_keys_sha256,
                 evidence_set_sha256, prediction_input_sha256, att48.DOCUMENT_HASH_VERSION,
                 doc_sha, derived["document_canonical_text"], derived["slate_sha256"],
                 derived["engine_revision"], derived["source_manifest_sha256"],
                 int(input_count), self.now()),
            )
            self._audit(conn, job_id, "PREFREEZE_BUNDLE_SEALED",
                        {"bundle_sha256": bundle_sha256, "prediction_input_sha256": prediction_input_sha256})
            conn.execute("COMMIT")
            return {"job_id": job_id, "duplicate": False, "bundle_sha256": bundle_sha256}
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def get_prefreeze_bundle(self, job_id: str) -> Optional[Dict[str, Any]]:
        self._require("get_research_bundle")
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM research48_prefreeze_bundles WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            return dict(row)
        finally:
            conn.close()

    def record_publication_binding(self, *, card_id: str, job_id: str, card_sha256: str,
                                   bundle_sha256: str, input_keys_sha256: str,
                                   evidence_set_sha256: str, prediction_input_sha256: str,
                                   input_count: int, attestation_count: int,
                                   document_sha256: str = "", document_hash_version: str = "",
                                   slate_sha256: str = "") -> Dict[str, Any]:
        self._require("archive_research_card")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM research48_publication_bindings WHERE job_id=?", (job_id,)
            ).fetchone()
            if existing is not None:
                same = (
                    existing["card_id"] == card_id and existing["card_sha256"] == card_sha256
                    and existing["bundle_sha256"] == bundle_sha256
                    and existing["input_keys_sha256"] == input_keys_sha256
                    and existing["evidence_set_sha256"] == evidence_set_sha256
                    and existing["prediction_input_sha256"] == prediction_input_sha256
                    and existing["document_sha256"] == document_sha256
                    and existing["slate_sha256"] == slate_sha256
                )
                conn.execute("COMMIT")
                if not same:
                    raise ArchiveError("DUPLICATE_CONFLICT", "publication binding conflict")
                return dict(existing) | {"duplicate": True}
            conn.execute(
                "INSERT INTO research48_publication_bindings(card_id,job_id,card_sha256,"
                "bundle_sha256,input_keys_sha256,evidence_set_sha256,prediction_input_sha256,"
                "document_sha256,document_hash_version,slate_sha256,input_count,attestation_count,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (card_id, job_id, card_sha256, bundle_sha256, input_keys_sha256,
                 evidence_set_sha256, prediction_input_sha256, document_sha256,
                 document_hash_version, slate_sha256, int(input_count),
                 int(attestation_count), self.now()),
            )
            self._audit(conn, job_id, "PUBLICATION_BOUND",
                        {"card_id": card_id, "prediction_input_sha256": prediction_input_sha256})
            conn.execute("COMMIT")
            return {"card_id": card_id, "job_id": job_id, "duplicate": False}
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def get_publication_binding(self, job_id: str) -> Optional[Dict[str, Any]]:
        self._require("get_research_binding")
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM research48_publication_bindings WHERE job_id=?", (job_id,)
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def get_card(self, job_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM archive_cards WHERE job_id=?", (job_id,)
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def get_job(self, job_id: str) -> Dict[str, Any]:
        return super().get_job(job_id)


# Keep function names importable without shadowing parameter names.
def input_keys_sha256_fn(keys):
    return input_keys_sha256(keys)


def evidence_set_sha256_fn(rows):
    return evidence_set_sha256(rows)


class SupabaseArchive48(SupabaseArchive47):
    """Role-restricted PostgREST client for 4.8 intake or publication only."""

    def __init__(self, base_url: str, worker_key: str, *,
                 publishable_key: str,
                 role: str = http_policy48.PUBLISHER_ROLE,
                 enqueuer_key: Optional[str] = None,
                 schema: str = http_policy48.SCHEMA_DEFAULT,
                 receipt_key: Optional[str] = None,
                 key_id: Optional[str] = None,
                 timeout: int = 30, transport=None):
        if enqueuer_key:
            raise ArchiveError("PUBLICATION_SECRET_FORBIDDEN", "4.8 client must not receive an enqueuer key")
        normalized = http_policy48.normalize_role(role)
        if normalized not in (http_policy48.PUBLISHER_ROLE, http_policy48.INTAKE_ROLE):
            raise ArchiveError("ARCHIVE_CONFIG", "4.8 client role must be intake or publisher")
        effective = normalized
        try:
            http_policy48.validate_research_jwt(worker_key, normalized)
        except ArchiveError:
            # A legacy bfo_research_worker JWT is publication-only in the 4.8
            # candidate, so accept it only for the publisher role.
            if normalized == http_policy48.PUBLISHER_ROLE:
                http_policy48.validate_research_jwt(worker_key, http_policy48.LEGACY_WORKER_ROLE)
                effective = http_policy48.LEGACY_WORKER_ROLE
            else:
                raise
        if not isinstance(base_url, str) or not base_url.strip():
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL required")
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        loopback = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if not (parsed.scheme == "https" or (parsed.scheme == "http" and loopback)):
            raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL must use https (loopback http allowed only for tests)")
        if not isinstance(worker_key, str) or len(worker_key) < 8:
            raise ArchiveError("ARCHIVE_CONFIG", "restricted JWT required")
        if not isinstance(schema, str) or schema != http_policy48.SCHEMA_DEFAULT:
            raise ArchiveError("ARCHIVE_CONFIG", f"archive schema must be {http_policy48.SCHEMA_DEFAULT}")
        public_key = http_policy48.validate_publishable_key(
            publishable_key, restricted_keys=(worker_key,),
        )
        self.base_url = base_url.rstrip("/")
        self._publishable_key = public_key
        self._worker_key = worker_key
        self._enqueuer_key = None
        self._has_enqueuer_key = False
        self.role = effective
        self.worker_role = effective
        self.enqueuer_role = http_policy48.ENQUEUER_ROLE
        self.schema = schema
        self.receipt_key = receipt_key
        self.key_id = key_id
        self.timeout = timeout
        self._transport = transport or urllib.request.urlopen

    def enqueue_job(self, *args, **kwargs):
        raise ArchiveError("HTTP_RPC_FORBIDDEN", "4.8 client cannot enqueue jobs")

    def _rpc(self, name: str, payload: Dict[str, Any], *, key: Optional[str] = None):
        if key is not None:
            raise ArchiveError("HTTP_ROLE_FORBIDDEN", "enqueue role is forbidden on the 4.8 client")
        token = self._worker_key
        role = self.role
        http_policy48.validate_research_jwt(token, role)
        http_policy48.check_rpc_allowed(role, name)
        headers = http_policy48.build_archive_headers(
            self._publishable_key, token, role,
            restricted_keys=(self._worker_key,),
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

    def record_prefreeze_input(self, *, job_id: str, input_key: str, source: str, url: str,
                               kind: str, sha256: str, size_bytes: int,
                               raw_text: Optional[str], content_bytes: Optional[bytes],
                               source_id: str, publisher: str,
                               prediction_input_sha256: str,
                               attestation: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None,
                               content_base64: Optional[str] = None) -> Dict[str, Any]:
        b64 = content_base64
        if b64 is None and content_bytes is not None:
            b64 = base64.b64encode(bytes(content_bytes)).decode("ascii")
        result = self._first(self._rpc("record_research_input", {
            "p_job_id": job_id, "p_input_key": input_key, "p_source": source,
            "p_url": url, "p_kind": kind, "p_sha256": sha256,
            "p_bytes": int(size_bytes), "p_raw_text": raw_text,
            "p_content_base64": b64, "p_source_id": source_id,
            "p_publisher": publisher, "p_prediction_input_sha256": prediction_input_sha256,
            "p_attestation": attestation, "p_metadata": metadata or {},
        }))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "pre-freeze input result must be an object")
        return result

    def seal_prefreeze_bundle(self, *, job_id: str, bundle_text: str, bundle_sha256: str,
                              snapshots_sha256: str, input_keys_sha256: str,
                              evidence_set_sha256: str, prediction_input_sha256: str,
                              input_count: int) -> Dict[str, Any]:
        result = self._first(self._rpc("seal_research_bundle", {
            "p_job_id": job_id, "p_bundle_text": bundle_text,
            "p_bundle_sha256": bundle_sha256, "p_snapshots_sha256": snapshots_sha256,
            "p_input_keys_sha256": input_keys_sha256,
            "p_evidence_set_sha256": evidence_set_sha256,
            "p_prediction_input_sha256": prediction_input_sha256,
            "p_input_count": int(input_count),
        }))
        if not isinstance(result, dict):
            raise ArchiveError("SUPABASE_RESPONSE_INVALID", "bundle result must be an object")
        return result

    def get_prefreeze_bundle(self, job_id: str) -> Optional[Dict[str, Any]]:
        result = self._first(self._rpc("get_research_bundle", {"p_job_id": job_id}))
        if result is None:
            return None
        if isinstance(result, list) and result and isinstance(result[0], dict) and "bundle_text" not in result[0]:
            result = result[0]
        return result if isinstance(result, dict) and result.get("bundle_text") else None

    def get_prefreeze_inputs(self, job_id: str) -> list:
        stored = self.get_prefreeze_bundle(job_id)
        inputs = stored.get("inputs") if isinstance(stored, dict) else None
        if not isinstance(inputs, list):
            return []
        out = []
        for row in inputs:
            if not isinstance(row, dict):
                continue
            item = dict(row)
            raw_text = item.get("raw_text")
            if item.get("content_base64") and raw_text is None:
                item["content_bytes"] = base64.b64decode(item["content_base64"])
            out.append(item)
        return out

    def get_publication_binding(self, job_id: str) -> Optional[Dict[str, Any]]:
        result = self._first(self._rpc("get_research_binding", {"p_job_id": job_id}))
        return result if isinstance(result, dict) and result.get("job_id") else None


class GuardedArchive48(GuardedArchive47):
    """4.7 guard with replay-at-freeze and signed binding enforcement."""

    def __init__(self, backend: Any, *, now_fn=None, prospective: bool = True,
                 enforce_card_gate: bool = True,
                 attestation_key: Optional[str] = None,
                 publication_only: bool = False):
        if publication_only:
            if attestation_key or getattr(backend, "attestation_key", None):
                raise ArchiveError("PUBLICATION_SECRET_FORBIDDEN", "publication worker must not hold a signer key")
            role = getattr(backend, "role", None) or getattr(backend, "worker_role", None)
            if role is not None:
                role = http_policy48.normalize_role(role)
                if role not in (http_policy48.PUBLISHER_ROLE, http_policy48.LEGACY_WORKER_ROLE):
                    raise ArchiveError("HTTP_ROLE_FORBIDDEN", "publication archive must use publisher role")
        super().__init__(backend, now_fn=now_fn, prospective=prospective,
                         enforce_card_gate=enforce_card_gate)
        self.attestation_key = None if publication_only else (
            attestation_key or getattr(backend, "attestation_key", None)
        )
        self.publication_only = bool(publication_only)

    def _persisted_info(self, job_id: str) -> Dict[str, Any]:
        return prefreeze48.load_persisted_bundle(
            self.backend, job_id,
            attestor_key=None if self.publication_only else self.attestation_key,
        )

    def record_evidence(self, *, job_id: str, evidence_key: str, source: str, url: str,
                        kind: str, retrieved_at: Any, published_at: Any, sha256: str,
                        size_bytes: int, status: str, pre_freeze: bool,
                        raw_text: Optional[str] = None,
                        metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if self.publication_only:
            # Publication is read-only over persisted evidence; never insert or replay writes.
            rows = self.backend.get_evidence(job_id)
            row = next((r for r in rows if r.get("evidence_key") == evidence_key), None)
            if row is None:
                raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", f"{evidence_key}: no persisted pre-freeze evidence")
            same = (
                row.get("sha256") == sha256 and int(row.get("bytes", -1)) == int(size_bytes)
                and row.get("url") == url and row.get("kind") == kind
                and row.get("status") == "VERIFIED"
                and row.get("pre_freeze") in (True, 1, "true")
            )
            if not same:
                raise ArchiveError("EVIDENCE_GATE_FAILED", f"{evidence_key}: persisted evidence differs")
            info = self._persisted_info(job_id)
            prefreeze48.verify_evidence_rows(rows, info)
            return {"id": row.get("id"), "duplicate": True, "sha256": sha256}
        if not self.prospective:
            return self.backend.record_evidence(
                job_id=job_id, evidence_key=evidence_key, source=source, url=url, kind=kind,
                retrieved_at=retrieved_at, published_at=published_at, sha256=sha256,
                size_bytes=size_bytes, status=status, pre_freeze=pre_freeze,
                raw_text=raw_text, metadata=metadata,
            )
        job = self._job(job_id)
        if prefreeze48.is_staging_job(job):
            return super().record_evidence(
                job_id=job_id, evidence_key=evidence_key, source=source, url=url, kind=kind,
                retrieved_at=retrieved_at, published_at=published_at, sha256=sha256,
                size_bytes=size_bytes, status=status, pre_freeze=pre_freeze,
                raw_text=raw_text, metadata=metadata,
            )
        rows = self.backend.get_evidence(job_id)
        row = next((r for r in rows if r.get("evidence_key") == evidence_key), None)
        cutoff = prefreeze48.evidence_cutoff(job)
        now = self._clock()
        if row is None:
            if status != "VERIFIED" or pre_freeze is not True:
                raise ArchiveError("EVIDENCE_POST_FREEZE", "only pre-freeze verified evidence may be stored")
            if now >= cutoff:
                raise ArchiveError("EVIDENCE_POST_FREEZE", "new evidence is rejected at/after freeze")
            raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", f"{evidence_key}: not committed by intake")
        usable = prefreeze48.prefreeze47.usable_evidence(row, cutoff, staging=False)
        same = (
            row.get("sha256") == sha256
            and int(row.get("bytes", -1)) == int(size_bytes)
            and row.get("url") == url
            and row.get("kind") == kind
            and row.get("status") == "VERIFIED"
            and row.get("pre_freeze") in (True, 1, "true")
        )
        if not usable or not same:
            raise ArchiveError("EVIDENCE_GATE_FAILED", f"{evidence_key}: committed evidence differs or is not pre-freeze verified")
        info = self._persisted_info(job_id)
        prefreeze48.verify_evidence_rows(rows, info)
        # Idempotent replay of evidence committed before freeze is allowed both
        # before and at/after freeze. No new row is created.
        return {"id": row.get("id"), "duplicate": True, "sha256": sha256}

    def archive_card(self, *, job_id: str, worker_id: str, idempotency_key: str,
                     card_text: str, card_sha256: str, freeze_at: Any, deadline_at: Any) -> Dict[str, Any]:
        job = self._job(job_id)
        info: Optional[Dict[str, Any]] = None
        gate: Optional[Dict[str, Any]] = None
        if self.prospective and not prefreeze48.is_staging_job(job):
            try:
                card = json.loads(card_text)
            except Exception:
                raise ArchiveError("CARD_INVALID", "card_text must be JSON")
            info = self._persisted_info(job_id)
            rows = self.backend.get_evidence(job_id)
            gate = prefreeze48.binding_card_gate(rows, info, job, card, self._clock)
        result = self.backend.archive_card(
            job_id=job_id, worker_id=worker_id, idempotency_key=idempotency_key,
            card_text=card_text, card_sha256=card_sha256, freeze_at=freeze_at, deadline_at=deadline_at,
        )
        if self.prospective and not prefreeze48.is_staging_job(job) and gate is not None and info is not None:
            if hasattr(self.backend, "get_card") and hasattr(self.backend, "record_publication_binding"):
                existing = self.backend.get_publication_binding(job_id)
                if existing is None:
                    card_row = self.backend.get_card(job_id)
                    if card_row is None:
                        raise ArchiveError("PUBLICATION_BINDING_MISSING", "archived card row missing")
                    self.backend.record_publication_binding(
                        card_id=card_row["id"], job_id=job_id, card_sha256=card_sha256,
                        bundle_sha256=info["bundle_sha256"],
                        input_keys_sha256=info["input_keys_sha256"],
                        evidence_set_sha256=info["evidence_set_sha256"],
                        prediction_input_sha256=info["prediction_input_sha256"],
                        document_sha256=info["document_sha256"],
                        document_hash_version=info["document_hash_version"],
                        slate_sha256=info["slate_sha256"],
                        input_count=int(info["input_count"]),
                        attestation_count=int(info["attestation_count"]),
                    )
                else:
                    prefreeze48.assert_published_binding(existing, info)
            prefreeze48.assert_published_binding(self.backend.get_publication_binding(job_id), info)
        return result

    def get_prefreeze_bundle(self, job_id: str):
        return self.backend.get_prefreeze_bundle(job_id)

    def get_prefreeze_inputs(self, job_id: str):
        return self.backend.get_prefreeze_inputs(job_id)

    def get_publication_binding(self, job_id: str):
        return self.backend.get_publication_binding(job_id)

    def record_prefreeze_input(self, **kwargs):
        if self.publication_only:
            raise ArchiveError("HTTP_RPC_FORBIDDEN", "publication worker cannot record pre-freeze inputs")
        return self.backend.record_prefreeze_input(**kwargs)

    def seal_prefreeze_bundle(self, **kwargs):
        if self.publication_only:
            raise ArchiveError("HTTP_RPC_FORBIDDEN", "publication worker cannot seal pre-freeze bundles")
        return self.backend.seal_prefreeze_bundle(**kwargs)
