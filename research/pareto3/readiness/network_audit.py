#!/usr/bin/env python3
"""Research-only live network audit for the Pareto 3.0 pilot.

Checks, with real network calls:
- Open-Meteo Previous Runs API by fetching a separate historical Week 16
  fixture (2025 season) with the pinned pre-cutoff lead rule. It never writes
  a pilot snapshot and never touches the real Week 16 cache.
- Every required nflverse GitHub release asset (17 files) through release API
  metadata and an HTTP HEAD download probe.
- ESPN schedule reachability on the production host and the alternate public
  host, with Week 16 game-ID coverage on the alternate host.
- GitHub API repository reachability and whether a separate reviewer account
  and reviewer-owned repository are available.

It writes no lock, receipt, grade, production file or cache file. Research only.
NO BET. This does not open the Dec 22-23 capture window.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import stat
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from live_adapter import iso_z, parse_utc, pilot_window
import analyze_selective_cohort as r21
from schedule_verify import TEAM_ABBRS
from custody import COLLECTOR_REPO

RELEASES = {
    "schedules": ["games.csv.gz"],
    "stats_team": [f"stats_team_week_{year}.csv.gz" for year in range(2023, 2027)],
    "stats_player": [f"stats_player_week_{year}.csv.gz" for year in range(2023, 2027)],
    "snap_counts": [f"snap_counts_{year}.csv.gz" for year in range(2023, 2027)],
    "injuries": [f"injuries_{year}.csv.gz" for year in range(2023, 2027)],
}
RELEASE_BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
GITHUB_API = "https://api.github.com"
ESPN_PRIMARY = (
    "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
    "?dates=2026&seasontype=2&week=16"
)
ESPN_ALTERNATE = (
    "https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
    "?dates=2026&seasontype=2&week=16"
)
OPEN_METEO_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
USER_AGENT = "ForecastEdge-Pareto3-NetworkAudit"


def _http_probe(url: str, *, method: str = "HEAD", timeout: int = 30,
                token: Optional[str] = None) -> Dict[str, Any]:
    """Return status and timing only; never log headers that could hold secrets."""
    started = time.monotonic()
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, */*"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if method == "HEAD":
                body = b""
            else:
                body = response.read(1_000_000)
            return {
                "url": url,
                "method": method,
                "http_status": response.status,
                "content_type": response.headers.get("content-type"),
                "content_length": response.headers.get("content-length"),
                "final_host": response.geturl().split("/")[2],
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "bytes_read": len(body),
            }
    except urllib.error.HTTPError as exc:
        return {
            "url": url,
            "method": method,
            "http_status": exc.code,
            "error": str(exc),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except Exception as exc:
        return {
            "url": url,
            "method": method,
            "http_status": None,
            "error": str(exc),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }


def _get_json(url: str, token: Optional[str] = None, timeout: int = 30) -> Tuple[int, Any]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json" if "api.github.com" in url else "application/json",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, {"error": str(exc)}


def historical_weather_fixture(cache_dir: Path) -> Tuple[List[Dict[str, Any]], datetime]:
    """Build a separate 2025 Week 16 fixture; never uses 2026 target games."""
    games = r21.load_research_games(cache_dir)
    fixture = [
        g for g in games
        if str(g.get("season")) == "2025" and int(g.get("week", -1)) == 16
    ]
    if len(fixture) != 16:
        raise RuntimeError(f"expected 16 historical 2025 Week 16 games, got {len(fixture)}")
    teams = set()
    for game in fixture:
        if str(game.get("home")) not in TEAM_ABBRS or str(game.get("away")) not in TEAM_ABBRS:
            raise RuntimeError(f"historical fixture has unknown team: {game.get('game_id')}")
        teams.update([str(game["home"]), str(game["away"])])
    if len(teams) != 32:
        raise RuntimeError("historical fixture does not contain all 32 teams once")
    freezes = {parse_utc(str(g["wednesday_freeze_utc"])) for g in fixture}
    if len(freezes) != 1:
        raise RuntimeError("historical fixture has inconsistent Wednesday freeze times")
    return sorted(fixture, key=lambda g: str(g["game_id"])), next(iter(freezes))


def validate_historical_weather(doc: Dict[str, Any], targets: List[Dict[str, Any]],
                                freeze: datetime) -> Dict[str, Any]:
    """Validate the historical API response relationally, not as a live capture."""
    if not isinstance(doc, dict) or not isinstance(doc.get("games"), dict):
        raise ValueError("weather response has no games mapping")
    generated = parse_utc(str(doc.get("generated_at_utc")))
    if generated.tzinfo is None:
        raise ValueError("weather generated_at_utc lacks timezone")
    expected = {str(g["game_id"]) for g in targets}
    got = set(doc["games"])
    if got != expected:
        raise ValueError(
            f"historical weather coverage mismatch: missing={sorted(expected - got)} "
            f"extra={sorted(got - expected)}"
        )
    leads = {}
    for target in targets:
        gid = str(target["game_id"])
        entry = doc["games"][gid]
        kickoff = parse_utc(str(target["date"]))
        available = parse_utc(str(entry.get("available_at_utc")))
        valid = parse_utc(str(entry.get("forecast_hour_utc")))
        if not (available < freeze):
            raise ValueError(f"{gid}: historical issue time is not before fixture freeze")
        if not (available <= valid <= kickoff):
            raise ValueError(f"{gid}: historical weather times are out of order")
        if valid != kickoff.replace(minute=0, second=0, microsecond=0):
            raise ValueError(f"{gid}: historical forecast hour is not the kickoff hour")
        lead_days = entry.get("lead_days")
        if type(lead_days) is not int or not (1 <= lead_days <= 7):
            raise ValueError(f"{gid}: invalid lead_days")
        if entry.get("lead_time_hours") != lead_days * 24:
            raise ValueError(f"{gid}: lead metadata disagrees")
        for key in ("temp_f", "wind_mph", "precip_mm"):
            value = entry.get(key)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"{gid}: {key} is not finite")
            if key in ("wind_mph", "precip_mm") and value < 0:
                raise ValueError(f"{gid}: {key} is negative")
        if entry.get("model") != r21.WEATHER_MODEL:
            raise ValueError(f"{gid}: unexpected weather model")
        if not str(entry.get("source") or "").strip():
            raise ValueError(f"{gid}: missing weather source")
        leads[gid] = lead_days
    values = list(doc["games"].values())
    return {
        "games": len(values),
        "teams": 32,
        "fixture_freeze_utc": iso_z(freeze),
        "api_generated_at_utc": iso_z(generated),
        "lead_days_by_game": leads,
        "min_lead_days": min(leads.values()),
        "max_lead_days": max(leads.values()),
        "wind_mph_range": [min(v["wind_mph"] for v in values), max(v["wind_mph"] for v in values)],
        "temp_f_range": [min(v["temp_f"] for v in values), max(v["temp_f"] for v in values)],
        "precip_mm_range": [min(v["precip_mm"] for v in values), max(v["precip_mm"] for v in values)],
    }


def probe_weather(cache_dir: Path) -> Dict[str, Any]:
    started = time.monotonic()
    try:
        targets, freeze = historical_weather_fixture(cache_dir)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            doc = r21.fetch_wednesday_weather(targets)
        summary = validate_historical_weather(doc, targets, freeze)
        fixture_hash = hashlib.sha256(
            json.dumps(targets, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return {
            "status": "PASS",
            "fixture": {
                "season": 2025,
                "week": 16,
                "description": "Historical Week 16 regular-season fixture, separate from 2026 Week 16",
                "targets_sha256": fixture_hash,
                "game_ids": [str(g["game_id"]) for g in targets],
                "cache_games_file": str(cache_dir / "games.csv.gz"),
            },
            "endpoint": OPEN_METEO_URL,
            "model": r21.WEATHER_MODEL,
            "validation": summary,
            "retrieval_log": doc.get("retrieval_log", []),
            "api_stdout": [line for line in buffer.getvalue().splitlines() if line.strip()],
            "response_sha256": hashlib.sha256(
                json.dumps(doc["games"], sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "note": "Historical network fixture only. No 2026 weather snapshot or pilot lock was written.",
        }
    except Exception as exc:
        return {
            "status": "FAIL",
            "endpoint": OPEN_METEO_URL,
            "error": str(exc),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }


def probe_nflverse() -> Dict[str, Any]:
    releases = {}
    failures = []
    for tag, names in RELEASES.items():
        status, doc = _get_json(f"{GITHUB_API}/repos/nflverse/nflverse-data/releases/tags/{tag}")
        if status != 200 or not isinstance(doc, dict):
            releases[tag] = {"api_status": status, "error": doc.get("error") if isinstance(doc, dict) else doc}
            failures.append(f"nflverse release {tag} API HTTP {status}")
            continue
        by_name = {a.get("name"): a for a in doc.get("assets", []) if isinstance(a, dict)}
        assets = []
        for name in names:
            meta = by_name.get(name)
            item: Dict[str, Any] = {"name": name, "tag": tag}
            if meta is None:
                item["status"] = "FAIL"
                item["error"] = "asset missing from release metadata"
                failures.append(f"nflverse asset missing: {tag}/{name}")
            else:
                url = meta.get("browser_download_url") or (RELEASE_BASE + f"{tag}/{name}")
                probe = _http_probe(url, method="HEAD")
                if probe.get("http_status") != 200:
                    fallback = _http_probe(url, method="GET")
                    # Range GET can return 200 after reading only the configured cap.
                    probe = fallback if fallback.get("http_status") == 200 else probe
                item.update({
                    "size": meta.get("size"),
                    "updated_at": meta.get("updated_at"),
                    "api_digest": meta.get("digest"),
                    "download_url": url,
                    "probe": probe,
                    "status": "PASS" if probe.get("http_status") == 200 else "FAIL",
                })
                if item["status"] != "PASS":
                    failures.append(f"nflverse asset unreachable: {tag}/{name} HTTP {probe.get('http_status')}")
            assets.append(item)
        releases[tag] = {
            "api_status": status,
            "release_updated_at": doc.get("updated_at"),
            "assets": assets,
        }
    return {
        "status": "PASS" if not failures else "FAIL",
        "release_count": len(RELEASES),
        "required_asset_count": sum(len(v) for v in RELEASES.values()),
        "reachable_asset_count": sum(
            1 for r in releases.values() for a in r.get("assets", []) if a.get("status") == "PASS"
        ),
        "releases": releases,
        "failures": failures,
    }


def probe_espn(schedule_path: Path) -> Dict[str, Any]:
    primary = _http_probe(ESPN_PRIMARY, method="GET")
    alt_status, alt_doc = _get_json(ESPN_ALTERNATE)
    approved = json.loads(schedule_path.read_text(encoding="utf-8"))
    weeks = [w for w in approved.get("weeks", []) if int(w.get("week", -1)) == 16]
    expected_ids = {str(g["id"]) for g in weeks[0]["games"]} if len(weeks) == 1 else set()
    alt: Dict[str, Any] = {"url": ESPN_ALTERNATE, "http_status": alt_status}
    alt_ok = False
    if alt_status == 200 and isinstance(alt_doc, dict):
        events = alt_doc.get("events", [])
        got_ids = {str(e.get("id")) for e in events if isinstance(e, dict)}
        alt.update({
            "event_count": len(events),
            "week": (alt_doc.get("week") or {}).get("number"),
            "season": (alt_doc.get("season") or {}).get("year"),
            "missing_game_ids": sorted(expected_ids - got_ids),
            "extra_game_ids": sorted(got_ids - expected_ids),
            "all_16_approved_ids_present": len(expected_ids) == 16 and got_ids == expected_ids,
        })
        alt_ok = alt["all_16_approved_ids_present"]
    else:
        alt["error"] = alt_doc.get("error") if isinstance(alt_doc, dict) else None
    return {
        "status": "PASS" if primary.get("http_status") == 200 and alt_ok else "ATTENTION",
        "primary_production_host": {
            **primary,
            "note": "Production scripts use this host. A 403 from this machine blocks production-host fetches from here.",
        },
        "alternate_public_host": alt,
        "alternate_host_reachable_with_week16_slate": alt_ok,
        "approved_schedule_snapshot": {
            "path": str(schedule_path),
            "sha256": hashlib.sha256(schedule_path.read_bytes()).hexdigest(),
            "updated_at": approved.get("updatedAt"),
            "week16_games": len(expected_ids),
        },
    }


def _identity(token: Optional[str], label: str) -> Dict[str, Any]:
    if not token:
        return {"label": label, "token_present": False}
    try:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
        }
        def get(url: str) -> Any:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                return json.load(r)
        user = get(f"{GITHUB_API}/user")
        repos = get(f"{GITHUB_API}/user/repos?per_page=100&affiliation=owner,collaborator,organization_member")
        orgs = get(f"{GITHUB_API}/user/orgs")
        return {
            "label": label,
            "token_present": True,
            "login": user.get("login"),
            "id": user.get("id"),
            "type": user.get("type"),
            "repos": [
                {"full_name": r.get("full_name"), "private": r.get("private"),
                 "owner": (r.get("owner") or {}).get("login")}
                for r in repos if isinstance(r, dict)
            ],
            "orgs": [o.get("login") for o in orgs if isinstance(o, dict)],
        }
    except Exception as exc:
        return {"label": label, "token_present": True, "error": str(exc)}


def probe_github_identity() -> Dict[str, Any]:
    collector = _identity(os.environ.get("GH_PUSH_TOKEN"), "collector_token")
    reviewer = _identity(os.environ.get("GH_RECEIPT_TOKEN"), "reviewer_token_env")
    owner = COLLECTOR_REPO.split("/", 1)[0]
    reviewer_ok = False
    reason = ""
    if not reviewer.get("token_present"):
        reason = (
            "GH_RECEIPT_TOKEN is not set. No separate reviewer GitHub account is connected. "
            "The only available account is the collector account " + str(collector.get("login")) + "."
        )
    elif reviewer.get("error"):
        reason = "Reviewer token check failed: " + str(reviewer["error"])
    else:
        login = str(reviewer.get("login") or "")
        collector_login = str(collector.get("login") or "")
        owned = [
            r["full_name"] for r in reviewer.get("repos", [])
            if str(r.get("owner") or "").casefold() == login.casefold()
            and str(r.get("full_name") or "").split("/", 1)[0].casefold() == login.casefold()
        ]
        if not login or login.casefold() == collector_login.casefold():
            reason = "Reviewer token belongs to the collector account; independence fails."
        elif login.casefold() == owner.casefold():
            reason = "Reviewer token belongs to the collector repository owner; independence fails."
        elif not owned:
            reason = "Reviewer account has no owned repository for the receipt."
        else:
            reviewer_ok = True
            reason = "Separate reviewer account owns at least one repository: " + ", ".join(owned)
    return {
        "collector": collector,
        "reviewer": reviewer,
        "collector_repository": COLLECTOR_REPO,
        "collector_repository_owner": owner,
        "independent_reviewer_account_and_repo_available": reviewer_ok,
        "reason": reason,
        "repo_api": _http_probe(f"{GITHUB_API}/repos/{COLLECTOR_REPO}", method="GET"),
        "note": "No account was created. The reviewer must supply their own GitHub account and repository.",
    }


def run_audit(cache_dir: Path, schedule_path: Path) -> Dict[str, Any]:
    checked_at = datetime.now(timezone.utc)
    weather = probe_weather(cache_dir)
    nflverse = probe_nflverse()
    espn = probe_espn(schedule_path)
    identity = probe_github_identity()
    window_start, cutoff = pilot_window(16)
    blockers: List[str] = []
    if weather.get("status") != "PASS":
        blockers.append("Open-Meteo historical weather fixture failed: " + str(weather.get("error")))
    if nflverse.get("status") != "PASS":
        blockers.extend(nflverse.get("failures", []))
    if not espn.get("alternate_host_reachable_with_week16_slate"):
        blockers.append("ESPN alternate public host did not return the approved Week 16 slate.")
    if espn.get("primary_production_host", {}).get("http_status") != 200:
        blockers.append(
            "ESPN production scoreboard host site.api.espn.com returned HTTP "
            + str(espn.get("primary_production_host", {}).get("http_status"))
            + " from this machine; use the approved schedule snapshot and alternate ESPN host, or refresh from a reachable network."
        )
    if not identity.get("independent_reviewer_account_and_repo_available"):
        blockers.append("No independent reviewer-owned GitHub account and repository are available in this session.")
    core_ok = (
        weather.get("status") == "PASS"
        and nflverse.get("status") == "PASS"
        and espn.get("alternate_host_reachable_with_week16_slate") is True
        and identity.get("collector", {}).get("login") is not None
    )
    return {
        "status": "PASS_WITH_BLOCKERS" if core_ok and blockers else ("PASS" if core_ok else "FAIL"),
        "warning": "Research only. NO BET. No real Week 16 lock or snapshot was created.",
        "checked_at_utc": iso_z(checked_at),
        "real_window": {
            "open": iso_z(window_start),
            "cutoff": iso_z(cutoff),
            "window_open": False,
            "note": "This audit runs before the real window; it does not capture live inputs.",
        },
        "weather_api_historical_fixture": weather,
        "nflverse_release_assets": nflverse,
        "espn_schedule": espn,
        "github_identity_and_reviewer": identity,
        "blockers": blockers,
        "summary": {
            "historical_weather_fetch": weather.get("status"),
            "nflverse_assets": f"{nflverse.get('reachable_asset_count')}/{nflverse.get('required_asset_count')}",
            "espn_primary_http": espn.get("primary_production_host", {}).get("http_status"),
            "espn_alternate_week16_ok": espn.get("alternate_host_reachable_with_week16_slate"),
            "independent_reviewer_available": identity.get("independent_reviewer_account_and_repo_available"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_cache = Path(__file__).resolve().parents[5] / "modelb_work" / "cache_r2_6"
    parser.add_argument("--cache-dir", type=Path, default=default_cache)
    parser.add_argument("--schedule", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    schedule_path = args.schedule or (Path(__file__).resolve().parents[3] / "data" / "nfl-schedule.json")
    result = run_audit(args.cache_dir, schedule_path)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "summary": result["summary"],
        "blockers": result["blockers"],
        "out": str(args.out) if args.out else None,
    }, indent=2, sort_keys=True))
    return 0 if result["status"].startswith("PASS") else 1


if __name__ == "__main__":
    raise SystemExit(main())
