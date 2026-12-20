"""OpenTimestamps calendar submission and strict pending-proof classification.

A calendar response is a pending proof. It is not a completed independent
timestamp certification. Pending proofs are recorded and explicitly rejected
as completed timestamp proof. No Bitcoin block-header verification is done.
"""
import hashlib
import urllib.error
import urllib.request
from datetime import datetime, timezone

from ats35.protocol import parse_utc, zulu

VERSION = "ats35-ots-1.0"
PENDING_ATTESTATION = bytes.fromhex("83dfe30d2ef90c8e")
BITCOIN_ATTESTATION = bytes.fromhex("0588960d73d71901")
LITECOIN_ATTESTATION = bytes.fromhex("06869d6676e4e0a8")
ETHEREUM_ATTESTATION = bytes.fromhex("30fe808899b5f5ba")
ATTESTATION_NAMES = {
    PENDING_ATTESTATION: "pending_calendar",
    BITCOIN_ATTESTATION: "bitcoin_block_header",
    LITECOIN_ATTESTATION: "litecoin_block_header",
    ETHEREUM_ATTESTATION: "ethereum_block_header",
}
MAX_PROOF_BYTES = 65536
DEFAULT_CALENDARS = (
    ("opentimestamps_a", "https://a.pool.opentimestamps.org/digest"),
    ("opentimestamps_b", "https://b.pool.opentimestamps.org/digest"),
    ("eternitywall", "https://a.pool.eternitywall.com/digest"),
    ("catallaxy", "https://ots.btc.catallaxy.com/digest"),
)


class OTSProofError(ValueError):
    pass


