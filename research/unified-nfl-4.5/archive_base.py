#!/usr/bin/env python3
"""Shared archive contract helpers for Unified NFL Research Integration 4.2.

Research only. NO BET. No production state is read or written.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
from typing import Any, Dict, Optional

UTC = dt.timezone.utc
ARCHIVE_NAME = "bfo_research26"
RECEIPT_VERSION = "bfo_research26.receipt.v1"
RECEIPT_KEY_ID_DEFAULT = "bfo_research26-v1"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
JOB_STATUSES = ("QUEUED", "CLAIMED", "ARCHIVED", "BLOCKED", "EXPIRED")
EVIDENCE_STATUSES = ("VERIFIED", "REJECTED_LATE", "REJECTED_UNVERIFIED")
SUPPLEMENT_KINDS = ("HYPOTHETICAL_QB_SCENARIO", "INJURY_TRIAGE", "ACQUISITION_NOTE")


class ArchiveError(RuntimeError):
    """Fail-closed archive error with a stable machine code."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path) -> str:
    return sha256_bytes(path.read_bytes())


def parse_utc(value: Any) -> dt.datetime:
    if isinstance(value, dt.datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ArchiveError("INVALID_TIMESTAMP", repr(value))
    if parsed.tzinfo is None:
        raise ArchiveError("INVALID_TIMESTAMP", "timezone is required")
    return parsed.astimezone(UTC)


def iso_us(value: Any) -> str:
    return parse_utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def receipt_message(receipt_id: str, slot: str, idempotency_key: str,
                    card_sha256: str, sealed_at: str, deadline_at: str,
                    key_id: str) -> bytes:
    lines = [
        RECEIPT_VERSION,
        receipt_id,
        slot,
        idempotency_key,
        card_sha256,
        sealed_at,
        deadline_at,
        key_id,
    ]
    return "\n".join(lines).encode("utf-8")


def sign_receipt(key: str, receipt_id: str, slot: str, idempotency_key: str,
                 card_sha256: str, sealed_at: str, deadline_at: str,
                 key_id: str) -> str:
    if not isinstance(key, str) or len(key) < 32:
        raise ArchiveError("RECEIPT_KEY_INVALID", "receipt HMAC key must have at least 32 characters")
    msg = receipt_message(receipt_id, slot, idempotency_key, card_sha256,
                          sealed_at, deadline_at, key_id)
    return hmac.new(key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_signature(receipt: Dict[str, Any], key: str, expected_key_id: Optional[str] = None) -> Dict[str, Any]:
    """Verify a receipt object. Never trusts receipt['verified']."""
    if not isinstance(receipt, dict):
        raise ArchiveError("RECEIPT_INVALID", "receipt must be an object")
    required = (
        "archive", "receipt_id", "job_id", "slot", "idempotency_key",
        "card_sha256", "sealed_at", "freeze_at", "deadline_at",
        "key_id", "signature",
    )
    missing = [name for name in required if not isinstance(receipt.get(name), str) or not receipt[name]]
    if missing:
        raise ArchiveError("RECEIPT_INVALID", f"missing fields: {missing}")
    if receipt["archive"] != ARCHIVE_NAME:
        raise ArchiveError("RECEIPT_INVALID", "wrong archive")
    if not UUID_RE.match(receipt["receipt_id"]):
        raise ArchiveError("RECEIPT_INVALID", "invalid receipt_id")
    if not UUID_RE.match(receipt["job_id"]):
        raise ArchiveError("RECEIPT_INVALID", "invalid job_id")
    if not SHA_RE.match(receipt["card_sha256"]):
        raise ArchiveError("RECEIPT_INVALID", "invalid card_sha256")
    if not re.match(r"^[0-9a-f]{64}$", receipt["signature"]):
        raise ArchiveError("RECEIPT_INVALID", "invalid signature format")
    if expected_key_id is not None and receipt["key_id"] != expected_key_id:
        raise ArchiveError("RECEIPT_KEY_ID_MISMATCH", receipt["key_id"])
    sealed = parse_utc(receipt["sealed_at"])
    freeze = parse_utc(receipt["freeze_at"])
    deadline = parse_utc(receipt["deadline_at"])
    if not (freeze <= sealed < deadline):
        raise ArchiveError("RECEIPT_OUTSIDE_DEADLINE", "sealed_at outside [freeze, deadline)")
    expected = sign_receipt(
        key, receipt["receipt_id"], receipt["slot"], receipt["idempotency_key"],
        receipt["card_sha256"], receipt["sealed_at"], receipt["deadline_at"], receipt["key_id"],
    )
    if not hmac.compare_digest(receipt["signature"], expected):
        raise ArchiveError("RECEIPT_SIGNATURE_INVALID", "HMAC does not match")
    out = dict(receipt)
    out["verified"] = True
    return out


def validate_card(card: Any, slot: str = "") -> Dict[str, Any]:
    """Validate the research card shape required by the publication gate."""
    if not isinstance(card, dict):
        raise ArchiveError("CARD_INVALID", "card must be an object")
    if card.get("research_only") is not True or card.get("wager") != "NO BET":
        raise ArchiveError("CARD_INVALID", "research_only and NO BET are required")
    if card.get("status") != "RESEARCH_ONLY":
        raise ArchiveError("CARD_INVALID", "card status must be RESEARCH_ONLY")
    games = card.get("games")
    if not isinstance(games, list) or not games:
        raise ArchiveError("CARD_INVALID", "games must be a non-empty list")
    if card.get("count") != len(games):
        raise ArchiveError("CARD_INVALID", "count does not equal games length")
    selected = sum(1 for g in games if isinstance(g, dict) and g.get("selected_status") == "RESEARCH_ONLY")
    blocked = sum(1 for g in games if isinstance(g, dict) and g.get("selected_status") == "BLOCKED")
    if card.get("selected_count") != selected or card.get("blocked_count") != blocked:
        raise ArchiveError("CARD_INVALID", "selected_count or blocked_count mismatch")
    if selected + blocked != len(games):
        raise ArchiveError("CARD_INVALID", "every game must be selected or blocked")
    if slot and card.get("slot") not in (None, slot):
        raise ArchiveError("CARD_INVALID", "card slot mismatch")
    return {"count": len(games), "selected_count": selected, "blocked_count": blocked}
