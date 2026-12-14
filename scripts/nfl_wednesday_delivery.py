"""Schedule and verify the Wednesday review archive using GitHub artifact receipts."""
import argparse
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import zipfile
from zoneinfo import ZoneInfo

from nfl_review_current_schedule import upcoming_schedule

ET = ZoneInfo("America/New_York")
MODELS = {"A", "B", "C", "C-QB"}
PREPARATION_SLOTS = (10, 17, 37, 40)
SLOTS = {10: (10, 0), 40: (10, 40), 17: (10, 17), 37: (10, 37), 0: (11, 0), 7: (11, 7), 15: (11, 15), 30: (11, 30)}


def stamp(value):
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp requires a timezone")
    return parsed


def slot_times(now):
    local = now.astimezone(ET)
    if local.weekday() != 2:
        raise ValueError("Wednesday delivery window is closed")
    return {slot: local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            for slot, (hour, minute) in SLOTS.items()}


def gate(now, slot):
    times = slot_times(now)
    if os.environ.get("FORECASTEDGE_INDEPENDENT_DATE") and (
            os.environ["FORECASTEDGE_INDEPENDENT_DATE"] != times[0].date().isoformat()):
        raise ValueError("Independent recovery date does not match this Wednesday")
    if now < times[slot] or (slot in (0, 7) and now >= times[30]):
        raise ValueError("Trigger ran outside its permitted window")
    if slot in PREPARATION_SLOTS and now >= times[0]:
        raise ValueError("Preparation missed the prediction cutoff")
    return times


def validate_archive(blob, times, uploaded):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        manifest = json.load(archive.extractfile("manifest.json"))
        required = {"inputs/schedule.json", "inputs/projections.json", "inputs/draft.json",
                    "inputs/shadow.json", "inputs/history.json", "report.json", "report.html"}
        if not required <= manifest["members"].keys():
            raise ValueError("Archive manifest is incomplete")
        names = archive.getnames()
        if len(names) != len(set(names)) or set(names) != set(manifest["members"]) | {"manifest.json"}:
            raise ValueError("Archive members do not match manifest")
        members = {}
        for name, info in manifest["members"].items():
            payload = archive.extractfile(name).read()
            if len(payload) != info["bytes"] or hashlib.sha256(payload).hexdigest() != info["sha256"]:
                raise ValueError("Archive member digest mismatch")
            members[name] = payload
    if not members["report.html"].strip():
        raise ValueError("Missing printable review")
    evaluated = stamp(manifest["evaluatedAt"])
    started = manifest.get("preparationStartedAt") or manifest["githubRunStartedAt"]
    if not times[10] <= stamp(started) <= evaluated <= times[0]:
        raise ValueError("Archive missed the prediction cutoff")
    projections = json.loads(members["inputs/projections.json"])
    schedule = json.loads(members["inputs/schedule.json"])
    week, = schedule["weeks"]
    expected = {str(game["id"]): game for game in week["games"]}
    if not expected or len(expected) != len(week["games"]):
        raise ValueError("Missing or duplicate scheduled game IDs")
    kickoff = min(stamp(game["date"]) for game in expected.values())
    if not evaluated <= uploaded < min(times[30], kickoff):
        raise ValueError("Artifact missed the delivery deadline or earliest kickoff")
    if not times[10] <= stamp(projections["sourceComparisonFrozenAt"]) <= stamp(projections["generatedAt"]) <= evaluated:
        raise ValueError("Invalid projection timestamps")
    report = json.loads(members["report.json"])
    if any((document["season"], document["week"]) != (schedule["season"], week["week"])
           for document in (projections, report)):
        raise ValueError("Archive week does not match the schedule")
    projected = winners(projections, expected, "winnerPick")
    shown = winners(report, expected, "winner")
    if projected != shown or any(model["wagerStatus"] != "NO BET"
                                for game in report["games"] for model in game["models"].values()):
        raise ValueError("Report does not match review-only predictions and NO BET status")
    return kickoff


def winners(document, expected, pick_key):
    matches = {}
    for game in document["games"]:
        gid = str(game["id"])
        if gid in matches or gid not in expected or set(game["models"]) != MODELS:
            raise ValueError("Incomplete or duplicate four-model coverage")
        if any(game[key] != expected[gid][key] for key in ("date", "home", "away")):
            raise ValueError("Prediction matchup or kickoff mismatch")
        picks = {model: row[pick_key] for model, row in game["models"].items()}
        if any(pick not in (game["home"], game["away"]) for pick in picks.values()):
            raise ValueError("Missing or invalid predicted winner")
        matches[gid] = picks
    if matches.keys() != expected.keys():
        raise ValueError("Missing scheduled predictions")
    return matches


def gh(endpoint, *args):
    return subprocess.check_output(["gh", "api", endpoint, *args], timeout=45)


