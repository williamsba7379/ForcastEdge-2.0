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
    snapshots_sha = sha256_text(canonical_json(document))
    nflverse_text = json.dumps({"season": 2026, "week": 16, "games": len(document["games"])}, sort_keys=True)
    weather_text = json.dumps({
        "week": 16, "games": len(document["games"]), "source": "Open-Meteo Previous Runs API",
        "model": "jma_seamless", "all_before_freeze": True,
    }, sort_keys=True)
    official_html = (
        "<html><head><title>Week 16 practice update</title>"
        "<meta property=\"article:published_time\" content=\"2026-12-23T13:00:00Z\"></head>"
        "<body>Research fixture official team page before the freeze.</body></html>"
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


def enqueue_week16_job(archive, built: dict, *, key: str = "research48-job-1",
                       slot: str = "research48-w16-a") -> dict:
    freeze = parse_utc(WEEK16_FREEZE)
    deadline = parse_utc(WEEK16_DEADLINE)
    kickoff = parse_utc(min(iso_us(parse_utc(g["date"])) for g in built["document"]["games"]))
    return archive.enqueue_job(
        key, 2026, 16, slot, freeze, deadline, kickoff, week16_job_spec(built, slot),
    )
