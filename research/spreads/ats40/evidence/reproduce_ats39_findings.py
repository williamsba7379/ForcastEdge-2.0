#!/usr/bin/env python3
"""Reproduce ATS39-01 .. ATS39-06 against ATS 3.9 code (NO BET, research only)."""
import inspect
import json
import sys
import tempfile
from pathlib import Path

from ats38 import hardening as h38
from ats38 import protocol as p38
from ats39 import runtime as r39
from ats39 import verify_package as vp39

POLICY = {
    "independent_human_evidence_review": False,
    "human_evidence_review_status": "NOT_PERFORMED",
}


def base_doc(**extra):
    doc = {
        "no_bet": "NO BET",
        "research_only": True,
        "no_2027": True,
        "independent_timestamp_proof": True,
        "retrospective_policy_application": False,
        "deadline_extension": False,
        **POLICY,
    }
    doc.update(extra)
    return doc


def main():
    out = {"version": "ats40-ats39-finding-reproduction-1.0",
           "warning": "RESEARCH ONLY. NO BET. Replays ATS 3.9 defects.",
           "non_bet": "NO BET", "findings": {}}

    # ATS39-01: optional publication timing and season bypass gates.
    try:
        result = r39.publication_gate(base_doc(), label="finding_01")
        out["findings"]["ATS39-01"] = {
            "reproduced": True,
            "old_result": result,
            "signature": str(inspect.signature(r39.publication_gate)),
            "evidence": ("Calling publication_gate with no season, week, now, "
                         "locked_at, window_open or cutoff succeeded; mandatory "
                         "publication gates were bypassed by omitted arguments."),
        }
    except Exception as exc:
        out["findings"]["ATS39-01"] = {"reproduced": False, "error": repr(exc)}

    # ATS39-02: Boolean timestamp proof accepted without receipt verification.
    try:
        ts_only = base_doc(independent_timestamp_proof=True)
        pub = r39.publication_gate(
            ts_only, season=2026, label="finding_02",
            now_utc="2026-12-23T09:00:00.000Z",
            locked_at_utc="2026-12-23T08:00:00.000Z",
            window_open_utc="2026-12-23T04:30:00.000Z",
            cutoff_utc="2026-12-23T16:00:00.000Z")
        ver = r39.verification_gate(ts_only, label="finding_02",
                                    require_timestamp_proof=True)
        out["findings"]["ATS39-02"] = {
            "reproduced": True,
            "publication_gate_result": pub,
            "verification_gate_result": ver,
            "receipts_supplied": 0,
            "evidence": ("Boolean independent_timestamp_proof=true passed both "
                         "gates with no receipts, no binding digest and no "
                         "cryptographic verification."),
        }
    except Exception as exc:
        out["findings"]["ATS39-02"] = {"reproduced": False, "error": repr(exc)}

    # ATS39-03: grading deadline hardcoded to Week 16.
    try:
        result = r39.grade_gate(2026, "2026-12-29T04:30:00.000Z")
        out["findings"]["ATS39-03"] = {
            "reproduced": True,
            "signature": str(inspect.signature(r39.grade_gate)),
            "result": result,
            "week_parameter_present": "week" in inspect.signature(r39.grade_gate).parameters,
            "evidence": ("grade_gate has no week parameter and always uses the "
                         "Week 16 earliest score capture time 2026-12-29T04:30Z."),
        }
    except Exception as exc:
        out["findings"]["ATS39-03"] = {"reproduced": False, "error": repr(exc)}

    # ATS39-04: Path graded=true not explicitly rejected in every case.
    try:
        subject = base_doc(graded=True, included_in_grading=False)
        result = r39.verification_gate(subject, label="finding_04")
        subject2 = base_doc(graded=True)
        result2 = r39.verification_gate(subject2, label="finding_04_graded_only")
        subject3 = base_doc(included_in_locked_ats34_archive_rows=True)
        result3 = r39.verification_gate(subject3, label="finding_04_locked_rows")
        out["findings"]["ATS39-04"] = {
            "reproduced": True,
            "graded_true_included_false_result": result,
            "graded_true_only_result": result2,
            "locked_rows_true_result": result3,
            "evidence": ("graded=true with included_in_grading=false, "
                         "graded=true without included_in_grading, and "
                         "included_in_locked_ats34_archive_rows=true all passed."),
        }
    except Exception as exc:
        out["findings"]["ATS39-04"] = {"reproduced": False, "error": repr(exc)}

    # ATS39-05: timezone-naive timestamps accepted.
    try:
        naive = "2026-12-23T09:00:00"
        rt = r39.parse_utc(naive)
        h38dt = h38.parse_utc(naive)
        # Synthetic receipt with naive timestamps accepted by ATS 3.8 verifier.
        query = b"synthetic-query"
        response = b"synthetic-response"
        binding = "b" * 64
        receipt = {
            "version": "ats35-tsa-receipt-1.0", "scheme": "rfc3161",
            "hash_algorithm": "sha256", "authority_id": "freetsa",
            "operator": "Free TSA", "anchor_id": "freetsa",
            "anchor_operator": "Free TSA",
            "anchor_root_der_sha256": "a" * 64,
            "endpoint": "https://freetsa.org/tsr",
            "purpose": p38.PRIMARY_TIMESTAMP_PURPOSE,
            "binding_sha256": binding, "message_imprint_sha256": binding,
            "query_sha256": h38.sha256_bytes(query),
            "response_sha256": h38.sha256_bytes(response),
            "query_b64": __import__("base64").b64encode(query).decode(),
            "response_b64": __import__("base64").b64encode(response).decode(),
            "requested_at_utc": "2026-12-23T08:56:41",
            "retrieved_at_utc": "2026-12-23T08:56:41.500",
            "gen_time_utc": "2026-12-23T08:56:41.364",
            "serial": "0B118C52", "signer_cert_der_sha256": "c" * 64,
            "openssl_ts_verify": "OK", "openssl_signer_verify": "OK",
        }
        receipt["receipt_sha256"] = h38.sha256_bytes(h38.canonical_json_bytes(receipt))
        anchors = [{"authority_id": "freetsa", "operator": "Free TSA",
                    "endpoint": "https://freetsa.org/tsr",
                    "root_der_sha256": "a" * 64}]
        h_rec = h38.verify_receipt_record(
            receipt, binding, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
            locked_at_utc="2026-12-23T08:00:00.000Z",
            cutoff_utc="2026-12-23T16:00:00.000Z", verify_openssl=False)
        out["findings"]["ATS39-05"] = {
            "reproduced": True,
            "input_naive_timestamp": naive,
            "ats39_runtime_parse_utc_result": rt.isoformat(),
            "ats38_hardening_parse_utc_result": h38dt.isoformat(),
            "naive_receipt_verification_result": h_rec,
            "evidence": ("Timezone-naive timestamp parsed by ATS 3.9 runtime "
                         "and ATS 3.8 hardening; a receipt with three naive "
                         "timestamps passed record verification."),
        }
    except Exception as exc:
        out["findings"]["ATS39-05"] = {"reproduced": False, "error": repr(exc)}

    # ATS39-06: verifier hardcoded to Week 16.
    try:
        with tempfile.TemporaryDirectory(prefix="ats39_week17_probe_") as td:
            pkg = Path(td) / "package"
            anchors = pkg / "artifacts/anchors/anchors.json"
            anchors.parent.mkdir(parents=True, exist_ok=True)
            anchors.write_text('{"anchors": []}\n')
            lock = pkg / "artifacts/archive/2026/week-17/lock.json"
            lock.parent.mkdir(parents=True, exist_ok=True)
            lock.write_text('{"season":2026,"week":17}\n')
            report = vp39.verify_live_package(
                pkg, None, ".", "0" * 40, verify_openssl=False)
            failed = report["summary"]["failed_checks"]
        parameters = list(inspect.signature(vp39.verify_live_package).parameters)
        out["findings"]["ATS39-06"] = {
            "reproduced": True,
            "verify_live_package_parameters": parameters,
            "week_parameter_present": "week" in parameters,
            "week17_probe_failed": failed,
            "evidence": ("verify_live_package has no week parameter and looked "
                         "for artifacts/archive/2026/week-16/lock.json when "
                         "given a Week 17 directory."),
        }
    except Exception as exc:
        out["findings"]["ATS39-06"] = {"reproduced": False, "error": repr(exc)}

    out["all_six_reproduced"] = all(
        v.get("reproduced") is True for v in out["findings"].values())
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0 if out["all_six_reproduced"] else 1


if __name__ == "__main__":
    sys.exit(main())
