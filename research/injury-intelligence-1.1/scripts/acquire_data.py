#!/usr/bin/env python3
"""Download the free authentic 2023-2026 nflverse inputs used by Injury Intelligence 1.1.

Network is required only for this acquisition step. The committed processed data
and offline ZIP allow the regression, backtest, scenarios, triage, and integration
to run with no network access. No credentials or paid services are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE = "https://github.com/nflverse/nflverse-data/releases/download"
SOURCES = {
    "games.csv": f"{BASE}/schedules/games.csv",
    "depth_charts_2023.csv": f"{BASE}/depth_charts/depth_charts_2023.csv",
    "depth_charts_2024.csv.gz": f"{BASE}/depth_charts/depth_charts_2024.csv.gz",
    "depth_charts_2025.csv.gz": f"{BASE}/depth_charts/depth_charts_2025.csv.gz",
    "depth_charts_2026.csv.gz": f"{BASE}/depth_charts/depth_charts_2026.csv.gz",
}
for _y in (2023, 2024, 2025, 2026):
    SOURCES[f"stats_player_week_{_y}.csv"] = f"{BASE}/stats_player/stats_player_week_{_y}.csv"
    SOURCES[f"injuries_{_y}.csv"] = f"{BASE}/injuries/injuries_{_y}.csv"
    SOURCES[f"roster_weekly_{_y}.csv.gz"] = f"{BASE}/weekly_rosters/roster_weekly_{_y}.csv.gz"


def fetch(name: str, url: str, cache: Path, force: bool = False) -> dict:
    path = cache / name
    if path.exists() and path.stat().st_size > 100 and not force:
        data = path.read_bytes()
        return {"file": name, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "cached": True}
    req = urllib.request.Request(url, headers={"User-Agent": "ForecastEdge-Injury-Intelligence-1.1/1.0"})
    with urllib.request.urlopen(req, timeout=180) as response:
        data = response.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"file": name, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "cached": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("/workspace/chats/f08de51b29bcc5f0a44bc618/modelb_work/injury11_cache"))
    parser.add_argument("--manifest", type=Path, default=PKG / "logs" / "acquisition_manifest.json")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fetch, name, url, args.cache, args.force) for name, url in SOURCES.items()]
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda r: r["file"])
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "status": "AUTHENTIC_FREE_SOURCES_ACQUIRED",
        "provider": "nflverse-data public GitHub releases (free, public, no credentials)",
        "files": results,
        "total_bytes": sum(r["bytes"] for r in results),
        "file_count": len(results),
    }
    args.manifest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": doc["status"], "files": len(results), "total_bytes": doc["total_bytes"]}, indent=2))


if __name__ == "__main__":
    main()
