#!/usr/bin/env python3
"""Safe manual emergency delivery and independent fallback for Wednesday predictions.

It builds on the existing fail-closed preparation, handoff and archive rules.
A late archive is clearly labelled EMERGENCY_DELIVERY and never claims to be
an on-time frozen card. All scheduled games and all four models are required,
with NO BET and no projected-score ties or winner contradictions.

Actual user delivery is a signed report/archive link or a webhook message that
contains all predictions. A local file or a private database receipt is not
counted as delivery.
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forecastedge_notify as notify  # noqa: E402
import nfl_backup_publication as pub  # noqa: E402
from nfl_current_week_review_handoff import prepare as build_report  # noqa: E402
from nfl_four_model_review_report import render  # noqa: E402
from nfl_wednesday_delivery import ET, stamp  # noqa: E402

MODELS = ("A", "B", "C", "C-QB")
REQUIRED_WEEK15_GAMES = 16
REQUIRED_WEEK15_ROWS = 64
MAX_ARCHIVE = 16 * 1024 * 1024


class EmergencyError(ValueError):
    pass


def _json_members(blob):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        names = archive.getnames()
        if len(names) != len(set(names)):
            raise EmergencyError("Duplicate archive members")
        manifest = json.load(archive.extractfile("manifest.json"))
        members = manifest.get("members", {})
        if set(names) != set(members) | {"manifest.json"}:
            raise EmergencyError("Archive member set does not match manifest")
        files = {}
        for name in names:
            if name == "manifest.json":
                continue
            data = archive.extractfile(name).read()
            if len(data) != members[name]["bytes"] or hashlib.sha256(data).hexdigest() != members[name]["sha256"]:
                raise EmergencyError("Archive member digest mismatch: " + name)
            files[name] = data
        html = archive.extractfile("report.html").read()
    required = {"inputs/schedule.json", "inputs/draft.json", "inputs/shadow.json",
                "inputs/history.json", "inputs/projections.json", "report.json", "report.html"}
    if not required <= set(files):
        raise EmergencyError("Archive is missing required inputs or report")
    return manifest, files, html


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def validate_emergency_archive(blob, day, now):
    """Validate a complete emergency four-model archive. Fail closed on any gap."""
    if not isinstance(blob, (bytes, bytearray)) or len(blob) > MAX_ARCHIVE:
        raise EmergencyError("Invalid archive bytes")
    now = stamp(now.isoformat() if isinstance(now, dt.datetime) else str(now))
    local = now.astimezone(ET)
    if local.weekday() != 2 or local.date().isoformat() != day:
        raise EmergencyError("Emergency delivery requires the current Wednesday Eastern date")
    if local.time() < dt.time(10, 0):
        raise EmergencyError("Emergency delivery opens at 10:00 AM Eastern")
    manifest, files, html = _json_members(blob)
    if manifest.get("deliveryMode") != "EMERGENCY_DELIVERY" or manifest.get("status") != "EMERGENCY_DELIVERY":
        raise EmergencyError("Archive is not explicitly labelled EMERGENCY_DELIVERY")
    if not html.strip():
        raise EmergencyError("Missing printable report")
    docs = {name: json.loads(files[name]) for name in files if name.endswith(".json")}
    report = docs["report.json"]
    schedule = docs["inputs/schedule.json"]
    projections = docs["inputs/projections.json"]
    weeks = schedule.get("weeks") or []
    if len(weeks) != 1:
        raise EmergencyError("Schedule must contain exactly one selected week")
    week = weeks[0]
    games = week.get("games") or []
    expected = {str(game["id"]): game for game in games}
    if not expected or len(expected) != len(games):
        raise EmergencyError("Missing or duplicate scheduled game IDs")
    season, week_number = schedule.get("season"), week.get("week")
    teams = [game[side] for game in games for side in ("away", "home")]
    if len(teams) != len(set(teams)):
        raise EmergencyError("Duplicate team in slate")
    if len(teams) + len(schedule.get("byes") or []) != 32 or len(set(teams + (schedule.get("byes") or []))) != 32:
        raise EmergencyError("Incomplete 32-team slate or bye coverage")
    if (season, week_number) == (2026, 15):
        if len(expected) != REQUIRED_WEEK15_GAMES:
            raise EmergencyError("Week 15 requires 16 games")
    if report.get("deliveryMode") != "EMERGENCY_DELIVERY" or report.get("emergencyDelivery") is not True:
        raise EmergencyError("Report is not labelled EMERGENCY_DELIVERY")
    if (report.get("season"), report.get("week")) != (season, week_number):
        raise EmergencyError("Report week does not match schedule")
    if (projections.get("season"), projections.get("week")) != (season, week_number):
        raise EmergencyError("Projection week does not match schedule")
    shown = {str(game["id"]): game for game in report.get("games", [])}
    if len(shown) != len(report.get("games", [])) or set(shown) != set(expected):
        raise EmergencyError("Report game coverage does not match the schedule")
    projected = {str(game["id"]): game for game in projections.get("games", [])}
    if len(projected) != len(projections.get("games", [])) or set(projected) != set(expected):
        raise EmergencyError("Projection game coverage does not match the schedule")
    row_count = 0
    kickoff = min(stamp(game["date"]) for game in expected.values())
    for gid, game in shown.items():
        source = expected[gid]
        if any(game.get(key) != source.get(key) for key in ("date", "home", "away")):
            raise EmergencyError("Report matchup or kickoff mismatch " + gid)
        if set(game.get("models", {})) != set(MODELS):
            raise EmergencyError("Incomplete four-model coverage " + gid)
        picks = projected[gid].get("models", {})
        if set(picks) != set(MODELS):
            raise EmergencyError("Incomplete projected four-model coverage " + gid)
        for model in MODELS:
            row = game["models"][model]
            pick = row.get("winner")
            if row.get("wagerStatus") != "NO BET":
                raise EmergencyError("NO BET policy violation " + gid + " " + model)
            if pick not in (game["home"], game["away"]) or picks[model].get("winnerPick") != pick:
                raise EmergencyError("Winner mismatch between report and projections " + gid + " " + model)
            away, home = row.get("projectedAway"), row.get("projectedHome")
            if not _number(away) or not _number(home):
                raise EmergencyError("Missing or invalid projected score " + gid + " " + model)
            if away == home:
                raise EmergencyError("Projected-score tie is not allowed " + gid + " " + model)
            if (pick == game["home"] and not home > away) or (pick == game["away"] and not away > home):
                raise EmergencyError("Projected-score contradiction " + gid + " " + model)
            row_count += 1
    if row_count != len(expected) * len(MODELS):
        raise EmergencyError("Prediction count does not match games x four models")
    if (season, week_number) == (2026, 15) and row_count != REQUIRED_WEEK15_ROWS:
        raise EmergencyError("Week 15 requires 64 predictions")
    evaluated = stamp(manifest["evaluatedAt"])
    started = stamp(manifest.get("preparationStartedAt") or manifest.get("githubRunStartedAt"))
    cutoff = local.replace(hour=11, minute=0, second=0, microsecond=0)
    if not started <= evaluated <= now + dt.timedelta(seconds=60):
        raise EmergencyError("Archive generation timestamps are invalid")
    if stamp(report["sourceGeneratedAt"]) != evaluated:
        raise EmergencyError("Report generation time does not match manifest")
    if now - evaluated > dt.timedelta(hours=4):
        raise EmergencyError("Emergency archive is stale")
    if now >= kickoff or evaluated >= kickoff:
        raise EmergencyError("Emergency delivery is not allowed at or after earliest kickoff")
    if not 0 <= (kickoff.astimezone(ET).date() - local.date()).days < 7:
        raise EmergencyError("Kickoff is outside the requested week")
    timing = report.get("deliveryTiming")
    if evaluated >= cutoff:
        if timing != "AFTER_11AM_NOT_ON_TIME" or "LATE REVIEW ONLY" not in report.get("notice", ""):
            raise EmergencyError("Late emergency archive must keep the late label")
    elif timing != "PRE_CUTOFF_PREPARATION":
        raise EmergencyError("Pre-cutoff emergency archive has wrong timing label")
    expected_report = build_report(
        schedule, docs["inputs/draft.json"], docs["inputs/shadow.json"], docs["inputs/history.json"],
        evaluated, projections, docs.get("inputs/market.json"), delivery_mode="emergency")
    if expected_report != report:
        raise EmergencyError("Report does not match frozen inputs and model projections")
    if render(expected_report).encode() != html:
        raise EmergencyError("Printable report differs from model inputs")
    return {
        "day": day,
        "season": season,
        "week": week_number,
        "gameCount": len(expected),
        "predictionCount": row_count,
        "noBet": True,
        "predictionTies": 0,
        "winnerContradictions": 0,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "kickoff": kickoff.isoformat(),
        "evaluatedAt": evaluated.isoformat(),
        "deliveryTiming": timing,
        "onTime": evaluated < cutoff,
        "late": evaluated >= cutoff,
        "notice": report.get("notice", ""),
    }


def _load_report(blob):
    _, files, _ = _json_members(blob)
    return json.loads(files["report.json"]), files["report.html"]


def predictions_text(report, meta, report_url=None):
    season, week = report.get("season"), report.get("week")
    lines = [
        f"ForecastEdge NFL {season} Week {week}: {meta['gameCount']} games, {meta['predictionCount']} predictions. NO BET.",
        ("Delivery timing: PRE-CUTOFF (on time before 11:00 AM Eastern)." if meta["onTime"] else
         "Delivery timing: EMERGENCY AFTER 11:00 AM EASTERN - NOT AN ON-TIME FROZEN CARD."),
        f"Archive SHA-256: {meta['sha256']}",
    ]
    for game in report["games"]:
        lines.append("")
        lines.append(f"{game['away']} @ {game['home']} | {game['date']}")
        for model in MODELS:
            row = game["models"][model]
            lines.append(f"  {model}: {row['winner']} | away {row['projectedAway']} - home {row['projectedHome']}")
    lines.append("")
    lines.append("NO BET policy preserved. C and C-QB are model variants; all rows are review-only.")
    if report_url:
        lines.append("Full report and download: " + report_url)
    return "\n".join(lines)


def _http_post(url, data, token, timeout=30):
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "::1", "localhost")):
        raise EmergencyError("Publication URL requires HTTPS or loopback")
    req = Request(url, data=data, headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/octet-stream",
    })
    try:
        with build_opener(pub.NoRedirect()).open(req, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        try:
            result = json.load(error)
        except Exception:
            result = {"status": "HTTP_" + str(error.code)}
        raise EmergencyError(f"Publication service returned HTTP {error.code}: {result}") from error


def _http_get(url, token, timeout=15):
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "::1", "localhost")):
        raise EmergencyError("Publication URL requires HTTPS or loopback")
    req = Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with build_opener(pub.NoRedirect()).open(req, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return {"status": "NOT_DELIVERED"}
        raise EmergencyError(f"Publication service returned HTTP {error.code}") from error


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def deliver_archive(blob, day, now=None, out=None, publication_url=None, publication_token=None,
                    delivery_base_url=None, delivery_secret=None, webhook=None, dry_run=False, sender=None):
    """Validate, optionally publish, send the user message and write a receipt."""
    now = now or dt.datetime.now(dt.timezone.utc)
    meta = validate_emergency_archive(blob, day, now)
    report, html = _load_report(blob)
    out = Path(out or "emergency-out")
    out.mkdir(parents=True, exist_ok=True)
    archive_name = f"forecastedge-{day}-emergency-four-model.tar.gz"
    _atomic_write(out / archive_name, blob)
    _atomic_write(out / "report.html", html)
    _atomic_write(out / "predictions.txt", predictions_text(report, meta).encode())
    links, publication = None, None
    if publication_url:
        if not publication_token:
            raise EmergencyError("Publication token is required with publication URL")
        base = publication_url.rstrip("/")
        sealed = _http_post(base + "/emergency/seal", blob, publication_token)
        published = _http_post(base + "/emergency/publish", b"", publication_token)
        if published.get("status") not in ("PUBLISHED", "ALREADY_PUBLISHED"):
            raise EmergencyError("Emergency publication failed: " + json.dumps(published, sort_keys=True))
        secret = delivery_secret or os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or publication_token
        links = pub.delivery_links(day, "emergency", (delivery_base_url or publication_url).rstrip("/"),
                                   secret, now)
        publication = {"sealed": sealed, "published": published, "links": links}
        _atomic_write(out / "predictions.txt",
                      predictions_text(report, meta, links["reportUrl"]).encode())
    text = predictions_text(report, meta, links["reportUrl"] if links else None)
    event_id = "fe-delivery-" + day + "-" + meta["sha256"][:12]
    payload = {
        "event": "forecastedge.daily_delivery",
        "eventId": event_id,
        "workflow": "ForecastEdge NFL weekly delivery",
        "status": "emergency_delivery" if meta["late"] else "emergency_pre_cutoff_delivery",
        "generatedAt": now.isoformat(),
        "text": text,
        "delivery": {**meta, "eventId": event_id, "emergency": True, "reportUrl": links["reportUrl"] if links else None},
    }
    receipt = {
        "status": "DRY_RUN_VALIDATED" if dry_run else "DELIVERED_TO_CHANNEL",
        "day": day,
        "season": meta["season"],
        "week": meta["week"],
        "gameCount": meta["gameCount"],
        "predictionCount": meta["predictionCount"],
        "noBet": True,
        "emergency": True,
        "deliveryTiming": meta["deliveryTiming"],
        "onTime": meta["onTime"],
        "late": meta["late"],
        "archiveSHA256": meta["sha256"],
        "archivePath": str(out / archive_name),
        "reportPath": str(out / "report.html"),
        "predictionsPath": str(out / "predictions.txt"),
        "eventId": event_id,
        "userConfirmed": False,
        "userReceiptStatus": "AWAITING_USER_CONFIRMATION",
        "notice": meta["notice"],
    }
    if publication:
        receipt["publication"] = publication
    if not dry_run:
        url = webhook or os.environ.get("FORECASTEDGE_DELIVERY_WEBHOOK") or os.environ.get("FORECASTEDGE_ALERT_WEBHOOK")
        if not url or not url.strip():
            _atomic_write(out / "delivery-failed.json", (json.dumps({**receipt, "status": "CHANNEL_NOT_CONFIGURED",
                        "error": "Set FORECASTEDGE_ALERT_WEBHOOK or FORECASTEDGE_DELIVERY_WEBHOOK"}, indent=2) + "\n").encode())
            raise EmergencyError("No user delivery webhook is configured; predictions were not delivered")
        try:
            (sender or notify.send)(url.strip(), payload)
        except Exception as exc:
            _atomic_write(out / "delivery-failed.json", (json.dumps({**receipt, "status": "CHANNEL_SEND_FAILED",
                        "error": str(exc)}, indent=2) + "\n").encode())
            raise EmergencyError("User delivery webhook failed: " + str(exc)) from exc
        receipt["channel"] = "webhook"
        receipt["channelAcceptedAt"] = dt.datetime.now(dt.timezone.utc).isoformat()
        receipt["userReceiptStatus"] = "SENT_TO_CHANNEL_AWAITING_CONFIRMATION"
    receipt_path = out / "delivery-receipt.json"
    _atomic_write(receipt_path, (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode())
    return receipt


def _delivery_state(day, publication_url, token):
    if not publication_url or not token:
        return {"status": "UNKNOWN"}
    try:
        return _http_get(publication_url.rstrip("/") + "/delivery-receipt/" + day, token)
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": str(exc)}


def auto_deliver(day=None, now=None, runner=None):
    """Independent host fallback: run the local emergency pipeline if delivery is missing."""
    if os.environ.get("FORECASTEDGE_EMERGENCY_AUTO") != "1":
        raise EmergencyError("Set FORECASTEDGE_EMERGENCY_AUTO=1 to enable automatic fallback")
    now = now or dt.datetime.now(dt.timezone.utc)
    local = now.astimezone(ET)
    if local.weekday() != 2:
        return {"status": "NOT_WEDNESDAY"}
    target = day or local.date().isoformat()
    if target != local.date().isoformat():
        raise EmergencyError("Eastern date does not match the current Wednesday")
    if not dt.time(10, 20) <= local.time() < dt.time(11, 30):
        return {"status": "OUTSIDE_AUTO_WINDOW", "localTime": local.isoformat()}
    state = _delivery_state(target, os.environ.get("FORECASTEDGE_PUBLICATION_URL"),
                            os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN"))
    if state.get("status") == "VERIFIED":
        return {"status": "ALREADY_DELIVERED", "day": target, "userConfirmed": state.get("userConfirmed", False)}
    lock_dir = Path(os.environ.get("FORECASTEDGE_STATE_DIR", tempfile.gettempdir()))
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / "forecastedge-emergency-auto.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "BUSY"}
        env = dict(os.environ, FORECASTEDGE_EMERGENCY_DAY=target)
        command = ["bash", str(Path(__file__).resolve().parents[1] / "ops/nfl-backup/emergency_delivery.sh")]
        result = (runner or subprocess.run)(command, env=env)
        return {"status": "RAN", "day": target, "returncode": result.returncode}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_validate = sub.add_parser("validate")
    p_validate.add_argument("--archive", type=Path, required=True)
    p_validate.add_argument("--day", required=True)
    p_validate.add_argument("--now")
    p_deliver = sub.add_parser("deliver")
    p_deliver.add_argument("--archive", type=Path, required=True)
    p_deliver.add_argument("--day", required=True)
    p_deliver.add_argument("--out", type=Path, default=Path("emergency-out"))
    p_deliver.add_argument("--now")
    p_deliver.add_argument("--publication-url")
    p_deliver.add_argument("--publication-token")
    p_deliver.add_argument("--delivery-base-url")
    p_deliver.add_argument("--dry-run", action="store_true")
    p_auto = sub.add_parser("auto")
    p_auto.add_argument("--day")
    p_auto.add_argument("--now")
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            now = stamp(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
            meta = validate_emergency_archive(args.archive.read_bytes(), args.day, now)
            print(json.dumps(meta, sort_keys=True))
            return 0
        if args.command == "deliver":
            now = stamp(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
            receipt = deliver_archive(
                args.archive.read_bytes(), args.day, now=now, out=args.out,
                publication_url=args.publication_url or os.environ.get("FORECASTEDGE_PUBLICATION_URL"),
                publication_token=args.publication_token or os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN"),
                delivery_base_url=args.delivery_base_url or os.environ.get("FORECASTEDGE_DELIVERY_BASE_URL"),
                dry_run=args.dry_run)
            print(json.dumps(receipt, sort_keys=True))
            return 0
        if args.command == "auto":
            now = stamp(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
            result = auto_deliver(args.day, now=now)
            print(json.dumps(result, sort_keys=True))
            return 0 if result.get("status") in ("NOT_WEDNESDAY", "OUTSIDE_AUTO_WINDOW",
                                                 "ALREADY_DELIVERED", "BUSY", "RAN") and result.get("returncode", 0) == 0 else 1
    except (EmergencyError, ValueError, OSError, KeyError, TypeError) as exc:
        print(f"::error::Emergency delivery failed: {exc}")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
