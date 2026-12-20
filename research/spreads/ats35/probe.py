"""Live TSA and OpenTimestamps probe. Not a prediction lock. Research only."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34.protocol import parse_utc, zulu
from ats35 import ots, tsa
from ats35.protocol import NO_BET, TSA_BINDING_VERSION

ROOT = Path(__file__).parent
DEFAULT_TSA_OUT = ROOT / "live_tsa_receipts.json"
DEFAULT_OTS_OUT = ROOT / "live_ots_proofs.json"
PROBE_ID = "ats35-live-tsa-probe-2026-12-20"


def run_tsa_probe(out_path=None, now_utc=None, anchors_path=None, timeout=30):
    anchors = tsa.load_anchors(anchors_path)
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    start = now.replace(microsecond=0)
    binding = tsa.make_binding_probe(PROBE_ID, start)
    bdig = tsa.binding_digest(binding)
    cutoff = start + timedelta(minutes=15)
    receipts, failures = [], []
    for aid in sorted(anchors):
        try:
            rec = tsa.issue_receipt(
                aid, bdig, start, cutoff, anchors,
                purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK", timeout=timeout)
            receipts.append(rec)
        except Exception as exc:
            failures.append(dict(authority_id=aid, error=type(exc).__name__ + ": " + str(exc)))
    custody = None
    custody_error = None
    if len(receipts) >= 2:
        try:
            custody = tsa.verify_custody(
                receipts, bdig, start, cutoff, anchors,
                now_utc=start + timedelta(minutes=15),
                purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
        except Exception as exc:
            custody_error = type(exc).__name__ + ": " + str(exc)
    out = dict(
        version=TSA_BINDING_VERSION,
        status=("PASS_TWO_PLUS_INDEPENDENT_TSA" if custody else "FAIL"),
        purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
        no_bet=NO_BET, no_lock_created=True, not_a_prediction_lock=True,
        probe_id=PROBE_ID,
        probe_started_utc=zulu(start),
        probe_cutoff_utc=zulu(cutoff),
        binding=binding,
        binding_sha256=bdig,
        pinned_authorities=sorted(anchors),
        receipt_count=len(receipts),
        verified_authorities=[r["authority_id"] for r in receipts],
        failures=failures,
        receipts=receipts,
        custody=custody,
        custody_error=custody_error,
        independent_human_evidence_review=False,
        note=("Real RFC3161 receipts over a probe digest only. No prediction lock, "
              "no 2026/2027 outcome, NO BET."),
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def run_ots_probe(out_path=None, now_utc=None, digest_hex=None, fetcher=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    if digest_hex:
        if not tsa.sha256_hex(digest_hex):
            raise ValueError("digest_hex must be 32-byte sha256 hex")
        digest = bytes.fromhex(digest_hex)
        source = "external digest"
    else:
        binding = tsa.make_binding_probe(PROBE_ID, now.replace(microsecond=0))
        digest_hex = tsa.binding_digest(binding)
        digest = bytes.fromhex(digest_hex)
        source = "sha256 of TSA probe binding"
    results = ots.submit_to_calendars(digest, fetcher=fetcher)
    out = dict(
        version="ats35-ots-probe-1.0",
        status="SUBMITTED_PENDING_CALENDAR_RECEIPTS_ONLY",
        no_bet=NO_BET, no_lock_created=True, not_a_prediction_lock=True,
        probe_started_utc=zulu(now),
        digest_sha256=digest_hex,
        digest_source=source,
        calendar_count=len(results),
        submitted_count=sum(1 for r in results if r["submitted"]),
        completed_independent_timestamp_count=0,
        all_pending_not_completed=all(
            r["classification"].get("completed_independent_timestamp") is False for r in results),
        results=results,
        warnings=[
            "Pending OpenTimestamps proofs are NOT completed independent timestamp certification.",
            "No Bitcoin block-header verification is implemented or claimed.",
        ],
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.5 live timestamp probe (NO BET)")
    p.add_argument("--tsa-out")
    p.add_argument("--ots-out")
    p.add_argument("--now")
    a = p.parse_args()
    now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tsa_out = run_tsa_probe(a.tsa_out or DEFAULT_TSA_OUT, now_utc=now)
    ots_out = run_ots_probe(a.ots_out or DEFAULT_OTS_OUT, now_utc=now,
                            digest_hex=tsa_out["binding_sha256"])
    print(json.dumps(dict(tsa=tsa_out, ots=ots_out), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
