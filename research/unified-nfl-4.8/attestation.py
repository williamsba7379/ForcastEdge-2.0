#!/usr/bin/env python3
"""Verifiable source attestations and input binding for Unified NFL Research 4.8.

Research only. NO BET. The caller cannot create a trusted attestation from a
boolean metadata flag. A verifier signs one canonical message per evidence
input with a pinned attestation key. The message binds the job, input key,
kind, URL, digest, byte length, publisher, source id and the complete
prediction-input digest. PostgreSQL verifies the same message and signature
with the key stored only in a locked table.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from archive_base import ArchiveError, sha256_bytes, sha256_text

VERSION = "bfo_research48.attestation.v1"
DEFAULT_KEY_ID = "research48-verifier-v1"


def input_keys_sha256(keys: Iterable[str]) -> str:
    ordered = sorted(str(k) for k in keys)
    return sha256_text("\n".join(ordered))


def evidence_set_sha256(inputs: Sequence[Mapping[str, Any]]) -> str:
    ordered = sorted(inputs, key=lambda row: str(row["evidence_key"]))
    lines = [
        "|".join([
            str(row["evidence_key"]),
            str(row["sha256"]),
            str(int(row["bytes"])),
            str(row.get("source_id", "")),
        ])
        for row in ordered
    ]
    return sha256_text("\n".join(lines))


def prediction_input_sha256(snapshots_sha256: str, input_keys_sha: str,
                            evidence_set_sha: str) -> str:
    return sha256_text(f"{snapshots_sha256}|{input_keys_sha}|{evidence_set_sha}")


def attestation_message(*, job_id: str, evidence_key: str, kind: str, url: str,
                        sha256: str, size_bytes: int, source_id: str,
                        publisher: str, prediction_input_sha256_value: str) -> str:
    return "|".join([
        VERSION,
        str(job_id),
        str(evidence_key),
        str(kind),
        str(url),
        str(sha256),
        str(int(size_bytes)),
        str(source_id),
        str(publisher),
        str(prediction_input_sha256_value),
    ])


class SourceAttestor:
    """Independent verifier/attestor signing inputs with a pinned key.

    Production uses an external verifier service or a key available only to the
    verifier and locked in the database. Local tests use a test key.
    """

    def __init__(self, key: str, key_id: str = DEFAULT_KEY_ID):
        if not isinstance(key, str) or len(key) < 32:
            raise ArchiveError("ATTESTATION_KEY_INVALID", "attestation key must have at least 32 characters")
        self._key = key
        self.key_id = key_id

    def sign(self, *, job_id: str, evidence_key: str, kind: str, url: str,
             sha256: str, size_bytes: int, source_id: str, publisher: str,
             prediction_input_sha256_value: str) -> Dict[str, Any]:
        message = attestation_message(
            job_id=job_id, evidence_key=evidence_key, kind=kind, url=url,
            sha256=sha256, size_bytes=size_bytes, source_id=source_id,
            publisher=publisher, prediction_input_sha256_value=prediction_input_sha256_value,
        )
        signature = hmac.new(
            self._key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return {
            "version": VERSION,
            "key_id": self.key_id,
            "message": message,
            "signature": signature,
            "job_id": str(job_id),
            "evidence_key": str(evidence_key),
            "kind": str(kind),
            "url": str(url),
            "sha256": str(sha256),
            "bytes": int(size_bytes),
            "source_id": str(source_id),
            "publisher": str(publisher),
            "prediction_input_sha256": str(prediction_input_sha256_value),
        }


def verify_attestation(attestation: Any, key: str, *, job_id: str, evidence_key: str,
                       kind: str, url: str, sha256: str, size_bytes: int,
                       source_id: str, publisher: str,
                       prediction_input_sha256_value: str) -> Dict[str, Any]:
    if not isinstance(attestation, dict):
        raise ArchiveError("ATTESTATION_MISSING", "signed attestation object required")
    expected = attestation_message(
        job_id=job_id, evidence_key=evidence_key, kind=kind, url=url,
        sha256=sha256, size_bytes=size_bytes, source_id=source_id,
        publisher=publisher, prediction_input_sha256_value=prediction_input_sha256_value,
    )
    if attestation.get("version") != VERSION or attestation.get("message") != expected:
        raise ArchiveError("ATTESTATION_MISMATCH", "attestation message does not match evidence binding")
    signature = attestation.get("signature")
    expected_sig = hmac.new(
        key.encode("utf-8"), expected.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, expected_sig):
        raise ArchiveError("ATTESTATION_SIGNATURE_INVALID", "attestation signature does not match pinned key")
    for field in ("job_id", "evidence_key", "kind", "url", "sha256", "source_id",
                  "publisher", "prediction_input_sha256"):
        if str(attestation.get(field)) != str({
            "job_id": job_id, "evidence_key": evidence_key, "kind": kind, "url": url,
            "sha256": sha256, "source_id": source_id, "publisher": publisher,
            "prediction_input_sha256": prediction_input_sha256_value,
        }[field]):
            raise ArchiveError("ATTESTATION_MISMATCH", f"attestation field {field} differs")
    if int(attestation.get("bytes", -1)) != int(size_bytes):
        raise ArchiveError("ATTESTATION_MISMATCH", "attestation bytes differs")
    return dict(attestation)


def verify_content_digest(*, raw_text: Any, content_bytes: Any, sha256: str, size_bytes: int) -> bytes:
    """Verify actual content; return the exact bytes. Flags are never trusted."""
    if raw_text is not None:
        if not isinstance(raw_text, str):
            raise ArchiveError("SOURCE_CONTENT_INVALID", "raw_text must be a string")
        data = raw_text.encode("utf-8")
        if content_bytes is not None and bytes(content_bytes) != data:
            raise ArchiveError("SOURCE_BYTES_CONFLICT", "content bytes differ from raw_text")
    elif content_bytes is not None:
        if not isinstance(content_bytes, (bytes, bytearray)):
            raise ArchiveError("SOURCE_CONTENT_INVALID", "content_bytes must be bytes")
        data = bytes(content_bytes)
    else:
        raise ArchiveError("SOURCE_CONTENT_REQUIRED", "raw_text or content_bytes required")
    if size_bytes <= 0 or len(data) != int(size_bytes):
        raise ArchiveError("SOURCE_LENGTH_MISMATCH", "declared bytes do not match actual content")
    if sha256_bytes(data) != sha256:
        raise ArchiveError("SOURCE_DIGEST_MISMATCH", "declared sha256 does not match actual content")
    return data


def input_manifest_rows(inputs: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "evidence_key": str(row["evidence_key"]),
            "sha256": str(row["sha256"]),
            "bytes": int(row["bytes"]),
            "source_id": str(row.get("source_id", "")),
        }
        for row in sorted(inputs, key=lambda r: str(r["evidence_key"]))
    ]
