"""RFC 3161 timestamp requests, submissions and pinned-anchor verification.

This module creates real DER RFC3161 queries, submits them over HTTP(S), and
verifies responses with OpenSSL against pinned root certificates. A verified
timestamp proves only that a trusted timestamp authority signed a digest at a
stated time. It is not independent human review of evidence quality.
"""
import base64
import hashlib
import json
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35.protocol import (
    MAX_CLOCK_SKEW_SECONDS,
    MIN_TSA_AUTHORITIES,
    MIN_TSA_OPERATORS,
    NO_BET,
    TSA_BINDING_VERSION,
    TSA_SCHEME,
    parse_utc,
    zulu,
)

ROOT = Path(__file__).parent
DEFAULT_ANCHORS_PATH = ROOT / "anchors.json"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_RESPONSE_BYTES = 1024 * 1024


class TSAError(ValueError):
    pass


class TSAVerificationError(TSAError):
    pass


class TSATimeError(TSAError):
    pass


class TSADuplicateError(TSAError):
    pass


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_hex(value):
    return isinstance(value, str) and bool(SHA_RE.match(value))


def _openssl(args, input_bytes=None):
    try:
        proc = subprocess.run(
            ["openssl", *args], input=input_bytes, capture_output=True, timeout=60)
    except FileNotFoundError:
        raise TSAError("openssl executable not found")
    except subprocess.TimeoutExpired:
        raise TSAError("openssl verification timed out")
    return proc


def load_anchors(path=None):
    """Load and pin-check root certificates. Any mismatch fails closed."""
    path = Path(path or DEFAULT_ANCHORS_PATH)
    base = path.parent
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise TSAError("cannot load anchor registry: " + str(exc))
    if data.get("version") != "ats35-anchors-1.0":
        raise TSAError("invalid anchor registry version")
    entries = data.get("anchors")
    if not isinstance(entries, list) or not entries:
        raise TSAError("anchor registry is empty")
    out = {}
    for rec in entries:
        if not isinstance(rec, dict):
            raise TSAError("invalid anchor record")
        for key in ("authority_id", "operator", "endpoint", "ca_file",
                    "ca_file_sha256", "root_der_sha256"):
            if not rec.get(key):
                raise TSAError("anchor record missing " + key)
        aid = rec["authority_id"]
        if aid in out:
            raise TSAError("duplicate authority id " + aid)
        if not str(rec["endpoint"]).startswith(("http://", "https://")):
            raise TSAError("invalid anchor endpoint")
        ca_path = base / rec["ca_file"]
        if not ca_path.exists():
            raise TSAError("pinned root certificate missing for " + aid)
        raw = ca_path.read_bytes()
        if sha256_bytes(raw) != rec["ca_file_sha256"]:
            raise TSAError("pinned root file hash mismatch for " + aid)
        der = _openssl(["x509", "-in", str(ca_path), "-outform", "DER"])
        if der.returncode != 0:
            raise TSAError("pinned root is not a valid certificate for " + aid)
        if hashlib.sha256(der.stdout).hexdigest() != rec["root_der_sha256"]:
            raise TSAError("pinned root certificate fingerprint mismatch for " + aid)
        item = dict(rec)
        item["ca_path"] = str(ca_path)
        out[aid] = item
    return out


def make_binding_probe(probe_id, created_at_utc):
    return dict(
        version=TSA_BINDING_VERSION,
        purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
        probe_id=str(probe_id),
        created_at_utc=zulu(parse_utc(created_at_utc)),
    )


def binding_for_lock(lock_sha256, evidence_manifest_sha256, season, week,
                     locked_at_utc, cutoff_utc):
    if not sha256_hex(lock_sha256):
        raise TSAError("invalid lock digest for TSA binding")
    if not sha256_hex(evidence_manifest_sha256):
        raise TSAError("invalid evidence manifest digest for TSA binding")
    return dict(
        version=TSA_BINDING_VERSION,
        purpose="PROSPECTIVE_PREDICTION_LOCK",
        lock_sha256=lock_sha256,
        evidence_manifest_sha256=evidence_manifest_sha256,
        season=int(season),
        week=int(week),
        locked_at_utc=zulu(parse_utc(locked_at_utc)),
        cutoff_utc=zulu(parse_utc(cutoff_utc)),
        status=NO_BET,
    )


