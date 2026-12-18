#!/usr/bin/env python3
"""Independent source authentication tests for Research 4.7 (local only)."""
from __future__ import annotations

import hashlib
import hmac
import json
import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError  # noqa: E402
import source_auth  # noqa: E402
from source_auth import (  # noqa: E402
    DEFAULT_MANIFEST,
    SourceAuthenticator,
    sign_manifest,
    verify_manifest_signature,
)
from helpers47 import sha256_bytes  # noqa: E402

DATA = b"nflverse binary csv bytes\n"
DIGEST = sha256_bytes(DATA)
RAW_HTML = "<html><script type=\"application/ld+json\">{\"datePublished\":\"2026-12-17T10:00:00Z\"}</script></html>"
RAW_DIGEST = hashlib.sha256(RAW_HTML.encode("utf-8")).hexdigest()


def nflverse_item(**overrides):
    item = {
        "url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
        "source": "nflverse-data GitHub releases",
        "kind": "NFLVERSE_FILE",
        "publisher": "nflverse-data",
        "sha256": DIGEST,
        "bytes": len(DATA),
        "content_bytes": DATA,
    }
    item.update(overrides)
    return item


def official_item(**overrides):
    item = {
        "url": "https://www.jaguars.com/news/tight-timeline-liam-coen-gives-update-on-trevor-lawrence",
        "source": "official Jaguars page",
        "kind": "OFFICIAL_TEAM_PAGE",
        "publisher": "official NFL team site",
        "sha256": RAW_DIGEST,
        "bytes": len(RAW_HTML.encode("utf-8")),
        "raw_text": RAW_HTML,
    }
    item.update(overrides)
    return item


class DefaultManifestSourceTests(unittest.TestCase):
    def setUp(self):
        self.auth = SourceAuthenticator()

    def test_default_manifest_has_approved_hosts_and_no_unauthenticated_host(self):
        hosts = {e["host"] for e in DEFAULT_MANIFEST["sources"]}
        self.assertIn("github.com", hosts)
        self.assertIn("previous-runs-api.open-meteo.com", hosts)
        self.assertIn("www.jaguars.com", hosts)
        self.assertNotIn("example.invalid", hosts)
        self.assertIn("official-team:www.jaguars.com", self.auth.sources)
        sql = (PKG / "migrations" / "007_research47_source_auth.sql").read_text(encoding="utf-8")
        for entry in DEFAULT_MANIFEST["sources"]:
            self.assertIn(entry["source_id"], sql)
            self.assertIn(entry["host"], sql)

    def test_valid_source_binary_and_official_raw(self):
        binary = self.auth.verify_item(nflverse_item())
        self.assertTrue(binary["verified"])
        self.assertEqual(binary["source_id"], "nflverse-data-release")
        self.assertEqual(binary["publisher"], "nflverse-data")
        self.assertEqual(binary["digest"], DIGEST)
        self.assertEqual(binary["bytes"], len(DATA))
        self.assertFalse(binary["raw_present"])
        self.assertTrue(binary["binary_verified"])
        self.assertFalse(binary["signature_verified"])
        official = self.auth.verify_item(official_item())
        self.assertTrue(official["verified"])
        self.assertTrue(official["raw_present"])
        self.assertFalse(official["binary_verified"])
        self.assertEqual(official["source_id"], "official-team:www.jaguars.com")

    def test_official_team_page_requires_raw_evidence(self):
        for raw in (None, "", "   "):
            with self.assertRaises(ArchiveError) as ctx:
                self.auth.verify_item(official_item(raw_text=raw))
            self.assertEqual(ctx.exception.code, "SOURCE_RAW_REQUIRED")

    def test_wrong_host_and_path_are_rejected(self):
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(url="https://example.invalid/releases/download/games.csv.gz"))
        self.assertEqual(ctx.exception.code, "SOURCE_HOST_NOT_APPROVED")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(
                url="https://github.com/attacker/nflverse-data/releases/download/games.csv.gz"))
        self.assertEqual(ctx.exception.code, "SOURCE_URL_NOT_APPROVED")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(
                url="http://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz"))
        self.assertEqual(ctx.exception.code, "SOURCE_URL_INSECURE")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(
                url="https://user@github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz"))
        self.assertEqual(ctx.exception.code, "SOURCE_URL_CREDENTIALS")

    def test_wrong_publisher_is_rejected(self):
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(publisher="unknown mirror"))
        self.assertEqual(ctx.exception.code, "SOURCE_PUBLISHER_MISMATCH")

    def test_bad_digest_wrong_length_and_missing_bytes(self):
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(sha256="0" * 64))
        self.assertEqual(ctx.exception.code, "SOURCE_DIGEST_MISMATCH")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(bytes=len(DATA) + 1))
        self.assertEqual(ctx.exception.code, "SOURCE_LENGTH_MISMATCH")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(content_bytes=None))
        self.assertEqual(ctx.exception.code, "SOURCE_BYTES_REQUIRED")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(content_bytes=b"different bytes"))
        self.assertEqual(ctx.exception.code, "SOURCE_DIGEST_MISMATCH")
        with self.assertRaises(ArchiveError) as ctx:
            self.auth.verify_item(nflverse_item(sha256="not-a-digest"))
        self.assertEqual(ctx.exception.code, "SOURCE_DIGEST_INVALID")


