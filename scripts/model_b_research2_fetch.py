#!/usr/bin/env python3
"""Fetch and authenticate free public inputs for Model B Research 2.0.

Sources (no paid service, no API key):
- nflverse-data GitHub release assets for 2023-2026:
  schedules/games.csv.gz, stats_team, stats_player, snap_counts, injuries.
- Open-Meteo Previous Runs API (JMA GSM/MSM seamless) with an explicit fixed
  24-hour lead time for the archived forecast valid at each kickoff hour.

The script stores raw bytes unchanged, computes SHA-256, records GitHub release
asset metadata, and checks any published digest/size before writing the input
manifest. It does not modify production data or models.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

RELEASE = "https://github.com/nflverse/nflverse-data/releases/download/"
API_TAGS = ("injuries", "schedules", "stats_team", "stats_player", "snap_counts")
USER_AGENT = "ForecastEdge-Model-B-Research-2.0"
WEATHER_MODEL = "jma_seamless"
WEATHER_LEAD_HOURS = 24

COORD = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4010), "BAL": (39.2779, -76.6227),
    "BUF": (42.7738, -78.7868), "CAR": (35.2251, -80.8528), "CHI": (41.8623, -87.6167),
    "CIN": (39.0955, -84.5160), "CLE": (41.5061, -81.6995), "DAL": (32.7473, -97.0945),
    "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3240, -81.6373),
    "KC": (39.0489, -94.4839), "LV": (36.0908, -115.1833), "LAC": (33.9535, -118.3392),
    "LAR": (33.9535, -118.3392), "MIA": (25.9580, -80.2389), "MIN": (44.9736, -93.2581),
    "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158),
    "SEA": (47.5952, -122.3316), "SF": (37.4033, -121.9694), "TB": (27.9759, -82.5033),
    "TEN": (36.1665, -86.7713), "WAS": (38.9077, -76.8645),
}
ALIAS = {"LA": "LAR"}


def fetch(url: str, timeout: int = 120, accept: Optional[str] = None) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError("unreachable")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def release_asset_metadata() -> Dict[str, Any]:
    """Fetch GitHub release asset metadata (size/date/digest) for provenance."""
    out: Dict[str, Any] = {"retrieved_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                           "releases": {}}
    for tag in API_TAGS:
        api_url = f"https://api.github.com/repos/nflverse/nflverse-data/releases/tags/{tag}"
        raw = fetch(api_url, 60, "application/vnd.github+json")
        rel = json.loads(raw)
        assets = {}
        for a in rel.get("assets", []):
            assets[a["name"]] = {
                "asset_id": a.get("id"), "name": a.get("name"), "size": a.get("size"),
                "updated_at": a.get("updated_at"), "browser_download_url": a.get("browser_download_url"),
                "api_digest": a.get("digest"),
            }
        # Fallback: the release asset HTML lists sha256 for some assets whose
        # API digest is null.
        html_url = f"https://github.com/nflverse/nflverse-data/releases/expanded_assets/{tag}"
        try:
            page = fetch(html_url, 60).decode("utf-8", "replace")
        except Exception:
            page = ""
        for name, asset in assets.items():
            if asset.get("api_digest"):
                continue
            marker = f"/releases/download/{tag}/{name}"
            idx = page.find(marker)
            if idx < 0:
                continue
            window = page[idx:idx + 1800]
            match = re.search(r"sha256:([0-9a-fA-F]{64})", window)
            if match:
                asset["html_published_sha256"] = match.group(1).lower()
        out["releases"][tag] = {
            "tag": tag, "release_updated_at": rel.get("updated_at"),
            "release_published_at": rel.get("published_at"), "assets": assets,
        }
    return out


def read_games_for_weather(cache: Path) -> List[Dict[str, str]]:
    with gzip.open(cache / "games.csv.gz", "rt", encoding="utf-8", errors="replace", newline="") as handle:
        return [r for r in csv.DictReader(handle)
                if r.get("season") in ("2023", "2024", "2025", "2026")
                and r.get("game_type") == "REG" and r.get("gametime")
                and r.get("home_score") not in ("", None) and r.get("away_score") not in ("", None)]


def build_weather(cache: Path, games: List[Dict[str, str]]) -> Dict[str, Any]:
    by_season: Dict[str, List[Tuple[str, str, dt.datetime]]] = {}
    for r in games:
        stamp = dt.datetime.fromisoformat(f"{r['gameday']}T{r['gametime']}").replace(tzinfo=dt.timezone.utc)
        home = ALIAS.get(r["home_team"], r["home_team"])
        if home in COORD:
            by_season.setdefault(r["season"], []).append((r["game_id"], home, stamp))
    teams = sorted(COORD)
    game_weather: Dict[str, Any] = {}
    retrieval_log = []
    for season in ("2023", "2024", "2025", "2026"):
        targets = by_season.get(season, [])
        if not targets:
            continue
        start = min(stamp.date() for _, _, stamp in targets).isoformat()
        end = max(stamp.date() for _, _, stamp in targets).isoformat()
        by_home: Dict[str, Dict[str, Tuple[Any, Any, Any]]] = {}
        for i in range(0, len(teams), 8):
            batch = teams[i:i + 8]
            params = {
                "latitude": ",".join(str(COORD[t][0]) for t in batch),
                "longitude": ",".join(str(COORD[t][1]) for t in batch),
                "start_date": start, "end_date": end,
                "hourly": "temperature_2m_previous_day1,wind_speed_10m_previous_day1,precipitation_previous_day1",
                "models": WEATHER_MODEL, "timezone": "UTC",
                "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "mm",
            }
            url = "https://previous-runs-api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
            raw = json.loads(fetch(url, 180))
            objs = raw if isinstance(raw, list) else [raw]
            for team, obj in zip(batch, objs):
                h = obj.get("hourly") or {}
                names = {
                    "temperature_2m_previous_day1": "temperature_2m_previous_day1",
                    "wind_speed_10m_previous_day1": "wind_speed_10m_previous_day1",
                    "precipitation_previous_day1": "precipitation_previous_day1",
                }
                times = h.get("time", [])
                for j, tm in enumerate(times):
                    vals = tuple(h.get(k, [None] * len(times))[j] for k in names)
                    by_home.setdefault(team, {})[tm] = vals
            retrieval_log.append({"season": season, "start_date": start, "end_date": end,
                                  "batch": batch, "lead_time_hours": WEATHER_LEAD_HOURS,
                                  "model": WEATHER_MODEL})
            print("weather", season, start, end, "batch", i // 8 + 1)
        season_count = 0
        for gid, home, stamp in targets:
            valid = stamp.replace(minute=0, second=0, microsecond=0)
            key = valid.strftime("%Y-%m-%dT%H:%M")
            vals = by_home.get(home, {}).get(key)
            if not vals or any(vals[k] is None for k in range(3)):
                continue
            temp_f, wind_mph, precip_mm = vals
            available = valid - dt.timedelta(hours=WEATHER_LEAD_HOURS)
            game_weather[gid] = {
                "forecast_hour_utc": valid.strftime("%Y-%m-%dT%H:%MZ"),
                "available_at_utc": available.strftime("%Y-%m-%dT%H:%MZ"),
                "lead_time_hours": WEATHER_LEAD_HOURS,
                "temp_f": round(float(temp_f), 2),
                "wind_mph": round(float(wind_mph), 2),
                "precip_mm": round(float(precip_mm), 3),
                "home": home,
                "model": WEATHER_MODEL,
                "source": "Open-Meteo Previous Runs API archived forecast with fixed 24-hour lead time; not in-game observations",
            }
            season_count += 1
        print("weather mapped", season, season_count)
    return {
        "source": "Open-Meteo Previous Runs API archived forecast with fixed 24-hour lead time",
        "model": WEATHER_MODEL,
        "lead_time_hours": WEATHER_LEAD_HOURS,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "retrieval_log": retrieval_log,
        "games": dict(sorted(game_weather.items())),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--refresh-weather", action="store_true")
    args = parser.parse_args(argv)
    cache = args.cache_dir
    cache.mkdir(parents=True, exist_ok=True)
    retrieved_at = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest: Dict[str, Any] = {
        "generated_at_utc": retrieved_at, "retrieved_at_utc": retrieved_at,
        "note": "Raw free public inputs, unchanged bytes; SHA-256 and GitHub asset metadata recorded.",
        "files": [],
    }

    urls = {"games.csv.gz": ("schedules", RELEASE + "schedules/games.csv.gz")}
    for year in range(2023, 2027):
        urls[f"stats_team_week_{year}.csv.gz"] = ("stats_team", RELEASE + f"stats_team/stats_team_week_{year}.csv.gz")
        urls[f"stats_player_week_{year}.csv.gz"] = ("stats_player", RELEASE + f"stats_player/stats_player_week_{year}.csv.gz")
        urls[f"snap_counts_{year}.csv.gz"] = ("snap_counts", RELEASE + f"snap_counts/snap_counts_{year}.csv.gz")
        urls[f"injuries_{year}.csv.gz"] = ("injuries", RELEASE + f"injuries/injuries_{year}.csv.gz")

    assets_doc = release_asset_metadata()
    (cache / "github_release_assets.json").write_text(json.dumps(assets_doc, indent=2) + "\n", encoding="utf-8")
    manifest["github_release_assets_file"] = "github_release_assets.json"
    manifest["github_release_assets_sha256"] = sha256((cache / "github_release_assets.json").read_bytes())

    for name, (tag, url) in urls.items():
        path = cache / name
        data = path.read_bytes() if path.exists() else fetch(url)
        if not path.exists():
            path.write_bytes(data)
        digest = sha256(data)
        asset = assets_doc["releases"].get(tag, {}).get("assets", {}).get(name, {})
        published = asset.get("api_digest")
        if not published and asset.get("html_published_sha256"):
            published = "sha256:" + asset["html_published_sha256"]
        digest_match = None
        if published:
            digest_match = published.lower() == "sha256:" + digest
            if not digest_match:
                raise RuntimeError(f"published digest mismatch for {name}: {published} != {digest}")
        size_match = None if asset.get("size") is None else int(asset["size"]) == len(data)
        if size_match is False:
            raise RuntimeError(f"published size mismatch for {name}: {asset['size']} != {len(data)}")
        manifest["files"].append({
            "name": name, "tag": tag, "url": url, "bytes": len(data), "sha256": digest,
            "github_asset_id": asset.get("asset_id"),
            "github_asset_updated_at_utc": asset.get("updated_at"),
            "published_digest": published, "digest_match": digest_match,
            "published_size_match": size_match,
        })
        print("OK", name, len(data), "digest_match", digest_match)

    weather_path = cache / "weather_pregame.json"
    if weather_path.exists() and not args.refresh_weather:
        weather_doc = json.loads(weather_path.read_text(encoding="utf-8"))
    else:
        games = read_games_for_weather(cache)
        weather_doc = build_weather(cache, games)
        weather_path.write_text(json.dumps(weather_doc, indent=1) + "\n", encoding="utf-8")
    canonical = json.dumps(weather_doc.get("games", {}), sort_keys=True, separators=(",", ":")).encode()
    manifest["weather_file"] = "weather_pregame.json"
    manifest["weather_file_bytes"] = weather_path.stat().st_size
    manifest["weather_file_sha256"] = sha256(weather_path.read_bytes())
    manifest["weather_canonical_sha256"] = sha256(canonical)
    manifest["weather_games"] = len(weather_doc.get("games", {}))
    manifest["weather_source"] = weather_doc.get("source")
    manifest["weather_model"] = weather_doc.get("model")
    manifest["weather_lead_time_hours"] = weather_doc.get("lead_time_hours")
    (cache / "input_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("weather_games", manifest["weather_games"], "canonical_sha256", manifest["weather_canonical_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
