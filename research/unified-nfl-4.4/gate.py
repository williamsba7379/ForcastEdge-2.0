#!/usr/bin/env python3
"""Research-only publication gate with authenticated evidence and archive receipts.

Mirrors the preserved research/bfo-select-3.0/gate.mjs checks, but the archive
call is backed by a transactional database function that enforces the deadline
atomically. Research only. NO BET.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Dict, Iterable, Optional

from archive_base import (
    ArchiveError,
    iso_us,
    parse_utc,
    validate_card,
    verify_signature,
)

PRODUCTION_FREEZES = {
    16: "2026-12-23T16:00:00Z",
    17: "2026-12-30T16:00:00Z",
    18: "2027-01-06T16:00:00Z",
}
REHEARSAL_FREEZES = {
    15: "2026-12-16T16:00:00Z",
}


def blocked(reason: str) -> Dict[str, Any]:
    return {"status": "BLOCKED", "reason": reason, "bet": "NO BET", "research_only": True}


def publish_research(*, freeze: Any, kickoffs: Iterable[Any], week: int,
                     official_verified: bool, input_verified: bool,
                     card: Dict[str, Any], card_text: str, card_sha256: str,
                     clock: Callable[[], dt.datetime],
                     archive: Any, job: Dict[str, Any], worker_id: str,
                     idempotency_key: str, deadline: Any,
                     rehearsal_mode: bool = False,
                     staging_mode: bool = False,
                     expected_game_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Publish a research card through the atomic archive.

    `clock` is the host/database clock. The Supabase archive re-checks its own
    database clock inside the sealing transaction and returns the authoritative
    sealed_at timestamp, which is HMAC-verified here before accepting.
    """
    try:
        freeze_dt = parse_utc(freeze)
        deadline_dt = parse_utc(deadline)
        kicks = [parse_utc(k) for k in kickoffs]
    except Exception:
        return blocked("invalid schedule")
    if not kicks:
        return blocked("invalid schedule")
    try:
        week_int = int(week)
    except Exception:
        return blocked("wrong freeze")
    if staging_mode:
        # Staging uses a live database-clock envelope around the committed
        # Week 15 authentic fixture. Production freeze windows stay unchanged.
        if rehearsal_mode or week_int != 15:
            return blocked("wrong freeze")
    else:
        expected = REHEARSAL_FREEZES if rehearsal_mode else PRODUCTION_FREEZES
        if week_int not in expected or freeze_dt != parse_utc(expected[week_int]):
            return blocked("wrong freeze")
    end = min(freeze_dt + dt.timedelta(minutes=30), min(kicks))
    if deadline_dt != end:
        return blocked("invalid schedule")
    if parse_utc(job.get("deadline_at")) != deadline_dt:
        return blocked("invalid schedule")

    def valid() -> bool:
        now = parse_utc(clock())
        return freeze_dt <= now < end

    if not valid() or official_verified is not True or input_verified is not True:
        return blocked("deadline or evidence")
    try:
        info = validate_card(card, str(job.get("slot", "")))
    except ArchiveError:
        return blocked("incomplete research card")
    if (card.get("research_only") is not True or card.get("wager") != "NO BET"
            or info["count"] != len(kicks) or info["selected_count"] != len(kicks)
            or info["blocked_count"] != 0):
        return blocked("incomplete research card")
    if staging_mode and card.get("staging_only") is not True:
        return blocked("incomplete research card")
    if expected_game_ids is not None:
        want = set(str(x) for x in expected_game_ids)
        got = {str(g.get("game_id")) for g in card.get("games", []) if isinstance(g, dict)}
        if want != got:
            return blocked("incomplete research card")
    if not valid():
        return blocked("deadline")
    try:
        receipt = archive.archive_card(
            job_id=str(job["id"]),
            worker_id=worker_id,
            idempotency_key=idempotency_key,
            card_text=card_text,
            card_sha256=card_sha256,
            freeze_at=freeze_dt,
            deadline_at=deadline_dt,
        )
    except Exception:
        return blocked("archive failure")
    try:
        verified = verify_signature(
            receipt,
            archive.receipt_key,
            getattr(archive, "key_id", None),
        )
    except Exception:
        return blocked("receipt or deadline")
    # The receipt must refer to this exact archive call.
    if (verified.get("job_id") != str(job["id"])
            or verified.get("slot") != str(job.get("slot", ""))
            or verified.get("idempotency_key") != idempotency_key
            or verified.get("card_sha256") != card_sha256
            or verified.get("freeze_at") != iso_us(freeze_dt)
            or verified.get("deadline_at") != iso_us(deadline_dt)):
        return blocked("receipt or deadline")
    sealed = parse_utc(verified["sealed_at"])
    if not (freeze_dt <= sealed < end):
        return blocked("receipt or deadline")
    if not valid():
        return blocked("receipt or deadline")
    return {
        "status": "RESEARCH_ONLY",
        "research_only": True,
        "bet": "NO BET",
        "wager": "NO BET",
        "receipt": verified,
    }
