#!/usr/bin/env python3
"""Targeted Research 4.8 readiness repairs: custody, fetcher, canonical binding."""
from __future__ import annotations

import copy
import inspect
import json
import os
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(BASE47), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive48 import GuardedArchive48, LocalArchive48  # noqa: E402
from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from attestation import (  # noqa: E402
    DOCUMENT_HASH_VERSION, SigningKeyCustody, SourceAttestor,
    assert_key_independent, assert_publication_env_safe, document_binding,
    document_sha256, publication_env_violations,
)
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, MutableClock, RECEIPT_KEY, WEEK16_DEADLINE, WEEK16_FREEZE,
    fixture_expected_slate, fixture_snapshot_builder, fixture_transport,
    week16_fixture, week16_job_spec,
)
import http_policy48  # noqa: E402
import prefreeze48  # noqa: E402
import signer48  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402


class KeyCustodyTests(unittest.TestCase):
    def test_file_custody_requires_owner_only_regular_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_path = root / "signer.key"
            key_path.write_text(ATTESTATION_KEY + "\n", encoding="utf-8")
            os.chmod(key_path, 0o600)
            custody = SigningKeyCustody.from_file(key_path)
            self.assertEqual(custody.attestor()._key, ATTESTATION_KEY)
            os.chmod(key_path, 0o644)
            with self.assertRaises(ArchiveError) as ctx:
                SigningKeyCustody.from_file(key_path)
            self.assertEqual(ctx.exception.code, "SIGNER_KEY_FILE_PERMISSIONS")
            os.chmod(key_path, 0o600)
            link = root / "link.key"
            link.symlink_to(key_path)
            with self.assertRaises(ArchiveError) as ctx:
                SigningKeyCustody.from_file(link)
            self.assertEqual(ctx.exception.code, "SIGNER_KEY_FILE_INSECURE")
            with self.assertRaises(ArchiveError) as ctx:
                SigningKeyCustody.from_file(root / "missing.key")
            self.assertEqual(ctx.exception.code, "SIGNER_KEY_FILE_MISSING")
        env_custody = SigningKeyCustody.from_env({"RESEARCH48_SIGNER_KEY": ATTESTATION_KEY})
        self.assertEqual(env_custody.attestor()._key, ATTESTATION_KEY)

    def test_signer_key_must_be_independent_from_other_secrets(self):
        assert_key_independent(ATTESTATION_KEY, env={})
        for name in ("RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC",
                     "RESEARCH45_WORKER_KEY", "RESEARCH45_PUBLISHER_KEY", "RESEARCH45_ENQUEUER_KEY",
                     "RESEARCH45_INTAKE_KEY", "SUPABASE_PUBLISHABLE_KEY",
                     "RESEARCH48_SIGNER_WAKE_HMAC"):
            with self.subTest(name=name):
                with self.assertRaises(ArchiveError) as ctx:
                    assert_key_independent(ATTESTATION_KEY, env={name: ATTESTATION_KEY})
                self.assertEqual(ctx.exception.code, "SIGNER_KEY_NOT_INDEPENDENT")

    def test_publication_env_forbids_signer_intake_and_enqueuer_secrets(self):
        bad = {
            "RESEARCH48_ATTESTATION_KEY": "x",
            "RESEARCH48_ATTESTATION_KEY_FILE": "x",
            "RESEARCH48_SIGNER_KEY": "x",
            "RESEARCH48_SIGNER_KEY_FILE": "x",
            "RESEARCH45_ENQUEUER_KEY": "x",
            "RESEARCH45_INTAKE_KEY": "x",
            "RESEARCH48_SIGNER_WAKE_HMAC": "x",
        }
        self.assertEqual(set(publication_env_violations(bad)), set(bad))
        with self.assertRaises(ArchiveError) as ctx:
            assert_publication_env_safe(bad)
        self.assertEqual(ctx.exception.code, "PUBLICATION_SECRET_FORBIDDEN")
        assert_publication_env_safe({"SUPABASE_URL": "https://example.invalid"})
        # Publication-only archive refuses a signer key and intake role.
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "roles.sqlite3"
            clock = MutableClock("2026-12-23T15:06:00Z")
            intake_backend = LocalArchive48(
                db, RECEIPT_KEY, clock=clock, attestation_key=ATTESTATION_KEY,
                role="bfo_research_intake",
            )
            with self.assertRaises(ArchiveError) as ctx:
                GuardedArchive48(
                    intake_backend, now_fn=clock, prospective=True,
                    attestation_key=ATTESTATION_KEY, publication_only=True,
                )
            self.assertEqual(ctx.exception.code, "PUBLICATION_SECRET_FORBIDDEN")
            publisher_backend = LocalArchive48(
                db, RECEIPT_KEY, clock=clock, attestation_key=None,
                role="bfo_research_publisher",
            )
            pub_archive = GuardedArchive48(
                publisher_backend, now_fn=clock, prospective=True, publication_only=True,
            )
            with self.assertRaises(ArchiveError) as ctx:
                pub_archive.record_prefreeze_input(job_id="x")
            self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")
            with self.assertRaises(ArchiveError) as ctx:
                intake_backend.archive_card(
                    job_id="x", worker_id="w", idempotency_key="k", card_text="{}",
                    card_sha256="a" * 64, freeze_at=WEEK16_FREEZE, deadline_at=WEEK16_DEADLINE,
                )
            self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")