class SignedManifestTests(unittest.TestCase):
    MANIFEST_KEY = "unit-test-only-manifest-signing-key-0123456789abcdef"
    SOURCE_KEY = "unit-test-only-source-signing-key-0123456789abcdef01"

    def _manifest(self, **entry_overrides):
        entry = {
            "source_id": "pinned-source",
            "host": "data.example.org",
            "url_prefix": "https://data.example.org/v1/",
            "publisher": "Example Org",
            "pinned_sha256": DIGEST,
            "pinned_bytes": len(DATA),
            "signature_required": True,
            "signing_key_id": "k1",
        }
        entry.update(entry_overrides)
        manifest = {
            "version": "4.7-test",
            "signing_keys": {"k1": self.SOURCE_KEY},
            "sources": [entry],
        }
        return sign_manifest(manifest, self.MANIFEST_KEY)

    def _item(self, **overrides):
        item = {
            "url": "https://data.example.org/v1/file.bin",
            "source": "Example Org release",
            "kind": "NFLVERSE_FILE",
            "publisher": "Example Org",
            "sha256": DIGEST,
            "bytes": len(DATA),
            "content_bytes": DATA,
            "signature": hmac.new(self.SOURCE_KEY.encode(), DATA, hashlib.sha256).hexdigest(),
        }
        item.update(overrides)
        return item

    def test_signed_manifest_pinned_digest_and_signature_chain_accepts(self):
        manifest = self._manifest()
        auth = SourceAuthenticator(manifest, manifest_key=self.MANIFEST_KEY)
        out = auth.verify_item(self._item())
        self.assertTrue(out["verified"])
        self.assertTrue(out["digest_pinned"])
        self.assertTrue(out["length_pinned"])
        self.assertTrue(out["signature_verified"])
        self.assertEqual(out["manifest_sha256"], auth.manifest_sha256)

    def test_bad_manifest_signature_or_unsigned_custom_manifest_rejected(self):
        manifest = self._manifest()
        bad = dict(manifest)
        bad["signature"] = "0" * 64
        with self.assertRaises(ArchiveError) as ctx:
            SourceAuthenticator(bad, manifest_key=self.MANIFEST_KEY)
        self.assertEqual(ctx.exception.code, "SOURCE_MANIFEST_SIGNATURE_INVALID")
        with self.assertRaises(ArchiveError) as ctx:
            SourceAuthenticator(manifest)
        self.assertEqual(ctx.exception.code, "SOURCE_MANIFEST_SIGNATURE_INVALID")
        tampered = dict(manifest)
        tampered["sources"] = [dict(manifest["sources"][0], publisher="Attacker")]
        with self.assertRaises(ArchiveError):
            verify_manifest_signature(tampered, self.MANIFEST_KEY)

    def test_bad_content_signature_and_missing_signature_rejected(self):
        auth = SourceAuthenticator(self._manifest(), manifest_key=self.MANIFEST_KEY)
        with self.assertRaises(ArchiveError) as ctx:
            auth.verify_item(self._item(signature="0" * 64))
        self.assertEqual(ctx.exception.code, "SOURCE_SIGNATURE_INVALID")
        with self.assertRaises(ArchiveError) as ctx:
            auth.verify_item(self._item(signature=None))
        self.assertEqual(ctx.exception.code, "SOURCE_SIGNATURE_INVALID")
        with self.assertRaises(ArchiveError) as ctx:
            auth.verify_item(self._item(signature="short"))
        self.assertEqual(ctx.exception.code, "SOURCE_SIGNATURE_INVALID")

    def test_pinned_digest_and_pinned_length_mismatch_rejected(self):
        auth = SourceAuthenticator(self._manifest(), manifest_key=self.MANIFEST_KEY)
        other = b"other bytes with same declared? no"
        other_digest = sha256_bytes(other)
        # Declared digest matches actual bytes but not the pinned manifest digest.
        with self.assertRaises(ArchiveError) as ctx:
            auth.verify_item(self._item(
                content_bytes=other, sha256=other_digest, bytes=len(other),
                signature=hmac.new(self.SOURCE_KEY.encode(), other, hashlib.sha256).hexdigest(),
            ))
        self.assertEqual(ctx.exception.code, "SOURCE_PINNED_DIGEST_MISMATCH")
        # Pinned length differs from actual even when digest is right.
        auth_len = SourceAuthenticator(self._manifest(pinned_bytes=len(DATA) + 5),
                                       manifest_key=self.MANIFEST_KEY)
        with self.assertRaises(ArchiveError) as ctx:
            auth_len.verify_item(self._item())
        self.assertEqual(ctx.exception.code, "SOURCE_PINNED_LENGTH_MISMATCH")

    def test_signature_key_missing_fails_closed(self):
        manifest = self._manifest()
        manifest["signing_keys"] = {}
        signed = sign_manifest(manifest, self.MANIFEST_KEY)
        auth = SourceAuthenticator(signed, manifest_key=self.MANIFEST_KEY)
        with self.assertRaises(ArchiveError) as ctx:
            auth.verify_item(self._item())
        self.assertEqual(ctx.exception.code, "SOURCE_SIGNATURE_KEY_MISSING")


if __name__ == "__main__":
    unittest.main(verbosity=2)
