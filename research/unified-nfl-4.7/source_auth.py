#!/usr/bin/env python3
"""Independent source authenticity controls for Unified NFL Research 4.7.

Research only. NO BET. This module goes beyond hash equality:

  * Every evidence URL must match an approved source manifest entry by exact
    host and URL prefix.
  * The declared publisher identity must match the manifest publisher.
  * A digest must match the actual bytes. Manifest entries may pin an exact
    digest and byte length.
  * A signed source manifest (HMAC-SHA256 with a pinned key) and optional
    per-source content signatures form the signature chain.
  * When raw_text is absent (binary evidence), the actual byte payload must be
    supplied and verified. Official team pages must keep raw_text.

Unauthenticated hosts such as example.invalid are rejected. No network call
is made by this module.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
if str(BASE45) not in sys.path:
    sys.path.insert(0, str(BASE45))

from archive_base import ArchiveError, canonical_json, sha256_bytes, sha256_text  # noqa: E402

REPO_ROOT = PKG.parents[1]
OFFICIAL_CATALOG = REPO_ROOT / "data" / "model-c-official-team-domain-catalog.json"
ALLOWED_KINDS = ("OFFICIAL_TEAM_PAGE", "NFLVERSE_FILE", "WEATHER_ARCHIVE", "MANIFEST", "SOURCE_METADATA")
DIGEST_RE = __import__("re").compile(r"^[0-9a-f]{64}$")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _official_hosts() -> List[str]:
    data = json.loads(OFFICIAL_CATALOG.read_text(encoding="utf-8"))
    hosts = set()
    for info in (data.get("teams") or {}).values():
        host = (urllib.parse.urlsplit(str(info.get("newsIndex", ""))).hostname or "").lower()
        if host:
            hosts.add(host)
            if not host.startswith("www."):
                hosts.add("www." + host)
    hosts.update({"jaguars.com", "www.jaguars.com", "houstontexans.com", "www.houstontexans.com"})
    return sorted(hosts)


def build_default_manifest() -> Dict[str, Any]:
    sources = [
        {
            "source_id": "nflverse-data-release",
            "host": "github.com",
            "url_prefix": "https://github.com/nflverse/nflverse-data/releases/download/",
            "publisher": "nflverse-data",
        },
        {
            "source_id": "open-meteo-previous-runs",
            "host": "previous-runs-api.open-meteo.com",
            "url_prefix": "https://previous-runs-api.open-meteo.com/v1/forecast",
            "publisher": "Open-Meteo",
        },
    ]
    for host in _official_hosts():
        sources.append({
            "source_id": f"official-team:{host}",
            "host": host,
            "url_prefix": f"https://{host}/news/",
            "publisher": "official NFL team site",
        })
    return {"version": "4.7", "sources": sources}


DEFAULT_MANIFEST = build_default_manifest()


def _manifest_body(manifest: Dict[str, Any]) -> str:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return canonical_json(body)


def sign_manifest(manifest: Dict[str, Any], key: str) -> Dict[str, Any]:
    if not isinstance(key, str) or len(key) < 32:
        raise ArchiveError("SOURCE_MANIFEST_KEY_INVALID", "manifest signing key must have at least 32 characters")
    signed = {k: v for k, v in manifest.items() if k != "signature"}
    signed["signature"] = hmac.new(key.encode("utf-8"), _manifest_body(signed).encode("utf-8"), hashlib.sha256).hexdigest()
    return signed


def verify_manifest_signature(manifest: Dict[str, Any], key: str) -> None:
    if not isinstance(manifest, dict) or not isinstance(key, str) or len(key) < 32:
        raise ArchiveError("SOURCE_MANIFEST_SIGNATURE_INVALID", "signed manifest and pinned key required")
    signature = manifest.get("signature")
    expected = hmac.new(key.encode("utf-8"), _manifest_body(manifest).encode("utf-8"), hashlib.sha256).hexdigest()
    if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, expected):
        raise ArchiveError("SOURCE_MANIFEST_SIGNATURE_INVALID", "manifest signature does not match pinned key")


def verify_content_signature(data: bytes, signature: Optional[str], key: Optional[str]) -> bool:
    if not isinstance(signature, str) or len(signature) != 64 or not isinstance(key, str) or not key:
        return False
    expected = hmac.new(key.encode("utf-8"), data, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


class SourceAuthenticator:
    """Verify source identity, URL allowlist, digest pin and signature chain."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None, *,
                 manifest_key: Optional[str] = None,
                 allow_loopback: bool = False):
        self.allow_loopback = bool(allow_loopback)
        if manifest is None:
            self.manifest = DEFAULT_MANIFEST
        else:
            if not isinstance(manifest, dict) or not isinstance(manifest.get("sources"), list):
                raise ArchiveError("SOURCE_MANIFEST_INVALID", "manifest sources list required")
            if manifest_key is not None:
                verify_manifest_signature(manifest, manifest_key)
            elif manifest is not DEFAULT_MANIFEST and not manifest.get("_trusted_default"):
                # Custom manifests must carry a valid signature unless explicitly
                # built from the default constant.
                raise ArchiveError("SOURCE_MANIFEST_SIGNATURE_INVALID", "custom manifest must be signed")
            self.manifest = manifest
        self.manifest_sha256 = sha256_text(_manifest_body(self.manifest))
        self.sources = {}
        for entry in self.manifest.get("sources", []):
            if not isinstance(entry, dict) or not entry.get("source_id") or not entry.get("host") or not entry.get("publisher"):
                raise ArchiveError("SOURCE_MANIFEST_INVALID", "manifest entry is incomplete")
            host = str(entry["host"]).lower()
            prefix = str(entry.get("url_prefix", ""))
            if not prefix.startswith("https://") or host not in prefix:
                raise ArchiveError("SOURCE_MANIFEST_INVALID", f"bad url_prefix for {entry['source_id']}")
            self.sources[str(entry["source_id"])] = {**entry, "host": host, "url_prefix": prefix}
        if not self.sources:
            raise ArchiveError("SOURCE_MANIFEST_INVALID", "manifest has no approved sources")

    def _match_source(self, url: str) -> Tuple[Any, Dict[str, Any]]:
        parsed = urllib.parse.urlsplit(str(url))
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        if parsed.username or parsed.password:
            raise ArchiveError("SOURCE_URL_CREDENTIALS", "URL userinfo is not allowed")
        loop_ok = self.allow_loopback and host in LOOPBACK_HOSTS
        if scheme != "https" and not (scheme == "http" and loop_ok):
            raise ArchiveError("SOURCE_URL_INSECURE", "approved sources must use https")
        matches = [e for e in self.sources.values()
                   if e["host"] == host and str(url).startswith(e["url_prefix"])]
        if not matches:
            host_known = any(e["host"] == host for e in self.sources.values())
            if host_known:
                raise ArchiveError("SOURCE_URL_NOT_APPROVED", f"URL path is not in the approved manifest for {host}")
            raise ArchiveError("SOURCE_HOST_NOT_APPROVED", host or "missing host")
        matches.sort(key=lambda e: len(e["url_prefix"]), reverse=True)
        return parsed, matches[0]

    def verify(self, *, url: str, source: str, kind: str, publisher: str,
               declared_sha256: str, declared_bytes: int,
               raw_text: Optional[str] = None, content_bytes: Optional[bytes] = None,
               signature: Optional[str] = None, signature_key_id: Optional[str] = None) -> Dict[str, Any]:
        if kind not in ALLOWED_KINDS:
            raise ArchiveError("SOURCE_KIND_INVALID", str(kind))
        if not isinstance(source, str) or not source.strip():
            raise ArchiveError("SOURCE_IDENTITY_MISSING", "source description required")
        if not isinstance(declared_sha256, str) or not DIGEST_RE.match(declared_sha256):
            raise ArchiveError("SOURCE_DIGEST_INVALID", "declared sha256 must be 64 lowercase hex")
        if not isinstance(declared_bytes, int) or isinstance(declared_bytes, bool) or declared_bytes < 0:
            raise ArchiveError("SOURCE_LENGTH_INVALID", "declared bytes must be a non-negative integer")

        _, entry = self._match_source(url)
        if not isinstance(publisher, str) or publisher != entry["publisher"]:
            raise ArchiveError("SOURCE_PUBLISHER_MISMATCH", "publisher identity does not match approved source")

        if kind == "OFFICIAL_TEAM_PAGE":
            if not isinstance(raw_text, str) or not raw_text.strip():
                raise ArchiveError("SOURCE_RAW_REQUIRED", "official team page evidence must keep raw_text")
            if content_bytes is not None and content_bytes != raw_text.encode("utf-8"):
                raise ArchiveError("SOURCE_BYTES_CONFLICT", "content_bytes differ from raw_text")
            data = raw_text.encode("utf-8")
            raw_present = True
        elif raw_text is not None:
            if content_bytes is not None and content_bytes != raw_text.encode("utf-8"):
                raise ArchiveError("SOURCE_BYTES_CONFLICT", "content_bytes differ from raw_text")
            data = raw_text.encode("utf-8")
            raw_present = True
        elif content_bytes is not None:
            if not isinstance(content_bytes, (bytes, bytearray)):
                raise ArchiveError("SOURCE_BYTES_REQUIRED", "content_bytes must be bytes")
            data = bytes(content_bytes)
            raw_present = False
        else:
            raise ArchiveError("SOURCE_BYTES_REQUIRED", "binary evidence requires the actual bytes for verification")

        digest = sha256_bytes(data)
        length = len(data)
        if digest != declared_sha256:
            raise ArchiveError("SOURCE_DIGEST_MISMATCH", "actual bytes do not match declared sha256")
        if length != declared_bytes:
            raise ArchiveError("SOURCE_LENGTH_MISMATCH", f"declared {declared_bytes} bytes, actual {length}")
        pinned_digest = entry.get("pinned_sha256")
        if pinned_digest is not None and digest != pinned_digest:
            raise ArchiveError("SOURCE_PINNED_DIGEST_MISMATCH", "content differs from the pinned digest")
        pinned_bytes = entry.get("pinned_bytes")
        if pinned_bytes is not None and int(pinned_bytes) != length:
            raise ArchiveError("SOURCE_PINNED_LENGTH_MISMATCH", "content length differs from the pinned length")

        key_id = signature_key_id or entry.get("signing_key_id")
        keys = self.manifest.get("signing_keys") or {}
        signing_key = keys.get(key_id) if key_id and isinstance(keys, dict) else None
        signature_required = bool(entry.get("signature_required", False))
        signature_verified = False
        if signature is not None or signature_required:
            if not signing_key:
                raise ArchiveError("SOURCE_SIGNATURE_KEY_MISSING", "no pinned signing key for source")
            if not verify_content_signature(data, signature, signing_key):
                raise ArchiveError("SOURCE_SIGNATURE_INVALID", "content signature does not match pinned key")
            signature_verified = True
        if signature_required and not signature_verified:
            raise ArchiveError("SOURCE_SIGNATURE_REQUIRED", "signature chain required for this source")

        return {
            "verified": True,
            "source_id": entry["source_id"],
            "host": entry["host"],
            "publisher": entry["publisher"],
            "url_prefix": entry["url_prefix"],
            "kind": kind,
            "digest": digest,
            "bytes": length,
            "raw_present": raw_present,
            "binary_verified": not raw_present,
            "digest_pinned": bool(pinned_digest),
            "length_pinned": bool(pinned_bytes is not None),
            "signature_verified": signature_verified,
            "manifest_sha256": self.manifest_sha256,
        }

    def verify_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return self.verify(
            url=item.get("url"), source=item.get("source", ""), kind=item.get("kind", ""),
            publisher=item.get("publisher", ""),
            declared_sha256=item.get("sha256"),
            declared_bytes=item.get("bytes"),
            raw_text=item.get("raw_text"),
            content_bytes=item.get("content_bytes"),
            signature=item.get("signature"),
            signature_key_id=item.get("signature_key_id"),
        )
