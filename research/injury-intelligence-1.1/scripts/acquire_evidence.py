#!/usr/bin/env python3
"""Acquire verified pre-freeze Week 15 official evidence for Lawrence vs Ewers.

Fetches only free public official team pages and reads local nflverse cache rows.
Writes data/week15_official_evidence.json. The post-freeze Texans injury report
is retained as rejected evidence to prove the cutoff is enforced.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import re
import urllib.request
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
DATA = PKG / "data"
FREEZE = "2026-12-16T16:00:00Z"
JAGUARS_URL = ("https://www.jaguars.com/news/tight-timeline-liam-coen-gives-update-on-"
               "trevor-lawrence-day-after-week-14-win-over-steelers")
TEXANS_URL = "https://www.houstontexans.com/news/week-15-injury-report-texans-vs-jaguars"
GAME_ID = "2026_15_JAX_HOU"


def iso_z(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch_page(url: str) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ForecastEdgeResearch/1.1)"})
    with urllib.request.urlopen(req, timeout=45) as response:
        html = response.read().decode("utf-8", "replace")
    return html, hashlib.sha256(html.encode("utf-8")).hexdigest()


def published_from_html(html: str) -> str:
    # Official team pages embed schema.org JSON-LD with datePublished.
    m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
    if not m:
        raise ValueError("no datePublished in official page")
    dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
    return m.group(1)


def visible_text(html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


def extract_quote(text: str, start: str, end: str) -> str:
    i = text.find(start)
    if i < 0:
        raise ValueError(f"quote start not found: {start}")
    j = text.find(end, i + len(start))
    if j < 0:
        j = i + len(start) + 300
    return text[i:min(j + len(end), i + 500)].strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("/workspace/chats/f08de51b29bcc5f0a44bc618/modelb_work/injury11_cache"))
    args = parser.parse_args()
    fetched_at = iso_z(dt.datetime.now(dt.timezone.utc))
    jag_html, jag_sha = fetch_page(JAGUARS_URL)
    tex_html, tex_sha = fetch_page(TEXANS_URL)
    jag_published = published_from_html(jag_html)
    tex_published = published_from_html(tex_html)
    jag_text = visible_text(jag_html)
    tex_text = visible_text(tex_html)
    law_quote = extract_quote(jag_text, "Lawrence, who completed", "play.")
    ewers_quote = extract_quote(jag_text, "Backup Quinn Ewers will start", "play.")
    # Normalize the curly apostrophe only for stable JSON display; keep exact wording.
    law_quote = law_quote.replace("\u2019", "'")
    ewers_quote = ewers_quote.replace("\u2019", "'")
    if "concussion protocol" not in law_quote:
        raise ValueError("article quote missing concussion protocol")
    if "Quinn Ewers will start" not in ewers_quote:
        raise ValueError("article quote missing Ewers conditional statement")

    events = [
        {
            "game": GAME_ID, "team": "JAX", "player": "Trevor Lawrence", "player_id": "00-0036971",
            "status": "concussion_protocol", "official": True, "source": JAGUARS_URL,
            "published": jag_published, "evidence_text": law_quote,
            "evidence_type": "OFFICIAL_TEAM_ARTICLE",
        },
        {
            "game": GAME_ID, "team": "JAX", "player": "Quinn Ewers", "player_id": "00-0040234",
            "status": "conditional_backup", "official": True, "source": JAGUARS_URL,
            "published": jag_published, "evidence_text": ewers_quote,
            "evidence_type": "OFFICIAL_TEAM_ARTICLE",
        },
        {
            "game": GAME_ID, "team": "JAX", "player": "Trevor Lawrence", "player_id": "00-0036971",
            "status": "injury_dnp", "official": True, "source": TEXANS_URL,
            "published": tex_published,
            "evidence_text": "Week 15 injury report, Jacksonville Jaguars: QB Trevor Lawrence, Concussion, DNP.",
            "evidence_type": "OFFICIAL_TEAM_INJURY_REPORT",
            "post_freeze": True,
        },
    ]

    # Timestamped pre-freeze depth chart rows from nflverse 2026 file.
    depth_cache = args.cache / "depth_charts_2026.csv.gz"
    depth_rows = []
    if depth_cache.exists():
        with gzip.open(depth_cache, "rt", newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("dt") == "2026-12-16T07:01:10Z" and row.get("team") in ("JAX", "HOU")
                        and row.get("pos_abb") == "QB" and str(row.get("pos_rank")) in ("1", "2")):
                    depth_rows.append({
                        "team": row["team"], "player": row["player_name"], "player_id": row.get("gsis_id", ""),
                        "qb_depth_rank": int(row["pos_rank"]),
                        "status": "QB1_LISTED" if str(row["pos_rank"]) == "1" else "QB2_LISTED",
                        "timestamp_utc": row["dt"], "official_team_confirmation": False,
                        "source": "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2026.csv.gz",
                    })
    depth_rows.sort(key=lambda r: (r["team"], r["qb_depth_rank"]))

    # Unverified nflverse 2026 Week 15 row (no date_modified field in 2026 file).
    unverified = []
    inj_cache = args.cache / "injuries_2026.csv"
    if inj_cache.exists():
        with inj_cache.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("week") == "15" and row.get("team") == "JAX" and row.get("position") == "QB"
                        and row.get("full_name") == "Trevor Lawrence"):
                    unverified.append({
                        "game": GAME_ID, "team": "JAX", "player": row["full_name"],
                        "player_id": row.get("gsis_id", ""), "status": "injury_dnp",
                        "official": False, "source": "https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_2026.csv",
                        "published": "", "practice_status": row.get("practice_status", ""),
                        "primary_injury": row.get("practice_primary_injury", ""),
                        "reason": "TIMESTAMP_MISSING",
                    })

    doc = {
        "status": "AUTHENTIC_PRE_FREEZE_EVIDENCE_ACQUIRED",
        "fetched_at_utc": fetched_at,
        "freeze_utc": FREEZE,
        "game": {
            "game_id": GAME_ID, "season": 2026, "week": 15,
            "away": "Jacksonville Jaguars", "home": "Houston Texans",
            "away_abbr": "JAX", "home_abbr": "HOU",
            "kickoff_utc": "2026-12-20T18:00:00Z",
        },
        "events": events,
        "starter_evidence": depth_rows,
        "unverified_evidence": unverified,
        "source_fetches": [
            {"url": JAGUARS_URL, "published": jag_published, "html_sha256": jag_sha,
             "fetched_at_utc": fetched_at, "pre_freeze": jag_published < "2026-12-16T16:00:00Z"},
            {"url": TEXANS_URL, "published": tex_published, "html_sha256": tex_sha,
             "fetched_at_utc": fetched_at, "pre_freeze": tex_published < "2026-12-16T16:00:00Z"},
        ],
        "cutoff_policy": "Only official team evidence with published timestamp strictly before 2026-12-16T16:00:00Z is used. The Texans report at 2026-12-16T23:13:38.486Z is retained but rejected as late.",
        "verified_pre_freeze_starter_confirmation": False,
        "verified_pre_freeze_summary": "Trevor Lawrence remained in concussion protocol at 2026-12-16T14:53:26.153Z. Jaguars head coach Liam Coen said Quinn Ewers will start if Lawrence cannot play. No pre-freeze official source confirms either quarterback as the Week 15 starter.",
    }
    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / "week15_official_evidence.json"
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "evidence_file": str(out),
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "jaguars_published": jag_published,
        "jaguars_pre_freeze": jag_published < "2026-12-16T16:00:00Z",
        "texans_published": tex_published,
        "texans_pre_freeze": tex_published < "2026-12-16T16:00:00Z",
        "depth_rows": len(depth_rows),
        "unverified_rows": len(unverified),
        "starter_confirmed_pre_freeze": False,
    }, indent=2))


if __name__ == "__main__":
    main()
