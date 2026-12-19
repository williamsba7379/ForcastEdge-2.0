#!/usr/bin/env python3
"""Verifiable canonical bindings and attestations for Unified NFL Research 4.8.

Research only. NO BET. The signing key belongs to a separate intake signer.
The publication worker must not read it. Every signed message is an
unambiguous length-prefixed canonical encoding. Prediction cards bind the exact
canonical prediction document, its complete slate, the engine revision and the
approved source manifest.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from archive_base import ArchiveError, canonical_json, sha256_bytes, sha256_text

VERSION = "bfo_research48.attestation.v1"
VERSION_V2 = "bfo_research48.attestation.v2"
DOCUMENT_ATTESTATION_VERSION = "bfo_research48.document_attestation.v1"
DOCUMENT_HASH_VERSION = "bfo_research48.document.v1"
SLATE_HASH_VERSION = "bfo_research48.slate.v1"
PREDICTION_INPUT_VERSION = "bfo_research48.prediction_input.v2"
BINDING_VERSION = "bfo_research48.binding.v2"
DEFAULT_KEY_ID = "research48-verifier-v1"

SIGNER_KEY_ENV = "RESEARCH48_SIGNER_KEY"
SIGNER_KEY_FILE_ENV = "RESEARCH48_SIGNER_KEY_FILE"
SIGNER_KEY_ID_ENV = "RESEARCH48_SIGNER_KEY_ID"
INTAKE_KEY_ENV = "RESEARCH45_INTAKE_KEY"
FORBIDDEN_PUBLICATION_ENV = (
    "RESEARCH48_ATTESTATION_KEY",
    "RESEARCH48_ATTESTATION_KEY_FILE",
    SIGNER_KEY_ENV,
    SIGNER_KEY_FILE_ENV,
    "RESEARCH45_ENQUEUER_KEY",
    INTAKE_KEY_ENV,
    "RESEARCH48_SIGNER_WAKE_HMAC",
)

_GAME_ID_SEASON_RE = re.compile(r"^(\d{4})_\d{1,2}_[A-Za-z0-9]+_[A-Za-z0-9]+$")


def canonical_fields_message(version: str, fields: Mapping[str, Any]) -> str:
    """Length-prefixed canonical message; values cannot shift field boundaries."""
    lines = [str(version)]
    for key in sorted(fields):
        value = str(fields[key])
        lines.append(f"{key}:{len(value.encode('utf-8'))}:{value}")
    return "\n".join(lines)


def document_canonical_text(document: Mapping[str, Any]) -> str:
    if not isinstance(document, Mapping):
        raise ArchiveError("DOCUMENT_INVALID", "prediction document must be an object")
    try:
        return canonical_json(dict(document))
    except Exception:
        raise ArchiveError("DOCUMENT_INVALID", "prediction document is not finite JSON") from None


def document_sha256(document: Mapping[str, Any]) -> str:
    """Versioned hash over the exact canonical JSON text, independent of file pretty-printing."""
    return sha256_text(DOCUMENT_HASH_VERSION + "\n" + document_canonical_text(document))


def slate_game_ids(document: Mapping[str, Any]) -> List[str]:
    if not isinstance(document, Mapping) or not isinstance(document.get("games"), list) or not document["games"]:
        raise ArchiveError("SLATE_INVALID", "prediction document games list required")
    ids: List[str] = []
    for game in document["games"]:
        if not isinstance(game, Mapping):
            raise ArchiveError("SLATE_INVALID", "each game entry must be an object")
        gid = game.get("game_id")
        if not isinstance(gid, str) or not gid or any(ch in gid for ch in "\r\n"):
            raise ArchiveError("SLATE_INVALID", "each game needs a single-line game_id")
        ids.append(gid)
    if len(ids) != len(set(ids)):
        raise ArchiveError("SLATE_DUPLICATE_GAME", "prediction document contains duplicate games")
    return sorted(ids)


def slate_sha256(game_ids: Iterable[str]) -> str:
    ordered = sorted(str(gid) for gid in game_ids)
    if not ordered or any(not gid or "\n" in gid or "\r" in gid for gid in ordered):
        raise ArchiveError("SLATE_INVALID", "slate game ids invalid")
    if len(ordered) != len(set(ordered)):
        raise ArchiveError("SLATE_DUPLICATE_GAME", "duplicate slate game id")
    return sha256_text(SLATE_HASH_VERSION + "\n" + "\n".join(ordered))


def document_binding(document: Mapping[str, Any], job: Mapping[str, Any],
                     spec: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Validate exact full-slate coverage and return canonical binding values."""
    doc_text = document_canonical_text(document)
    doc_sha = document_sha256(document)
    ids = slate_game_ids(document)
    slate_sha = slate_sha256(ids)
    spec = spec if isinstance(spec, Mapping) else (job.get("spec") if isinstance(job.get("spec"), Mapping) else {})
    try:
        job_season = int(job.get("season"))
        job_week = int(job.get("week"))
    except (TypeError, ValueError):
        raise ArchiveError("SLATE_SEASON_MISMATCH", "job season and week are required") from None
    if job_season < 2000 or job_season > 2100:
        raise ArchiveError("SLATE_SEASON_MISMATCH", "job season out of range")
    if spec.get("season") is not None:
        try:
            spec_season = int(spec.get("season"))
        except (TypeError, ValueError):
            raise ArchiveError("SLATE_SEASON_MISMATCH", "job spec season invalid") from None
        if spec_season != job_season:
            raise ArchiveError("SLATE_SEASON_MISMATCH", "job spec season differs from job")
    if spec.get("week") is not None:
        try:
            spec_week = int(spec.get("week"))
        except (TypeError, ValueError):
            raise ArchiveError("SLATE_WEEK_MISMATCH", "job spec week invalid") from None
        if spec_week != job_week:
            raise ArchiveError("SLATE_WEEK_MISMATCH", "job spec week differs from job")
    slate = spec.get("slate") if isinstance(spec, Mapping) else None
    if not isinstance(slate, list) or not slate:
        raise ArchiveError("SLATE_INVALID", "job spec slate required for full-slate coverage")
    job_ids: List[str] = []
    kicks: Dict[str, str] = {}
    for entry in slate:
        if not isinstance(entry, Mapping):
            raise ArchiveError("SLATE_INVALID", "job spec slate entry must be an object")
        gid = entry.get("game_id")
        if not isinstance(gid, str) or not gid:
            raise ArchiveError("SLATE_INVALID", "job spec slate game_id missing")
        job_ids.append(gid)
        if entry.get("season") is not None:
            try:
                entry_season = int(entry.get("season"))
            except (TypeError, ValueError):
                raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: spec slate season invalid") from None
            if entry_season != job_season:
                raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: spec slate season differs from job")
        if entry.get("kickoff"):
            kicks[gid] = str(entry["kickoff"])
    if len(job_ids) != len(set(job_ids)):
        raise ArchiveError("SLATE_DUPLICATE_GAME", "job spec slate contains duplicates")
    if sorted(job_ids) != ids:
        missing = sorted(set(job_ids) - set(ids))
        extra = sorted(set(ids) - set(job_ids))
        raise ArchiveError(
            "SLATE_COVERAGE_MISMATCH",
            f"document slate differs from job slate; missing={missing[:5]} extra={extra[:5]}",
        )
    games = document.get("games") if isinstance(document, Mapping) else []
    for game in games:
        gid = str(game.get("game_id"))
        if gid in kicks:
            date = game.get("date")
            if date is not None and str(date) != kicks[gid]:
                # Normalise equivalent UTC timestamps.
                from archive_base import iso_us, parse_utc
                try:
                    if iso_us(parse_utc(date)) != iso_us(parse_utc(kicks[gid])):
                        raise ArchiveError("SLATE_KICKOFF_MISMATCH", f"{gid}: kickoff differs from job slate")
                except ArchiveError:
                    raise
                except Exception:
                    raise ArchiveError("SLATE_KICKOFF_MISMATCH", f"{gid}: invalid kickoff") from None
        try:
            game_season = int(game.get("season"))
        except (TypeError, ValueError):
            raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: game season missing or invalid") from None
        if game_season != job_season:
            raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: game season differs from job")
        match = _GAME_ID_SEASON_RE.match(gid)
        if match and int(match.group(1)) != job_season:
            raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: game id season differs from job")
        week = game.get("week")
        if week is not None and int(week) != job_week:
            raise ArchiveError("SLATE_WEEK_MISMATCH", f"{gid}: week differs from job")
    return {
        "version": BINDING_VERSION,
        "document_canonical_text": doc_text,
        "document_sha256": doc_sha,
        "document_hash_version": DOCUMENT_HASH_VERSION,
        "slate_game_ids": ids,
        "slate_count": len(ids),
        "slate_sha256": slate_sha,
    }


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
                            evidence_set_sha: str, *,
                            slate_sha256: Optional[str] = None,
                            engine_revision: Optional[str] = None,
                            source_manifest_sha256: Optional[str] = None) -> str:
    if slate_sha256 is None and engine_revision is None and source_manifest_sha256 is None:
        # Legacy v1 helper retained for older local tests.
        return sha256_text(f"{snapshots_sha256}|{input_keys_sha}|{evidence_set_sha}")
    fields = {
        "document_sha256": str(snapshots_sha256),
        "engine_revision": str(engine_revision or ""),
        "evidence_set_sha256": str(evidence_set_sha),
        "input_keys_sha256": str(input_keys_sha),
        "slate_sha256": str(slate_sha256 or ""),
        "source_manifest_sha256": str(source_manifest_sha256 or ""),
    }
    return sha256_text(canonical_fields_message(PREDICTION_INPUT_VERSION, fields))


