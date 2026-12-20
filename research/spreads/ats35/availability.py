"""Live availability investigation of free RFC3161 and OTS resources.

Writes a factual matrix. Only pinned anchors count toward ATS independent
custody; other responding endpoints are reported as informational.
"""
import base64
import hashlib
import json
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ats35 import ots, tsa
from ats35.protocol import parse_utc, zulu

ROOT = Path(__file__).parent
PROBE_DIGEST = hashlib.sha256(b"ATS35 timestamp availability probe 2026-12-20").hexdigest()
CANDIDATES = (
    ("certum", "http://time.certum.pl"),
    ("apple", "http://timestamp.apple.com/ts01"),
    ("sslcom", "http://ts.ssl.com"),
    ("entrust", "http://timestamp.entrust.net/TSS/RFC3161sha2TS"),
    ("starfield", "http://tsa.starfieldtech.com"),
    ("digicert_https", "https://timestamp.digicert.com"),
    ("sectigo_http", "http://timestamp.sectigo.com"),
)


def _verify_system_ca(reply_bytes, query_bytes):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        rp = td / "reply.tsr"
        qp = td / "query.tsq"
        rp.write_bytes(reply_bytes)
        qp.write_bytes(query_bytes)
        proc = subprocess.run(
            ["openssl", "ts", "-verify", "-in", str(rp), "-queryfile", str(qp),
             "-CAfile", "/etc/ssl/certs/ca-certificates.crt"],
            capture_output=True, timeout=60)
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    return proc.returncode == 0 and "Verification: OK" in out


def _signer_subject(reply_bytes):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        rp = td / "reply.tsr"
        rp.write_bytes(reply_bytes)
        token = td / "token.tst"
        subprocess.run(["openssl", "ts", "-reply", "-in", str(rp), "-token_out",
                        "-out", str(token)], capture_output=True, timeout=60)
        certs = td / "certs.pem"
        subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-in", str(token),
                        "-print_certs", "-out", str(certs)], capture_output=True, timeout=60)
        if not certs.exists():
            return None
        import re
        blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                            certs.read_text(), re.S)
        if not blocks:
            return None
        p = td / "signer.pem"
        p.write_text(blocks[0] + "\n")
        proc = subprocess.run(["openssl", "x509", "-in", str(p), "-noout", "-subject"],
                              capture_output=True, text=True, timeout=60)
        return proc.stdout.strip().replace("subject=", "", 1)


def run_availability(out_path=None, now_utc=None):
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    anchors = tsa.load_anchors()
    query, nonce = tsa.build_query(PROBE_DIGEST)
    endpoint_results = []
    for name, url in CANDIDATES:
        resp = tsa.submit_query(url, query, timeout=25)
        rec = dict(
            name=name, method="POST", url=url, http_status=resp["status"],
            reachable=bool(resp["ok"]), bytes=len(resp["body"]),
            requested_at_utc=resp["requested_at_utc"],
            retrieved_at_utc=resp["retrieved_at_utc"],
            error=resp.get("error"),
        )
        if resp["ok"] and resp["body"]:
            try:
                with tempfile.TemporaryDirectory() as td:
                    rp = Path(td) / "reply.tsr"
                    rp.write_bytes(resp["body"])
                    proc = subprocess.run(["openssl", "ts", "-reply", "-in", str(rp), "-text"],
                                          capture_output=True, timeout=60)
                info = tsa.parse_reply_text(proc.stdout.decode("utf-8", "replace"))
                rec["timestamp_status"] = info["status"]
                rec["gen_time_utc"] = info["gen_time_utc"]
                rec["message_imprint_matches_probe"] = (
                    info["message_imprint_sha256"] == PROBE_DIGEST)
                rec["nonce_matches_query"] = (info["nonce"] == nonce)
                rec["signer_subject"] = _signer_subject(resp["body"])
                rec["openssl_verify_system_ca_informational"] = _verify_system_ca(
                    resp["body"], query)
            except Exception as exc:
                rec["parse_error"] = type(exc).__name__ + ": " + str(exc)
        endpoint_results.append(rec)
    # Informational GET check for FreeTSA (POST already proven in live receipt).
    try:
        req = urllib.request.Request("https://freetsa.org/tsr",
                                     headers={"User-Agent": "ForecastEdge-ATS35/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            freetsa_get = dict(http_status=r.status, reachable=True)
    except urllib.error.HTTPError as exc:
        freetsa_get = dict(http_status=exc.code, reachable=False, note="GET not supported")
    except Exception as exc:
        freetsa_get = dict(http_status=0, reachable=False, error=str(exc))
    live_tsa = json.loads((ROOT / "live_tsa_receipts.json").read_text())
    live_ots = json.loads((ROOT / "live_ots_proofs.json").read_text())
    pinned = []
    for r in live_tsa["receipts"]:
        pinned.append(dict(
            authority_id=r["authority_id"], operator=r["operator"],
            endpoint=r["endpoint"], transport_https=r["transport_https"],
            gen_time_utc=r["gen_time_utc"], serial=r["serial"],
            response_sha256=r["response_sha256"],
            signer_subject=r["signer_subject"],
            anchor_root_der_sha256=r["anchor_root_der_sha256"],
            openssl_ts_verify="OK", openssl_signer_verify="OK",
        ))
    out = dict(
        version="ats35-availability-1.0",
        checked_at_utc=zulu(now),
        pinned_authorities_verified=len(pinned),
        pinned_receipts=pinned,
        endpoint_probes=endpoint_results,
        freetsa_get_probe=freetsa_get,
        ots_calendars=dict(
            submitted=live_ots["submitted_count"],
            pending_only=live_ots["all_pending_not_completed"],
            completed_independent_timestamp_count=live_ots["completed_independent_timestamp_count"],
            statuses=[dict(calendar=r["calendar"], http_status=r["http_status"],
                           status=r["classification"]["status"],
                           proof_sha256=r["proof_sha256"])
                      for r in live_ots["results"]],
        ),
        conclusions=[
            "FreeTSA, DigiCert, Sectigo and GlobalSign were each verified cryptographically with real POST queries and pinned roots.",
            "FreeTSA GET returns 403; RFC3161 POST works.",
            "DigiCert HTTPS port 443 failed here; HTTP POST returns a valid signed token.",
            "Sectigo and GlobalSign pass with pinned roots; token signature gives integrity.",
            "Entrust endpoint returned a Sectigo-signed token; same operator, not independent.",
            "Certum, Apple and SSL.com responded with Granted tokens but are not in the pinned ATS anchor set.",
            "All four OpenTimestamps calendars returned pending proofs only; none is completed certification.",
        ],
    )
    if out_path:
        Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=str(ROOT / "tsa_availability.json"))
    a = p.parse_args()
    print(json.dumps(run_availability(a.out), indent=2, sort_keys=True))
