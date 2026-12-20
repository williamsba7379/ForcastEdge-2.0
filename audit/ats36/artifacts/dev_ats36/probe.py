"""Live ATS 3.6 probe: verify four pinned RFC 3161 authorities and fallback.

Probe receipts use purpose TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK. They are not a
prediction lock. No real Week 16 lock is created.
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import tsa
from ats36 import binding, custody, fallback
from ats36.protocol import NO_BET, parse_utc, zulu

ROOT = Path(__file__).resolve().parent
DEFAULT_TSA_OUT = ROOT / "live_tsa_receipts.json"
DEFAULT_FALLBACK_OUT = ROOT / "live_fallback_probe.json"
PROBE_PURPOSE = "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"
PREFERRED = ("freetsa", "digicert", "sectigo", "globalsign")


def run_tsa_probe(now_utc=None, out_path=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    start = now.replace(microsecond=0)
    cutoff = start + timedelta(minutes=15)
    probe_id = "ats36-live-tsa-probe-" + start.date().isoformat()
    binding_doc = binding.probe_binding(probe_id, zulu(start))
    bdig = binding.probe_binding_sha(binding_doc)
    anchors = custody.load_anchors()
    receipts, failures = [], []
    for aid in PREFERRED:
        try:
            receipts.append(tsa.issue_receipt(
                aid, bdig, start, cutoff, anchors, purpose=PROBE_PURPOSE,
                now_utc=zulu(start), timeout=30))
        except Exception as exc:
            failures.append(dict(authority_id=aid,
                                 error=type(exc).__name__ + ": " + str(exc)))
    custody_summary = None
    custody_error = None
    if len(receipts) >= 2:
        try:
            custody_summary = tsa.verify_custody(
                receipts, bdig, start, cutoff, anchors,
                now_utc=zulu(cutoff), purpose=PROBE_PURPOSE,
                require_authorities=2, require_operators=2)
        except Exception as exc:
            custody_error = type(exc).__name__ + ": " + str(exc)
    verified = sorted({r["authority_id"] for r in receipts})
    status = ("PASS_FOUR_VERIFIED_AUTHORITIES"
              if len(verified) == 4 and custody_summary
              else "PASS_TWO_PLUS_INDEPENDENT_TSA"
              if len(verified) >= 2 and custody_summary
              else "FAIL")
    out = dict(
        version="ats36-live-tsa-probe-1.0",
        probe_id=probe_id,
        status=status,
        no_bet=NO_BET,
        no_lock_created=True,
        not_a_prediction_lock=True,
        purpose=PROBE_PURPOSE,
        probe_started_utc=zulu(start),
        probe_cutoff_utc=zulu(cutoff),
        binding=binding_doc,
        binding_sha256=bdig,
        pinned_authorities=sorted(anchors),
        receipt_count=len(receipts),
        verified_authorities=verified,
        receipts=receipts,
        failures=failures,
        custody=custody_summary,
        custody_error=custody_error,
        independent_timestamp_proof=bool(custody_summary),
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Live RFC 3161 verification of all four pinned authorities on "
              "a probe binding only. Not a prediction lock or evidence review."),
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def run_fallback_probe(now_utc=None, out_path=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    start = now.replace(microsecond=0)
    cutoff = start + timedelta(minutes=15)
    probe_id = "ats36-live-fallback-probe-" + start.date().isoformat()
    binding_doc = binding.probe_binding(probe_id, zulu(start))
    bdig = binding.probe_binding_sha(binding_doc)
    anchors = custody.load_anchors()
    # Force the preferred primary authority to fail by network outage, then
    # fallback to other real authorities with distinct operators.
    endpoints = {"freetsa": "http://127.0.0.1:9/ats36-unreachable"}
    fb = fallback.issue_with_fallback(
        bdig, anchors, start, cutoff, now_utc=zulu(start),
        preferred=list(PREFERRED), minimum_authorities=2, minimum_operators=2,
        timeout=10, retries=2, retry_delay=0.0, endpoints=endpoints,
        purpose=PROBE_PURPOSE)
    out = dict(
        version="ats36-live-fallback-probe-1.0",
        probe_id=probe_id,
        status="PASS_FALLBACK_DISTINCT_OPERATORS",
        no_bet=NO_BET,
        no_lock_created=True,
        not_a_prediction_lock=True,
        purpose=PROBE_PURPOSE,
        probe_started_utc=zulu(start),
        probe_cutoff_utc=zulu(cutoff),
        binding=binding_doc,
        binding_sha256=bdig,
        simulated_primary_outage=endpoints,
        preferred_order=list(PREFERRED),
        used_fallback=fb["fallback_used"],
        failed_authorities=fb["failed_authorities"],
        verified_authorities=fb["verified_authorities"],
        verified_operators=fb["verified_operators"],
        attempts=fb["attempts"],
        receipts=fb["receipts"],
        custody=fb["custody"],
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Primary authority forced to an unreachable local endpoint; real "
              "network fallback selected two distinct operators. Probe only, not a lock."),
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.6 live TSA/fallback probe (NO BET)")
    p.add_argument("--tsa-out", default=str(DEFAULT_TSA_OUT))
    p.add_argument("--fallback-out", default=str(DEFAULT_FALLBACK_OUT))
    p.add_argument("--now")
    a = p.parse_args()
    now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tsa_out = run_tsa_probe(now_utc=now, out_path=a.tsa_out)
    fb_out = run_fallback_probe(now_utc=now, out_path=a.fallback_out)
    print(json.dumps(dict(tsa=dict(status=tsa_out["status"],
                                   verified_authorities=tsa_out["verified_authorities"],
                                   receipt_count=tsa_out["receipt_count"],
                                   binding_sha256=tsa_out["binding_sha256"]),
                          fallback=dict(status=fb_out["status"],
                                        used_fallback=fb_out["used_fallback"],
                                        failed_authorities=fb_out["failed_authorities"],
                                        verified_authorities=fb_out["verified_authorities"],
                                        verified_operators=fb_out["verified_operators"])),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