class StrictFetcherTests(unittest.TestCase):
    APPROVED = ("https://github.com/nflverse/nflverse-data/releases/download/"
                "schedules/games.csv.gz")

    def _fetch(self, transport, url=None, **kwargs):
        clock = lambda: parse_utc("2026-12-23T15:06:00Z")
        fetcher = signer48.StrictHttpsFetcher(transport=transport, clock=clock, **kwargs)
        return fetcher.get(url or self.APPROVED)

    def _error(self, transport, url=None, **kwargs):
        with self.assertRaises(ArchiveError) as ctx:
            self._fetch(transport, url, **kwargs)
        return ctx.exception.code

    def test_valid_https_redirect_chain_is_recorded(self):
        hop = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz?hop=2"
        def transport(url, timeout=30):
            if url == self.APPROVED:
                return 302, {"Location": hop}, b""
            return 200, {}, b"ok-bytes"
        resource = self._fetch(transport)
        self.assertEqual(resource.data, b"ok-bytes")
        self.assertEqual(resource.final_url, hop)
        self.assertEqual(resource.redirect_chain, [{"from": self.APPROVED, "to": hop, "status": "302"}])
        self.assertEqual(resource.retrieved_at, "2026-12-23T15:06:00.000000Z")
        self.assertIsNone(resource.published_at)
        def with_pub(url, timeout=30):
            return 200, {"Last-Modified": "Sun, 20 Dec 2026 10:00:00 GMT"}, b"ok-bytes"
        self.assertEqual(self._fetch(with_pub).published_at, "2026-12-20T10:00:00.000000Z")
        def bad_pub(url, timeout=30):
            return 200, {"Last-Modified": "not-a-date"}, b"ok-bytes"
        self.assertEqual(self._error(bad_pub), "SOURCE_TIMESTAMP_INVALID")
        def future_pub(url, timeout=30):
            return 200, {"Last-Modified": "Thu, 24 Dec 2026 10:00:00 GMT"}, b"ok-bytes"
        self.assertEqual(self._error(future_pub), "SOURCE_TIMESTAMP_INVALID")

    def test_insecure_unapproved_credentials_and_http_errors_fail_closed(self):
        self.assertEqual(self._error(lambda url, timeout=30: (200, {}, b"x"),
                                     "http://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz"),
                         "SOURCE_URL_INSECURE")
        self.assertEqual(self._error(lambda url, timeout=30: (200, {}, b"x"),
                                     "https://evil.example/nflverse/nflverse-data/releases/download/schedules/games.csv.gz"),
                         "SOURCE_HOST_NOT_APPROVED")
        self.assertEqual(self._error(lambda u, timeout=30: (500, {}, b"fail")),
                         "SOURCE_HTTP_ERROR")
        self.assertEqual(self._error(lambda u, timeout=30: (200, {}, b"x"),
                                     "https://github.com/other/repo/file"),
                         "SOURCE_URL_NOT_APPROVED")
        self.assertEqual(self._error(lambda u, timeout=30: (200, {}, b"x"),
                                     "https://user:pass@github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz"),
                         "SOURCE_URL_CREDENTIALS")
        self.assertEqual(self._error(lambda u, timeout=30: (200, {}, b"abcd"),
                                     max_bytes=3), "SOURCE_TOO_LARGE")

    def test_invalid_redirects_fail_closed(self):
        def redirect_to(location):
            return lambda url, timeout=30: (302, {"Location": location}, b"")
        self.assertEqual(self._error(redirect_to("http://github.com/nflverse/nflverse-data/releases/download/x")),
                         "SOURCE_URL_INSECURE")
        self.assertEqual(self._error(redirect_to("https://evil.example/file")),
                         "SOURCE_HOST_NOT_APPROVED")
        self.assertEqual(self._error(redirect_to("https://github.com/other/repo/file")),
                         "SOURCE_URL_NOT_APPROVED")
        self.assertEqual(self._error(lambda u, timeout=30: (302, {}, b"")),
                         "SOURCE_REDIRECT_INVALID")
        hop2 = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz?hop=2"
        def loop(url, timeout=30):
            return (302, {"Location": self.APPROVED if "hop=2" in url else hop2}, b"")
        self.assertEqual(self._error(loop), "SOURCE_REDIRECT_LOOP")
        def chain(url, timeout=30):
            n = 2 if "hop=1" in url else (3 if "hop=2" in url else 1)
            return 302, {"Location": self.APPROVED + f"?hop={n}"}, b""
        self.assertEqual(self._error(chain, max_redirects=1), "SOURCE_REDIRECT_LIMIT")