def prediction_input_sha256_v2(*, document_sha256_value: str, slate_sha256_value: str,
                               engine_revision: str, source_manifest_sha256: str,
                               input_keys_sha: str, evidence_set_sha: str) -> str:
    return prediction_input_sha256(
        document_sha256_value, input_keys_sha, evidence_set_sha,
        slate_sha256=slate_sha256_value, engine_revision=engine_revision,
        source_manifest_sha256=source_manifest_sha256,
    )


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


def attestation_message_v2(*, job_id: str, evidence_key: str, kind: str, url: str,
                           sha256: str, size_bytes: int, source_id: str,
                           publisher: str, prediction_input_sha256_value: str,
                           document_sha256_value: str, document_hash_version: str,
                           slate_sha256_value: str, engine_revision: str,
                           source_manifest_sha256: str) -> str:
    return canonical_fields_message(VERSION_V2, {
        "job_id": str(job_id),
        "evidence_key": str(evidence_key),
        "kind": str(kind),
        "url": str(url),
        "sha256": str(sha256),
        "bytes": str(int(size_bytes)),
        "source_id": str(source_id),
        "publisher": str(publisher),
        "prediction_input_sha256": str(prediction_input_sha256_value),
        "document_sha256": str(document_sha256_value),
        "document_hash_version": str(document_hash_version),
        "slate_sha256": str(slate_sha256_value),
        "engine_revision": str(engine_revision),
        "source_manifest_sha256": str(source_manifest_sha256),
    })