def _read_varint(data, i):
    if i >= len(data):
        raise OTSProofError("truncated OpenTimestamps varint")
    first = data[i]
    i += 1
    if first < 0xFD:
        return first, i
    size = {0xFD: 2, 0xFE: 4, 0xFF: 8}[first]
    if i + size > len(data):
        raise OTSProofError("truncated OpenTimestamps varint value")
    value = int.from_bytes(data[i:i + size], "little")
    i += size
    if value < (1 << (8 * size // 2)):
        raise OTSProofError("non-canonical OpenTimestamps varint")
    return value, i


def _read_varbytes(data, i):
    n, i = _read_varint(data, i)
    if i + n > len(data):
        raise OTSProofError("truncated OpenTimestamps argument")
    return data[i:i + n], i + n


def parse_proof(data):
    """Parse one linear serialized timestamp path. Reject malformed data."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise OTSProofError("empty OpenTimestamps proof")
    if len(data) > MAX_PROOF_BYTES:
        raise OTSProofError("OpenTimestamps proof too large")
    data = bytes(data)
    i = 0
    ops = []
    attestations = []
    while i < len(data):
        tag = data[i]
        i += 1
        if tag in (0xF0, 0xF1):
            arg, i = _read_varbytes(data, i)
            if not arg:
                raise OTSProofError("empty OpenTimestamps operation argument")
            ops.append("append" if tag == 0xF0 else "prepend")
        elif tag == 0x02:
            ops.append("reverse")
        elif tag == 0x03:
            ops.append("hexlify")
        elif tag == 0x08:
            ops.append("sha256")
        elif tag == 0x00:
            if i + 8 > len(data):
                raise OTSProofError("truncated OpenTimestamps attestation tag")
            att_tag = data[i:i + 8]
            i += 8
            payload, i = _read_varbytes(data, i)
            name = ATTESTATION_NAMES.get(att_tag, "unknown")
            if name == "pending_calendar":
                # PendingAttestation payload is a serialized URI: varbytes.
                uri, used = _read_varbytes(payload, 0)
                if used != len(payload):
                    raise OTSProofError("pending calendar URI has trailing bytes")
                try:
                    decoded = uri.decode("utf-8")
                except UnicodeDecodeError:
                    raise OTSProofError("pending calendar URL is not UTF-8")
                if not decoded.startswith(("http://", "https://")):
                    raise OTSProofError("pending calendar record is not a URL")
            else:
                decoded = payload.hex()
            attestations.append(dict(type=name, tag=att_tag.hex(), payload=decoded))
            if i != len(data):
                raise OTSProofError("unsupported trailing/forks in OpenTimestamps proof")
            break
        else:
            raise OTSProofError("unsupported OpenTimestamps operation tag 0x%02x" % tag)
    if not attestations:
        raise OTSProofError("OpenTimestamps proof has no attestation")
    return dict(operations=ops, attestations=attestations)


def classify_proof(data):
    """Classify a proof. Never reports pending or unverified bytes as complete."""
    parsed = parse_proof(data)
    types = [a["type"] for a in parsed["attestations"]]
    has_pending = "pending_calendar" in types
    has_bitcoin = "bitcoin_block_header" in types
    if has_pending and not has_bitcoin:
        status = "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED"
        reason = ("Pending OpenTimestamps calendar receipt only. "
                  "Not completed independent timestamp certification.")
    elif has_bitcoin:
        status = "BITCOIN_ATTESTATION_UNVERIFIED_NOT_ACCEPTED"
        reason = ("Bitcoin attestation present but block-header/merkle validation "
                  "is not implemented. Not accepted as completed timestamp certification.")
    else:
        status = "NOT_CERTIFIED"
        reason = "No pending or Bitcoin attestation found."
    return dict(
        version=VERSION,
        status=status,
        completed_independent_timestamp=False,
        independent_timestamp_certified=False,
        has_pending=has_pending,
        has_bitcoin_attestation=has_bitcoin,
        attestations=parsed["attestations"],
        operations=parsed["operations"],
        reason=reason,
        warning="OpenTimestamps result is not completed independent timestamp certification.",
    )


def submit_calendar(url, digest_bytes, fetcher=None, timeout=30):
    if not isinstance(digest_bytes, (bytes, bytearray)) or len(digest_bytes) != 32:
        raise OTSProofError("OpenTimestamps calendar accepts a 32-byte digest")
    started = datetime.now(timezone.utc)
    if fetcher is not None:
        resp = fetcher(url, bytes(digest_bytes))
        body = resp.get("body", b"")
        if isinstance(body, str):
            body = body.encode()
        status = int(resp.get("status", 200))
        finished = datetime.now(timezone.utc)
        return dict(ok=200 <= status < 300 and bool(body), status=status, body=body,
                    error=resp.get("error"), url=url,
                    requested_at_utc=zulu(started), retrieved_at_utc=zulu(finished))
    req = urllib.request.Request(
        url, data=bytes(digest_bytes), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/vnd.opentimestamps.v1",
                 "User-Agent": "ForecastEdge-ATS35-OTS/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(MAX_PROOF_BYTES + 1)
            status = r.status
    except urllib.error.HTTPError as exc:
        return dict(ok=False, status=exc.code, body=b"",
                    error="HTTPError " + str(exc.code), url=url,
                    requested_at_utc=zulu(started),
                    retrieved_at_utc=zulu(datetime.now(timezone.utc)))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return dict(ok=False, status=0, body=b"",
                    error=type(exc).__name__ + ": " + str(exc), url=url,
                    requested_at_utc=zulu(started),
                    retrieved_at_utc=zulu(datetime.now(timezone.utc)))
    finished = datetime.now(timezone.utc)
    if len(body) > MAX_PROOF_BYTES:
        return dict(ok=False, status=status, body=b"", error="proof exceeds size limit",
                    url=url, requested_at_utc=zulu(started), retrieved_at_utc=zulu(finished))
    return dict(ok=200 <= int(status) < 300 and bool(body), status=int(status), body=body,
                error=None, url=url, requested_at_utc=zulu(started),
                retrieved_at_utc=zulu(finished))


def submit_to_calendars(digest_bytes, calendars=DEFAULT_CALENDARS, fetcher=None,
                        timeout=30):
    results = []
    for name, url in calendars:
        resp = submit_calendar(url, digest_bytes, fetcher=fetcher, timeout=timeout)
        rec = dict(
            calendar=name, url=url, http_status=resp["status"],
            requested_at_utc=resp["requested_at_utc"],
            retrieved_at_utc=resp["retrieved_at_utc"],
            proof_bytes=len(resp.get("body") or b""),
            proof_sha256=(hashlib.sha256(resp["body"]).hexdigest() if resp.get("body") else None),
            submitted=bool(resp["ok"]),
            error=resp.get("error"),
        )
        if resp.get("body"):
            import base64
            rec["proof_b64"] = base64.b64encode(resp["body"]).decode("ascii")
            try:
                rec["classification"] = classify_proof(resp["body"])
            except OTSProofError as exc:
                rec["classification"] = dict(
                    status="INVALID_PROOF", completed_independent_timestamp=False,
                    reason=str(exc))
        else:
            rec["classification"] = dict(
                status="NO_PROOF", completed_independent_timestamp=False,
                reason="No calendar proof returned.")
        results.append(rec)
    return results