def binding_digest(binding):
    if not isinstance(binding, dict):
        raise TSAError("binding must be a dict")
    return sha256_bytes(canonical_json(binding))


def build_query(binding_sha256):
    """Create a DER query with certificate request and a fresh OpenSSL nonce."""
    if not sha256_hex(binding_sha256):
        raise TSAError("invalid binding digest")
    with tempfile.TemporaryDirectory() as td:
        query = Path(td) / "req.tsq"
        proc = _openssl(["ts", "-query", "-digest", binding_sha256, "-sha256",
                         "-cert", "-out", str(query)])
        if proc.returncode != 0 or not query.exists():
            raise TSAError("openssl failed to build RFC3161 query: " +
                           proc.stderr.decode("utf-8", "replace")[:300])
        raw = query.read_bytes()
    nonce = parse_query_nonce(raw)
    if nonce is None:
        raise TSAError("RFC3161 query has no nonce")
    return raw, nonce


def parse_query_nonce(query_bytes):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "q.tsq"
        p.write_bytes(query_bytes)
        proc = _openssl(["ts", "-query", "-in", str(p), "-text"])
    if proc.returncode != 0:
        raise TSAError("invalid RFC3161 query DER")
    text = proc.stdout.decode("utf-8", "replace")
    m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", text)
    return m.group(1).upper() if m else None