def document_attestation_message(*, job_id: str, document_sha256_value: str,
                                 document_hash_version: str, slate_sha256_value: str,
                                 game_count: int, freeze_utc: str, deadline_utc: str,
                                 engine_revision: str, source_manifest_sha256: str) -> str:
    return canonical_fields_message(DOCUMENT_ATTESTATION_VERSION, {
        "job_id": str(job_id),
        "document_sha256": str(document_sha256_value),
        "document_hash_version": str(document_hash_version),
        "slate_sha256": str(slate_sha256_value),
        "game_count": str(int(game_count)),
        "freeze_utc": str(freeze_utc),
        "deadline_utc": str(deadline_utc),
        "engine_revision": str(engine_revision),
        "source_manifest_sha256": str(source_manifest_sha256),
    })


def _hmac_hex(key: str, message: str) -> str:
    return hmac.new(key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


class SourceAttestor:
    """Signer-side attestor. Keep its key only in the independent intake process."""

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
        return {
            "version": VERSION,
            "key_id": self.key_id,
            "message": message,
            "signature": _hmac_hex(self._key, message),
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

    def sign_v2(self, *, job_id: str, evidence_key: str, kind: str, url: str,
                sha256: str, size_bytes: int, source_id: str, publisher: str,
                prediction_input_sha256_value: str, document_sha256_value: str,
                document_hash_version: str, slate_sha256_value: str,
                engine_revision: str, source_manifest_sha256: str) -> Dict[str, Any]:
        message = attestation_message_v2(
            job_id=job_id, evidence_key=evidence_key, kind=kind, url=url,
            sha256=sha256, size_bytes=size_bytes, source_id=source_id,
            publisher=publisher, prediction_input_sha256_value=prediction_input_sha256_value,
            document_sha256_value=document_sha256_value,
            document_hash_version=document_hash_version,
            slate_sha256_value=slate_sha256_value, engine_revision=engine_revision,
            source_manifest_sha256=source_manifest_sha256,
        )
        return {
            "version": VERSION_V2,
            "key_id": self.key_id,
            "message": message,
            "signature": _hmac_hex(self._key, message),
            "job_id": str(job_id),
            "evidence_key": str(evidence_key),
            "kind": str(kind),
            "url": str(url),
            "sha256": str(sha256),
            "bytes": int(size_bytes),
            "source_id": str(source_id),
            "publisher": str(publisher),
            "prediction_input_sha256": str(prediction_input_sha256_value),
            "document_sha256": str(document_sha256_value),
            "document_hash_version": str(document_hash_version),
            "slate_sha256": str(slate_sha256_value),
            "engine_revision": str(engine_revision),
            "source_manifest_sha256": str(source_manifest_sha256),
        }

    def sign_document(self, *, job_id: str, document_sha256_value: str,
                      document_hash_version: str, slate_sha256_value: str,
                      game_count: int, freeze_utc: str, deadline_utc: str,
                      engine_revision: str, source_manifest_sha256: str) -> Dict[str, Any]:
        message = document_attestation_message(
            job_id=job_id, document_sha256_value=document_sha256_value,
            document_hash_version=document_hash_version,
            slate_sha256_value=slate_sha256_value, game_count=game_count,
            freeze_utc=freeze_utc, deadline_utc=deadline_utc,
            engine_revision=engine_revision,
            source_manifest_sha256=source_manifest_sha256,
        )
        return {
            "version": DOCUMENT_ATTESTATION_VERSION,
            "key_id": self.key_id,
            "message": message,
            "signature": _hmac_hex(self._key, message),
            "job_id": str(job_id),
            "document_sha256": str(document_sha256_value),
            "document_hash_version": str(document_hash_version),
            "slate_sha256": str(slate_sha256_value),
            "game_count": int(game_count),
            "freeze_utc": str(freeze_utc),
            "deadline_utc": str(deadline_utc),
            "engine_revision": str(engine_revision),
            "source_manifest_sha256": str(source_manifest_sha256),
        }


def verify_attestation(attestation: Any, key: str, *, job_id: str, evidence_key: str,
                       kind: str, url: str, sha256: str, size_bytes: int,
                       source_id: str, publisher: str,
                       prediction_input_sha256_value: str,
                       document_sha256_value: Optional[str] = None,
                       document_hash_version: Optional[str] = None,
                       slate_sha256_value: Optional[str] = None,
                       engine_revision: Optional[str] = None,
                       source_manifest_sha256: Optional[str] = None) -> Dict[str, Any]:
    if not isinstance(attestation, dict):
        raise ArchiveError("ATTESTATION_MISSING", "signed attestation object required")
    version = attestation.get("version")
    base_expected_fields = {
        "job_id": str(job_id), "evidence_key": str(evidence_key), "kind": str(kind),
        "url": str(url), "sha256": str(sha256), "source_id": str(source_id),
        "publisher": str(publisher),
        "prediction_input_sha256": str(prediction_input_sha256_value),
    }
    if version == VERSION_V2:
        doc_sha = document_sha256_value if document_sha256_value is not None else attestation.get("document_sha256")
        doc_ver = document_hash_version if document_hash_version is not None else attestation.get("document_hash_version")
        slate_sh = slate_sha256_value if slate_sha256_value is not None else attestation.get("slate_sha256")
        engine = engine_revision if engine_revision is not None else attestation.get("engine_revision")
        manifest_sh = source_manifest_sha256 if source_manifest_sha256 is not None else attestation.get("source_manifest_sha256")
        if not all(isinstance(v, str) and v for v in (doc_sha, doc_ver, slate_sh, engine, manifest_sh)):
            raise ArchiveError("ATTESTATION_MISMATCH", "v2 attestation binding fields missing")
        expected = attestation_message_v2(
            job_id=job_id, evidence_key=evidence_key, kind=kind, url=url,
            sha256=sha256, size_bytes=size_bytes, source_id=source_id,
            publisher=publisher, prediction_input_sha256_value=prediction_input_sha256_value,
            document_sha256_value=doc_sha, document_hash_version=doc_ver,
            slate_sha256_value=slate_sh, engine_revision=engine,
            source_manifest_sha256=manifest_sh,
        )
        expected_fields = {
            **base_expected_fields, "document_sha256": doc_sha,
            "document_hash_version": doc_ver, "slate_sha256": slate_sh,
            "engine_revision": engine, "source_manifest_sha256": manifest_sh,
        }
    elif version == VERSION:
        expected = attestation_message(
            job_id=job_id, evidence_key=evidence_key, kind=kind, url=url,
            sha256=sha256, size_bytes=size_bytes, source_id=source_id,
            publisher=publisher, prediction_input_sha256_value=prediction_input_sha256_value,
        )
        expected_fields = base_expected_fields
    else:
        raise ArchiveError("ATTESTATION_MISMATCH", "unknown attestation version")
    if attestation.get("message") != expected:
        raise ArchiveError("ATTESTATION_MISMATCH", "attestation message does not match evidence binding")
    signature = attestation.get("signature")
    expected_sig = _hmac_hex(key, expected)
    if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, expected_sig):
        raise ArchiveError("ATTESTATION_SIGNATURE_INVALID", "attestation signature does not match pinned key")
    for field, expected_value in expected_fields.items():
        if str(attestation.get(field)) != expected_value:
            raise ArchiveError("ATTESTATION_MISMATCH", f"attestation field {field} differs")
    if int(attestation.get("bytes", -1)) != int(size_bytes):
        raise ArchiveError("ATTESTATION_MISMATCH", "attestation bytes differs")
    return dict(attestation)


def verify_document_attestation(attestation: Any, key: str, *, job_id: str,
                                document_sha256_value: str, document_hash_version: str,
                                slate_sha256_value: str, game_count: int,
                                freeze_utc: str, deadline_utc: str,
                                engine_revision: str,
                                source_manifest_sha256: str) -> Dict[str, Any]:
    if not isinstance(attestation, dict):
        raise ArchiveError("DOCUMENT_ATTESTATION_MISSING", "signed document attestation required")
    expected = document_attestation_message(
        job_id=job_id, document_sha256_value=document_sha256_value,
        document_hash_version=document_hash_version,
        slate_sha256_value=slate_sha256_value, game_count=game_count,
        freeze_utc=freeze_utc, deadline_utc=deadline_utc,
        engine_revision=engine_revision,
        source_manifest_sha256=source_manifest_sha256,
    )
    if attestation.get("version") != DOCUMENT_ATTESTATION_VERSION or attestation.get("message") != expected:
        raise ArchiveError("DOCUMENT_ATTESTATION_MISMATCH", "document attestation message differs")
    signature = attestation.get("signature")
    if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, _hmac_hex(key, expected)):
        raise ArchiveError("DOCUMENT_ATTESTATION_SIGNATURE_INVALID", "document attestation signature invalid")
    for field, expected_value in {
        "job_id": str(job_id), "document_sha256": str(document_sha256_value),
        "document_hash_version": str(document_hash_version),
        "slate_sha256": str(slate_sha256_value),
        "engine_revision": str(engine_revision),
        "source_manifest_sha256": str(source_manifest_sha256),
    }.items():
        if str(attestation.get(field)) != expected_value:
            raise ArchiveError("DOCUMENT_ATTESTATION_MISMATCH", f"document attestation field {field} differs")
    if int(attestation.get("game_count", -1)) != int(game_count):
        raise ArchiveError("DOCUMENT_ATTESTATION_MISMATCH", "document attestation game count differs")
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


