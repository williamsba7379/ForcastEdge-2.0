#!/usr/bin/env python3
"""Write an append-only permanent freeze record for a delivered review archive.

The record keeps pick and digest fields only. It never rewrites an existing
record and never changes an archived pick.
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

MODELS = {"A", "B", "C", "C-QB"}


def verify_archive(blob):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        names = archive.getnames()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive members")
        manifest = json.load(archive.extractfile("manifest.json"))
        members = manifest.get("members", {})
        if set(names) != set(members) | {"manifest.json"}:
            raise ValueError("Archive member set does not match manifest")
        payloads = {}
        for name, info in members.items():
            data = archive.extractfile(name).read()
            if len(data) != info["bytes"] or hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise ValueError("Archive member digest mismatch: " + name)
            payloads[name] = data
    report = json.loads(payloads["report.json"])
    games = []
    for game in report["games"]:
        if set(game["models"]) != MODELS:
            raise ValueError("Missing model in review report")
        rows = game["models"]
        picks = {model: rows[model]["winner"] for model in sorted(MODELS)}
        statuses = {model: rows[model].get("wagerStatus") for model in sorted(MODELS)}
        if any(value != "NO BET" for value in statuses.values()):
            raise ValueError("Non NO BET row in review archive")
        if any(pick not in (game["home"], game["away"]) for pick in picks.values()):
            raise ValueError("Invalid winner in review archive")
        games.append({
            "id": str(game["id"]), "date": game["date"],
            "away": game["away"], "home": game["home"],
            "picks": picks, "wagerStatus": statuses,
        })
    return {"report": report, "manifest": manifest, "games": games}


def build_record(blob, day, archive_name="four-model-review.tar.gz"):
    from nfl_wednesday_delivery import ET, stamp, slot_times, validate_archive
    date = dt.date.fromisoformat(day)
    times = slot_times(dt.datetime.combine(date, dt.time(11), ET))
    verified = verify_archive(blob)
    manifest = verified["manifest"]
    report = verified["report"]
    evaluated = stamp(manifest["evaluatedAt"])
    validate_archive(blob, times, evaluated)
    if date.isoformat() != day or report.get("deliveryTiming") != "PRE_CUTOFF_PREPARATION" or evaluated >= times[0]:
        raise ValueError("Late or misdated review")
    if any(not 0 <= (stamp(g["date"]).astimezone(ET).date()-date).days < 7 for g in report["games"]):
        raise ValueError("Kickoff outside requested slate")
    return {
        "day": day,
        "archiveName": archive_name,
        "archiveBytes": len(blob),
        "archiveSHA256": hashlib.sha256(blob).hexdigest(),
        "reportJSONSHA256": hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "season": report.get("season"),
        "week": report.get("week"),
        "sourceStatus": report.get("sourceStatus"),
        "generatedAt": report.get("sourceGeneratedAt"),
        "evaluatedAt": manifest.get("evaluatedAt"),
        "preparationStartedAt": manifest.get("preparationStartedAt"),
        "preparationRevision": manifest.get("externalRevision"),
        "historicalEligibilityVerified": manifest.get("historicalEligibilityVerified", False),
        "deliveryVerification": manifest.get("deliveryVerification"),
        "degradations": manifest.get("degradations", []),
        "gameCount": len(verified["games"]),
        "games": verified["games"],
        "notice": "Append-only freeze evidence. Picks are never edited. Review only; not an official frozen card unless a separate frozen-card record exists.",
    }


def write_once(directory, record):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (record["day"] + ".json")
    raw = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode()
    if path.exists():
        existing = json.loads(path.read_bytes())
        if existing.get("archiveSHA256") != record["archiveSHA256"]:
            raise ValueError(f"Conflicting permanent record for {record['day']}")
        if existing.get("games") != record["games"]:
            raise ValueError(f"Conflicting frozen picks for {record['day']}")
        print(f"ALREADY_ARCHIVED {path}")
        return False
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".freeze-", suffix=".json")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            return write_once(directory, record)
        dirfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"ARCHIVED {path}")
    return True


if __name__ == "__main__":
    raise SystemExit("Use nfl_publish_dashboard.py with a verified publication receipt")
