#!/usr/bin/env python3
"""Authentic free-source evidence acquisition for Unified NFL Research 4.2.

Research only. NO BET. Free public sources only:
- nflverse-data GitHub releases, with published digest/size verification;
- Open-Meteo Previous Runs archived forecasts (Wednesday lead-time rule);
- official NFL team pages, restricted to the official team domain catalog,
  with raw HTML SHA-256 and embedded publication time verification.

No paid service, API key, or production write is used. Missing or late
evidence fails closed and is never used as a pre-freeze adjustment.
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_bytes, sha256_file, sha256_text

PKG_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PKG_ROOT.parents[1]
for rel in (
    "scripts",
    "research/independent-audit",
    "research/selective-cohort-2.1",
    "research/causal-factor-attribution-2.3",
    "research/bfo-engine-1.0",
    "research/bfo-select-2.6",
    "research/injury-intelligence-1.1/scripts",
):
    path = str(REPO_ROOT / rel)
    if path not in sys.path:
        sys.path.insert(0, path)

import analyze_selective_cohort as r21  # noqa: E402
import audit_spec  # noqa: E402
import model_b_research2_fetch as fetch  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402
from injury_triage import assess as triage_assess  # noqa: E402
from live_predict import validate_snapshot  # noqa: E402

UTC = dt.timezone.utc
DEFAULT_NOW = lambda: dt.datetime.now(UTC)  # noqa: E731
OFFICIAL_CATALOG = REPO_ROOT / "data" / "model-c-official-team-domain-catalog.json"
DOMAIN_CATALOG: Dict[str, Any] = json.loads(OFFICIAL_CATALOG.read_text(encoding="utf-8"))
OFFICIAL_TEAM_HOSTS = set()
for _team, _info in DOMAIN_CATALOG.get("teams", {}).items():
    _host = urllib.parse.urlsplit(_info.get("newsIndex", "")).hostname
    if _host:
        OFFICIAL_TEAM_HOSTS.add(_host.lower())
        OFFICIAL_TEAM_HOSTS.add(_host.lower().removeprefix("www."))
        OFFICIAL_TEAM_HOSTS.add("www." + _host.lower().removeprefix("www."))
OFFICIAL_TEAM_HOSTS.update({"jaguars.com", "www.jaguars.com", "houstontexans.com", "www.houstontexans.com"})
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
DATE_PUBLISHED_RE = re.compile(r'"datePublished"\s*:\s*"([^"]+)"')
META_PUBLISHED_RES = (
    re.compile(r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']article:published_time["\']', re.I),
)


def _now_iso(now_fn: Callable[[], dt.datetime]) -> str:
    return iso_us(now_fn())


def _published_from_html(html: str) -> Optional[dt.datetime]:
    candidates = []
    m = DATE_PUBLISHED_RE.search(html)
    if m:
        candidates.append(m.group(1))
    for pattern in META_PUBLISHED_RES:
        m = pattern.search(html)
        if m:
            candidates.append(m.group(1))
    for raw in candidates:
        try:
            parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            continue
        return parsed.astimezone(UTC)
    return None


def _validate_official_url(url: str, allowed_hosts: Iterable[str], allow_insecure_loopback: bool = False) -> str:
    parsed = urllib.parse.urlsplit(str(url))
    host = (parsed.hostname or "").lower()
    scheme = parsed.scheme.lower()
    allow = {h.lower() for h in allowed_hosts}
    if allow_insecure_loopback and host in LOOPBACK_HOSTS:
        allow |= LOOPBACK_HOSTS
    if scheme == "https":
        pass
    elif scheme == "http" and allow_insecure_loopback and host in LOOPBACK_HOSTS:
        pass
    else:
        raise ArchiveError("UNTRUSTED_OFFICIAL_URL", "official evidence must use https")
    if host not in allow:
        raise ArchiveError("UNTRUSTED_OFFICIAL_HOST", host)
    return url


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: Iterable[str], allow_insecure_loopback: bool = False):
        super().__init__()
        self.allowed_hosts = {h.lower() for h in allowed_hosts}
        self.allow_insecure_loopback = allow_insecure_loopback

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_official_url(newurl, self.allowed_hosts, self.allow_insecure_loopback)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_get(url: str, allowed_hosts: Iterable[str], allow_insecure_loopback: bool,
              max_bytes: int = 1_000_000, timeout: int = 30) -> Tuple[bytes, str]:
    _validate_official_url(url, allowed_hosts, allow_insecure_loopback)
    opener = urllib.request.build_opener(_SameHostRedirectHandler(allowed_hosts, allow_insecure_loopback))
    request = urllib.request.Request(
        url, headers={"User-Agent": "ForecastEdge-Unified-Research-4.2 (official evidence)"}
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            final_url = response.geturl()
            _validate_official_url(final_url, allowed_hosts, allow_insecure_loopback)
            data = response.read(max_bytes + 1)
    except ArchiveError:
        raise
    except urllib.error.HTTPError as exc:
        raise ArchiveError("EVIDENCE_FETCH_FAILED", f"HTTP {exc.code}") from None
    except Exception as exc:
        raise ArchiveError("EVIDENCE_FETCH_FAILED", type(exc).__name__) from None
    if len(data) > max_bytes:
        raise ArchiveError("EVIDENCE_TOO_LARGE", f"limit {max_bytes}")
    return data, final_url


def acquire_official_page(url: str, *, game: str, team: str, player: str, status: str,
                          freeze_at: Any, now_fn: Callable[[], dt.datetime] = DEFAULT_NOW,
                          allowed_hosts: Optional[Iterable[str]] = None,
                          allow_insecure_loopback: bool = False,
                          max_bytes: int = 1_000_000,
                          opener=None) -> Dict[str, Any]:
    """Fetch and authenticate one official team page.

    Returns an evidence record with raw HTML, SHA-256, byte count, retrieved
    timestamp and parsed publication timestamp. Late or timestamp-missing pages
    are returned as REJECTED_* records and are never treated as usable evidence.
    """
    freeze = parse_utc(freeze_at)
    allow = set(OFFICIAL_TEAM_HOSTS if allowed_hosts is None else allowed_hosts)
    if opener is not None:
        _validate_official_url(url, allow, allow_insecure_loopback)
        raw, final_url = opener(url)
        data = raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
        if len(data) > max_bytes:
            raise ArchiveError("EVIDENCE_TOO_LARGE", f"limit {max_bytes}")
    else:
        data, final_url = _http_get(url, allow, allow_insecure_loopback, max_bytes)
    retrieved = now_fn()
    html = data.decode("utf-8", "replace")
    published = _published_from_html(html)
    if published is None:
        result = "REJECTED_UNVERIFIED"
        reason = "TIMESTAMP_MISSING"
        pre_freeze = False
    elif published >= freeze:
        result = "REJECTED_LATE"
        reason = "PUBLISHED_AT_OR_AFTER_CUTOFF"
        pre_freeze = False
    else:
        result = "VERIFIED"
        reason = None
        pre_freeze = True
    return {
        "game": game,
        "team": team,
        "player": player,
        "status": status,
        "official": True,
        "source": url,
        "final_url": final_url,
        "published": iso_us(published) if published else None,
        "retrieved_at": iso_us(retrieved),
        "sha256": sha256_bytes(data),
        "bytes": len(data),
        "evidence_type": "OFFICIAL_TEAM_PAGE",
        "raw_text": html,
        "pre_freeze": pre_freeze,
        "verification": result,
        "reason": reason,
        "http_status": 200,
    }


def acquire_official_sources(sources: Sequence[Dict[str, Any]], freeze_at: Any,
                             now_fn: Callable[[], dt.datetime] = DEFAULT_NOW,
                             allowed_hosts: Optional[Iterable[str]] = None,
                             allow_insecure_loopback: bool = False,
                             opener=None) -> Dict[str, Any]:
    """Acquire configured official pages and return records, accepted events, errors."""
    records: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    freeze = parse_utc(freeze_at)
    allowed_status = {
        "concussion_protocol", "injury_dnp", "questionable", "doubtful", "out",
        "cleared", "confirmed_starter", "conditional_backup", "healthy_verified",
    }
    for index, source in enumerate(sources or []):
        key = str(source.get("key") or f"official-{index}")
        try:
            if source.get("status") not in allowed_status:
                raise ArchiveError("UNKNOWN_STATUS", str(source.get("status")))
            record = acquire_official_page(
                str(source["url"]),
                game=str(source["game"]), team=str(source["team"]), player=str(source["player"]),
                status=str(source["status"]), freeze_at=freeze, now_fn=now_fn,
                allowed_hosts=allowed_hosts, allow_insecure_loopback=allow_insecure_loopback,
                opener=opener,
            )
            record["key"] = key
            records.append(record)
            if record["verification"] == "VERIFIED":
                events.append({
                    "game": record["game"], "team": record["team"], "player": record["player"],
                    "status": record["status"], "official": True, "source": record["source"],
                    "published": record["published"], "evidence_type": "OFFICIAL_TEAM_PAGE",
                    "sha256": record["sha256"],
                })
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            errors.append({"key": key, "code": str(code), "detail": str(exc)[:300]})
    return {"records": records, "verified_events": events, "errors": errors}


def verify_sources_manifest(manifest_path: Path, base_dir: Path) -> Dict[str, Any]:
    """Verify every file listed in an Injury Intelligence sources_manifest.json."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("sources") if isinstance(manifest.get("sources"), list) else manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ArchiveError("MANIFEST_INVALID", "sources list missing")
    checked = []
    errors = []
    for entry in entries:
        name = entry.get("file") or entry.get("name")
        path = base_dir / str(name)
        if not path.exists():
            errors.append(f"missing:{name}")
            continue
        data = path.read_bytes()
        digest = sha256_bytes(data)
        if digest != entry.get("sha256"):
            errors.append(f"sha256:{name}")
        if "bytes" in entry and int(entry["bytes"]) != len(data):
            errors.append(f"bytes:{name}")
        checked.append({
            "file": name, "sha256": digest, "bytes": len(data),
            "url": entry.get("source_url") or entry.get("url"),
        })
    if errors:
        raise ArchiveError("MANIFEST_MISMATCH", "; ".join(errors[:10]))
    return {
        "manifest_path": str(manifest_path), "manifest_sha256": sha256_file(manifest_path),
        "files_verified": len(checked), "files": checked,
    }


