#!/usr/bin/env python3
"""Independent signer acquisition-to-publication integration (local only).

The signer independently fetches allowlisted HTTPS URLs through a scripted
transport, builds and signs the canonical prediction document binding, and
persists inputs through the intake role. A fresh publication-only worker with
no signing key publishes from persisted evidence after freeze.
"""
from __future__ import annotations

import copy
import gzip
import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(BASE47), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive48 import GuardedArchive48, LocalArchive48  # noqa: E402
from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_bytes  # noqa: E402
from attestation import SigningKeyCustody, document_sha256  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, MutableClock, RECEIPT_KEY, WEEK16_FREEZE,
    fixture_expected_slate, fixture_snapshot_builder, fixture_transport,
    week16_fixture, week16_job_spec,
)
import prefreeze48  # noqa: E402
import signer48  # noqa: E402
import worker48  # noqa: E402
from worker import WorkerConfig  # noqa: E402

VERIFIED_HTML = (
    "<html><head><title>Week 16 practice update</title>"
    "<meta property=\"article:published_time\" content=\"2026-12-23T13:00:00Z\">"
    "</head><body>Jacksonville Jaguars head coach said Verified Player is questionable for "
    "Sunday's Week 16 game against the Texans in the 2026 season.</body></html>"
)
LATE_HTML = (
    "<html><head><title>Late update</title>"
    "<meta property=\"article:published_time\" content=\"2026-12-23T16:10:00Z\">"
    "</head><body>Published after the freeze cutoff; must be rejected.</body></html>"
)
OFFICIAL_SOURCES = [
    {
        "key": "w16-jaguars-verified",
        "url": "https://www.jaguars.com/news/week16-verified-update",
        "game": "2026_16_JAX_HOU", "team": "JAX", "player": "Verified Player",
        "status": "questionable",
    },
    {
        "key": "w16-texans-late",
        "url": "https://www.houstontexans.com/news/week16-late-update",
        "game": "2026_16_JAX_HOU", "team": "HOU", "player": "Late Player",
        "status": "questionable",
    },
]


class AcquisitionToPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "integration.sqlite3"
        self.cache_dir = self.root / "cache"
        self.work_dir = self.root / "work"
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.fixture = week16_fixture()

    def tearDown(self):
        self.tmp.cleanup()

    def _intake(self, spec):
        backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=ATTESTATION_KEY, role="bfo_research_intake",
        )
        archive = GuardedArchive48(
            backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        kickoff = parse_utc(min(iso_us(parse_utc(g["date"]))
                                for g in self.fixture["document"]["games"]))
        job = backend.enqueue_job(
            "research48-integration-1", 2026, 16, "research48-w16-integration",
            parse_utc(WEEK16_FREEZE), parse_utc("2026-12-23T16:30:00Z"),
            kickoff, spec,
        )
        transport, seen = fixture_transport(VERIFIED_HTML, LATE_HTML, redirect_once=True)
        fetcher = signer48.StrictHttpsFetcher(transport=transport, clock=self.clock)
        signer = signer48.IndependentSigner48(
            SigningKeyCustody(ATTESTATION_KEY), fetcher, clock=self.clock,
            snapshot_builder=fixture_snapshot_builder(self.fixture, self.clock),
            expected_slate_fn=fixture_expected_slate(self.fixture),
            work_root=self.work_dir, cache_root=self.cache_dir, env={},
        )
        return backend, archive, job, signer, seen

    def test_signer_intake_then_publication_from_persisted_inputs_only(self):
        spec = week16_job_spec(self.fixture, slot="research48-w16-integration")
        spec["evidence"]["official_sources"] = copy.deepcopy(OFFICIAL_SOURCES)
        backend, archive, job, signer, seen = self._intake(spec)
        with mock.patch.object(signer48.fetch2, "fetch",
                               side_effect=AssertionError("signer must use its strict fetcher")):
            intake = signer.process_job(archive, job)
        self.assertEqual(intake["status"], "EVIDENCE_COMMITTED", intake.get("reason"))
        self.assertEqual(intake["committed"], 19)
        # Independent retrieval touched approved HTTPS URLs only.
        self.assertGreaterEqual(len(seen), 19)
        self.assertTrue(all(u.startswith("https://") for u in seen))
        self.assertTrue(any(u.endswith("games.csv.gz?redirected=1") for u in seen))

        inputs = backend.get_prefreeze_inputs(job["id"])
        self.assertEqual(len(inputs), 19)
        input_keys = {row["input_key"] for row in inputs}
        self.assertIn("official:w16-jaguars-verified", input_keys)
        self.assertNotIn("official:w16-texans-late", input_keys)
        self.assertTrue(any(k.startswith("nflverse:") for k in input_keys))
        self.assertIn("weather:week_targets", input_keys)
        rows = backend.get_evidence(job["id"])
        self.assertEqual(len(rows), 19)
        self.assertTrue(all(r["status"] == "VERIFIED" and bool(r["pre_freeze"]) for r in rows))
        self.assertNotIn("official:w16-texans-late", {r["evidence_key"] for r in rows})
        nflverse_row = next(r for r in rows if r["evidence_key"].startswith("nflverse:"))
        self.assertEqual(nflverse_row["published_at"], "2026-12-20T10:00:00.000000Z")

        stored = backend.get_prefreeze_bundle(job["id"])
        bundle = json.loads(stored["bundle_text"])
        self.assertEqual(len(bundle["official"]["records"]), 1)
        self.assertEqual(bundle["official"]["records"][0]["key"], "w16-jaguars-verified")
        self.assertTrue(bundle["official"]["records"][0]["content_verified"])
        self.assertTrue(bundle["official"]["records"][0]["content_verification"]["verified"])
        self.assertEqual(bundle["research48"]["version"], "bfo_research48.bundle.v2")
        self.assertEqual(bundle["research48"]["input_count"], 19)
        self.assertEqual(len(bundle["research48"]["inputs"]), 19)
        self.assertEqual(len(bundle["official"]["verified_events"]), 1)

        # Pretty-printed snapshot file bytes differ from the canonical document
        # hash, yet deserialize to the exact canonical document and hash.
        snapshot_path = Path(bundle["meta"]["snapshots_path"])
        file_bytes = snapshot_path.read_bytes()
        pretty_doc = json.loads(file_bytes.decode("utf-8"))
        canonical_text = canonical_json(pretty_doc)
        self.assertNotEqual(canonical_text, file_bytes.decode("utf-8"))
        self.assertEqual(document_sha256(pretty_doc), stored["document_sha256"])
        self.assertEqual(bundle["research48"]["document_canonical_text"], canonical_text)
        self.assertNotEqual(sha256_bytes(file_bytes), stored["document_sha256"])
        self.assertEqual(bundle["document_sha256"], bundle["meta"]["snapshots_sha256"])
        self.assertEqual(bundle["document_hash_version"], "bfo_research48.document.v1")
        self.assertEqual(stored["slate_sha256"], bundle["slate_sha256"])

        info = prefreeze48.load_persisted_bundle(backend, job["id"], attestor_key=ATTESTATION_KEY)
        self.assertEqual(info["input_count"], 19)
        self.assertEqual(info["document_sha256"], stored["document_sha256"])

        # Missing or tampered evidence rows fail complete-coverage checks.
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows[:-1], info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_COVERAGE_MISMATCH")
        tampered = [dict(r) for r in rows]
        tampered[0]["sha256"] = "0" * 64
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(tampered, info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_BINDING_MISMATCH")

        # Post-freeze fresh publication-only worker/archive with no signing key.
        self.clock.set("2026-12-23T16:05:00Z")
        fresh_backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=None, role="bfo_research_publisher",
        )
        fresh_archive = GuardedArchive48(
            fresh_backend, now_fn=self.clock, prospective=True,
            publication_only=True,
        )
        fresh_worker = worker48.ResearchWorker48(
            fresh_archive,
            WorkerConfig(
                worker_id="worker-publish", receipt_key=RECEIPT_KEY,
                live_acquisition=False, work_dir=self.work_dir,
                cache_dir=self.cache_dir, lease_seconds=300,
            ),
            clock=self.clock,
        )
        self.assertIsNone(getattr(fresh_worker, "attestor", None))
        with mock.patch.object(signer48.fetch2, "fetch",
                               side_effect=AssertionError("no live fetch after freeze")), \
             mock.patch.object(signer48.evidence45, "_http_get",
                               side_effect=AssertionError("no live HTTP after freeze")):
            published = fresh_worker.run_once()
        self.assertEqual(published["status"], "RESEARCH_ONLY", published.get("reason"))
        self.assertTrue(published["published_from_persisted_inputs"])
        self.assertFalse(published["acquisition_after_freeze"])
        self.assertFalse(published["signing_key_present"])
        self.assertEqual(published["bundle_sha256"], stored["bundle_sha256"])
        self.assertEqual(published["document_sha256"], stored["document_sha256"])
        self.assertEqual(published["slate_sha256"], stored["slate_sha256"])
        self.assertEqual(published["prediction_input_sha256"], stored["prediction_input_sha256"])
        self.assertEqual(published["count"], 16)
        self.assertEqual(published["selected_count"], 16)
        self.assertEqual(published["wager"], "NO BET")
        binding = fresh_backend.get_publication_binding(job["id"])
        prefreeze48.assert_published_binding(binding, info)
        self.assertEqual(binding["input_count"], 19)
        self.assertEqual(binding["document_sha256"], stored["document_sha256"])
        self.assertEqual(binding["slate_sha256"], stored["slate_sha256"])
        card = json.loads(fresh_backend.get_card(job["id"])["card_text"])
        self.assertEqual(card["evidence"]["document_sha256"], stored["document_sha256"])
        self.assertEqual(card["evidence"]["slate_sha256"], stored["slate_sha256"])
        self.assertEqual(card["evidence"]["pre_freeze_verified_count"], 19)
        self.assertEqual(card["evidence"]["attestation_count"], 19)
        self.assertNotIn("official:w16-texans-late", json.dumps(card))
        self.assertEqual(fresh_backend.get_job(job["id"])["status"], "ARCHIVED")

        # Duplicate publication is rejected/blocked without a second card.
        self.assertEqual(fresh_worker.run_once()["status"], "IDLE")
        self.assertEqual(fresh_backend.counts()["archive_cards"], 1)
        self.assertEqual(fresh_backend.counts()["archive_receipts"], 1)

    def test_default_acquisition_and_snapshot_builder_path_without_injected_builder(self):
        # No snapshot_builder or expected_slate_fn: exercise the real default
        # nflverse download, default slate derivation, default live snapshot
        # builder and default Open-Meteo weather parsing. Only the network
        # boundary (HTTPS transport and weather fetch_url) is scripted.
        target_id = "2026_16_JAX_HOU"
        kickoff = iso_us(parse_utc("2026-12-27T18:00:00Z"))
        game_header = (
            "game_id,season,week,game_type,gameday,gametime,home_team,away_team,"
            "home_score,away_score,roof,home_rest,away_rest,spread_line,total_line,"
            "home_qb_name,away_qb_name\n"
        )
        game_row = f"{target_id},2026,16,REG,2026-12-27,13:00,HOU,JAX,,,,7,7,,,\n"
        gz_games = gzip.compress((game_header + game_row).encode("utf-8"))
        gz_empty = gzip.compress(b"")
        official_html = (
            "<html><head><title>Default path update</title>"
            "<meta property=\"article:published_time\" content=\"2026-12-23T13:00:00Z\">"
            "</head><body>Jacksonville Jaguars said Verified Player is questionable for "
            "Sunday's Week 16 game against the Texans in the 2026 season.</body></html>"
        )
        seen = []

        def transport(url: str, timeout: int = 30):
            seen.append(url)
            if url.startswith("https://www.jaguars.com/news/"):
                return 200, {"Last-Modified": "Wed, 23 Dec 2026 13:00:00 GMT"}, official_html.encode("utf-8")
            if url.startswith("https://github.com/nflverse/nflverse-data/releases/download/"):
                filename = url.split("?", 1)[0].rsplit("/", 1)[-1]
                body = gz_games if filename == "games.csv.gz" else gz_empty
                return 200, {"Last-Modified": "Sun, 20 Dec 2026 10:00:00 GMT"}, body
            raise AssertionError(f"unexpected URL: {url}")

        def fake_weather_fetch(url: str, timeout: int = 180):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            lats = query["latitude"][0].split(",")
            start_date = query["start_date"][0]
            hourly = {"time": [f"{start_date}T18:00"]}
            for day in range(1, 8):
                hourly[f"temperature_2m_previous_day{day}"] = [40.0]
                hourly[f"wind_speed_10m_previous_day{day}"] = [5.0]
                hourly[f"precipitation_previous_day{day}"] = [0.0]
            payload = [{"hourly": hourly} for _ in lats]
            return json.dumps(payload if len(payload) > 1 else payload[0]).encode("utf-8")

        official_sources = [{
            "key": "default-jaguars",
            "url": "https://www.jaguars.com/news/default-path-update",
            "game": target_id, "team": "JAX", "player": "Verified Player",
            "status": "questionable",
        }]
        spec = {
            "research_only": True, "wager": "NO BET", "bet": "NO BET",
            "season": 2026, "week": 16, "slot": "research48-default-path",
            "freeze_utc": iso_us(parse_utc(WEEK16_FREEZE)),
            "deadline_utc": iso_us(parse_utc("2026-12-23T16:30:00Z")),
            "kickoffs": [kickoff],
            "slate": [{"game_id": target_id, "home": "HOU", "away": "JAX", "kickoff": kickoff}],
            "evidence": {"mode": "live_free_sources", "official_sources": official_sources},
            "hypothetical_qb_scenarios": [],
        }
        backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=ATTESTATION_KEY, role="bfo_research_intake",
        )
        archive = GuardedArchive48(
            backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        job = backend.enqueue_job(
            "research48-default-path", 2026, 16, "research48-default-path",
            parse_utc(WEEK16_FREEZE), parse_utc("2026-12-23T16:30:00Z"),
            parse_utc(kickoff), spec,
        )
        signer = signer48.IndependentSigner48(
            SigningKeyCustody(ATTESTATION_KEY),
            signer48.StrictHttpsFetcher(transport=transport, clock=self.clock),
            clock=self.clock, work_root=self.work_dir,
            cache_root=self.cache_dir, env={},
        )
        self.assertIsNone(signer.snapshot_builder)
        self.assertIsNone(signer.expected_slate_fn)
        with mock.patch.object(signer48.evidence45.r21, "fetch_url", side_effect=fake_weather_fetch), \
             mock.patch.object(signer48.fetch2, "fetch",
                               side_effect=AssertionError("default signer must use strict fetcher")):
            result = signer.process_job(archive, job)
        self.assertEqual(result["status"], "EVIDENCE_COMMITTED", result.get("reason"))
        self.assertEqual(result["committed"], 19)
        self.assertEqual(len(seen), 18)  # 17 nflverse files plus one official page
        self.assertTrue(any(".csv.gz" in url for url in seen))
        self.assertTrue(any("previous-runs-api.open-meteo.com" not in url for url in seen))
        inputs = backend.get_prefreeze_inputs(job["id"])
        keys = {row["input_key"] for row in inputs}
        self.assertEqual(len(inputs), 19)
        self.assertIn("weather:week_targets", keys)
        self.assertIn("official:default-jaguars", keys)
        self.assertEqual(sum(1 for key in keys if key.startswith("nflverse:")), 17)
        bundle = json.loads(backend.get_prefreeze_bundle(job["id"])["bundle_text"])
        self.assertEqual(len(bundle["document"]["games"]), 1)
        self.assertEqual(bundle["document"]["games"][0]["game_id"], target_id)
        self.assertEqual(bundle["research48"]["slate_game_ids"], [target_id])
        self.assertEqual(bundle["official"]["records"][0]["content_verified"], True)
        self.assertIn("weather_path", bundle["meta"])
        self.assertTrue(Path(bundle["meta"]["weather_path"]).is_file())
        self.assertTrue(Path(bundle["meta"]["snapshots_path"]).is_file())
        self.assertEqual(bundle["meta"]["weather_games"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
