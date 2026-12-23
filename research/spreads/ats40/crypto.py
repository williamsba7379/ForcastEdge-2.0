"""Actual RFC 3161 cryptographic receipt verification bound to ATS 4.0 gates.

A Boolean claim or stored openssl flag is never accepted as timestamp proof.
Each receipt token is verified with OpenSSL against a pinned root, and its
message imprint, nonce, genTime, signer chain and certificate EKU are checked
against the exact publication binding digest.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

from ats38 import hardening as h38
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class CryptoReceiptError(ValueError):
    """Raised when actual receipt verification fails closed."""


def _require(condition, message):
    if not condition:
        raise CryptoReceiptError(str(message))


def _hex64(value):
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def _openssl(args):
    proc = subprocess.run(["openssl"] + args, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    return proc


def _anchor_map(anchors):
    if isinstance(anchors, dict):
        return anchors
    if isinstance(anchors, (list, tuple)):
        out = {}
        for item in anchors:
            _require(isinstance(item, dict) and item.get("authority_id"),
                     "anchor entry missing authority_id")
            aid = item["authority_id"]
            _require(aid not in out, "duplicate pinned anchor: " + str(aid))
            out[aid] = item
        return out
    raise CryptoReceiptError("anchors must be a mapping or list")


def _pem_path_for_anchor(aid, anchor, work_dir, supplied_path=None):
    """Return a PEM path whose certificate DER hash equals the pinned root."""
    _require(isinstance(anchor, dict), "anchor missing for " + str(aid))
    pinned = anchor.get("root_der_sha256")
    _require(_hex64(pinned), "anchor root_der_sha256 invalid for " + str(aid))
    src = supplied_path or anchor.get("ca_path")
    _require(src is not None, "pinned root file path missing for " + str(aid))
    src = Path(src)
    _require(src.is_file(), "pinned root file missing for " + str(aid) + ": " + str(src))
    raw = src.read_bytes()
    _require(raw, "pinned root file empty for " + str(aid))
    if b"-----BEGIN CERTIFICATE-----" in raw:
        # Keep only the first certificate so the pinned root cannot be widened
        # with extra trust anchors from the same file.
        blocks = re.findall(
            rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", raw, re.S)
        _require(blocks, "pinned root PEM has no certificate for " + str(aid))
        pem_path = Path(work_dir) / (str(aid) + "_root.pem")
        pem_path.write_bytes(blocks[0] + b"\n")
    else:
        pem_path = Path(work_dir) / (str(aid) + "_root.pem")
        proc = _openssl(["x509", "-inform", "DER", "-in", str(src),
                         "-outform", "PEM", "-out", str(pem_path)])
        _require(proc.returncode == 0, "cannot convert pinned root to PEM for " + str(aid))
    der = _openssl(["x509", "-in", str(pem_path), "-outform", "DER"])
    _require(der.returncode == 0 and der.stdout,
             "pinned root is not a valid certificate for " + str(aid))
    got = hashlib.sha256(der.stdout).hexdigest()
    _require(got == pinned,
             "pinned root DER hash mismatch for " + str(aid) + ": " + got)
    return str(pem_path)


def verify_receipt_cryptographic(receipt, expected_binding_sha256,
                                 expected_purpose, anchors, root_pems=None,
                                 locked_at_utc=None, cutoff_utc=None,
                                 receipt_dir=None, work_dir=None):
    """Strictly verify one receipt record and its raw RFC 3161 token."""
    _require(_hex64(expected_binding_sha256),
             "expected binding SHA-256 invalid for receipt verification")
    _require(isinstance(expected_purpose, str) and expected_purpose,
             "expected receipt purpose is required")
    _require(isinstance(receipt, dict), "receipt must be an object")
    amap = _anchor_map(anchors)
    aid = receipt.get("authority_id")
    _require(isinstance(aid, str) and aid in amap,
             "receipt authority is not pinned: " + str(aid))
    anchor = amap[aid]
    try:
        validate_utc_fields(receipt, "receipt")
        for key in ("requested_at_utc", "retrieved_at_utc", "gen_time_utc"):
            _require(isinstance(receipt.get(key), str),
                     "receipt missing timestamp field: " + key)
            parse_utc(receipt[key])
        requested = parse_utc(receipt["requested_at_utc"])
        retrieved = parse_utc(receipt["retrieved_at_utc"])
        gen_time = parse_utc(receipt["gen_time_utc"])
        if locked_at_utc is None or cutoff_utc is None:
            raise CryptoReceiptError(
                "locked_at_utc and cutoff_utc are required for receipt verification")
        locked = parse_utc(locked_at_utc)
        cutoff = parse_utc(cutoff_utc)
    except TimestampError as exc:
        raise CryptoReceiptError("receipt timestamp rejected: " + str(exc)) from exc
    _require(locked < cutoff, "receipt lock time must be before cutoff")
    _require(requested <= retrieved, "receipt retrieved before requested")
    _require(requested < cutoff and retrieved < cutoff,
             "receipt request/retrieval at or after cutoff")
    _require(gen_time < cutoff, "receipt genTime at or after cutoff")
    _require(gen_time >= locked, "receipt genTime before lock time")
    _require(gen_time <= retrieved, "receipt genTime after retrieval")

    created_td = None
    try:
        if work_dir is None:
            created_td = tempfile.TemporaryDirectory(prefix="ats40_receipt_roots_")
            work_dir = created_td.name
        supplied = (root_pems or {}).get(aid)
        pem = _pem_path_for_anchor(aid, anchor, work_dir, supplied_path=supplied)
        # Strict verification first rejected naive times; h38 re-parses canonical
        # strings here and performs full OpenSSL token, imprint and EKU checks.
        meta = h38.verify_receipt_record(
            receipt, expected_binding_sha256, expected_purpose, amap,
            root_pems={aid: pem}, locked_at_utc=zulu(locked),
            cutoff_utc=zulu(cutoff), verify_openssl=True,
            receipt_dir=receipt_dir)
    except CryptoReceiptError:
        raise
    except Exception as exc:
        raise CryptoReceiptError("cryptographic receipt verification failed: " +
                                 str(exc)) from exc
    finally:
        if created_td is not None:
            created_td.cleanup()
    _require(meta.get("operator") == anchor.get("operator"),
             "verified receipt operator differs from pinned anchor for " + str(aid))
    _require(meta.get("endpoint") == anchor.get("endpoint"),
             "verified receipt endpoint differs from pinned anchor for " + str(aid))
    _require(meta.get("anchor_root_der_sha256") == anchor.get("root_der_sha256"),
             "verified receipt root differs from pinned anchor for " + str(aid))
    _require(meta.get("gen_time_utc") == receipt.get("gen_time_utc"),
             "verified genTime differs from receipt record")
    _require(meta.get("message_imprint_sha256", expected_binding_sha256) ==
             expected_binding_sha256,
             "verified message imprint differs from binding")
    return {
        "authority_id": aid,
        "operator": meta.get("operator"),
        "endpoint": meta.get("endpoint"),
        "gen_time_utc": meta.get("gen_time_utc"),
        "serial": meta.get("serial"),
        "response_sha256": meta.get("response_sha256"),
        "signer_cert_der_sha256": meta.get("signer_cert_der_sha256"),
        "anchor_root_der_sha256": meta.get("anchor_root_der_sha256"),
        "message_imprint_sha256": expected_binding_sha256,
        "openssl_verified": True,
    }


def verify_receipt_set(receipts, expected_binding_sha256, expected_purpose,
                       anchors, *, locked_at_utc, cutoff_utc, root_pems=None,
                       receipt_dir_base=None, min_authorities=2,
                       min_operators=2):
    """Verify >=2 independent RFC 3161 receipts from distinct operators."""
    _require(isinstance(receipts, list) and receipts,
             "actual timestamp receipts are required; boolean proof is insufficient")
    _require(_hex64(expected_binding_sha256),
             "binding SHA-256 required for cryptographic receipt verification")
    _require(isinstance(expected_purpose, str) and expected_purpose,
             "receipt purpose required")
    amap = _anchor_map(anchors)
    _require(isinstance(amap, dict) and amap, "pinned anchors are required")
    locked = parse_utc(locked_at_utc)
    cutoff = parse_utc(cutoff_utc)
    _require(locked < cutoff, "receipt lock time must be before cutoff")
    authorities, operators, responses = set(), set(), set()
    verified = []
    with tempfile.TemporaryDirectory(prefix="ats40_receipt_set_") as td:
        for idx, rec in enumerate(receipts):
            _require(isinstance(rec, dict), "receipt must be an object")
            aid = rec.get("authority_id")
            _require(aid not in authorities,
                     "duplicate timestamp authority receipt: " + str(aid))
            _require(rec.get("response_sha256") not in responses,
                     "duplicate timestamp response bytes")
            receipt_dir = None
            if receipt_dir_base is not None:
                receipt_dir = Path(receipt_dir_base) / f"receipt_{idx}_{aid}"
            meta = verify_receipt_cryptographic(
                rec, expected_binding_sha256, expected_purpose, amap,
                root_pems=root_pems, locked_at_utc=locked, cutoff_utc=cutoff,
                receipt_dir=receipt_dir, work_dir=td)
            operator = meta["operator"]
            _require(isinstance(operator, str) and operator,
                     "receipt operator missing")
            _require(operator not in operators,
                     "timestamp receipts must come from distinct operators: " + operator)
            authorities.add(aid)
            operators.add(operator)
            responses.add(meta["response_sha256"])
            verified.append(meta)
    _require(len(authorities) >= min_authorities,
             f"need at least {min_authorities} independent timestamp authorities; got {len(authorities)}")
    _require(len(operators) >= min_operators,
             f"need at least {min_operators} distinct timestamp operators; got {len(operators)}")
    return {
        "version": "ats40-cryptographic-receipt-verification-1.0",
        "verified": True,
        "cryptographic": True,
        "openssl_rfc3161_verified": True,
        "boolean_only_rejected": True,
        "binding_sha256": expected_binding_sha256,
        "purpose": expected_purpose,
        "locked_at_utc": zulu(locked),
        "cutoff_utc": zulu(cutoff),
        "distinct_authorities": len(authorities),
        "distinct_operators": len(operators),
        "receipt_count": len(verified),
        "receipts": verified,
        "note": ("Each RFC3161 token was verified with OpenSSL against a pinned "
                 "root and bound to the exact publication binding digest. This "
                 "proves independent timestamping only, not human review."),
    }


def verify_timestamp_bundle(bundle, expected_binding_sha256, expected_purpose,
                            anchors, *, locked_at_utc, cutoff_utc,
                            root_pems=None, receipt_dir_base=None):
    """Verify a stored timestamp bundle, including strict times and receipts."""
    _require(isinstance(bundle, dict), "timestamp bundle must be an object")
    try:
        validate_utc_fields(bundle, "timestamp_bundle")
    except TimestampError as exc:
        raise CryptoReceiptError("timestamp bundle timestamp rejected: " + str(exc)) from exc
    _require(bundle.get("independent_timestamp_proof") is True,
             "timestamp bundle must explicitly claim independent_timestamp_proof=true")
    _require(bundle.get("binding_sha256") == expected_binding_sha256,
             "timestamp bundle binding digest mismatch")
    return verify_receipt_set(
        bundle.get("receipts"), expected_binding_sha256, expected_purpose,
        anchors, locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc,
        root_pems=root_pems, receipt_dir_base=receipt_dir_base)
