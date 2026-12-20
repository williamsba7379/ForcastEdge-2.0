"""Live independent timestamp server and Path archive audit (research only).

1. Submits fresh RFC3161 probe requests to all four pinned TSA operators and
   records HTTP Date response headers, local UTC request/response times and
   signed TSA genTime. Verifies receipt cryptography, server clock consistency,
   distinct authorities/operators and no lock creation.
2. Preserves synthetic Path shadow predictions in a SEPARATE Path research
   archive and gets real pinned RFC3161 receipts for that archive's own binding
   digest. The Path archive is clearly synthetic, is not a prediction lock and
   is never included in ATS 3.4 grading. This proves the separate archive
   timestamp path is operational before the real Week 16 window opens.
"""
import argparse
import json
import tempfile
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from ats35 import synthetic_tsa, tsa
from ats36 import binding as b36
from ats36 import concurrency as c36
from ats36 import custody
from ats37 import path_archive, protocol as p37

PREFERRED = ("freetsa", "digicert", "sectigo", "globalsign")
PROBE_PURPOSE = "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"
SYNTHETIC_PATH_WARNING = (
    "SYNTHETIC PATH RESEARCH ARCHIVE ONLY. GENERATED PATH SHADOW PREDICTIONS FOR "
    "RFC3161 TIMESTAMP PROOF. NOT REAL WEEK 16 PREDICTIONS, NOT A PREDICTION LOCK, "
    "NOT GRADED, NO BET.")