def find_archive(name, times, now, *, repo=None, ref=None):
    repo = repo or os.environ["GITHUB_REPOSITORY"]
    ref = ref or os.environ["GITHUB_REF_NAME"]
    prefix = f"repos/{repo}/actions/artifacts"
    pages = json.loads(gh(f"{prefix}?name={name}&per_page=100", "--paginate", "--slurp"))
    matches = [item for page in pages for item in page["artifacts"]
               if item["name"] == name and not item["expired"]
               and (item.get("workflow_run") or {}).get("head_branch") == ref]
    if len(matches) > 1:
        raise ValueError(f"Duplicate artifact receipts for {name}")
    if not matches:
        return None
    item, = matches
    run_id = int(item["workflow_run"]["id"])
    run = json.loads(gh(f"repos/{repo}/actions/runs/{run_id}"))
    independent_actor = os.environ.get("FORECASTEDGE_RECOVERY_ACTOR", "")
    trusted_dispatch = (run["event"] == "workflow_dispatch" and independent_actor
                        and (run.get("actor") or {}).get("login") == independent_actor
                        and run.get("run_attempt") == 1)
    if (run["path"].split("@", 1)[0] != ".github/workflows/model-c-draft.yml"
            or (run["event"] != "schedule" and not trusted_dispatch)):
        raise ValueError("Artifact came from an unexpected workflow")
    uploaded = stamp(item["created_at"])
    if uploaded > now:
        raise ValueError("Artifact timestamp is in the future")
    zipped = gh(f"{prefix}/{item['id']}/zip")
    if item.get("digest") != "sha256:" + hashlib.sha256(zipped).hexdigest():
        raise ValueError("GitHub artifact digest mismatch")
    with zipfile.ZipFile(io.BytesIO(zipped)) as artifact:
        blob = artifact.read("four-model-review.tar.gz")
    return blob, validate_archive(blob, times, uploaded), item


class InvalidPreparation(ValueError):
    pass


def find_preparation(name, times, now):
    errors = []
    for slot in PREPARATION_SLOTS:
        try:
            receipt = find_archive(f"{name}-prepared-{slot}", times, now)
        except (ValueError, KeyError, TypeError, OSError, EOFError, subprocess.SubprocessError,
                tarfile.TarError, zipfile.BadZipFile) as error:
            errors.append(f"{slot}: {error}")
            continue
        if receipt:
            return receipt
    if errors:
        raise InvalidPreparation("Invalid preparation receipts: " + "; ".join(errors))
    return None


def confirm_empty_slate(cutoff):
    # Check the complete regular-season boards as of the prediction cutoff.
    # A game starting after that cutoff must not disappear from a late check.
    if upcoming_schedule(cutoff) is not None:
        return False
    message = "NO_SCHEDULED_GAMES: ESPN confirmed no eligible regular-season NFL slate."
    print(message)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as out:
            print(message, file=out)
    return True


def _archive_degradations(blob):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        manifest = json.load(archive.extractfile("manifest.json"))
    return [str(item) for item in manifest.get("degradations", [])]


def output(key, value):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"{key}={value}", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("gate", "stage", "deliver", "verify"))
    parser.add_argument("slot", type=int, choices=SLOTS)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    times = gate(now, args.slot)
    name = "nfl-review-" + times[0].date().isoformat()
    if args.mode == "gate":
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"name={name}", file=out)
        return
    if args.mode == "stage":
        validate_archive(args.archive.read_bytes(), times, now)
        return
    published = find_archive(name, times, now)
    if published:
        if stamp(published[2]["created_at"]) < times[0]:
            raise ValueError("Delivery artifact was published before the cutoff")
        item = published[2]
        degradations = _archive_degradations(published[0])
        message = (f"DELIVERY_VERIFIED: Wednesday review archive, GitHub artifact {item['id']}, "
                   f"uploaded {item['created_at']}, transport {item.get('digest', 'unavailable')}; "
                   f"degradations={','.join(degradations) if degradations else 'none'}; "
                   "archive members and printable report verified. Not an official frozen card.")
        print(message)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a") as out:
                print(message, file=out)
        return
    if args.mode == "verify":
        if confirm_empty_slate(times[0]):
            return
        raise ValueError(f"No verified ForecastEdge delivery at the 11:{args.slot:02d} Eastern check")
    try:
        staged = find_preparation(name, times, now)
    except InvalidPreparation as error:
        if args.slot != 7:
            raise
        print(f"::warning::{error}")
        staged = None
    if staged is None:
        if confirm_empty_slate(times[0]):
            return
        if args.slot == 7:
            output("late_review", "true")
            print("DEADLINE_DELIVERY_UNVERIFIED: starting a separately labeled review-only recovery")
            return
        raise ValueError("No cutoff-eligible preparation archive")
    blob, kickoff, _ = staged
    if dt.datetime.now(dt.timezone.utc) >= min(times[30], kickoff):
        raise ValueError("Delivery window closed before upload")
    args.archive.write_bytes(blob)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("upload=true", file=out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile,
            subprocess.SubprocessError) as error:
        print(f"::error::ForecastEdge Wednesday delivery failed: {error}")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a") as out:
                print(f"**ForecastEdge Wednesday delivery failed.** {error}", file=out)
        raise SystemExit(1)