def pinned_engine_revision() -> str:
    """Deterministic pinned engine revision from the unchanged 4.5 pins."""
    try:
        import pins as pins45
    except Exception:
        return "ForecastEdge-engine-unified-nfl-4.2"
    def _stable(value):
        if isinstance(value, dict):
            return {str(k): _stable(v) for k, v in sorted(value.items())}
        if isinstance(value, (list, tuple)):
            return [_stable(v) for v in value]
        if isinstance(value, set):
            return sorted(str(v) for v in value)
        return str(value)

    payload = {
        "engine_manifest_file_count": int(getattr(pins45, "EXPECTED_ENGINE_MANIFEST_FILES", 0) or 0),
        "preserved_files": _stable(getattr(pins45, "EXPECTED_FILES", {}) or {}),
        "selector_files": _stable(getattr(pins45, "EXPECTED_SELECTOR_FILES", {}) or {}),
        "select_2_4_sha256": str(getattr(pins45, "EXPECTED_SELECT_2_4_SHA256", "")),
        "calibration_pin": str(getattr(pins45, "EXPECTED_CALIBRATION_PIN", "")),
    }
    return sha256_text(canonical_json(payload))


class SigningKeyCustody:
    """Owner-only signing-key custody for the independent intake process."""

    def __init__(self, key: str, key_id: str = DEFAULT_KEY_ID, source: str = "injected"):
        if not isinstance(key, str) or len(key) < 32:
            raise ArchiveError("SIGNER_KEY_INVALID", "signer key must contain at least 32 characters")
        self._key = key
        self.key_id = key_id
        self.source = source

    def attestor(self) -> SourceAttestor:
        return SourceAttestor(self._key, self.key_id)

    @classmethod
    def from_file(cls, path: Path | str, key_id: Optional[str] = None) -> "SigningKeyCustody":
        path = Path(path)
        try:
            info = path.lstat()
        except FileNotFoundError:
            raise ArchiveError("SIGNER_KEY_FILE_MISSING", "signer key file does not exist") from None
        if stat.S_ISLNK(info.st_mode):
            raise ArchiveError("SIGNER_KEY_FILE_INSECURE", "signer key file must not be a symlink")
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("SIGNER_KEY_FILE_INSECURE", "signer key path must be a regular file")
        if info.st_mode & 0o077:
            raise ArchiveError("SIGNER_KEY_FILE_PERMISSIONS", "signer key file must be owner-only (0600)")
        if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
            raise ArchiveError("SIGNER_KEY_FILE_OWNER", "signer key file must be owned by the signer user")
        if info.st_size <= 0 or info.st_size > 4096:
            raise ArchiveError("SIGNER_KEY_INVALID", "signer key file size invalid")
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except Exception:
            raise ArchiveError("SIGNER_KEY_FILE_UNREADABLE", "signer key file cannot be read") from None
        if len(raw) < 32:
            raise ArchiveError("SIGNER_KEY_INVALID", "signer key must contain at least 32 characters")
        return cls(raw, key_id or DEFAULT_KEY_ID, source=f"file:{path}")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "SigningKeyCustody":
        source = os.environ if env is None else env
        key_id = source.get(SIGNER_KEY_ID_ENV) or DEFAULT_KEY_ID
        path = source.get(SIGNER_KEY_FILE_ENV)
        if path:
            return cls.from_file(path, key_id)
        key = source.get(SIGNER_KEY_ENV)
        if key:
            return cls(key, key_id, source="env")
        raise ArchiveError("SIGNER_KEY_REQUIRED", "signer key custody is not configured")


