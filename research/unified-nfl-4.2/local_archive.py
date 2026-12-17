#!/usr/bin/env python3
"""Local transactional archive for unattended staging rehearsal.

This is a rehearsal backend, not production. It uses SQLite transactions and
server-side injected clock checks so the same archive contract can be tested
without paid services or live Supabase credentials. Production uses the
Postgres RPC migrations in migrations/.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from archive_base import (
    ARCHIVE_NAME,
    ArchiveError,
    EVIDENCE_STATUSES,
    JOB_STATUSES,
    RECEIPT_KEY_ID_DEFAULT,
    SHA_RE,
    SUPPLEMENT_KINDS,
    canonical_json,
    iso_us,
    parse_utc,
    sha256_text,
    sign_receipt,
    validate_card,
    verify_signature,
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    slot TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('QUEUED','CLAIMED','ARCHIVED','BLOCKED','EXPIRED')),
    freeze_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    earliest_kickoff_at TEXT NOT NULL,
    spec_text TEXT NOT NULL,
    spec_sha256 TEXT NOT NULL CHECK (length(spec_sha256)=64),
    claimed_by TEXT,
    claimed_at TEXT,
    claim_expires_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (season, week, slot),
    CHECK (freeze_at < deadline_at),
    CHECK (deadline_at <= earliest_kickoff_at),
    CHECK (status <> 'ARCHIVED' OR claimed_by IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    evidence_key TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    published_at TEXT,
    sha256 TEXT NOT NULL CHECK (length(sha256)=64),
    bytes INTEGER NOT NULL CHECK (bytes >= 0),
    status TEXT NOT NULL CHECK (status IN ('VERIFIED','REJECTED_LATE','REJECTED_UNVERIFIED')),
    pre_freeze INTEGER NOT NULL CHECK (pre_freeze IN (0,1)),
    raw_text TEXT,
    metadata_text TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (job_id, evidence_key)
);
CREATE TABLE IF NOT EXISTS archive_cards (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    slot TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    card_text TEXT NOT NULL,
    card_sha256 TEXT NOT NULL CHECK (length(card_sha256)=64),
    freeze_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    sealed_at TEXT NOT NULL,
    key_id TEXT NOT NULL,
    UNIQUE (season, week, slot),
    CHECK (sealed_at >= freeze_at),
    CHECK (sealed_at < deadline_at)
);
CREATE TABLE IF NOT EXISTS archive_receipts (
    receipt_id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL UNIQUE REFERENCES archive_cards(id),
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),
    slot TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    card_sha256 TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    signature TEXT NOT NULL CHECK (length(signature)=64),
    key_id TEXT NOT NULL,
    sealed_at TEXT NOT NULL,
    freeze_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS supplements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    kind TEXT NOT NULL,
    payload_text TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256)=64),
    created_at TEXT NOT NULL,
    UNIQUE (job_id, kind, sha256)
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    event TEXT NOT NULL,
    at TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE TRIGGER IF NOT EXISTS forbid_evidence_update BEFORE UPDATE ON evidence
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_evidence_delete BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_cards_update BEFORE UPDATE ON archive_cards
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_cards_delete BEFORE DELETE ON archive_cards
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_receipts_update BEFORE UPDATE ON archive_receipts
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_receipts_delete BEFORE DELETE ON archive_receipts
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_supplements_update BEFORE UPDATE ON supplements
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_supplements_delete BEFORE DELETE ON supplements
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_audit_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_audit_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS forbid_jobs_delete BEFORE DELETE ON jobs
BEGIN SELECT RAISE(ABORT, 'BFO_RESEARCH26_APPEND_ONLY'); END;
"""


