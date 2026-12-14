#!/usr/bin/env python3
"""Build dashboard current-week files from a verified review archive.

This never edits frozen predictions or historical records. It only writes the
derived dashboard views current-week.json and four-model-review-latest.json.
"""
import argparse
import datetime as dt
import hashlib
import io
import json
import os
import tarfile
import tempfile
from pathlib import Path

from nfl_freeze_archive import build_record, write_once
from nfl_wednesday_delivery import ET, stamp, slot_times, validate_archive, find_archive, confirm_empty_slate
from nfl_backup_publication import request, primary_opening, digest
from nfl_recovery_store import check_live, unpack


def cycle(now):
    date = now.astimezone(ET).date()
    return date - dt.timedelta(days=(date.weekday()-2)%7)


MODELS = ("A", "B", "C", "C-QB")


def build_current_week(report, archive_sha, now=None, stale_after_hours=192):
    now = now or dt.datetime.now(dt.timezone.utc)
    games = []
    for game in report["games"]:
        models = {}
        for model in MODELS:
            row = game["models"][model]
            models[model] = {
                "winner": row["winner"],
                "confidence": row.get("confidence", "NOT AVAILABLE"),
                "wagerStatus": row.get("wagerStatus", "NO BET"),
                "projectionStatus": row.get("projectionStatus"),
            }
        games.append({
            "id": str(game["id"]), "date": game["date"],
            "away": game["away"], "home": game["home"], "models": models,
        })
    if not games:
        raise ValueError("Empty review report")
    generated = report.get("sourceGeneratedAt") or report.get("generatedAt")
    generated_at = dt.datetime.fromisoformat(generated.replace("Z", "+00:00"))
    stale = (generated_at > now or cycle(now) != generated_at.astimezone(ET).date()
             or now - generated_at > dt.timedelta(hours=stale_after_hours)
             or any(cycle(stamp(g["date"])) != cycle(now) for g in games))
    return {
        "season": report["season"],
        "week": report["week"],
        "status": "REVIEW_ONLY_INCOMPLETE",
        "generatedAt": generated,
        "publishedAt": now.isoformat(),
        "archiveSHA256": archive_sha,
        "firstKickoff": min(g["date"] for g in games),
        "stale": stale,
        "staleAfterHours": stale_after_hours,
        "warnings": [
            "REVIEW ONLY. Not official. NO BET.",
            "Model C matches Model A when no verified adjustment applies. C-QB is a variant of C.",
            "Do not treat this file as a calibrated betting recommendation.",
        ],
        "games": games,
    }


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".dashboard-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(json.dumps(obj, indent=2) + "\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def collect(day, now):
    date = dt.date.fromisoformat(day)
    if date.isoformat() != day or date > cycle(now):
        raise ValueError("Invalid publication date")
    times = slot_times(dt.datetime.combine(date, dt.time(11), ET))
    if os.getenv("FORECASTEDGE_PUBLICATION_URL"):
        receipt = request("/receipt/" + day)
        if receipt.get("status") == "NO_ARCHIVE" and confirm_empty_slate(times[10]):
            return None
        if receipt.get("status") != "VERIFIED" or receipt.get("day") != day:
            raise ValueError("Missing or incorrect publisher receipt")
        if receipt["source"] not in ("primary", "backup"):
            raise ValueError("Unknown publisher")
        blob = request("/archive/" + day)
        if digest(blob) != receipt["sha256"]:
            raise ValueError("Receipt digest mismatch")
        sealed = stamp(receipt["sealed_at"])
        published = stamp(receipt["published_at"])
        kickoff = validate_archive(blob, times, sealed)
        deadline = min(kickoff, times[30])
        opening = primary_opening(times[0], deadline)
        if receipt["source"] == "backup":
            opening = min(times[7], opening + (deadline-opening)/2)
        if not times[10] <= sealed < min(kickoff, times[0], published):
            raise ValueError("Invalid seal time")
    else:
        entry = find_archive("nfl-review-" + day, times, now)
        if not entry:
            if confirm_empty_slate(times[10]):
                return None
            raise ValueError("Missing GitHub delivery receipt")
        blob, kickoff, item = entry
        published = stamp(item["created_at"])
        opening, deadline = times[0], min(kickoff, times[30])
        receipt = dict(source="github", artifactID=item["id"], published_at=item["created_at"])
    if published > now or not opening <= published < deadline:
        raise ValueError("Publication outside permitted window")
    check_live(blob, times)
    evidence = dict(status="VERIFIED", day=day, source=receipt["source"],
                    published_at=published.isoformat(), sha256=digest(blob))
    if receipt["source"] == "github":
        evidence["artifactID"] = receipt["artifactID"]
    else:
        evidence["sealed_at"] = receipt["sealed_at"]
    return blob, evidence


def publish(day, now, archive_dir, data_dir):
    entry = collect(day, now)
    if entry is None:
        return "NO_SLATE"
    blob, receipt = entry
    record = build_record(blob, day)
    docs = unpack(blob)
    report = docs["report.json"]
    record["receipt"] = receipt
    record["projections"] = docs.get("market-comparison.json", docs["inputs/projections.json"])
    current = build_current_week(report, receipt["sha256"], now)
    write_once(archive_dir, record)
    if current["stale"]:
        return "ARCHIVED_ONLY"
    current.update(receipt=receipt, publishedAt=receipt["published_at"])
    latest = dict(report, receipt=receipt, stale=False, archiveSHA256=receipt["sha256"])
    for filename in ("current-week.json","four-model-review-latest.json"):
        target = data_dir / filename
        if target.exists():
            old = json.loads(target.read_bytes())
            previous = old.get("receipt",{}).get("day","")
            if previous > day or (previous == day and old.get("archiveSHA256") != receipt["sha256"]):
                raise ValueError("Refusing rollback or conflicting dashboard")
    write_json(data_dir / "current-week.json", current)
    write_json(data_dir / "four-model-review-latest.json", latest)
    return "VERIFIED_REVIEW"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day")
    parser.add_argument("--output-dir", type=Path, default=Path("data/four-model-archive"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--report", type=Path, help="Validate a local report without publication")
    args = parser.parse_args()
    if args.report:
        report = json.loads(args.report.read_bytes())
        if any(row.get("wagerStatus") != "NO BET" for g in report["games"] for row in g["models"].values()):
            raise ValueError("Report contains a non NO BET row")
        raise ValueError("Publication requires a verified receipt")
    os.environ["FORECASTEDGE_PREPARE"] = "1"
    now = dt.datetime.now(dt.timezone.utc)
    print(publish(args.day or cycle(now).isoformat(), now, args.output_dir, args.data_dir))


if __name__ == "__main__":
    main()