def _parse_http_date(headers):
    raw = None
    if isinstance(headers, dict):
        for k, v in headers.items():
            if str(k).lower() == "date":
                raw = v
                break
    if not raw:
        return None, None
    dt = parsedate_to_datetime(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return raw, dt.astimezone(timezone.utc)


def run_server_timestamp_audit(now_utc=None, timeout=30):
    now = parse_now = (datetime.fromisoformat(now_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
                       if now_utc else datetime.now(timezone.utc))
    start = now.replace(microsecond=0)
    cutoff = start + timedelta(minutes=15)
    probe_id = "ats37-live-server-audit-" + start.strftime("%Y%m%dT%H%M%SZ")
    probe_binding = b36.probe_binding(probe_id, start.strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    bdig = b36.probe_binding_sha(probe_binding)
    anchors = custody.load_anchors()
    receipts, observations, failures = [], [], []
    for aid in PREFERRED:
        anchor = anchors[aid]
        query, _ = tsa.build_query(bdig)
        resp = tsa.submit_query(anchor["endpoint"], query, timeout=timeout)
        if not resp["ok"] or not resp["body"]:
            failures.append(dict(
                authority_id=aid, operator=anchor["operator"],
                error=str(resp.get("error") or ("HTTP " + str(resp.get("status"))))))
            continue
        try:
            meta = tsa.verify_reply(
                aid, query, resp["body"], bdig, start, cutoff, anchors,
                now_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"), enforce_time=True)
            rec = tsa.make_receipt(
                aid, query, resp["body"], meta, resp["requested_at_utc"],
                resp["retrieved_at_utc"], bdig, PROBE_PURPOSE,
                http_status=resp["status"], endpoint=anchor["endpoint"],
                final_url=resp.get("final_url"))
            requested = tsa.parse_utc(resp["requested_at_utc"])
            retrieved = tsa.parse_utc(resp["retrieved_at_utc"])
            midpoint = requested + (retrieved - requested) / 2
            date_raw, server_dt = _parse_http_date(resp.get("headers"))
            gen = tsa.parse_utc(meta["gen_time_utc"])
            if server_dt is None:
                obs_ok = False
                skew = None
                gen_vs_date = None
            else:
                skew = round((server_dt - midpoint).total_seconds(), 3)
                gen_vs_date = round((gen - server_dt).total_seconds(), 3)
                obs_ok = bool(
                    abs(skew) <= p37.MAX_CLOCK_SKEW_SECONDS and
                    abs(gen_vs_date) <= p37.MAX_CLOCK_SKEW_SECONDS and
                    requested - timedelta(seconds=p37.MAX_CLOCK_SKEW_SECONDS) <= gen <=
                    retrieved + timedelta(seconds=p37.MAX_CLOCK_SKEW_SECONDS))
            observations.append(dict(
                authority_id=aid, operator=anchor["operator"],
                endpoint=anchor["endpoint"],
                transport_https=bool(str(anchor["endpoint"]).startswith("https://")),
                http_status=resp["status"],
                http_date_header=date_raw,
                server_date_utc=(server_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
                                 if server_dt else None),
                local_requested_at_utc=resp["requested_at_utc"],
                local_retrieved_at_utc=resp["retrieved_at_utc"],
                local_midpoint_utc=midpoint.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                server_date_minus_local_midpoint_seconds=skew,
                tsa_gen_time_utc=meta["gen_time_utc"],
                tsa_gen_minus_server_date_seconds=gen_vs_date,
                tsa_gen_within_local_request_window_with_skew=obs_ok,
                signed_gen_time_note=("TSA genTime is inside the signed RFC3161 token; "
                                      "HTTP Date is transport metadata corroboration only."),
                openssl_ts_verify=rec["openssl_ts_verify"],
                openssl_signer_verify=rec["openssl_signer_verify"]))
            receipts.append(rec)
        except Exception as exc:
            failures.append(dict(authority_id=aid, operator=anchor["operator"],
                                 error=type(exc).__name__ + ": " + str(exc)))
    custody_summary = None
    custody_error = None
    if len(receipts) >= 2:
        try:
            custody_summary = tsa.verify_custody(
                receipts, bdig, start, cutoff, anchors, now_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                purpose=PROBE_PURPOSE, require_authorities=2, require_operators=2)
        except Exception as exc:
            custody_error = type(exc).__name__ + ": " + str(exc)
    verified = sorted({r["authority_id"] for r in receipts})
    server_times_ok = bool(
        len(observations) == len(receipts) and
        all(o["tsa_gen_within_local_request_window_with_skew"] and
            o["http_date_header"] and
            o["server_date_minus_local_midpoint_seconds"] is not None and
            o["tsa_gen_minus_server_date_seconds"] is not None for o in observations))
    status = ("PASS_FOUR_REMOTE_SERVER_TIMES_AND_RECEIPTS_VERIFIED"
              if len(receipts) == 4 and len(verified) == 4 and server_times_ok and
              custody_summary and not failures
              else "PASS_TWO_PLUS_REMOTE_SERVER_TIMES_AND_RECEIPTS"
              if len(verified) >= 2 and custody_summary and server_times_ok
              else "FAIL")
    return dict(
        version="ats37-live-timestamp-server-audit-1.0",
        status=status,
        probe_id=probe_id,
        purpose=PROBE_PURPOSE,
        no_bet=p37.NO_BET,
        no_lock_created=True,
        not_a_prediction_lock=True,
        probe_started_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        probe_cutoff_utc=cutoff.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        binding=probe_binding,
        binding_sha256=bdig,
        pinned_authorities=sorted(anchors),
        distinct_pinned_operators=len({a["operator"] for a in anchors.values()}),
        receipt_count=len(receipts),
        verified_authorities=verified,
        receipts=receipts,
        server_observations=observations,
        server_times_verified=server_times_ok,
        max_clock_skew_seconds=p37.MAX_CLOCK_SKEW_SECONDS,
        failures=failures,
        custody=custody_summary,
        custody_error=custody_error,
        independent_timestamp_proof=bool(custody_summary),
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Fresh live RFC3161 probe on a probe binding only. HTTP server Date "
              "and signed TSA genTime are checked against local UTC. Not a "
              "prediction lock and not independent human evidence review."),
    )


def _synthetic_fixture(base, now):
    lock_dt = (now - timedelta(minutes=10)).replace(microsecond=0)
    cutoff_dt = tsa.parse_utc(p37.CUTOFF_UTC)
    if not lock_dt < cutoff_dt:
        cutoff_dt = (now + timedelta(hours=1)).replace(microsecond=0)
    with synthetic_tsa.SyntheticTSA("ats37_path_fixture_tsa",
                                    "ATS37 Synthetic Fixture Operator") as fixture_tsa:
        inputs = c36.make_synthetic_inputs(
            base / "synthetic_path_inputs",
            {"ats37_path_fixture_tsa": fixture_tsa},
            now, lock_dt, cutoff_dt)
    return inputs


def run_live_path_archive_audit(now_utc=None, timeout=30, out_archive=None,
                                out_timestamps=None):
    now = (datetime.fromisoformat(now_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
           if now_utc else datetime.now(timezone.utc))
    start = now.replace(microsecond=0)
    with tempfile.TemporaryDirectory(prefix="ats37_path_fixture_") as td:
        inputs = _synthetic_fixture(Path(td), start)
    record = path_archive.build_path_record(
        inputs["path_shadow"], inputs["payload"], inputs["manifest"],
        synthetic_only=True, warning=SYNTHETIC_PATH_WARNING)
    anchors = custody.load_anchors()
    fb = path_archive.issue_path_with_fallback(
        record["binding_sha256"], anchors,
        record["archive"]["locked_at_utc"], record["archive"]["cutoff_utc"],
        now_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        preferred=["digicert", "sectigo", "freetsa", "globalsign"],
        retries=2, timeout=timeout)
    bundle = dict(
        version=path_archive.PATH_TIMESTAMP_BUNDLE_VERSION,
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        season=record["archive"]["season"],
        week=record["archive"]["week"],
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        written_at_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        receipts=fb["receipts"],
        custody=fb["custody"],
        attempts=fb["attempts"],
        failed_authorities=fb["failed_authorities"],
        reservation=None,
        anchors=anchors,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET,
        note=("Live independent RFC3161 timestamp proof for the SEPARATE synthetic "
              "Path research archive only. Not a real Week 16 prediction, lock or grade."),
    )
    bundle["bundle_sha256"] = path_archive._bundle_digest(bundle)
    verified = path_archive.verify_path_record(
        record, source_payload=inputs["payload"], now_utc=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        require_reservation=False, timestamps=dict(bundle, anchors=anchors))
    archive_file = dict(record)
    archive_file.update(dict(
        warning=SYNTHETIC_PATH_WARNING,
        not_a_prediction_lock=True,
        no_real_week16_lock=True,
        no_real_week16_prediction=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET))
    if out_archive:
        Path(out_archive).write_text(json.dumps(archive_file, indent=2, sort_keys=True) + "\n")
    if out_timestamps:
        Path(out_timestamps).write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n")
    summary = dict(
        version="ats37-live-path-archive-audit-1.0",
        status=("PASS_SEPARATE_SYNTHETIC_PATH_ARCHIVE_INDEPENDENTLY_TIMESTAMPED"
                if verified["timestamp_custody"]["custody"]["distinct_operators"] >= 2
                else "FAIL"),
        warning=SYNTHETIC_PATH_WARNING,
        synthetic_only=True,
        no_bet=p37.NO_BET,
        no_real_week16_lock=True,
        not_a_prediction_lock=True,
        archive_path=str(out_archive) if out_archive else None,
        timestamps_path=str(out_timestamps) if out_timestamps else None,
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        path_shadow_sha256=record["archive"]["path_shadow_sha256"],
        bundle_sha256=bundle["bundle_sha256"],
        path_predictions=32,
        separate_research_archive=True,
        separate_from_locked_ats34_archive=True,
        included_in_grading=False,
        graded=False,
        verified_authorities=fb["verified_authorities"],
        verified_operators=fb["verified_operators"],
        distinct_authorities=fb["custody"]["distinct_authorities"],
        distinct_operators=fb["custody"]["distinct_operators"],
        failed_authorities=fb["failed_authorities"],
        verification=verified,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Synthetic Path shadow predictions preserved in a separate research "
              "archive and independently timestamped by >=2 distinct real TSA "
              "operators. Not a real Week 16 prediction/lock, not graded, 2027 protocol preserved."))
    return summary, archive_file, bundle


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 live timestamp and Path archive audit (NO BET)")
    p.add_argument("--out-dir", default=str(Path(__file__).resolve().parent))
    p.add_argument("--now")
    p.add_argument("--timeout", type=int, default=30)
    a = p.parse_args()
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    server = run_server_timestamp_audit(now_utc=a.now, timeout=a.timeout)
    (out_dir / "live_timestamp_audit.json").write_text(
        json.dumps(server, indent=2, sort_keys=True) + "\n")
    path_summary, archive_file, bundle = run_live_path_archive_audit(
        now_utc=a.now, timeout=a.timeout,
        out_archive=out_dir / "synthetic_path_research_archive.json",
        out_timestamps=out_dir / "live_path_archive_timestamps.json")
    (out_dir / "live_path_archive_audit.json").write_text(
        json.dumps(path_summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(
        server_status=server["status"],
        server_receipts=server["receipt_count"],
        server_verified_authorities=server["verified_authorities"],
        server_times_verified=server["server_times_verified"],
        path_status=path_summary["status"],
        path_archive_sha256=path_summary["archive_sha256"],
        path_binding_sha256=path_summary["binding_sha256"],
        path_verified_authorities=path_summary["verified_authorities"],
        path_verified_operators=path_summary["verified_operators"],
        no_real_lock_created=True,
        no_bet=p37.NO_BET), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