class CanonicalBindingRepairTests(unittest.TestCase):
    def setUp(self):
        self.fixture = week16_fixture()
        self.job_spec = week16_job_spec(self.fixture)

    def test_pretty_and_canonical_documents_hash_equally_and_changes_differ(self):
        doc = self.fixture["document"]
        canonical = canonical_json(doc)
        pretty = json.dumps(doc, indent=2, sort_keys=True) + "\n"
        self.assertNotEqual(canonical, pretty)
        self.assertEqual(json.loads(canonical), json.loads(pretty))
        self.assertEqual(document_sha256(json.loads(canonical)), document_sha256(json.loads(pretty)))
        self.assertEqual(document_sha256(doc), sha256_text(DOCUMENT_HASH_VERSION + "\n" + canonical))
        self.assertNotEqual(sha256_text(pretty), document_sha256(doc))
        changed = copy.deepcopy(doc)
        changed["games"][0]["home_score"] = 99
        self.assertNotEqual(document_sha256(changed), document_sha256(doc))

    def test_full_slate_coverage_rejects_missing_extra_duplicate_and_changed_kickoff(self):
        doc = self.fixture["document"]
        job = {"season": 2026, "week": 16, "spec": self.job_spec}
        bound = document_binding(doc, job, self.job_spec)
        self.assertEqual(bound["slate_count"], len(doc["games"]))
        missing_doc = {"games": copy.deepcopy(doc["games"][1:])}
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(missing_doc, job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_COVERAGE_MISMATCH")
        extra_doc = {"games": copy.deepcopy(doc["games"]) + [{
            "game_id": "2026_16_EXTRA_GAME", "week": 16,
            "date": doc["games"][0]["date"],
        }]}
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(extra_doc, job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_COVERAGE_MISMATCH")
        dup_doc = {"games": copy.deepcopy(doc["games"]) + [copy.deepcopy(doc["games"][0])]}
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(dup_doc, job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_DUPLICATE_GAME")
        kick_doc = copy.deepcopy(doc)
        kick_doc["games"][0]["date"] = iso_us(parse_utc(kick_doc["games"][0]["date"]))
        kick_doc["games"][0]["date"] = "2026-12-25T23:59:00.000000Z"
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(kick_doc, job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_KICKOFF_MISMATCH")

    def test_changed_document_differs_from_sealed_canonical_binding(self):
        changed = copy.deepcopy(self.fixture)
        changed["document"]["games"][0]["home_score"] = 99
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.canonical_document_fields(
                {"season": 2026, "week": 16, "spec": self.job_spec}, changed
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_DOCUMENT_HASH_MISMATCH")

    def test_wrong_season_game_meta_job_spec_and_game_id_rejected(self):
        doc = self.fixture["document"]
        job = {"season": 2026, "week": 16, "spec": self.job_spec}
        wrong_game = copy.deepcopy(doc)
        wrong_game["games"][0]["season"] = 2025
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(wrong_game, job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_SEASON_MISMATCH")
        wrong_job = dict(job, season=2025)
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(doc, wrong_job, self.job_spec)
        self.assertEqual(ctx.exception.code, "SLATE_SEASON_MISMATCH")
        wrong_spec = copy.deepcopy(self.job_spec)
        wrong_spec["season"] = 2025
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(doc, job, wrong_spec)
        self.assertEqual(ctx.exception.code, "SLATE_SEASON_MISMATCH")
        wrong_slate_spec = copy.deepcopy(self.job_spec)
        wrong_slate_spec["slate"][0]["season"] = 2025
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(doc, job, wrong_slate_spec)
        self.assertEqual(ctx.exception.code, "SLATE_SEASON_MISMATCH")
        wrong_ids_doc = copy.deepcopy(doc)
        ids = [str(g["game_id"]) for g in wrong_ids_doc["games"]]
        for game in wrong_ids_doc["games"]:
            game["game_id"] = "2025_16_" + str(game["game_id"]).split("_", 2)[2]
        wrong_ids_spec = copy.deepcopy(self.job_spec)
        for entry, gid in zip(wrong_ids_spec["slate"], ids):
            entry["game_id"] = "2025_16_" + gid.split("_", 2)[2]
        with self.assertRaises(ArchiveError) as ctx:
            document_binding(wrong_ids_doc, job, wrong_ids_spec)
        self.assertEqual(ctx.exception.code, "SLATE_SEASON_MISMATCH")
        wrong_meta = copy.deepcopy(self.fixture)
        wrong_meta["meta"]["season"] = 2025
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.canonical_document_fields(job, wrong_meta)
        self.assertEqual(ctx.exception.code, "EVIDENCE_SCOPE_MISMATCH")

    def test_signer_exposes_no_arbitrary_document_or_digest_signing_request(self):
        clock = MutableClock("2026-12-23T15:06:00Z")
        transport, _seen = fixture_transport("<html></html>")
        signer = signer48.IndependentSigner48(
            SigningKeyCustody(ATTESTATION_KEY),
            signer48.StrictHttpsFetcher(transport=transport, clock=clock),
            clock=clock, env={},
        )
        self.assertFalse(hasattr(signer, "sign_document"))
        self.assertFalse(hasattr(signer, "sign_built"))
        self.assertFalse(hasattr(signer, "sign_attestation"))
        for name in ("acquire", "process_job", "acquire_and_sign", "run_intake"):
            params = set(inspect.signature(getattr(signer, name)).parameters)
            self.assertFalse(params & {"document", "built", "digest", "sha256", "attestation"})

    def test_official_content_must_support_claim_and_negation_rejected(self):
        clock = MutableClock("2026-12-23T15:06:00Z")
        source = {
            "key": "content-official",
            "url": "https://www.jaguars.com/news/content-check",
            "game": "2026_16_JAX_HOU", "team": "JAX", "player": "Verified Player",
            "status": "questionable",
        }

        def acquire(html: str):
            fetcher = signer48.StrictHttpsFetcher(
                transport=lambda url, timeout=30: (
                    200, {"Last-Modified": "Wed, 23 Dec 2026 13:00:00 GMT"},
                    html.encode("utf-8"),
                ),
                clock=clock,
            )
            signer = signer48.IndependentSigner48(
                SigningKeyCustody(ATTESTATION_KEY), fetcher, clock=clock, env={},
            )
            return signer._acquire_official([source], parse_utc(WEEK16_FREEZE))

        def page(body: str) -> str:
            return (
                "<html><head><meta property=\"article:published_time\" "
                "content=\"2026-12-23T13:00:00Z\"><script>var x='Verified Player questionable JAX';</script>"
                f"</head><body>{body}</body></html>"
            )

        good = acquire(page(
            "Jacksonville Jaguars coach said Verified Player is questionable for "
            "Week 16 against the Texans in the 2026 season."
        ))
        record = good["records"][0]
        self.assertEqual(record["verification"], "VERIFIED")
        self.assertTrue(record["content_verified"])
        self.assertEqual(record["content_verification"]["code"], "OFFICIAL_CONTENT_VERIFIED")
        self.assertTrue(record["content_verification"]["player_supported"])
        self.assertTrue(record["content_verification"]["team_supported"])
        self.assertTrue(record["content_verification"]["status_supported"])
        self.assertTrue(record["content_verification"]["game_supported"])
        self.assertEqual(record["content_verification"]["game_evidence"],
                         "2026 season; week 16; jax; hou")
        self.assertEqual(len(good["verified_events"]), 1)

        cases = {
            "wrong_player": (
                "Jaguars coach said Other Player is questionable for Week 16 against the Texans.",
                "player",
            ),
            "wrong_team": (
                "Coach said Verified Player is questionable for Week 16 against the Texans.",
                "team",
            ),
            "wrong_status": (
                "Jaguars coach said Verified Player is out for Week 16 against the Texans.",
                "status",
            ),
            "negated_status": (
                "Jaguars coach said Verified Player is not questionable for Week 16 against the Texans.",
                "status",
            ),
            "script_only": ("Jaguars Week 16 practice update against the Texans.", "player"),
            "other_player_other_sentence": (
                "Other Player is questionable for Week 16 against the Texans. "
                "Verified Player is healthy for Week 16 against the Texans.",
                "player",
            ),
            "other_player_same_sentence": (
                "Other Player is questionable for Week 16 against the Texans, "
                "while Verified Player is healthy.",
                "player",
            ),
            "hidden_script_only": (
                "<script>Jaguars coach said Verified Player is questionable for Week 16 against the Texans.",
                "player",
            ),
            "unclosed_script": (
                "Jaguars Week 16 update. <script>Verified Player is questionable for Week 16 against the Texans.",
                "player",
            ),
            "script_attribute_with_gt": (
                "<script data-note='>'>Verified Player is questionable for Week 16 against the Texans.</script>",
                "player",
            ),
            "previous_game_last_week": (
                "Jaguars coach said Verified Player was questionable last week against the Texans.",
                "game",
            ),
            "previous_game_week_15": (
                "Jaguars coach said Verified Player is questionable for Week 15 against the Texans.",
                "game",
            ),
            "wrong_opponent": (
                "Jaguars coach said Verified Player is questionable for Week 16 against the Colts.",
                "game",
            ),
            "missing_game_context": (
                "Jaguars coach said Verified Player is questionable for Sunday.",
                "game",
            ),
            "wrong_season_content": (
                "Jaguars coach said Verified Player is questionable for Week 16 "
                "against the Texans in the 2025 season.",
                "game",
            ),
            "missing_season_content": (
                "Jaguars coach said Verified Player is questionable for Week 16 "
                "against the Texans.",
                "game",
            ),
        }
        for name, (body, missing_field) in cases.items():
            with self.subTest(case=name):
                result = acquire(page(body))
                rec = result["records"][0]
                self.assertEqual(rec["verification"], "REJECTED_UNVERIFIED")
                self.assertFalse(rec["pre_freeze"])
                self.assertFalse(rec["content_verified"])
                self.assertEqual(rec["reason"], "CONTENT_MISMATCH")
                self.assertIn(missing_field, rec["content_verification"]["missing"])
                self.assertEqual(result["verified_events"], [])

        # Same-sentence other-player forms with conjunctions/parentheses must fail.
        for case_name, body in {
            "comma_and": (
                "Other Player is questionable for Week 16 against the Texans, "
                "and Verified Player is healthy."
            ),
            "plain_and": (
                "Other Player is questionable for Week 16 against the Texans "
                "and Verified Player is healthy."
            ),
            "close_and_other": (
                "Other Player is questionable and Verified Player is healthy "
                "for Week 16 against the Texans in the 2026 season."
            ),
            "distinct_named_player": (
                "Verified Player is healthy and Jalen Hurts is questionable "
                "for Week 16 against the Texans in the 2026 season."
            ),
            "distinct_single_name": (
                "Verified Player is healthy and Jalen is questionable "
                "for Week 16 against the Texans in the 2026 season."
            ),
            "parenthetical": (
                "Other Player is questionable for Week 16 against the Texans "
                "(Verified Player is healthy)."
            ),
            "unclosed_script_body": (
                "Jaguars Week 16 update <script>Verified Player is questionable "
                "for Week 16 against the Texans."
            ),
        }.items():
            with self.subTest(case=case_name):
                result = acquire(page(body))
                rec = result["records"][0]
                self.assertEqual(rec["verification"], "REJECTED_UNVERIFIED")
                self.assertFalse(rec["content_verified"])
                self.assertEqual(result["verified_events"], [])
        # A valid follow-on status for the same claimed player still passes
        # when non-player capitalized words (weekday/team/season) are present.
        valid_follow_on = acquire(page(
            "Jaguars coach said Verified Player was limited Wednesday and is "
            "questionable for Week 16 against the Texans in the 2026 season."
        ))
        self.assertTrue(valid_follow_on["records"][0]["content_verified"])

        # Hidden elements never contribute visible text; visible text survives.
        self.assertNotIn("hiddenclaim", signer48.visible_html_text(
            "<html><body>safe<script>hiddenclaim"
        ))
        self.assertNotIn("hiddenclaim", signer48.visible_html_text(
            "<html><body><style>.x{}</style>safe<script data-x='>'>hiddenclaim</script></body></html>"
        ))
        self.assertIn("safe", signer48.visible_html_text(
            "<html><body>safe<script>hiddenclaim</script> tail</body></html>"
        ))

        # A record marked VERIFIED without content verification fails closed.
        unverified = copy.deepcopy(self.fixture)
        unverified["official"]["records"][0]["content_verified"] = False
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.items_from_built(unverified)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")

    def test_signer_late_input_and_changed_snapshot_file_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clock = MutableClock("2026-12-23T15:06:00Z")
            db = root / "repairs.sqlite3"
            intake_backend = LocalArchive48(
                db, RECEIPT_KEY, clock=clock, attestation_key=ATTESTATION_KEY,
                role="bfo_research_intake",
            )
            intake_archive = GuardedArchive48(
                intake_backend, now_fn=clock, prospective=True,
                attestation_key=ATTESTATION_KEY,
            )
            kickoff = parse_utc(min(iso_us(parse_utc(g["date"]))
                                    for g in self.fixture["document"]["games"]))
            job = intake_backend.enqueue_job(
                "research48-late-input", 2026, 16, "research48-w16-late",
                parse_utc(WEEK16_FREEZE), parse_utc(WEEK16_DEADLINE), kickoff,
                copy.deepcopy(self.job_spec),
            )
            late_built = copy.deepcopy(self.fixture)
            late_built["evidence_entries"][0]["retrieved_at"] = "2026-12-23T16:05:00Z"
            with self.assertRaises(ArchiveError) as ctx:
                prefreeze48.commit_prospective_bundle(
                    intake_archive, job, late_built, SourceAuthenticator(),
                    SourceAttestor(ATTESTATION_KEY), clock,
                )
            self.assertEqual(ctx.exception.code, "EVIDENCE_LATE")
            self.assertEqual(intake_backend.get_prefreeze_inputs(job["id"]), [])
            self.assertIsNone(intake_backend.get_prefreeze_bundle(job["id"]))

            # Snapshot file must match the exact document consumed by the signer.
            job2 = intake_backend.enqueue_job(
                "research48-changed-file", 2026, 16, "research48-w16-file",
                parse_utc(WEEK16_FREEZE), parse_utc(WEEK16_DEADLINE), kickoff,
                copy.deepcopy(self.job_spec) | {"slot": "research48-w16-file"},
            )
            real_builder = fixture_snapshot_builder(self.fixture, clock)
            def mismatched_builder(season, week, cache_dir, out_path, now_fn=None):
                built = real_builder(season, week, cache_dir, out_path, now_fn=now_fn)
                changed = copy.deepcopy(built["document"])
                changed["games"][0]["home"] = "CHANGED"
                Path(out_path).write_text(json.dumps(changed), encoding="utf-8")
                return built
            transport, _seen = fixture_transport("<html></html>")
            signer = signer48.IndependentSigner48(
                SigningKeyCustody(ATTESTATION_KEY),
                signer48.StrictHttpsFetcher(transport=transport, clock=clock),
                clock=clock, snapshot_builder=mismatched_builder,
                expected_slate_fn=fixture_expected_slate(self.fixture),
                work_root=root / "mismatch", cache_root=root / "mismatch-cache", env={},
            )
            with self.assertRaises(ArchiveError) as ctx:
                signer.process_job(intake_archive, job2)
            self.assertEqual(ctx.exception.code, "SNAPSHOT_DOCUMENT_MISMATCH")
            self.assertEqual(intake_backend.get_prefreeze_inputs(job2["id"]), [])
            self.assertIsNone(intake_backend.get_prefreeze_bundle(job2["id"]))


class ClaimWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "claim-windows.sqlite3"
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.fixture = week16_fixture()

    def tearDown(self):
        self.tmp.cleanup()

    def _backend(self, role):
        return LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=ATTESTATION_KEY, role=role,
        )

    def _enqueue(self, backend, key="research48-claim", slot="research48-w16-claim"):
        spec = week16_job_spec(self.fixture, slot=slot)
        kickoff = parse_utc(min(iso_us(parse_utc(g["date"]))
                                for g in self.fixture["document"]["games"]))
        return backend.enqueue_job(
            key, 2026, 16, slot, parse_utc(WEEK16_FREEZE),
            parse_utc(WEEK16_DEADLINE), kickoff, spec,
        )

    def test_claim_windows_reject_wrong_role_and_respect_boundaries(self):
        intake = self._backend(http_policy48.INTAKE_ROLE)
        job = self._enqueue(intake)
        early_pub = self._backend(http_policy48.PUBLISHER_ROLE)
        self.assertIsNone(early_pub.claim_job("pub-early", 60))
        state = intake.get_job(job["id"])
        self.assertEqual(state["status"], "QUEUED")
        self.assertEqual(state["attempts"], 0)

        claimed = intake.claim_job("intake-a", 60)
        self.assertEqual(claimed["id"], job["id"])
        self.assertEqual(claimed["claimed_by"], "intake-a")
        self.assertEqual(claimed["attempts"], 1)
        self.assertIsNone(self._backend(http_policy48.INTAKE_ROLE).claim_job("intake-b", 60))

        # At freeze, intake claims are closed; publication may supersede the
        # pre-freeze intake claim immediately, but a second publisher is blocked.
        self.clock.set(WEEK16_FREEZE)
        self.assertIsNone(self._backend(http_policy48.INTAKE_ROLE).claim_job("intake-late", 60))
        publication = early_pub.claim_job("pub-a", 60)
        self.assertIsNotNone(publication)
        self.assertEqual(publication["claimed_by"], "pub-a")
        self.assertEqual(publication["attempts"], 2)
        self.assertIsNone(self._backend(http_policy48.PUBLISHER_ROLE).claim_job("pub-b", 60))

        # A fresh publisher process reclaims after lease expiry.
        self.clock.set("2026-12-23T16:01:01Z")
        restarted = self._backend(http_policy48.PUBLISHER_ROLE)
        recovered = restarted.claim_job("pub-restart", 60)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered["claimed_by"], "pub-restart")
        self.assertEqual(recovered["attempts"], 3)

        # At/after deadline no role can claim and the job expires.
        self.clock.set(WEEK16_DEADLINE)
        self.assertIsNone(restarted.claim_job("pub-deadline", 60))
        expired = restarted.get_job(job["id"])
        self.assertEqual(expired["status"], "EXPIRED")
        self.assertEqual(expired["last_error"], "DEADLINE_EXCEEDED")

    def test_lock_contention_revalidates_clock_across_freeze_and_deadline(self):
        intake = self._backend(http_policy48.INTAKE_ROLE)
        self.clock.set("2026-12-23T15:59:50Z")
        job = self._enqueue(intake, key="research48-lock-freeze", slot="research48-w16-lock-freeze")
        lock_conn = sqlite3.connect(str(self.db_path), timeout=5, isolation_level=None)
        lock_conn.execute("BEGIN IMMEDIATE")
        results = []
        claimer = threading.Thread(
            target=lambda: results.append(
                self._backend(http_policy48.INTAKE_ROLE).claim_job("intake-blocked", 60)
            )
        )
        claimer.start()
        time.sleep(0.15)
        # While claim waits for the database write lock, wall clock crosses freeze_at.
        self.clock.set(WEEK16_FREEZE)
        lock_conn.execute("COMMIT")
        lock_conn.close()
        claimer.join(timeout=10)
        self.assertFalse(claimer.is_alive())
        self.assertEqual(results, [None])
        state = intake.get_job(job["id"])
        self.assertEqual(state["status"], "QUEUED")
        self.assertEqual(state["attempts"], 0)

        # Publication claim starts before deadline, waits for lock, then clock
        # crosses deadline_at. It must reject and expire with no claim attempt.
        self.clock.set("2026-12-23T16:29:50Z")
        lock_conn = sqlite3.connect(str(self.db_path), timeout=5, isolation_level=None)
        lock_conn.execute("BEGIN IMMEDIATE")
        pub_results = []
        publisher = threading.Thread(
            target=lambda: pub_results.append(
                self._backend(http_policy48.PUBLISHER_ROLE).claim_job("pub-blocked", 60)
            )
        )
        publisher.start()
        time.sleep(0.15)
        self.clock.set(WEEK16_DEADLINE)
        lock_conn.execute("COMMIT")
        lock_conn.close()
        publisher.join(timeout=10)
        self.assertFalse(publisher.is_alive())
        self.assertEqual(pub_results, [None])
        late = intake.get_job(job["id"])
        self.assertEqual(late["status"], "EXPIRED")
        self.assertEqual(late["last_error"], "DEADLINE_EXCEEDED")
        self.assertEqual(late["attempts"], 0)

    def test_concurrent_claims_single_winner_and_restart_recovery(self):
        intake = self._backend(http_policy48.INTAKE_ROLE)
        job = self._enqueue(intake)
        workers = 6
        barrier = threading.Barrier(workers)
        results = []
        lock = threading.Lock()

        def claim(index):
            backend = self._backend(http_policy48.INTAKE_ROLE)
            barrier.wait(timeout=10)
            result = backend.claim_job(f"intake-concurrent-{index}", 60)
            with lock:
                results.append(result)

        threads = [threading.Thread(target=claim, args=(i,)) for i in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        winners = [r for r in results if r is not None]
        self.assertEqual(len(winners), 1)
        state = intake.get_job(job["id"])
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["claimed_by"], winners[0]["claimed_by"])

        # Restart after lease expiry recovers the same job without duplication.
        self.clock.set("2026-12-23T15:07:01Z")
        recovered = self._backend(http_policy48.INTAKE_ROLE).claim_job("intake-restart", 60)
        self.assertEqual(recovered["id"], job["id"])
        self.assertEqual(recovered["claimed_by"], "intake-restart")
        self.assertEqual(recovered["attempts"], 2)

        # Concurrent publication claims at freeze still produce one winner.
        self.clock.set(WEEK16_FREEZE)
        pub_barrier = threading.Barrier(workers)
        pub_results = []

        def publish_claim(index):
            backend = self._backend(http_policy48.PUBLISHER_ROLE)
            pub_barrier.wait(timeout=10)
            result = backend.claim_job(f"pub-concurrent-{index}", 60)
            with lock:
                pub_results.append(result)

        pub_threads = [threading.Thread(target=publish_claim, args=(i,)) for i in range(workers)]
        for thread in pub_threads:
            thread.start()
        for thread in pub_threads:
            thread.join(timeout=20)
        pub_winners = [r for r in pub_results if r is not None]
        self.assertEqual(len(pub_winners), 1)
        final_state = intake.get_job(job["id"])
        self.assertEqual(final_state["attempts"], 3)
        self.assertEqual(final_state["claimed_by"], pub_winners[0]["claimed_by"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