def assert_key_independent(key: str, env: Optional[Mapping[str, str]] = None) -> None:
    source = os.environ if env is None else env
    if not isinstance(key, str) or len(key) < 32:
        raise ArchiveError("SIGNER_KEY_INVALID", "signer key must contain at least 32 characters")
    for name in (
        "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC", "RESEARCH45_WORKER_KEY",
        "RESEARCH45_PUBLISHER_KEY", "RESEARCH45_INTAKE_KEY", "RESEARCH45_ENQUEUER_KEY", "SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_SERVICE_ROLE_KEY", "RESEARCH48_SIGNER_WAKE_HMAC",
    ):
        other = source.get(name)
        if other and hmac.compare_digest(str(other), key):
            raise ArchiveError("SIGNER_KEY_NOT_INDEPENDENT", f"signer key must differ from {name}")


def publication_env_violations(env: Optional[Mapping[str, str]] = None) -> List[str]:
    source = os.environ if env is None else env
    return sorted(name for name in FORBIDDEN_PUBLICATION_ENV if name in source)


def assert_publication_env_safe(env: Optional[Mapping[str, str]] = None) -> None:
    bad = publication_env_violations(env)
    if bad:
        raise ArchiveError(
            "PUBLICATION_SECRET_FORBIDDEN",
            "publication worker must not be configured with " + ", ".join(bad),
        )