def verify_nflverse_cache_manifest(cache_dir: Path) -> Dict[str, Any]:
    """Verify cached nflverse raw files against input_manifest.json."""
    cache = Path(cache_dir)
    manifest_path = cache / "input_manifest.json"
    if not manifest_path.exists():
        raise ArchiveError("MANIFEST_MISSING", str(manifest_path))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ArchiveError("MANIFEST_INVALID", "files list missing")
    errors = []
    verified = []
    for entry in entries:
        name = entry.get("name")
        path = cache / str(name)
        if not path.exists():
            errors.append(f"missing:{name}")
            continue
        data = path.read_bytes()
        digest = sha256_bytes(data)
        if digest != entry.get("sha256"):
            errors.append(f"sha256:{name}")
        if "bytes" in entry and int(entry["bytes"]) != len(data):
            errors.append(f"bytes:{name}")
        if entry.get("published_digest") and entry.get("digest_match") is False:
            errors.append(f"published_digest:{name}")
        verified.append({
            "evidence_key": f"nflverse:{name}",
            "source": "nflverse-data GitHub releases",
            "url": entry.get("url") or fetch.RELEASE,
            "kind": "NFLVERSE_FILE",
            "retrieved_at": manifest.get("retrieved_at_utc") or manifest.get("generated_at_utc"),
            "published_at": entry.get("github_asset_updated_at_utc"),
            "sha256": digest,
            "bytes": len(data),
            "published_digest": entry.get("published_digest"),
            "published_size_match": entry.get("published_size_match"),
            "metadata": {
                "tag": entry.get("tag"),
                "digest_match": entry.get("digest_match"),
                "github_asset_id": entry.get("github_asset_id"),
            },
        })
    weather_name = manifest.get("weather_file")
    if weather_name:
        weather_path = cache / str(weather_name)
        if not weather_path.exists():
            errors.append(f"missing:{weather_name}")
        else:
            wdata = weather_path.read_bytes()
            if sha256_bytes(wdata) != manifest.get("weather_file_sha256"):
                errors.append(f"sha256:{weather_name}")
            else:
                verified.append({
                    "evidence_key": f"nflverse_weather:{weather_name}",
                    "source": "Open-Meteo Previous Runs API",
                    "url": "https://previous-runs-api.open-meteo.com/v1/forecast",
                    "kind": "WEATHER_ARCHIVE",
                    "retrieved_at": manifest.get("retrieved_at_utc") or manifest.get("generated_at_utc"),
                    "published_at": None,
                    "sha256": sha256_bytes(wdata),
                    "bytes": len(wdata),
                    "metadata": {"weather_games": manifest.get("weather_games"), "model": manifest.get("weather_model")},
                })
    if errors:
        raise ArchiveError("MANIFEST_MISMATCH", "; ".join(errors[:10]))
    return {
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "files_verified": len(verified),
        "entries": verified,
        "retrieved_at_utc": manifest.get("retrieved_at_utc") or manifest.get("generated_at_utc"),
    }


