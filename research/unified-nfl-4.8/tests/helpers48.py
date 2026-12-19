"""Shared local test helpers for Unified NFL Research 4.8."""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
TESTS47 = BASE47 / "tests"
for _p in (str(PKG), str(BASE45), str(BASE47), str(TESTS47)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import canonical_json, iso_us, parse_utc, sha256_bytes, sha256_text  # noqa: E402
from attestation import DOCUMENT_HASH_VERSION, document_sha256, pinned_engine_revision, slate_sha256, slate_game_ids  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402
from helpers47 import (  # noqa: E402,F401
    BASE_URL,
    JWT_SECRET,
    MutableClock,
    PUBLISHABLE_KEY,
    CaptureTransport,
    mint_jwt,
)

WEEK16_FREEZE = "2026-12-23T16:00:00Z"
WEEK16_DEADLINE = "2026-12-23T16:30:00Z"
RECEIPT_KEY = "unit-test-only-receipt-key-0123456789abcdef01234567"
ATTESTATION_KEY = "unit-test-only-attestation-key-0123456789abcdef012345"
TICK_KEY = "unit-test-only-tick-key-0123456789abcdef0123456789abcdef"
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$")


def _shift_iso(value, days: int):
    if isinstance(value, dict):
        return {k: _shift_iso(v, days) for k, v in value.items()}
    if isinstance(value, list):
        return [_shift_iso(v, days) for v in value]
    if isinstance(value, str) and ISO_RE.match(value):
        parsed = parse_utc(value)
        shifted = parsed + dt.timedelta(days=days)
        if value.endswith("Z") and "." not in value:
            return shifted.strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso_us(shifted)
    return value


def week16_fixture() -> dict:
    """Local Week 16 fixture from the preserved Week 15 committed snapshot.

    Only dates, week label and game_id prefix are shifted by 7 days. Numeric
    model inputs and the unchanged engine/Select 2.4 path are preserved.
    """
    import evidence as evidence45

    base = evidence45.committed_staging_evidence()
    document = copy.deepcopy(base["document"])
    for game in document["games"]:
        game["week"] = 16
        game["game_id"] = str(game["game_id"]).replace("2026_15_", "2026_16_", 1)
        shifted = _shift_iso(game, 7)
        game.clear()
        game.update(shifted)
    freeze = parse_utc(WEEK16_FREEZE)
    kickoffs = sorted(iso_us(parse_utc(game["date"])) for game in document["games"])
    snapshots_sha = document_sha256(document)
    slate_ids = slate_game_ids(document)
    slate_sha = slate_sha256(slate_ids)
    engine_revision = pinned_engine_revision()
    manifest_sha = SourceAuthenticator().manifest_sha256
    nflverse_text = json.dumps({"season": 2026, "week": 16, "games": len(document["games"])}, sort_keys=True)
    weather_text = json.dumps({
        "week": 16, "games": len(document["games"]), "source": "Open-Meteo Previous Runs API",
        "model": "jma_seamless", "all_before_freeze": True,
    }, sort_keys=True)
    official_html = (
        "<html><head><title>Week 16 practice update</title>"
        "<meta property=\"article:published_time\" content=\"2026-12-23T13:00:00Z\"></head>"
        "<body>Jacksonville Jaguars head coach said Test Player is questionable for "
        "Sunday's Week 16 game against the Texans in the 2026 season.</body></html>"
    )
    entries = [
        {
            "evidence_key": "nflverse:week16_schedule.json",
            "source": "nflverse-data GitHub releases",
            "url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
            "kind": "NFLVERSE_FILE", "publisher": "nflverse-data",
            "retrieved_at": "2026-12-23T15:00:00Z", "published_at": "2026-12-20T10:00:00Z",
            "sha256": sha256_text(nflverse_text), "bytes": len(nflverse_text.encode("utf-8")),
            "raw_text": nflverse_text,
            "metadata": {"fixture": "week16", "schedule_games": 16},
        },
        {
            "evidence_key": "nflverse:week16_binary.dat",
            "source": "nflverse-data GitHub releases",
            "url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/week16_extra.dat",
            "kind": "NFLVERSE_FILE", "publisher": "nflverse-data",
            "retrieved_at": "2026-12-23T15:02:00Z", "published_at": "2026-12-20T10:00:00Z",
            "sha256": sha256_text("week16 binary content stored as bytes, not raw_text"),
            "bytes": len("week16 binary content stored as bytes, not raw_text".encode("utf-8")),
            "content_bytes": "week16 binary content stored as bytes, not raw_text",
            "metadata": {"fixture": "week16", "binary": True},
        },
        {
            "evidence_key": "weather:week_targets",
            "source": "Open-Meteo Previous Runs API",
            "url": "https://previous-runs-api.open-meteo.com/v1/forecast",
            "kind": "WEATHER_ARCHIVE", "publisher": "Open-Meteo",
            "retrieved_at": "2026-12-23T15:05:00Z", "published_at": None,
            "sha256": sha256_text(weather_text), "bytes": len(weather_text.encode("utf-8")),
            "raw_text": weather_text,
            "metadata": {"weather_games": len(document["games"]), "model": "jma_seamless"},
        },
    ]
    official_record = {
        "key": "w16-jaguars-update",
        "source": "https://www.jaguars.com/news/week16-test-update",
        "publisher": "official NFL team site",
        "retrieved_at": "2026-12-23T14:00:00Z",
        "published": "2026-12-23T13:00:00Z",
        "sha256": sha256_text(official_html),
        "bytes": len(official_html.encode("utf-8")),
        "raw_text": official_html,
        "verification": "VERIFIED", "pre_freeze": True,
        "content_verified": True,
        "content_verification": {
            "verified": True, "code": "OFFICIAL_CONTENT_VERIFIED",
            "player_supported": True, "team_supported": True, "status_supported": True,
            "game_supported": True, "team_evidence": "jaguars", "status_evidence": "questionable",
            "game_evidence": "2026 season; week 16; jax; hou", "attribution": "single_segment", "missing": [],
        },
        "game": "2026_16_JAX_HOU", "team": "JAX", "player": "Test Player",
        "status": "questionable", "reason": "fixture", "http_status": 200,
    }
    return {
        "mode": "live_free_sources",
        "document": document,
        "meta": {
            "season": 2026, "week": 16, "game_count": len(document["games"]),
            "freeze_utc": iso_us(freeze),
            "earliest_kickoff_utc": kickoffs[0],
            "latest_kickoff_utc": kickoffs[-1],
            "snapshots_sha256": snapshots_sha,
            "snapshots_bytes": len(canonical_json(document).encode("utf-8")),
            "acquired_at_utc": "2026-12-23T15:10:00Z",
            "outcomes_read": False,
        },
        "snapshots_sha256": snapshots_sha,
        "document_sha256": snapshots_sha,
        "document_hash_version": DOCUMENT_HASH_VERSION,
        "slate_sha256": slate_sha,
        "slate_game_ids": slate_ids,
        "slate_count": len(slate_ids),
        "engine_revision": engine_revision,
        "source_manifest_sha256": manifest_sha,
        "evidence_entries": entries,
        "official": {
            "records": [official_record], "verified_events": [], "errors": [],
        },
        "injury_triage": None,
    }


def week16_job_spec(built: dict, slot: str = "research48-w16-a") -> dict:
    freeze = parse_utc(WEEK16_FREEZE)
    deadline = parse_utc(WEEK16_DEADLINE)
    kickoffs = sorted(iso_us(parse_utc(g["date"])) for g in built["document"]["games"])
    return {
        "research_only": True, "wager": "NO BET", "bet": "NO BET",
        "season": 2026, "week": 16, "slot": slot,
        "freeze_utc": iso_us(freeze), "deadline_utc": iso_us(deadline),
        "kickoffs": kickoffs,
        "slate": [
            {"game_id": g["game_id"], "home": g.get("home"), "away": g.get("away"),
             "kickoff": iso_us(parse_utc(g["date"]))}
            for g in built["document"]["games"]
        ],
        "evidence": {"mode": "live_free_sources", "official_sources": []},
        "hypothetical_qb_scenarios": [],
    }


def fixture_snapshot_builder(fixture: dict, clock):
    """Local snapshot builder that writes a pretty-printed document file."""
    def build(season, week, cache_dir, out_path, now_fn=None):
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pretty = json.dumps(fixture["document"], indent=2, sort_keys=True) + "\n"
        out_path.write_text(pretty, encoding="utf-8")
        weather_path = out_path.with_name(f"weather_{season}_week{int(week):02d}.json")
        weather_bytes = json.dumps({
            "games": {g["game_id"]: {"available_at_utc": "2026-12-20T12:00:00Z"}
                      for g in fixture["document"]["games"]},
        }, indent=1, sort_keys=True).encode("utf-8") + b"\n"
        weather_path.write_bytes(weather_bytes)
        meta = dict(fixture["meta"])
        meta.update({
            "snapshots_path": str(out_path),
            "snapshots_sha256": document_sha256(fixture["document"]),
            "snapshots_bytes": len(canonical_json(fixture["document"]).encode("utf-8")),
            "weather_path": str(weather_path),
            "weather_sha256": sha256_bytes(weather_bytes),
            "weather_bytes": len(weather_bytes),
            "weather_games": len(fixture["document"]["games"]),
            "weather_source": "Open-Meteo Previous Runs API",
            "weather_model": "jma_seamless",
            "acquired_at_utc": iso_us(parse_utc(clock())),
        })
        if int(meta["week"]) != int(week):
            raise AssertionError("fixture week mismatch")
        if iso_us(parse_utc(meta["freeze_utc"])) != iso_us(parse_utc(WEEK16_FREEZE)):
            raise AssertionError("fixture freeze mismatch")
        return {"document": fixture["document"], "meta": meta, "targets": []}
    return build


def fixture_expected_slate(fixture: dict):
    def expected(job, cache_dir):
        return [{"game_id": g["game_id"], "kickoff": g["date"]}
                for g in fixture["document"]["games"]]
    return expected


def fixture_transport(verified_html: str, late_html: str | None = None,
                      *, redirect_once: bool = False):
    """Scripted independent-source transport; returns (transport, seen_urls)."""
    seen: list[str] = []
    nflverse_prefix = "https://github.com/nflverse/nflverse-data/releases/download/"

    def transport(url: str, timeout: int = 30):
        seen.append(url)
        if "jaguars.com/news/" in url:
            return 200, {}, verified_html.encode("utf-8")
        if late_html is not None and "houstontexans.com/news/" in url:
            return 200, {}, late_html.encode("utf-8")
        if url.startswith(nflverse_prefix):
            if redirect_once and "games.csv.gz" in url and "redirected=1" not in url:
                return 302, {"Location": url + "?redirected=1"}, b""
            return 200, {"Last-Modified": "Sun, 20 Dec 2026 10:00:00 GMT"}, (
                "mock-free-public-bytes:" + url
            ).encode("utf-8")
        raise AssertionError(f"unexpected transport URL: {url}")

    return transport, seen


def enqueue_week16_job(archive, built: dict, *, key: str = "research48-job-1",
                       slot: str = "research48-w16-a") -> dict:
    freeze = parse_utc(WEEK16_FREEZE)
    deadline = parse_utc(WEEK16_DEADLINE)
    kickoff = parse_utc(min(iso_us(parse_utc(g["date"])) for g in built["document"]["games"]))
    return archive.enqueue_job(
        key, 2026, 16, slot, freeze, deadline, kickoff, week16_job_spec(built, slot),
    )
