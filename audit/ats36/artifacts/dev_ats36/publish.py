"""ATS 3.6 integrated publish: reserve, stamp with fallback, write immutable lock."""
from ats34 import archive
from ats36 import custody, fallback


def publish_ats36(archive_root, payload, manifest, path_shadow, cutoff_utc,
                  schedule_games, anchors, registry=None, holder="ats36-researcher",
                  now_utc=None, evidence_store=None, preferred=None, timeout=30,
                  retries=2, retry_delay=0.0, issuer=None, endpoints=None,
                  minimum_authorities=2, minimum_operators=2):
    """Reserve first (if registry given), stamp with TSA fallback, write first lock."""
    try:
        archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                 schedule_games=schedule_games)
    except ValueError as exc:
        raise custody.CustodyError("lock payload validation failed: " + str(exc))
    season, week = int(payload["season"]), int(payload["week"])
    prepared = custody.prepare_ats36_lock(
        payload, manifest, path_shadow, evidence_store=evidence_store)
    existing = custody._duplicate_exists(archive_root, season, week)
    if existing is not None:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    reservation_record = None
    reservation_outcome = None
    if registry is not None:
        outcome = registry.reserve(
            season, week, prepared["lock_sha256"], holder,
            metadata=dict(binding_sha256=prepared["binding_sha256"],
                          path_shadow_sha256=prepared["path_shadow_sha256"]),
            now_utc=now_utc)
        reservation_record = outcome["record"]
        reservation_outcome = dict(created=outcome["created"],
                                   retry=outcome["retry"], conflict=False)
    fb = fallback.issue_with_fallback(
        prepared["binding_sha256"], anchors, payload["locked_at_utc"],
        payload["cutoff_utc"], now_utc=now_utc, preferred=preferred,
        minimum_authorities=minimum_authorities,
        minimum_operators=minimum_operators,
        timeout=timeout, retries=retries, retry_delay=retry_delay,
        issuer=issuer, endpoints=endpoints,
        purpose="PROSPECTIVE_PREDICTION_LOCK")
    written = custody.write_ats36_lock(
        archive_root, payload, manifest, fb["receipts"], path_shadow,
        cutoff_utc, schedule_games, anchors, evidence_store=evidence_store,
        now_utc=now_utc, require_two=True, reservation=reservation_record,
        prepared=prepared)
    written["reservation"] = reservation_record
    written["reservation_outcome"] = reservation_outcome
    written["fallback"] = dict(
        used=fb["fallback_used"],
        failed_authorities=fb["failed_authorities"],
        attempts=fb["attempts"],
        verified_authorities=fb["verified_authorities"],
        verified_operators=fb["verified_operators"],
        retries=fb["retries"],
        preferred_order=fb["preferred_order"],
    )
    written["independent_timestamp_proof"] = True
    written["independent_human_evidence_review"] = False
    written["human_evidence_review_status"] = "NOT_PERFORMED"
    return written
