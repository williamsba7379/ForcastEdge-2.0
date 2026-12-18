#!/usr/bin/env python3
"""Separate prospective pre-freeze evidence intake for Unified NFL Research 4.7.

Research only. NO BET. Evidence must be acquired, authenticated, verified and
committed BEFORE freeze_at with pre_freeze=true. Late, missing, unauthenticated
or post-freeze evidence fails closed. Cards may use only pre-freeze verified
authenticated evidence.

The historical Week 15 staging envelope (week 15, staging_only, slot prefix
u44stage-delivery-w15-) stays explicitly segregated with its own cutoff and is
never usable by a production card.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text
from source_auth import SourceAuthenticator

STAGING_SLOT_PREFIX = "u44stage-delivery-w15-"
STAGING_CUTOFF = "2026-12-16T16:00:00Z"


def is_staging_job(job: Dict[str, Any]) -> bool:
    spec = job.get("spec") if isinstance(job.get("spec"), dict) else {}
    return (
        int(job.get("season", 0)) == 2026
        and int(job.get("week", 0)) == 15
        and spec.get("staging_only") is True
        and str(job.get("slot", "")).startswith(STAGING_SLOT_PREFIX)
    )


def evidence_cutoff(job: Dict[str, Any]) -> dt.datetime:
    if is_staging_job(job):
        return parse_utc(STAGING_CUTOFF)
    return parse_utc(job["freeze_at"])


def _item_metadata(item: Dict[str, Any], auth: Dict[str, Any]) -> Dict[str, Any]:
    metadata = dict(item.get("metadata") or {})
    metadata["source_auth"] = auth
    metadata["pre_freeze"] = True
    metadata["prospective_intake"] = True
    if auth.get("binary_verified"):
        metadata["binary_verified"] = True
    return metadata


def commit_prospective_evidence(archive: Any, job: Dict[str, Any],
                                items: Sequence[Dict[str, Any]],
                                authenticator: SourceAuthenticator,
                                now_fn: Callable[[], dt.datetime]) -> Dict[str, Any]:
    """Acquire, authenticate and commit evidence before the freeze cutoff.

    Raises a fail-closed ArchiveError on any missing, late, post-freeze or
    unauthenticated evidence item. No card can be built from rejected rows.
    """
    now = parse_utc(now_fn())
    cutoff = evidence_cutoff(job)
    freeze = parse_utc(job["freeze_at"])
    if not items:
        raise ArchiveError("EVIDENCE_MISSING", "no prospective evidence supplied")
    if is_staging_job(job) and now >= parse_utc(STAGING_CUTOFF):
        raise ArchiveError("EVIDENCE_POST_FREEZE", "week 15 staging envelope intake window closed")
    if now >= cutoff:
        raise ArchiveError("EVIDENCE_POST_FREEZE", f"intake at/after cutoff {iso_us(cutoff)}")
    job_id = str(job.get("id") or "")
    if not job_id:
        raise ArchiveError("EVIDENCE_INTAKE_INVALID", "job id required")

    prepared: List[Dict[str, Any]] = []
    seen_keys = set()
    for item in items:
        if not isinstance(item, dict):
            raise ArchiveError("EVIDENCE_INTAKE_INVALID", "evidence item must be an object")
        key = item.get("evidence_key")
        if not isinstance(key, str) or not key.strip() or key in seen_keys:
            raise ArchiveError("EVIDENCE_INTAKE_INVALID", "unique evidence_key required")
        seen_keys.add(key)
        retrieved = parse_utc(item.get("retrieved_at") or now)
        published_raw = item.get("published_at")
        published = parse_utc(published_raw) if published_raw else None
        if retrieved >= cutoff:
            raise ArchiveError("EVIDENCE_LATE", f"{key}: retrieved_at at/after cutoff")
        if published is not None and published >= cutoff:
            raise ArchiveError("EVIDENCE_LATE", f"{key}: published_at at/after cutoff")
        if retrieved > now:
            raise ArchiveError("EVIDENCE_TIME_INVALID", f"{key}: retrieved_at is in the future")
        if published is not None and published > retrieved:
            raise ArchiveError("EVIDENCE_TIME_INVALID", f"{key}: published_at after retrieved_at")
        auth = authenticator.verify_item(item)
        prepared.append({
            "evidence_key": key,
            "source": item.get("source", ""),
            "url": item["url"],
            "kind": item["kind"],
            "retrieved_at": retrieved,
            "published_at": published,
            "sha256": item["sha256"],
            "bytes": int(item["bytes"]),
            "raw_text": item.get("raw_text"),
            "metadata": _item_metadata(item, auth),
        })

    committed = []
    for row in prepared:
        result = archive.record_evidence(
            job_id=job_id,
            evidence_key=row["evidence_key"],
            source=row["source"],
            url=row["url"],
            kind=row["kind"],
            retrieved_at=iso_us(row["retrieved_at"]),
            published_at=iso_us(row["published_at"]) if row["published_at"] else None,
            sha256=row["sha256"],
            size_bytes=row["bytes"],
            status="VERIFIED",
            pre_freeze=True,
            raw_text=row["raw_text"],
            metadata=row["metadata"],
        )
        committed.append({"evidence_key": row["evidence_key"], "duplicate": bool(result.get("duplicate"))})
    return {
        "status": "EVIDENCE_COMMITTED",
        "committed": len(committed),
        "duplicates": sum(1 for row in committed if row["duplicate"]),
        "items": committed,
        "cutoff_utc": iso_us(cutoff),
        "freeze_utc": iso_us(freeze),
        "staging_segregated": is_staging_job(job),
        "research_only": True,
        "wager": "NO BET",
    }


def row_metadata(row: Dict[str, Any]) -> Dict[str, Any]:
    meta = row.get("metadata")
    if isinstance(meta, str):
        try:
            meta = __import__("json").loads(meta)
        except Exception:
            meta = {}
    return meta if isinstance(meta, dict) else {}


def row_created_at(row: Dict[str, Any]) -> str:
    return str(row.get("created_at") or row.get("retrieved_at") or "")


def usable_evidence(row: Dict[str, Any], cutoff: dt.datetime, *, staging: bool) -> bool:
    if row.get("status") != "VERIFIED" or row.get("pre_freeze") not in (True, 1, "true"):
        return False
    meta = row_metadata(row)
    auth = meta.get("source_auth")
    if not isinstance(auth, dict) or auth.get("verified") is not True:
        return False
    if row.get("raw_text") is None and auth.get("binary_verified") is not True:
        return False
    if row.get("kind") == "OFFICIAL_TEAM_PAGE" and not staging and not row.get("raw_text"):
        return False
    if staging:
        return True
    try:
        created = parse_utc(row_created_at(row))
        retrieved = parse_utc(row["retrieved_at"])
    except Exception:
        return False
    if created >= cutoff or retrieved >= cutoff:
        return False
    if row.get("published_at"):
        try:
            if parse_utc(row["published_at"]) >= cutoff:
                return False
        except Exception:
            return False
    return True


def gate_card_evidence(rows: Sequence[Dict[str, Any]], job: Dict[str, Any],
                       now_fn: Callable[[], dt.datetime]) -> Dict[str, Any]:
    """Card gate: only pre-freeze verified authenticated evidence may be used."""
    now = parse_utc(now_fn())
    cutoff = evidence_cutoff(job)
    staging = is_staging_job(job)
    if not staging and now < parse_utc(job["freeze_at"]):
        raise ArchiveError("EVIDENCE_TOO_EARLY", "research card cannot seal before freeze")
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    if not rows:
        raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", "no committed pre-freeze evidence")
    verified_rows = [r for r in rows if r.get("status") == "VERIFIED"]
    if not verified_rows:
        raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", "no verified pre-freeze evidence")
    bad = [r.get("evidence_key", "?") for r in verified_rows if not usable_evidence(r, cutoff, staging=staging)]
    if bad:
        raise ArchiveError(
            "EVIDENCE_GATE_FAILED",
            "verified evidence is late, post-freeze or unauthenticated: " + ", ".join(str(x) for x in bad[:5]),
        )
    usable = [r for r in verified_rows if usable_evidence(r, cutoff, staging=staging)]
    if not usable:
        raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", "no usable pre-freeze evidence")
    keys = sorted(str(r.get("evidence_key")) for r in usable)
    return {
        "ok": True,
        "count": len(usable),
        "evidence_keys": keys,
        "evidence_keys_sha256": sha256_text(canonical_json(keys)),
        "staging_segregated": staging,
        "cutoff_utc": iso_us(cutoff),
        "source_authenticated": True,
        "pre_freeze_verified": True,
    }


def select_card_evidence(rows: Iterable[Dict[str, Any]], job: Dict[str, Any]) -> List[Dict[str, Any]]:
    cutoff = evidence_cutoff(job)
    staging = is_staging_job(job)
    return [r for r in rows if usable_evidence(r, cutoff, staging=staging)]


def attach_card_evidence_fields(card: Dict[str, Any], gate: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(card)
    evidence = dict(out.get("evidence") or {})
    evidence["source_authenticated"] = True
    evidence["pre_freeze_verified"] = True
    evidence["pre_freeze_verified_count"] = int(gate["count"])
    evidence["evidence_keys_sha256"] = gate["evidence_keys_sha256"]
    out["evidence"] = evidence
    return out