def fetch_nflverse_raw(cache_dir: Path, now_fn: Callable[[], dt.datetime] = DEFAULT_NOW) -> Dict[str, Any]:
    """Fetch raw nflverse files from free GitHub releases and verify published digests.

    This is the live worker acquisition path. It does not fetch the historical
    weather cache; week weather is acquired separately with the Wednesday rule.
    """
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    retrieved_at = iso_us(now_fn())
    urls = {"games.csv.gz": ("schedules", fetch.RELEASE + "schedules/games.csv.gz"),
            "injuries_2023.csv.gz": ("injuries", fetch.RELEASE + "injuries/injuries_2023.csv.gz")}
    for year in range(2023, 2027):
        urls[f"stats_team_week_{year}.csv.gz"] = ("stats_team", fetch.RELEASE + f"stats_team/stats_team_week_{year}.csv.gz")
        urls[f"stats_player_week_{year}.csv.gz"] = ("stats_player", fetch.RELEASE + f"stats_player/stats_player_week_{year}.csv.gz")
        urls[f"snap_counts_{year}.csv.gz"] = ("snap_counts", fetch.RELEASE + f"snap_counts/snap_counts_{year}.csv.gz")
        # In v2 the injuries release uses one file per season; keep the existing 2023 name only
        # when present so the manifest remains compatible with the research cache.
        if year > 2023:
            urls[f"injuries_{year}.csv.gz"] = ("injuries", fetch.RELEASE + f"injuries/injuries_{year}.csv.gz")
    assets_doc = fetch.release_asset_metadata()
    assets_path = cache / "github_release_assets.json"
    assets_path.write_text(json.dumps(assets_doc, indent=2) + "\n", encoding="utf-8")
    manifest: Dict[str, Any] = {
        "generated_at_utc": retrieved_at,
        "retrieved_at_utc": retrieved_at,
        "note": "Raw free nflverse-data inputs; SHA-256 and published release digest/size verified.",
        "files": [],
        "github_release_assets_file": "github_release_assets.json",
        "github_release_assets_sha256": sha256_file(assets_path),
    }
    for name, (tag, url) in urls.items():
        path = cache / name
        data = path.read_bytes() if path.exists() else fetch.fetch(url)
        if not path.exists():
            path.write_bytes(data)
        digest = sha256_bytes(data)
        asset = assets_doc.get("releases", {}).get(tag, {}).get("assets", {}).get(name, {})
        published = asset.get("api_digest")
        if not published and asset.get("html_published_sha256"):
            published = "sha256:" + asset["html_published_sha256"]
        digest_match = None
        if published:
            digest_match = str(published).lower() == "sha256:" + digest
            if not digest_match:
                raise ArchiveError("PUBLISHED_DIGEST_MISMATCH", name)
        size_match = None if asset.get("size") is None else int(asset["size"]) == len(data)
        if size_match is False:
            raise ArchiveError("PUBLISHED_SIZE_MISMATCH", name)
        manifest["files"].append({
            "name": name, "tag": tag, "url": url, "bytes": len(data), "sha256": digest,
            "github_asset_id": asset.get("asset_id"),
            "github_asset_updated_at_utc": asset.get("updated_at"),
            "published_digest": published, "digest_match": digest_match,
            "published_size_match": size_match,
        })
    (cache / "input_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_live_week_snapshots(season: int, week: int, cache_dir: Path,
                              out_path: Path, now_fn: Callable[[], dt.datetime] = DEFAULT_NOW) -> Dict[str, Any]:
    """Build authentic Wednesday snapshots from verified free cache + Open-Meteo."""
    cache = Path(cache_dir)
    audit_spec.load_calibration(REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json")
    games = r21.load_research_games(cache)
    completed = [g for g in games if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")]
    targets = [
        g for g in games
        if int(g["season"]) == int(season) and int(g["week"]) == int(week)
        and g.get("home_score") in (None, "") and g.get("away_score") in (None, "")
    ]
    targets.sort(key=lambda g: (g["date"], str(g["game_id"])))
    if not targets:
        raise ArchiveError("NO_TARGET_GAMES", f"{season} week {week}")
    freeze_values = {str(g["wednesday_freeze_utc"]) for g in targets}
    if len(freeze_values) != 1:
        raise ArchiveError("FREEZE_MISMATCH", "target games have different Wednesday freezes")
    freeze = parse_utc(next(iter(freeze_values)))
    for game in targets:
        if parse_utc(str(game["date"])) <= freeze:
            raise ArchiveError("INVALID_SCHEDULE", f"{game['game_id']} kickoff is not after freeze")
    weather_doc = r21.fetch_wednesday_weather(targets)
    weather_path = Path(out_path).with_name(f"weather_{season}_week{int(week):02d}.json")
    weather_bytes = (json.dumps(weather_doc, indent=1, sort_keys=True) + "\n").encode("utf-8")
    weather_path.write_bytes(weather_bytes)
    weather_games = weather_doc.get("games") or {}
    for game in targets:
        row = weather_games.get(str(game["game_id"]))
        if not row or not row.get("available_at_utc"):
            raise ArchiveError("WEATHER_MISSING", str(game["game_id"]))
        if parse_utc(row["available_at_utc"]) >= parse_utc(str(game["wednesday_freeze_utc"])):
            raise ArchiveError("WEATHER_LATE", str(game["game_id"]))
    team_stats = prep.load_team_stats(cache, r21.SEASONS)
    player_stats = prep.load_player_stats(cache, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache, r21.SEASONS)
    injuries = prep.load_injuries(cache, r21.SEASONS)
    snapshots = []
    forbidden = 0
    timestamp_errors = []
    for game in targets:
        snap = r21.build_wednesday_features(game, completed, weather_doc, team_stats, player_stats, snap_counts, injuries)
        forbidden += len(find_forbidden_keys(snap))
        try:
            r21.validate_wednesday_evidence(snap)
        except Exception as exc:
            timestamp_errors.append(str(exc))
        snapshots.append(snap)
    if forbidden or timestamp_errors:
        raise ArchiveError("SNAPSHOT_VALIDATION_FAILED", f"forbidden={forbidden} timestamp_errors={len(timestamp_errors)}")
    document = {"games": snapshots}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    meta = {
        "season": int(season), "week": int(week), "game_count": len(snapshots),
        "freeze_utc": iso_us(freeze),
        "earliest_kickoff_utc": min(iso_us(g["date"]) for g in targets),
        "latest_kickoff_utc": max(iso_us(g["date"]) for g in targets),
        "snapshots_path": str(out_path), "snapshots_sha256": sha256_file(out_path),
        "snapshots_bytes": out_path.stat().st_size,
        "weather_path": str(weather_path), "weather_sha256": sha256_bytes(weather_bytes),
        "weather_bytes": len(weather_bytes), "weather_games": len(weather_games),
        "weather_source": weather_doc.get("source"), "weather_model": weather_doc.get("model"),
        "acquired_at_utc": iso_us(now_fn()),
        "outcomes_read": False,
        "all_games_unplayed_in_source_cache": True,
        "forbidden_outcome_or_market_keys": forbidden,
        "timestamp_errors": len(timestamp_errors),
    }
    return {"document": document, "meta": meta, "weather_doc": weather_doc, "targets": targets}


def validate_snapshot_document(document: Dict[str, Any], freeze_at: Any,
                               expected_week: Optional[int] = None) -> Dict[str, Any]:
    """Validate every snapshot through the unchanged live interface rules."""
    if not isinstance(document, dict) or not isinstance(document.get("games"), list) or not document["games"]:
        raise ArchiveError("SNAPSHOT_DOCUMENT_INVALID", "games list required")
    freeze = parse_utc(freeze_at)
    seen = set()
    summary = []
    for snapshot in document["games"]:
        if not isinstance(snapshot, dict):
            raise ArchiveError("SNAPSHOT_INVALID", "snapshot must be an object")
        if expected_week is not None and int(snapshot.get("week", -1)) != int(expected_week):
            raise ArchiveError("SNAPSHOT_WEEK_MISMATCH", str(snapshot.get("game_id")))
        game_id = str(snapshot.get("game_id"))
        if not game_id or game_id in seen:
            raise ArchiveError("SNAPSHOT_INVALID", f"duplicate or missing game_id {game_id}")
        seen.add(game_id)
        if find_forbidden_keys(snapshot):
            raise ArchiveError("FORBIDDEN_OBJECT_KEY", game_id)
        info = validate_snapshot(snapshot, "wednesday_1100_et")
        if parse_utc(info["freeze_utc"]) != freeze:
            raise ArchiveError("FREEZE_MISMATCH", game_id)
        if info.get("all_evidence_before_freeze") is not True:
            raise ArchiveError("EVIDENCE_NOT_PRE_FREEZE", game_id)
        if parse_utc(snapshot["date"]) <= freeze:
            raise ArchiveError("INVALID_SCHEDULE", game_id)
        summary.append({
            "game_id": game_id, "week": int(snapshot["week"]),
            "kickoff_utc": iso_us(snapshot["date"]),
            "freeze_utc": info["freeze_utc"],
        })
    return {
        "valid": True, "count": len(summary),
        "freeze_utc": iso_us(freeze),
        "earliest_kickoff_utc": min(row["kickoff_utc"] for row in summary),
        "latest_kickoff_utc": max(row["kickoff_utc"] for row in summary),
        "games": summary,
    }


def injury_triage_from_events(events: Sequence[Dict[str, Any]], freeze_at: Any,
                              scopes: Sequence[Dict[str, str]]) -> Dict[str, Any]:
    """Run unchanged Injury Intelligence 1.1 triage as separate metadata; no points."""
    freeze_s = iso_us(freeze_at)
    results = []
    for scope in scopes:
        result = triage_assess(events, scope, freeze_s)
        results.append(result)
    return {
        "engine_points_applied": 0.0,
        "apply_to_engine": False,
        "research_only": True,
        "wager": "NO BET",
        "players": results,
    }


def collect_committed_evidence() -> Dict[str, Any]:
    """Verify committed authentic Week 15 evidence and source manifests."""
    injury = REPO_ROOT / "research" / "injury-intelligence-1.1"
    official_path = injury / "data" / "week15_official_evidence.json"
    official = json.loads(official_path.read_text(encoding="utf-8"))
    freeze = parse_utc(official.get("freeze_utc"))
    for fetch_row in official.get("source_fetches", []):
        if fetch_row.get("url") not in official.get("_allowed", []) and not str(fetch_row.get("url", "")).startswith("https://"):
            raise ArchiveError("UNTRUSTED_OFFICIAL_URL", str(fetch_row.get("url")))
    # Verify embedded source HTML hashes are well formed and timestamps parse.
    for row in official.get("source_fetches", []):
        if not re.match(r"^[0-9a-f]{64}$", str(row.get("html_sha256", ""))):
            raise ArchiveError("MANIFEST_INVALID", "official html hash missing")
        parse_utc(row["published"])
        parse_utc(row["fetched_at_utc"])
    source_manifest_path = injury / "data" / "sources_manifest.json"
    dataset_manifest_path = injury / "data" / "dataset_manifest.json"
    dataset = json.loads(dataset_manifest_path.read_text(encoding="utf-8"))
    for name, entry in (dataset.get("files") or {}).items():
        path = injury / "data" / name
        if not path.exists() or sha256_file(path) != entry.get("sha256"):
            raise ArchiveError("MANIFEST_MISMATCH", f"dataset:{name}")
    snapshot_path = injury / "inputs" / "bfo_week15_source.json"
    if sha256_file(snapshot_path) != "0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156":
        raise ArchiveError("MANIFEST_MISMATCH", "bfo_week15_source.json")
    record_time = iso_us(dt.datetime.now(UTC))
    entries = []
    entries.append({
        "evidence_key": "committed:injuries:sources_manifest",
        "source": "committed nflverse source manifest (authentic acquisition cached outside Git)",
        "url": "https://github.com/nflverse/nflverse-data/releases",
        "kind": "MANIFEST",
        "retrieved_at": official.get("fetched_at_utc") or record_time,
        "published_at": None,
        "sha256": sha256_file(source_manifest_path),
        "bytes": source_manifest_path.stat().st_size,
        "metadata": json.loads(source_manifest_path.read_text(encoding="utf-8")),
    })
    entries.append({
        "evidence_key": "committed:injuries:official_evidence",
        "source": "official Jaguars and Texans pages (Jaguars pre-freeze; Texans late rejected)",
        "url": "https://www.jaguars.com/news/tight-timeline-liam-coen-gives-update-on-trevor-lawrence-day-after-week-14-win-over-steelers",
        "kind": "OFFICIAL_TEAM_PAGE",
        "retrieved_at": official.get("fetched_at_utc") or record_time,
        "published_at": next((r["published"] for r in official.get("source_fetches", []) if "jaguars.com" in r.get("url", "")), None),
        "sha256": sha256_file(official_path),
        "bytes": official_path.stat().st_size,
        "metadata": {
            "verified_pre_freeze_starter_confirmation": official.get("verified_pre_freeze_starter_confirmation"),
            "source_fetches": official.get("source_fetches", []),
        },
    })
    triage = injury_triage_from_events(
        official.get("events", []), freeze,
        [
            {"game": "2026_15_JAX_HOU", "team": "JAX", "player": "Trevor Lawrence"},
            {"game": "2026_15_JAX_HOU", "team": "JAX", "player": "Quinn Ewers"},
        ],
    )
    return {
        "official_evidence": official,
        "official_evidence_sha256": sha256_file(official_path),
        "snapshot_path": snapshot_path,
        "snapshot_sha256": sha256_file(snapshot_path),
        "freeze_utc": iso_us(freeze),
        "evidence_entries": entries,
        "injury_triage": triage,
    }


def live_acquire_evidence(season: int, week: int, cache_dir: Path, out_dir: Path,
                          official_sources: Sequence[Dict[str, Any]], freeze_at: Any,
                          now_fn: Callable[[], dt.datetime] = DEFAULT_NOW) -> Dict[str, Any]:
    """Live free-source acquisition used by the persistent worker."""
    cache = Path(cache_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fetch_nflverse_raw(cache, now_fn=now_fn)
    nflverse = verify_nflverse_cache_manifest(cache)
    built = build_live_week_snapshots(season, week, cache, out_dir / f"week{int(week):02d}_snapshots.json", now_fn=now_fn)
    official = acquire_official_sources(official_sources, freeze_at, now_fn=now_fn)
    snapshots_path = Path(built["meta"]["snapshots_path"])
    return {
        "mode": "live_free_sources",
        "document": built["document"],
        "meta": built["meta"],
        "snapshots_sha256": sha256_file(snapshots_path),
        "evidence_entries": nflverse["entries"] + [
            {
                "evidence_key": "weather:week_targets",
                "source": built["meta"]["weather_source"] or "Open-Meteo Previous Runs API",
                "url": "https://previous-runs-api.open-meteo.com/v1/forecast",
                "kind": "WEATHER_ARCHIVE",
                "retrieved_at": built["meta"]["acquired_at_utc"],
                "published_at": None,
                "sha256": built["meta"]["weather_sha256"],
                "bytes": built["meta"]["weather_bytes"],
                "metadata": {"weather_games": built["meta"]["weather_games"], "model": built["meta"]["weather_model"]},
            }
        ],
        "official": official,
        "nflverse_manifest_sha256": nflverse["manifest_sha256"],
    }


def committed_staging_evidence() -> Dict[str, Any]:
    """Load the authentic committed Week 15 staging snapshots and evidence."""
    collected = collect_committed_evidence()
    document = json.loads(collected["snapshot_path"].read_text(encoding="utf-8"))
    validation = validate_snapshot_document(document, collected["freeze_utc"], expected_week=15)
    built = {
        "mode": "committed_authentic_staging",
        "document": document,
        "meta": {
            "season": 2026, "week": 15, "game_count": validation["count"],
            "freeze_utc": validation["freeze_utc"],
            "earliest_kickoff_utc": validation["earliest_kickoff_utc"],
            "latest_kickoff_utc": validation["latest_kickoff_utc"],
            "snapshots_path": str(collected["snapshot_path"]),
            "snapshots_sha256": collected["snapshot_sha256"],
            "snapshots_bytes": collected["snapshot_path"].stat().st_size,
        },
        "snapshots_sha256": collected["snapshot_sha256"],
        "evidence_entries": collected["evidence_entries"],
        "injury_triage": collected["injury_triage"],
        "official": {
            "records": [],
            "verified_events": [],
            "errors": [],
            "committed_official_evidence_sha256": collected["official_evidence_sha256"],
        },
    }
    return built
