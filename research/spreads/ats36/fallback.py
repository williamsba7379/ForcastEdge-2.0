"""Reliable RFC 3161 fallback across distinct pinned TSA operators."""
import time

from ats35 import tsa
from ats36 import protocol as p36

DEFAULT_PREFERRED_ORDER = ("freetsa", "digicert", "sectigo", "globalsign")


def issue_with_fallback(binding_sha256, anchors, locked_at_utc, cutoff_utc,
                        now_utc=None, preferred=None, minimum_authorities=2,
                        minimum_operators=2, timeout=30, retries=2,
                        retry_delay=0.0, issuer=None, endpoints=None,
                        purpose="PROSPECTIVE_PREDICTION_LOCK"):
    """Submit receipts with retries and fallback to other distinct operators.

    Every pinned authority in the preferred order is attempted until the
    minimum number of verified receipts from distinct operators is reached.
    Failures, timeouts and duplicate operators are recorded; the call fails
    closed unless the final verified receipt set meets both minimums. The
    issuer callable is injectable for deterministic tests and synthetic TSAs.
    """
    anchors = anchors or {}
    order = list(preferred or DEFAULT_PREFERRED_ORDER)
    for aid in order:
        if aid not in anchors:
            raise tsa.TSAError("fallback order contains unpinned authority: " + str(aid))
    extra = [aid for aid in anchors if aid not in order]
    order.extend(sorted(extra))
    issuer = issuer or tsa.issue_receipt
    receipts = []
    verified_operators = set()
    attempts = []
    started_ns = time.monotonic()
    for aid in order:
        anchor = anchors[aid]
        if aid not in (preferred or DEFAULT_PREFERRED_ORDER) and len(verified_operators) >= minimum_operators:
            break
        if len(verified_operators) >= minimum_operators and len(receipts) >= minimum_authorities:
            break
        if aid in {r["authority_id"] for r in receipts}:
            continue
        if anchor["operator"] in verified_operators:
            attempts.append(dict(authority_id=aid, operator=anchor["operator"],
                                 status="skipped_same_operator", attempt=0,
                                 error="operator already verified; not independent"))
            if minimum_operators > 1:
                # Same operator cannot satisfy independence; keep looking.
                continue
        authority_attempts = []
        accepted = None
        for attempt in range(1, max(1, retries) + 1):
            rec_attempt = dict(authority_id=aid, operator=anchor["operator"],
                               attempt=attempt, status="failed", error=None)
            try:
                rec = issuer(
                    aid, binding_sha256, locked_at_utc, cutoff_utc, anchors,
                    purpose=purpose, now_utc=now_utc, timeout=timeout,
                    endpoints=endpoints)
                # Verify the returned receipt immediately; never trust issuer output.
                v = tsa.verify_custody(
                    [rec], binding_sha256, locked_at_utc, cutoff_utc, anchors,
                    now_utc=now_utc, purpose=purpose,
                    require_authorities=1, require_operators=1)
                if rec["authority_id"] != aid:
                    raise tsa.TSAVerificationError("issuer returned wrong authority")
                if rec["operator"] != anchor["operator"]:
                    raise tsa.TSAVerificationError("issuer returned wrong operator")
                if anchor["operator"] in verified_operators:
                    raise tsa.TSADuplicateError("same operator already verified")
                accepted = rec
                rec_attempt.update(status="verified",
                                   gen_time_utc=v["receipts"][0]["gen_time_utc"],
                                   serial=v["receipts"][0]["serial"])
                authority_attempts.append(rec_attempt)
                break
            except Exception as exc:
                rec_attempt["error"] = type(exc).__name__ + ": " + str(exc)
                authority_attempts.append(rec_attempt)
                if attempt < max(1, retries) and retry_delay > 0:
                    time.sleep(retry_delay)
        attempts.extend(authority_attempts)
        if accepted is not None:
            receipts.append(accepted)
            verified_operators.add(anchor["operator"])
        if (len(receipts) >= minimum_authorities and
                len(verified_operators) >= minimum_operators):
            break
    if len(receipts) < minimum_authorities or len(verified_operators) < minimum_operators:
        raise tsa.TSAError(
            "independent TSA fallback failed: got %d authorities and %d operators; "
            "need %d and %d" % (len(receipts), len(verified_operators),
                                minimum_authorities, minimum_operators))
    custody = tsa.verify_custody(
        receipts, binding_sha256, locked_at_utc, cutoff_utc, anchors,
        now_utc=now_utc, purpose=purpose,
        require_authorities=minimum_authorities,
        require_operators=minimum_operators)
    failed_authorities = sorted(
        {a["authority_id"] for a in attempts if a["status"] == "failed"} -
        {r["authority_id"] for r in receipts})
    retried = any(a["attempt"] > 1 and a["status"] == "verified" for a in attempts)
    return dict(
        version="ats36-tsa-fallback-1.0",
        binding_sha256=binding_sha256,
        preferred_order=list(preferred or DEFAULT_PREFERRED_ORDER),
        attempted_order=order,
        receipts=receipts,
        custody=custody,
        attempts=attempts,
        failed_authorities=failed_authorities,
        retried_after_failure=retried,
        fallback_used=bool(failed_authorities or retried or len(receipts) > minimum_authorities),
        verified_authorities=[r["authority_id"] for r in receipts],
        verified_operators=[r["operator"] for r in receipts],
        retries=max(1, retries),
        elapsed_seconds=round(time.monotonic() - started_ns, 6),
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Fallback accepts only verified receipts from distinct pinned TSA "
              "operators. Independent timestamp proof only; not human review."),
    )