class LocalArchive:
    """SQLite archive with atomic BEGIN IMMEDIATE deadline and duplicate checks."""

    def __init__(self, db_path: Path | str, receipt_key: str,
                 key_id: str = RECEIPT_KEY_ID_DEFAULT,
                 clock: Optional[Callable[[], dt.datetime]] = None):
        if not isinstance(receipt_key, str) or len(receipt_key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "receipt key must have at least 32 characters")
        self.db_path = str(db_path)
        self.receipt_key = receipt_key
        self.key_id = key_id
        self._clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self._local = threading.local()
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO audit_events(job_id,event,at,detail) VALUES(NULL,?,?,?)",
                ("ARCHIVE_INITIALIZED", self._now_text(), canonical_json({"archive": ARCHIVE_NAME})),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()

    def _now_text(self) -> str:
        return iso_us(self._clock())

    def set_clock(self, clock: Callable[[], dt.datetime]) -> None:
        self._clock = clock

    def now(self) -> str:
        return self._now_text()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _tx(self):
        conn = self._connect()
        conn.execute("BEGIN IMMEDIATE")
        return conn

    def _audit(self, conn: sqlite3.Connection, job_id: Optional[str], event: str, detail: Dict[str, Any]) -> None:
        conn.execute(
            "INSERT INTO audit_events(job_id,event,at,detail) VALUES(?,?,?,?)",
            (job_id, event, self._now_text(), canonical_json(detail)),
        )

    @staticmethod
    def _job_dict(row: sqlite3.Row) -> Dict[str, Any]:
        spec = json.loads(row["spec_text"])
        return {
            "id": row["id"],
            "idempotency_key": row["idempotency_key"],
            "season": row["season"],
            "week": row["week"],
            "slot": row["slot"],
            "status": row["status"],
            "freeze_at": row["freeze_at"],
            "deadline_at": row["deadline_at"],
            "earliest_kickoff_at": row["earliest_kickoff_at"],
            "spec": spec,
            "spec_sha256": row["spec_sha256"],
            "claimed_by": row["claimed_by"],
            "claimed_at": row["claimed_at"],
            "claim_expires_at": row["claim_expires_at"],
            "attempts": row["attempts"],
            "last_error": row["last_error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def enqueue_job(self, idempotency_key: str, season: int, week: int, slot: str,
                    freeze_at: Any, deadline_at: Any, earliest_kickoff_at: Any,
                    spec: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ArchiveError("INVALID_JOB", "idempotency_key required")
        if not isinstance(slot, str) or not slot.strip():
            raise ArchiveError("INVALID_JOB", "slot required")
        if not isinstance(spec, dict) or spec.get("research_only") is not True or spec.get("wager") != "NO BET":
            raise ArchiveError("INVALID_JOB", "spec must be research_only and NO BET")
        freeze = parse_utc(freeze_at)
        deadline = parse_utc(deadline_at)
        kickoff = parse_utc(earliest_kickoff_at)
        if not (freeze < deadline <= kickoff):
            raise ArchiveError("INVALID_DEADLINE", "require freeze < deadline <= earliest kickoff")
        if deadline > freeze + dt.timedelta(minutes=30):
            raise ArchiveError("INVALID_DEADLINE", "deadline exceeds freeze + 30 minutes")
        freeze_s, deadline_s, kickoff_s = iso_us(freeze), iso_us(deadline), iso_us(kickoff)
        spec_text = canonical_json(spec)
        spec_sha = sha256_text(spec_text)
        conn = self._tx()
        try:
            existing = conn.execute("SELECT * FROM jobs WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing is not None:
                if (existing["season"], existing["week"], existing["slot"], existing["spec_sha256"],
                        existing["freeze_at"], existing["deadline_at"], existing["earliest_kickoff_at"]) == (
                        season, week, slot, spec_sha, freeze_s, deadline_s, kickoff_s):
                    out = self._job_dict(existing)
                    out["duplicate"] = True
                    conn.execute("COMMIT")
                    return out
                raise ArchiveError("DUPLICATE_CONFLICT", "idempotency key exists with different job")
            other = conn.execute(
                "SELECT id FROM jobs WHERE season=? AND week=? AND slot=?",
                (season, week, slot),
            ).fetchone()
            if other is not None:
                raise ArchiveError("DUPLICATE_CONFLICT", "season/week/slot already exists")
            job_id = str(uuid.uuid4())
            now = self._now_text()
            conn.execute(
                "INSERT INTO jobs(id,idempotency_key,season,week,slot,status,freeze_at,deadline_at,"
                "earliest_kickoff_at,spec_text,spec_sha256,created_at,updated_at) "
                "VALUES(?,?,?,?,?,'QUEUED',?,?,?,?,?,?,?)",
                (job_id, idempotency_key, season, week, slot, freeze_s, deadline_s, kickoff_s,
                 spec_text, spec_sha, now, now),
            )
            self._audit(conn, job_id, "JOB_ENQUEUED", {"slot": slot, "spec_sha256": spec_sha})
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            out = self._job_dict(row)
            out["duplicate"] = False
            conn.execute("COMMIT")
            return out
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def claim_job(self, worker_id: str, lease_seconds: int = 300) -> Optional[Dict[str, Any]]:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ArchiveError("INVALID_WORKER", "worker_id required")
        if not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ArchiveError("INVALID_LEASE", "lease_seconds must be positive")
        conn = self._tx()
        try:
            now_dt = self._clock()
            now = iso_us(now_dt)
            # Expire jobs atomically at or after the database deadline.
            conn.execute(
                "UPDATE jobs SET status='EXPIRED', last_error='DEADLINE_EXCEEDED', updated_at=? "
                "WHERE status IN ('QUEUED','CLAIMED') AND ? >= deadline_at",
                (now, now),
            )
            row = conn.execute(
                "SELECT * FROM jobs WHERE ? < deadline_at AND "
                "(status='QUEUED' OR (status='CLAIMED' AND claim_expires_at <= ?)) "
                "ORDER BY created_at, id LIMIT 1",
                (now, now),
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
            self._audit(conn, row["id"], "JOB_CLAIMED", {"worker_id": worker_id, "attempt": row["attempts"] + 1})
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
            out = self._job_dict(row)
            conn.execute("COMMIT")
            return out
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def record_evidence(self, job_id: str, evidence_key: str, source: str, url: str,
                        kind: str, retrieved_at: Any, published_at: Any, sha256: str,
                        size_bytes: int, status: str, pre_freeze: bool,
                        raw_text: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if status not in EVIDENCE_STATUSES:
            raise ArchiveError("INVALID_EVIDENCE", "unknown evidence status")
        if status == "VERIFIED" and pre_freeze is not True:
            raise ArchiveError("INVALID_EVIDENCE", "verified evidence must be pre-freeze")
        if not SHA_RE.match(sha256 or "") or size_bytes < 0:
            raise ArchiveError("INVALID_EVIDENCE", "invalid evidence hash or size")
        if not isinstance(url, str) or not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ArchiveError("INVALID_EVIDENCE", "untrusted evidence URL")
        retrieved = iso_us(retrieved_at)
        published = iso_us(published_at) if published_at else None
        metadata_text = canonical_json(metadata or {})
        conn = self._tx()
        try:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None:
                raise ArchiveError("JOB_NOT_FOUND", job_id)
            existing = conn.execute(
                "SELECT * FROM evidence WHERE job_id=? AND evidence_key=?", (job_id, evidence_key)
            ).fetchone()
            if existing is not None:
                if (existing["sha256"] == sha256 and existing["status"] == status
                        and existing["bytes"] == size_bytes and existing["url"] == url
                        and existing["pre_freeze"] == int(bool(pre_freeze))):
                    conn.execute("COMMIT")
                    return {"id": existing["id"], "duplicate": True, "sha256": sha256}
                raise ArchiveError("DUPLICATE_CONFLICT", f"evidence conflict: {evidence_key}")
            cur = conn.execute(
                "INSERT INTO evidence(job_id,evidence_key,source,url,kind,retrieved_at,published_at,"
                "sha256,bytes,status,pre_freeze,raw_text,metadata_text,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, evidence_key, source, url, kind, retrieved, published, sha256,
                 int(size_bytes), status, int(bool(pre_freeze)), raw_text, metadata_text, self._now_text()),
            )
            self._audit(conn, job_id, "EVIDENCE_RECORDED", {"evidence_key": evidence_key, "status": status, "sha256": sha256})
            conn.execute("COMMIT")
            return {"id": cur.lastrowid, "duplicate": False, "sha256": sha256}
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def archive_card(self, job_id: str, worker_id: str, idempotency_key: str,
                     card_text: str, card_sha256: str, freeze_at: Any, deadline_at: Any) -> Dict[str, Any]:
        """Atomically enforce deadline, seal once, and return an HMAC receipt."""
        if not isinstance(card_text, str) or not card_text:
            raise ArchiveError("CARD_INVALID", "card_text required")
        if sha256_text(card_text) != card_sha256:
            raise ArchiveError("CARD_HASH_MISMATCH", "card_sha256 does not match card_text")
        try:
            card = json.loads(card_text)
        except json.JSONDecodeError as exc:
            raise ArchiveError("CARD_INVALID", f"invalid JSON: {exc}") from exc
        freeze_s = iso_us(freeze_at)
        deadline_s = iso_us(deadline_at)
        conn = self._tx()
        try:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None:
                raise ArchiveError("JOB_NOT_FOUND", job_id)
            validate_card(card, job["slot"])
            if freeze_s != job["freeze_at"] or deadline_s != job["deadline_at"]:
                raise ArchiveError("DEADLINE_MISMATCH", "caller deadline differs from job deadline")
            # Idempotent replay is checked first: an already sealed card returns its
            # original receipt even after the deadline, but a conflicting retry fails.
            existing = conn.execute(
                "SELECT * FROM archive_cards WHERE job_id=? OR idempotency_key=? "
                "OR (season=? AND week=? AND slot=?)",
                (job_id, idempotency_key, job["season"], job["week"], job["slot"]),
            ).fetchone()
            if existing is not None:
                same = (
                    existing["job_id"] == job_id
                    and existing["idempotency_key"] == idempotency_key
                    and existing["card_sha256"] == card_sha256
                    and existing["slot"] == job["slot"]
                    and existing["freeze_at"] == freeze_s
                    and existing["deadline_at"] == deadline_s
                )
                if not same:
                    raise ArchiveError("DUPLICATE_CONFLICT", "slot or idempotency key already sealed with different content")
                receipt_row = conn.execute(
                    "SELECT receipt_json FROM archive_receipts WHERE job_id=?", (job_id,)
                ).fetchone()
                conn.execute("COMMIT")
                receipt = json.loads(receipt_row["receipt_json"])
                verified = verify_signature(receipt, self.receipt_key, self.key_id)
                verified["duplicate"] = True
                return verified
            if job["status"] != "CLAIMED" or job["claimed_by"] != worker_id:
                raise ArchiveError("JOB_NOT_CLAIMED", "job is not claimed by this worker")
            now_dt = self._clock()
            now_s = iso_us(now_dt)
            if now_s < job["freeze_at"]:
                raise ArchiveError("TOO_EARLY", f"clock {now_s} before freeze {job['freeze_at']}")
            limit = min(
                parse_utc(job["deadline_at"]),
                parse_utc(job["earliest_kickoff_at"]),
                parse_utc(job["freeze_at"]) + dt.timedelta(minutes=30),
            )
            if now_dt >= limit:
                raise ArchiveError("DEADLINE_EXCEEDED", f"clock {now_s} reached deadline {iso_us(limit)}")
            if now_s >= job["claim_expires_at"]:
                raise ArchiveError("CLAIM_EXPIRED", "worker claim expired before sealing")
            receipt_id = str(uuid.uuid4())
            sealed_s = now_s
            signature = sign_receipt(
                self.receipt_key, receipt_id, job["slot"], idempotency_key,
                card_sha256, sealed_s, job["deadline_at"], self.key_id,
            )
            receipt = {
                "archive": ARCHIVE_NAME,
                "receipt_id": receipt_id,
                "job_id": job_id,
                "season": job["season"],
                "week": job["week"],
                "slot": job["slot"],
                "idempotency_key": idempotency_key,
                "card_sha256": card_sha256,
                "sealed_at": sealed_s,
                "freeze_at": job["freeze_at"],
                "deadline_at": job["deadline_at"],
                "key_id": self.key_id,
                "signature": signature,
                "algorithm": "HMAC-SHA256",
                "research_only": True,
                "bet": "NO BET",
                "verified": True,
            }
            card_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO archive_cards(id,job_id,season,week,slot,idempotency_key,card_text,"
                "card_sha256,freeze_at,deadline_at,sealed_at,key_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (card_id, job_id, job["season"], job["week"], job["slot"], idempotency_key,
                 card_text, card_sha256, job["freeze_at"], job["deadline_at"], sealed_s, self.key_id),
            )
            conn.execute(
                "INSERT INTO archive_receipts(receipt_id,card_id,job_id,slot,idempotency_key,"
                "card_sha256,receipt_json,signature,key_id,sealed_at,freeze_at,deadline_at,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (receipt_id, card_id, job_id, job["slot"], idempotency_key, card_sha256,
                 canonical_json(receipt), signature, self.key_id, sealed_s, job["freeze_at"],
                 job["deadline_at"], now_s),
            )
            conn.execute(
                "UPDATE jobs SET status='ARCHIVED', last_error=NULL, updated_at=? WHERE id=?",
                (now_s, job_id),
            )
            self._audit(conn, job_id, "CARD_SEALED", {"receipt_id": receipt_id, "card_sha256": card_sha256})
            conn.execute("COMMIT")
            verified = verify_signature(receipt, self.receipt_key, self.key_id)
            verified["duplicate"] = False
            return verified
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def block_job(self, job_id: str, worker_id: str, error: str) -> None:
        conn = self._tx()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ArchiveError("JOB_NOT_FOUND", job_id)
            if row["status"] == "ARCHIVED":
                conn.execute("COMMIT")
                return
            if row["claimed_by"] not in (None, worker_id):
                raise ArchiveError("JOB_NOT_CLAIMED", "another worker owns this job")
            error_text = str(error)[:1000]
            conn.execute(
                "UPDATE jobs SET status='BLOCKED', last_error=?, updated_at=? WHERE id=?",
                (error_text, self._now_text(), job_id),
            )
            self._audit(conn, job_id, "JOB_BLOCKED", {"error": error_text})
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def record_supplement(self, job_id: str, kind: str, payload: Any) -> Dict[str, Any]:
        if kind not in SUPPLEMENT_KINDS:
            raise ArchiveError("INVALID_SUPPLEMENT", "unknown supplement kind")
        payload_text = canonical_json(payload)
        digest = sha256_text(payload_text)
        conn = self._tx()
        try:
            job = conn.execute("SELECT id FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None:
                raise ArchiveError("JOB_NOT_FOUND", job_id)
            existing = conn.execute(
                "SELECT id FROM supplements WHERE job_id=? AND kind=? AND sha256=?",
                (job_id, kind, digest),
            ).fetchone()
            if existing is not None:
                conn.execute("COMMIT")
                return {"id": existing["id"], "duplicate": True, "sha256": digest}
            cur = conn.execute(
                "INSERT INTO supplements(job_id,kind,payload_text,sha256,created_at) VALUES(?,?,?,?,?)",
                (job_id, kind, payload_text, digest, self._now_text()),
            )
            self._audit(conn, job_id, "SUPPLEMENT_RECORDED", {"kind": kind, "sha256": digest})
            conn.execute("COMMIT")
            return {"id": cur.lastrowid, "duplicate": False, "sha256": digest}
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def verify_receipt(self, receipt: Dict[str, Any]) -> Dict[str, Any]:
        verified = verify_signature(receipt, self.receipt_key, self.key_id)
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT receipt_json, signature, card_sha256 FROM archive_receipts WHERE receipt_id=?",
                (receipt["receipt_id"],),
            ).fetchone()
            if row is None:
                raise ArchiveError("RECEIPT_NOT_FOUND", receipt["receipt_id"])
            if row["signature"] != receipt["signature"] or row["card_sha256"] != receipt["card_sha256"]:
                raise ArchiveError("RECEIPT_MISMATCH", "receipt differs from stored archive")
            return verified
        finally:
            conn.close()

    def get_job(self, job_id: str) -> Dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ArchiveError("JOB_NOT_FOUND", job_id)
            return self._job_dict(row)
        finally:
            conn.close()

    def counts(self) -> Dict[str, int]:
        conn = self._connect()
        try:
            return {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("jobs", "evidence", "archive_cards", "archive_receipts", "supplements", "audit_events")
            }
        finally:
            conn.close()

    def export_receipt(self, job_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT receipt_json FROM archive_receipts WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                return None
            return json.loads(row["receipt_json"])
        finally:
            conn.close()