def parse_reply_text(text):
    status_m = re.search(r"^Status:\s*(.+)$", text, re.M)
    if not status_m:
        raise TSAVerificationError("timestamp reply status missing")
    status = status_m.group(1).strip()
    if status != "Granted.":
        raise TSAVerificationError("timestamp status is not Granted: " + status)
    hash_m = re.search(r"^Hash Algorithm:\s*(\S+)", text, re.M)
    if not hash_m:
        raise TSAVerificationError("timestamp hash algorithm missing")
    hash_alg = hash_m.group(1).lower()
    if hash_alg != "sha256":
        raise TSAVerificationError("timestamp hash algorithm is not sha256")
    # Message imprint hex lines: "    0000 - 79 be ... 52   ascii"
    lines = text.splitlines()
    chunks = []
    in_msg = False
    for line in lines:
        if line.startswith("Message data:"):
            in_msg = True
            continue
        if in_msg:
            m = re.match(r"^\s*[0-9A-Fa-f]{4} - (.+)$", line)
            if m:
                hexpart = re.split(r"\s{2,}", m.group(1).strip())[0]
                normalized = hexpart.replace(" ", "").replace("-", "")
                if not re.fullmatch(r"[0-9A-Fa-f]+", normalized or ""):
                    raise TSAVerificationError("cannot parse timestamp message data")
                chunks.append(normalized)
                continue
            break
    if not chunks:
        raise TSAVerificationError("timestamp message imprint missing")
    imprint = "".join(chunks).lower()
    if not sha256_hex(imprint):
        raise TSAVerificationError("timestamp message imprint has invalid length")
    serial_m = re.search(r"^Serial number:\s*0x([0-9A-Fa-f]+)", text, re.M)
    if not serial_m:
        raise TSAVerificationError("timestamp serial number missing")
    serial = serial_m.group(1).upper()
    time_m = re.search(
        r"^Time stamp:\s*([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})"
        r"(?:\.(\d+))?\s+(\d{4})\s+GMT", text, re.M)
    if not time_m:
        raise TSAVerificationError("timestamp genTime missing or invalid")
    months = {m: i for i, m in enumerate(
        ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
    mon = months.get(time_m.group(1))
    if mon is None:
        raise TSAVerificationError("timestamp genTime month invalid")
    frac = (time_m.group(6) or "0")
    micro = int((frac + "000000")[:6])
    gen = datetime(int(time_m.group(7)), mon, int(time_m.group(2)),
                   int(time_m.group(3)), int(time_m.group(4)), int(time_m.group(5)),
                   micro, tzinfo=timezone.utc)
    policy_m = re.search(r"^Policy OID:\s*(\S+)", text, re.M)
    nonce_m = re.search(r"^Nonce:\s*0x([0-9A-Fa-f]+)", text, re.M)
    tsa_m = re.search(r"^TSA:\s*(.+)$", text, re.M)
    return dict(
        status=status,
        hash_algorithm=hash_alg,
        message_imprint_sha256=imprint,
        serial=serial,
        gen_time=gen,
        gen_time_utc=zulu(gen),
        policy_oid=(policy_m.group(1) if policy_m else None),
        nonce=(nonce_m.group(1).upper() if nonce_m else None),
        tsa_name=(tsa_m.group(1).strip() if tsa_m else None),
    )


def _extract_certs(reply_bytes, td):
    reply_p = Path(td) / "reply.tsr"
    reply_p.write_bytes(reply_bytes)
    token_p = Path(td) / "token.tst"
    proc = _openssl(["ts", "-reply", "-in", str(reply_p), "-token_out",
                     "-out", str(token_p)])
    if proc.returncode != 0:
        raise TSAVerificationError("cannot extract timestamp token: " +
                                  proc.stderr.decode("utf-8", "replace")[:300])
    certs_p = Path(td) / "certs.pem"
    proc = _openssl(["pkcs7", "-inform", "DER", "-in", str(token_p),
                     "-print_certs", "-out", str(certs_p)])
    if proc.returncode != 0 or not certs_p.exists():
        raise TSAVerificationError("cannot extract timestamp certificates")
    blocks = re.findall(
        r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
        certs_p.read_text(), re.S)
    if not blocks:
        raise TSAVerificationError("timestamp token contains no certificates")
    chain_p = Path(td) / "untrusted.pem"
    chain_p.write_text("\n".join(blocks) + "\n")
    signer_p = Path(td) / "signer.pem"
    signer_p.write_text(blocks[0] + "\n")
    return reply_p, chain_p, signer_p


def verify_reply(authority_id, query_bytes, reply_bytes, expected_binding_sha256,
                 not_before_utc, cutoff_utc, anchors, now_utc=None,
                 enforce_time=True):
    """Cryptographically verify one DER reply against pinned trust anchors."""
    if authority_id not in anchors:
        raise TSAVerificationError("timestamp authority is not pinned: " + str(authority_id))
    anchor = anchors[authority_id]
    if not sha256_hex(expected_binding_sha256):
        raise TSAVerificationError("invalid expected binding digest")
    for name, val in (("query", query_bytes), ("reply", reply_bytes)):
        if not isinstance(val, (bytes, bytearray)) or not val:
            raise TSAVerificationError("empty RFC3161 " + name)
    if len(reply_bytes) > MAX_RESPONSE_BYTES:
        raise TSAVerificationError("RFC3161 reply too large")
    expected_nonce = parse_query_nonce(query_bytes)
    if expected_nonce is None:
        raise TSAVerificationError("query nonce missing")
    with tempfile.TemporaryDirectory() as td:
        reply_p, chain_p, signer_p = _extract_certs(reply_bytes, td)
        query_p = Path(td) / "query.tsq"
        query_p.write_bytes(query_bytes)
        # Text parse first for status/time/imprint/nonce.
        proc = _openssl(["ts", "-reply", "-in", str(reply_p), "-text"])
        if proc.returncode != 0:
            raise TSAVerificationError("invalid RFC3161 reply DER: " +
                                      proc.stderr.decode("utf-8", "replace")[:200])
        info = parse_reply_text(proc.stdout.decode("utf-8", "replace"))
        if info["message_imprint_sha256"] != expected_binding_sha256.lower():
            raise TSAVerificationError("timestamp message imprint does not match binding digest")
        if info["nonce"] is None:
            raise TSAVerificationError("timestamp reply nonce missing")
        if info["nonce"] != expected_nonce:
            raise TSAVerificationError("timestamp reply nonce does not match query nonce")
        gen = info["gen_time"]
        now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
        if enforce_time:
            not_before = parse_utc(not_before_utc)
            cutoff = parse_utc(cutoff_utc)
            if not (not_before < cutoff):
                raise TSATimeError("timestamp window not_before must be before cutoff")
            if gen < not_before:
                raise TSATimeError("timestamp genTime is before the lock/binding time")
            if gen >= cutoff:
                raise TSATimeError("timestamp genTime is at or after cutoff")
            if gen > now + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
                raise TSATimeError("timestamp genTime is in the future")
        # Cryptographic signature, chain to pinned root, imprint and nonce.
        proc = _openssl(["ts", "-verify", "-in", str(reply_p),
                         "-queryfile", str(query_p),
                         "-CAfile", anchor["ca_path"],
                         "-untrusted", str(chain_p)])
        out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
        if proc.returncode != 0 or "Verification: OK" not in out:
            raise TSAVerificationError("OpenSSL timestamp verification failed: " +
                                       " ".join(out.split())[:300])
        # Signer certificate must be valid at genTime for timestamp purpose.
        attime = int(gen.timestamp())
        proc = _openssl(["verify", "-purpose", "timestampsign",
                         "-attime", str(attime),
                         "-CAfile", anchor["ca_path"],
                         "-untrusted", str(chain_p), str(signer_p)])
        out2 = (proc.stdout + proc.stderr).decode("utf-8", "replace")
        if proc.returncode != 0 or not out2.strip().endswith(": OK"):
            raise TSAVerificationError("TSA signer certificate chain/EKU check failed: " +
                                       " ".join(out2.split())[:300])
        x = _openssl(["x509", "-in", str(signer_p), "-noout", "-text"])
        xt = x.stdout.decode("utf-8", "replace")
        if x.returncode != 0 or "Time Stamping" not in xt:
            raise TSAVerificationError("TSA signer certificate lacks timeStamping EKU")
        subj_proc = _openssl(["x509", "-in", str(signer_p), "-noout", "-subject"])
        subject = subj_proc.stdout.decode("utf-8", "replace").strip().replace("subject=", "", 1)
        der = _openssl(["x509", "-in", str(signer_p), "-outform", "DER"])
        signer_sha = hashlib.sha256(der.stdout).hexdigest()
    return dict(
        verified=True,
        authority_id=authority_id,
        operator=anchor["operator"],
        endpoint=anchor["endpoint"],
        transport_https=bool(str(anchor["endpoint"]).startswith("https://")),
        policy_oid=info["policy_oid"],
        hash_algorithm=info["hash_algorithm"],
        message_imprint_sha256=info["message_imprint_sha256"],
        serial=info["serial"],
        gen_time_utc=info["gen_time_utc"],
        nonce=info["nonce"],
        tsa_name=info["tsa_name"],
        signer_subject=subject,
        signer_cert_der_sha256=signer_sha,
        anchor_id=authority_id,
        anchor_operator=anchor["operator"],
        anchor_root_der_sha256=anchor["root_der_sha256"],
        openssl_ts_verify="OK",
        openssl_signer_verify="OK",
    )


def submit_query(endpoint, query_bytes, timeout=30):
    req = urllib.request.Request(
        endpoint, data=query_bytes, method="POST",
        headers={
            "Content-Type": "application/timestamp-query",
            "Accept": "application/timestamp-reply",
            "User-Agent": "ForecastEdge-ATS35-TSA/1.0",
        })
    started = datetime.now(timezone.utc)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(MAX_RESPONSE_BYTES + 1)
            status = r.status
            headers = dict(r.headers.items())
            final_url = r.geturl()
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_RESPONSE_BYTES + 1)
        status = exc.code
        headers = dict(exc.headers.items()) if exc.headers else {}
        final_url = endpoint
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return dict(
            ok=False, status=0, body=b"", error=type(exc).__name__ + ": " + str(exc),
            requested_at_utc=zulu(started), retrieved_at_utc=zulu(datetime.now(timezone.utc)),
            final_url=endpoint, headers={},
        )
    finished = datetime.now(timezone.utc)
    if len(body) > MAX_RESPONSE_BYTES:
        return dict(ok=False, status=status, body=b"", error="reply exceeds size limit",
                    requested_at_utc=zulu(started), retrieved_at_utc=zulu(finished),
                    final_url=final_url, headers=headers)
    return dict(
        ok=bool(200 <= int(status) < 300), status=int(status), body=body,
        error=None, requested_at_utc=zulu(started), retrieved_at_utc=zulu(finished),
        final_url=final_url, headers=headers,
    )


def make_receipt(authority_id, query_bytes, reply_bytes, metadata,
                 requested_at_utc, retrieved_at_utc, binding_sha256, purpose,
                 http_status=200, endpoint=None, final_url=None):
    anchor_meta = {k: metadata.get(k) for k in (
        "operator", "transport_https", "policy_oid", "hash_algorithm",
        "message_imprint_sha256", "serial", "gen_time_utc", "nonce", "tsa_name",
        "signer_subject", "signer_cert_der_sha256", "anchor_id", "anchor_operator",
        "anchor_root_der_sha256", "openssl_ts_verify", "openssl_signer_verify")}
    rec = dict(
        version="ats35-tsa-receipt-1.0",
        scheme=TSA_SCHEME,
        authority_id=authority_id,
        endpoint=endpoint or anchor_meta["endpoint"],
        purpose=purpose,
        binding_sha256=binding_sha256,
        query_sha256=sha256_bytes(query_bytes),
        response_sha256=sha256_bytes(reply_bytes),
        query_b64=base64.b64encode(query_bytes).decode("ascii"),
        response_b64=base64.b64encode(reply_bytes).decode("ascii"),
        http_status=int(http_status),
        requested_at_utc=zulu(parse_utc(requested_at_utc)),
        retrieved_at_utc=zulu(parse_utc(retrieved_at_utc)),
        submission_final_url=final_url or endpoint or anchor_meta["endpoint"],
        **anchor_meta,
    )
    rec["receipt_sha256"] = sha256_bytes(canonical_json(rec))
    return rec


def issue_receipt(authority_id, binding_sha256, not_before_utc, cutoff_utc,
                  anchors, purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                  timeout=30, endpoints=None):
    """Make, submit and verify one real RFC3161 receipt."""
    if authority_id not in anchors:
        raise TSAError("timestamp authority is not pinned: " + str(authority_id))
    anchor = anchors[authority_id]
    endpoint = (endpoints or {}).get(authority_id, anchor["endpoint"])
    query_bytes, _ = build_query(binding_sha256)
    resp = submit_query(endpoint, query_bytes, timeout=timeout)
    if not resp["ok"] or not resp["body"]:
        raise TSAError("timestamp submission failed for " + authority_id + ": " +
                       str(resp.get("error") or ("HTTP " + str(resp.get("status")))))
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    metadata = verify_reply(
        authority_id, query_bytes, resp["body"], binding_sha256,
        not_before_utc, cutoff_utc, anchors, now_utc=now, enforce_time=True)
    return make_receipt(
        authority_id, query_bytes, resp["body"], metadata,
        resp["requested_at_utc"], resp["retrieved_at_utc"], binding_sha256,
        purpose, http_status=resp["status"], endpoint=endpoint,
        final_url=resp.get("final_url"))


def verify_receipt(receipt, expected_binding_sha256, not_before_utc, cutoff_utc,
                   anchors, now_utc=None, purpose=None):
    """Verify one stored receipt from raw bytes. Fail closed on any change."""
    if not isinstance(receipt, dict):
        raise TSAVerificationError("receipt must be a dict")
    for key in ("version", "scheme", "authority_id", "operator", "endpoint",
                "purpose", "binding_sha256", "query_sha256", "response_sha256",
                "query_b64", "response_b64", "gen_time_utc", "anchor_id",
                "anchor_operator", "anchor_root_der_sha256", "receipt_sha256"):
        if key not in receipt:
            raise TSAVerificationError("receipt missing " + key)
    if receipt["version"] != "ats35-tsa-receipt-1.0":
        raise TSAVerificationError("invalid receipt version")
    if receipt["scheme"] != TSA_SCHEME:
        raise TSAVerificationError("receipt is not an RFC3161 timestamp")
    body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    if receipt["receipt_sha256"] != sha256_bytes(canonical_json(body)):
        raise TSAVerificationError("receipt record hash mismatch")
    if receipt["purpose"] not in (
            "PROSPECTIVE_PREDICTION_LOCK", "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"):
        raise TSAVerificationError("unknown receipt purpose")
    if purpose is not None and receipt["purpose"] != purpose:
        raise TSAVerificationError("receipt purpose mismatch")
    if receipt["binding_sha256"] != expected_binding_sha256:
        raise TSAVerificationError("receipt binding digest mismatch")
    aid = receipt["authority_id"]
    if aid not in anchors:
        raise TSAVerificationError("receipt authority is not pinned: " + str(aid))
    if receipt.get("anchor_id") != aid:
        raise TSAVerificationError("receipt anchor id mismatch")
    anchor = anchors[aid]
    if receipt["operator"] != anchor["operator"] or receipt.get("anchor_operator") != anchor["operator"]:
        raise TSAVerificationError("receipt operator mismatch")
    if receipt["anchor_root_der_sha256"] != anchor["root_der_sha256"]:
        raise TSAVerificationError("receipt pinned root fingerprint mismatch")
    if receipt["endpoint"] != anchor["endpoint"]:
        raise TSAVerificationError("receipt endpoint mismatch")
    try:
        query_bytes = base64.b64decode(receipt["query_b64"], validate=True)
        reply_bytes = base64.b64decode(receipt["response_b64"], validate=True)
    except (ValueError, TypeError):
        raise TSAVerificationError("receipt base64 is invalid")
    if sha256_bytes(query_bytes) != receipt["query_sha256"]:
        raise TSAVerificationError("receipt query hash mismatch")
    if sha256_bytes(reply_bytes) != receipt["response_sha256"]:
        raise TSAVerificationError("receipt response hash mismatch")
    try:
        requested = parse_utc(receipt["requested_at_utc"])
        retrieved = parse_utc(receipt["retrieved_at_utc"])
        cutoff = parse_utc(cutoff_utc)
    except (KeyError, ValueError) as exc:
        raise TSAVerificationError("receipt timing metadata invalid: " + str(exc))
    if requested > retrieved:
        raise TSATimeError("timestamp receipt retrieved before request")
    if requested >= cutoff:
        raise TSATimeError("timestamp request at or after cutoff")
    if retrieved >= cutoff:
        raise TSATimeError("timestamp receipt retrieved at or after cutoff")
    meta = verify_reply(aid, query_bytes, reply_bytes, expected_binding_sha256,
                        not_before_utc, cutoff_utc, anchors, now_utc=now_utc)
    for key, value in meta.items():
        if key in receipt and receipt[key] != value:
            raise TSAVerificationError("receipt metadata mismatch: " + key)
    return meta


def verify_custody(receipts, expected_binding_sha256, not_before_utc, cutoff_utc,
                   anchors, now_utc=None, purpose="PROSPECTIVE_PREDICTION_LOCK",
                   require_authorities=MIN_TSA_AUTHORITIES,
                   require_operators=MIN_TSA_OPERATORS):
    """Require independent verified receipts from distinct TSA operators.

    Returns a custody summary. It explicitly distinguishes independent
    timestamp proof from independent human evidence review.
    """
    if not isinstance(receipts, list) or not receipts:
        raise TSAVerificationError("timestamp receipts missing")
    verified = []
    authorities = []
    operators = []
    response_hashes = set()
    for rec in receipts:
        meta = verify_receipt(rec, expected_binding_sha256, not_before_utc,
                              cutoff_utc, anchors, now_utc=now_utc, purpose=purpose)
        aid = rec["authority_id"]
        if aid in authorities:
            raise TSADuplicateError("duplicate timestamp authority receipt: " + aid)
        if rec["response_sha256"] in response_hashes:
            raise TSADuplicateError("duplicate timestamp response bytes")
        response_hashes.add(rec["response_sha256"])
        authorities.append(aid)
        if meta["operator"] in operators:
            raise TSADuplicateError("timestamp receipts must come from distinct operators: " +
                                    meta["operator"])
        operators.append(meta["operator"])
        verified.append(dict(
            authority_id=aid, operator=meta["operator"], endpoint=rec["endpoint"],
            gen_time_utc=meta["gen_time_utc"], serial=meta["serial"],
            response_sha256=rec["response_sha256"],
            signer_cert_der_sha256=meta["signer_cert_der_sha256"],
            anchor_root_der_sha256=meta["anchor_root_der_sha256"],
        ))
    if len(verified) < require_authorities:
        raise TSAVerificationError(
            f"need at least {require_authorities} independent timestamp authorities; got {len(verified)}")
    if len(set(operators)) < require_operators:
        raise TSAVerificationError(
            f"need at least {require_operators} distinct timestamp operators; got {len(set(operators))}")
    return dict(
        version="ats35-timestamp-custody-1.0",
        verified=True,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        distinct_authorities=len(set(authorities)),
        distinct_operators=len(set(operators)),
        receipt_count=len(verified),
        binding_sha256=expected_binding_sha256,
        cutoff_utc=zulu(parse_utc(cutoff_utc)),
        not_before_utc=zulu(parse_utc(not_before_utc)),
        receipts=verified,
        note=("Independent RFC3161 timestamp proof only. It does not prove "
              "independent human review of evidence quality or source accuracy."),
    )
