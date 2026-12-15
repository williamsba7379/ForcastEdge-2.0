#!/usr/bin/env python3
"""Safe manual emergency delivery and independent fallback for Wednesday predictions.

It builds on the existing fail-closed preparation, handoff and archive rules.
A late archive is clearly labelled EMERGENCY_DELIVERY and never claims to be
an on-time frozen card. All scheduled games and all four models are required,
with NO BET and no projected-score ties or winner contradictions.

Actual user delivery is a signed report/archive link or a webhook message that
contains all predictions. A local file or a private database receipt is not
counted as delivery. The four delivery stages are tracked separately:
archive published, channel accepted, report opened, user confirmed.
"""
import argparse
import contextlib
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
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forecastedge_notify as notify  # noqa: E402
import nfl_backup_publication as pub  # noqa: E402
from nfl_current_week_review_handoff import prepare as build_report  # noqa: E402
from nfl_four_model_review_report import render  # noqa: E402
from nfl_wednesday_delivery import ET, slot_times, stamp, validate_archive as validate_normal_archive  # noqa: E402

MODELS = ("A", "B", "C", "C-QB")
REQUIRED_WEEK15_GAMES = 16
REQUIRED_WEEK15_ROWS = 64
MAX_ARCHIVE = 16 * 1024 * 1024
CUTOFF = dt.time(11, 0)
DEADLINE = dt.time(11, 30)
AUTO_OPEN = dt.time(10, 20)
AUTO_CLOSE = dt.time(11, 30)
PRE_CUTOFF_RESCUE = dt.time(10, 50)
CHANNEL_LEASE = dt.timedelta(seconds=180)


class EmergencyError(ValueError):
    pass


def _redact(value):
    return notify.redact(value)


def _clock_for(now, clock):
    if clock is not None:
        return clock
    if now is not None:
        return lambda: now
    return lambda: dt.datetime.now(dt.timezone.utc)


def _preparation_validation_context():
    """Validate an already-generated pre-cutoff archive without opening new preparation."""
    @contextlib.contextmanager
    def manager():
        old = os.environ.get("FORECASTEDGE_PREPARE")
        os.environ["FORECASTEDGE_PREPARE"] = "1"
        try:
            yield
        finally:
            if old is None:
                os.environ.pop("FORECASTEDGE_PREPARE", None)
            else:
                os.environ["FORECASTEDGE_PREPARE"] = old
    return manager()


def _past_deadline(at, day):
    local = at.astimezone(ET)
    if local.date().isoformat() != day:
        return local.date().isoformat() > day
    return local.time() >= DEADLINE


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


def _validate_rows(report, projections, schedule, expected, week, season, day_count, day_rows, label):
    shown = {str(game["id"]): game for game in report.get("games", [])}
    if len(shown) != len(report.get("games", [])) or set(shown) != set(expected):
        raise EmergencyError(label + " game coverage does not match the schedule")
    projected = {str(game["id"]): game for game in projections.get("games", [])}
    if len(projected) != len(projections.get("games", [])) or set(projected) != set(expected):
        raise EmergencyError(label + " projection game coverage does not match the schedule")
    row_count = 0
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
    if (season, week) == (2026, 15):
        if len(expected) != day_count:
            raise EmergencyError("Week 15 requires 16 games")
        if row_count != day_rows:
            raise EmergencyError("Week 15 requires 64 predictions")
    return row_count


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
    row_count = _validate_rows(report, projections, schedule, expected, week_number, season,
                               REQUIRED_WEEK15_GAMES, REQUIRED_WEEK15_ROWS, "Report")
    kickoff = min(stamp(game["date"]) for game in expected.values())
    if not manifest.get("evaluatedAt"):
        raise EmergencyError("Archive generation timestamps are invalid")
    evaluated = stamp(manifest["evaluatedAt"])
    start_raw = manifest.get("preparationStartedAt") or manifest.get("githubRunStartedAt")
    if not start_raw:
        raise EmergencyError("Archive generation timestamps are invalid")
    started = stamp(start_raw)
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
    with _preparation_validation_context():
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
        "emergency": True,
        "frozenArchive": False,
    }


def validate_frozen_archive(blob, day, now):
    """Validate the original pre-cutoff frozen archive without regenerating it."""
    if not isinstance(blob, (bytes, bytearray)) or len(blob) > MAX_ARCHIVE:
        raise EmergencyError("Invalid archive bytes")
    now = stamp(now.isoformat() if isinstance(now, dt.datetime) else str(now))
    local = now.astimezone(ET)
    if local.weekday() != 2 or local.date().isoformat() != day:
        raise EmergencyError("Frozen archive delivery requires the current Wednesday Eastern date")
    try:
        times = slot_times(now)
        kickoff = validate_normal_archive(blob, times, now)
    except ValueError as exc:
        raise EmergencyError("Frozen archive failed normal validation: " + str(exc)) from exc
    manifest, files, html = _json_members(blob)
    if manifest.get("deliveryMode") == "EMERGENCY_DELIVERY" or manifest.get("status") == "EMERGENCY_DELIVERY":
        raise EmergencyError("Emergency archive is not the original frozen archive")
    if manifest.get("deliveryMode") not in (None, "NORMAL"):
        raise EmergencyError("Unknown archive delivery mode")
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
    if (report.get("season"), report.get("week")) != (season, week_number):
        raise EmergencyError("Report week does not match schedule")
    if (projections.get("season"), projections.get("week")) != (season, week_number):
        raise EmergencyError("Projection week does not match schedule")
    row_count = _validate_rows(report, projections, schedule, expected, week_number, season,
                               REQUIRED_WEEK15_GAMES, REQUIRED_WEEK15_ROWS, "Frozen report")
    if not manifest.get("evaluatedAt"):
        raise EmergencyError("Archive generation timestamps are invalid")
    evaluated = stamp(manifest["evaluatedAt"])
    if stamp(report.get("sourceGeneratedAt", "")) != evaluated:
        raise EmergencyError("Report generation time does not match manifest")
    if report.get("deliveryTiming") != "PRE_CUTOFF_PREPARATION":
        raise EmergencyError("Original frozen archive was not prepared before the cutoff")
    with _preparation_validation_context():
        expected_report = build_report(
            schedule, docs["inputs/draft.json"], docs["inputs/shadow.json"], docs["inputs/history.json"],
            evaluated, projections, docs.get("inputs/market.json"), delivery_mode="normal")
    if expected_report != report:
        raise EmergencyError("Frozen report does not match frozen inputs and model projections")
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
        "deliveryTiming": report.get("deliveryTiming"),
        "onTime": True,
        "late": False,
        "notice": report.get("notice", ""),
        "emergency": False,
        "frozenArchive": True,
    }


def _load_report(blob):
    _, files, _ = _json_members(blob)
    return json.loads(files["report.json"]), files["report.html"]


def predictions_text(report, meta, report_url=None):
    season, week = report.get("season"), report.get("week")
    if meta.get("frozenArchive"):
        timing_line = ("Delivery timing: ORIGINAL PRE-CUTOFF FROZEN ARCHIVE PRESERVED "
                       "(generated before 11:00 AM Eastern; delivered before the 11:30 deadline).")
    elif meta["onTime"]:
        timing_line = "Delivery timing: PRE-CUTOFF (on time before 11:00 AM Eastern)."
    else:
        timing_line = "Delivery timing: EMERGENCY AFTER 11:00 AM EASTERN - NOT AN ON-TIME FROZEN CARD."
    lines = [
        f"ForecastEdge NFL {season} Week {week}: {meta['gameCount']} games, {meta['predictionCount']} predictions. NO BET.",
        timing_line,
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
    except (URLError, OSError) as exc:
        raise EmergencyError("Publication service request failed: " + _redact(str(exc))) from exc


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
    except (URLError, OSError) as exc:
        raise EmergencyError("Publication service request failed: " + _redact(str(exc))) from exc


def _http_get_bytes(url, token, timeout=30):
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "::1", "localhost")):
        raise EmergencyError("Publication URL requires HTTPS or loopback")
    req = Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with build_opener(pub.NoRedirect()).open(req, timeout=timeout) as response:
            data = response.read(MAX_ARCHIVE + 1)
            if len(data) > MAX_ARCHIVE:
                raise EmergencyError("Archive download is too large")
            return data
    except HTTPError as error:
        raise EmergencyError(f"Archive download returned HTTP {error.code}") from error
    except (URLError, OSError) as exc:
        raise EmergencyError("Archive download failed: " + _redact(str(exc))) from exc


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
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


def _prepare_out(out):
    out = Path(out or "emergency-out")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(out, 0o700)
    except OSError:
        pass
    return out


class LocalState:
    """Durable local delivery-channel state, locked across processes."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass

    def _path(self, day, kind):
        return self.root / f"{day}.{kind}.json"

    def _lock(self):
        handle = (self.root / ".delivery-state.lock").open("a")
        fcntl.flock(handle, fcntl.LOCK_EX)
        return handle

    def _read(self, day, kind):
        path = self._path(day, kind)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_bytes())
        except (ValueError, OSError):
            return None

    def _write(self, day, kind, data):
        _atomic_write(self._path(day, kind), (json.dumps(data, sort_keys=True) + "\n").encode())

    def state(self, day, kind):
        with self._lock() as _handle:
            return self._read(day, kind)

    def claim(self, day, kind, event_id, channel, now):
        with self._lock() as _handle:
            data = self._read(day, kind)
            at = now.isoformat()
            if data:
                status = data.get("status")
                if status == "ACCEPTED":
                    return {"status": "ALREADY_ACCEPTED", "eventId": data.get("eventId"),
                            "acceptedAt": data.get("acceptedAt")}
                if status == "UNKNOWN":
                    return {"status": "OUTCOME_UNKNOWN", "eventId": data.get("eventId"),
                            "attemptedAt": data.get("attemptedAt")}
                if status == "SENDING":
                    attempted = stamp(data.get("attemptedAt", at))
                    if attempted + CHANNEL_LEASE > now:
                        return {"status": "IN_PROGRESS", "eventId": data.get("eventId"),
                                "attemptedAt": data.get("attemptedAt")}
                    data.update(status="UNKNOWN", updatedAt=at, detail="lease_expired")
                    self._write(day, kind, data)
                    return {"status": "OUTCOME_UNKNOWN", "eventId": data.get("eventId"),
                            "attemptedAt": data.get("attemptedAt")}
            record = {"eventId": event_id, "channel": channel, "status": "SENDING",
                      "attemptedAt": at, "updatedAt": at, "acceptedAt": None, "detail": None}
            self._write(day, kind, record)
            return {"status": "CLAIMED", "eventId": event_id, "attemptedAt": at}

    def finish(self, day, kind, event_id, status, detail, now):
        with self._lock() as _handle:
            data = self._read(day, kind)
            if not data:
                raise ValueError("No local channel attempt to complete")
            if data.get("eventId") != event_id:
                return {"status": "STALE_EVENT", "eventId": data.get("eventId")}
            if data.get("status") == "ACCEPTED":
                return {"status": "ALREADY_ACCEPTED", "eventId": event_id,
                        "acceptedAt": data.get("acceptedAt")}
            at = now.isoformat()
            data.update(status=status, updatedAt=at, detail=_redact(detail)[:500] if detail else None)
            if status == "ACCEPTED":
                data["acceptedAt"] = data.get("acceptedAt") or at
            self._write(day, kind, data)
            return {"status": status, "eventId": event_id, "acceptedAt": data.get("acceptedAt")}

    def record(self, day, kind, event_id, status, now):
        with self._lock() as _handle:
            data = self._read(day, kind) or {}
            at = now.isoformat()
            data.update(eventId=event_id, status=status, updatedAt=at,
                        channel=data.get("channel") or "webhook")
            if status == "ACCEPTED":
                data["acceptedAt"] = data.get("acceptedAt") or at
            self._write(day, kind, data)


class PublicationState:
    """Delivery-channel state stored in the shared publication service."""

    def __init__(self, base_url, token, timeout=15, allow_after_deadline=False):
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.allow_after_deadline = allow_after_deadline

    def _call(self, day, payload):
        return _http_post(self.base + "/delivery-channel/" + day,
                          json.dumps(payload, sort_keys=True).encode(), self.token, timeout=self.timeout)

    def claim(self, day, kind, event_id, channel, now):
        try:
            return self._call(day, {"action": "claim", "kind": kind, "eventId": event_id,
                                    "channel": channel,
                                    "allowAfterDeadline": bool(self.allow_after_deadline)})
        except Exception as exc:
            return {"status": "STATE_UNAVAILABLE", "error": _redact(str(exc))}

    def finish(self, day, kind, event_id, status, detail, now):
        try:
            return self._call(day, {"action": "complete", "kind": kind, "eventId": event_id,
                                    "status": status, "detail": _redact(detail) if detail else None})
        except Exception as exc:
            return {"status": "STATE_UNAVAILABLE", "error": _redact(str(exc))}


def _delivery_state(day, publication_url, token):
    if not publication_url or not token:
        return {"status": "UNKNOWN"}
    try:
        return _http_get(publication_url.rstrip("/") + "/delivery-receipt/" + day, token)
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": _redact(str(exc))}


def _normal_receipt(day, publication_url, token):
    if not publication_url or not token:
        return {"status": "UNKNOWN"}
    try:
        return _http_get(publication_url.rstrip("/") + "/receipt/" + day, token)
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": _redact(str(exc))}


def _emergency_receipt(day, publication_url, token):
    if not publication_url or not token:
        return {"status": "UNKNOWN"}
    try:
        return _http_get(publication_url.rstrip("/") + "/emergency/receipt/" + day, token)
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": _redact(str(exc))}


def _base_receipt(out, day, meta, kind, event_id, archive_name, status="PENDING"):
    return {
        "status": status,
        "success": False,
        "dryRun": False,
        "kind": kind,
        "day": day,
        "season": meta["season"],
        "week": meta["week"],
        "gameCount": meta["gameCount"],
        "predictionCount": meta["predictionCount"],
        "noBet": True,
        "emergency": bool(meta.get("emergency", kind == "emergency")),
        "frozenArchive": bool(meta.get("frozenArchive")),
        "deliveryTiming": meta["deliveryTiming"],
        "onTime": meta["onTime"],
        "late": meta["late"],
        "afterDeadline": False,
        "archiveSHA256": meta["sha256"],
        "archivePath": str(out / archive_name),
        "reportPath": str(out / "report.html"),
        "predictionsPath": str(out / "predictions.txt"),
        "eventId": event_id,
        "userConfirmed": False,
        "userReceiptStatus": "AWAITING_USER_CONFIRMATION",
        "deliveryStage": "NOT_PUBLISHED",
        "deliveryComplete": False,
        "channelStatus": "NOT_SENT",
        "stages": {
            "archivePublished": {"done": False, "at": None},
            "channelAccepted": {"done": False, "at": None},
            "reportOpened": {"done": False, "at": None},
            "userConfirmed": {"done": False, "at": None},
        },
        "notice": meta.get("notice", ""),
    }


def _write_failed(out, receipt, status, error, now=None):
    failed = dict(receipt)
    failed.update(status=status, success=False, error=_redact(error))
    if now is not None:
        failed["failedAt"] = now.isoformat()
    _atomic_write(out / "delivery-failed.json", (json.dumps(failed, indent=2, sort_keys=True) + "\n").encode())


def _write_receipt(out, receipt):
    _atomic_write(out / "delivery-receipt.json", (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode())


def sanitize_receipt(receipt):
    """Return a receipt safe for logs, summaries and GitHub artifacts."""
    allowed = ("status", "success", "dryRun", "kind", "day", "season", "week", "gameCount",
               "predictionCount", "noBet", "emergency", "frozenArchive", "deliveryTiming",
               "onTime", "late", "afterDeadline", "archiveSHA256", "eventId", "userConfirmed",
               "userReceiptStatus", "deliveryStage", "deliveryComplete", "channelStatus",
               "channelAcceptedAt", "channel", "deliveryChannelEventId", "notice", "error",
               "failedAt", "publicationStatus", "publicationError")
    out = {key: receipt.get(key) for key in allowed if key in receipt}
    if not out.get("status"):
        out["status"] = "UNKNOWN"
    stages = receipt.get("stages")
    if isinstance(stages, dict):
        out["stages"] = {key: {"done": bool((value or {}).get("done")),
                               "at": (value or {}).get("at")}
                         for key, value in stages.items()}
    publication = receipt.get("publication")
    if isinstance(publication, dict):
        out["publicationStatus"] = publication.get("status", "UNKNOWN")
        if publication.get("error"):
            out["publicationError"] = _redact(publication["error"])
    if out.get("error"):
        out["error"] = _redact(out["error"])
    return out


def _local_state_check(state_root, day, now):
    root = Path(state_root)
    if not root.exists():
        return None
    state = LocalState(root)
    for kind in ("normal", "emergency"):
        record = state.state(day, kind)
        if not record:
            continue
        status = record.get("status")
        if status == "ACCEPTED":
            return {"status": "AWAITING_USER_CONFIRMATION", "day": day, "kind": kind,
                    "userConfirmed": False, "deliveryStage": "CHANNEL_ACCEPTED",
                    "channelAcceptedAt": record.get("acceptedAt"),
                    "detail": "channel already accepted locally; duplicate send blocked"}
        if status == "UNKNOWN":
            return {"status": "CHANNEL_OUTCOME_UNKNOWN", "day": day, "kind": kind,
                    "userConfirmed": False, "detail": "channel outcome unknown; automatic resend blocked"}
        if status == "SENDING":
            try:
                attempted = stamp(record.get("attemptedAt", now.isoformat()))
            except (ValueError, TypeError):
                attempted = now
            if attempted + CHANNEL_LEASE > now:
                return {"status": "CHANNEL_IN_PROGRESS", "day": day, "kind": kind,
                        "userConfirmed": False}
    return None


def _dispatch_delivery(day, kind, event_id, out, receipt, payload, webhook, sender, backend,
                       local_state, clock, allow_after_deadline):
    def deadline_missed(message):
        receipt.update(status="DEADLINE_MISSED", success=False, afterDeadline=True,
                       onTime=False, late=True, userReceiptStatus="DEADLINE_MISSED")
        _write_failed(out, receipt, "DEADLINE_MISSED", message, clock())
        raise EmergencyError(message)

    url = webhook or os.environ.get("FORECASTEDGE_DELIVERY_WEBHOOK") or os.environ.get("FORECASTEDGE_ALERT_WEBHOOK")
    if not url or not url.strip():
        _write_failed(out, receipt, "CHANNEL_NOT_CONFIGURED",
                      "Set FORECASTEDGE_ALERT_WEBHOOK or FORECASTEDGE_DELIVERY_WEBHOOK", clock())
        raise EmergencyError("No user delivery webhook is configured; predictions were not delivered")
    now = clock()
    if _past_deadline(now, day) and not allow_after_deadline:
        deadline_missed("DEADLINE_MISSED: delivery deadline (11:30 AM Eastern) passed before channel send")
    if _past_deadline(now, day) and allow_after_deadline:
        if receipt.get("onTime"):
            receipt["onTime"] = False
            receipt["late"] = True

    def accepted_result(accepted_at):
        receipt.update(channel="webhook", channelAcceptedAt=accepted_at,
                       deliveryStage="CHANNEL_ACCEPTED", userConfirmed=False,
                       deliveryComplete=False)
        receipt["stages"]["channelAccepted"] = {"done": True, "at": accepted_at}
        if accepted_at:
            try:
                accepted_time = stamp(accepted_at)
            except (ValueError, TypeError):
                accepted_time = None
            if accepted_time is not None and _past_deadline(accepted_time, day):
                if allow_after_deadline:
                    receipt.update(status="LATE_REVIEW_ONLY_AFTER_DEADLINE_SENT", success=False,
                                   afterDeadline=True, onTime=False, late=True,
                                   userReceiptStatus="LATE_REVIEW_ONLY_AFTER_DEADLINE")
                    _write_receipt(out, receipt)
                    return receipt
                receipt.update(status="DELIVERED_AFTER_DEADLINE_NOT_VERIFIED", success=False,
                               afterDeadline=True, onTime=False, late=True,
                               userReceiptStatus="DELIVERED_AFTER_DEADLINE_NOT_VERIFIED")
                _write_receipt(out, receipt)
                raise EmergencyError("DELIVERED_AFTER_DEADLINE_NOT_VERIFIED: message was accepted after the 11:30 AM Eastern deadline")
        receipt.update(status="ALREADY_DELIVERED_TO_CHANNEL", success=True,
                       userReceiptStatus="SENT_TO_CHANNEL_AWAITING_CONFIRMATION")
        _write_receipt(out, receipt)
        return receipt

    local_record = local_state.state(day, kind)
    if local_record and local_record.get("status") in ("ACCEPTED", "UNKNOWN", "SENDING"):
        status = local_record.get("status")
        if status == "ACCEPTED":
            return accepted_result(local_record.get("acceptedAt"))
        if status == "UNKNOWN":
            receipt.update(status="CHANNEL_OUTCOME_UNKNOWN", success=False,
                           userReceiptStatus="CHANNEL_OUTCOME_UNKNOWN",
                           error="Channel outcome unknown; automatic resend blocked")
            _write_failed(out, receipt, "CHANNEL_OUTCOME_UNKNOWN",
                          "Channel outcome unknown; automatic resend blocked", now)
            raise EmergencyError("CHANNEL_OUTCOME_UNKNOWN: the channel may already have accepted the message")
        try:
            attempted = stamp(local_record.get("attemptedAt", now.isoformat()))
        except (ValueError, TypeError):
            attempted = now
        if attempted + CHANNEL_LEASE > now:
            receipt.update(status="CHANNEL_IN_PROGRESS", success=False,
                           userReceiptStatus="CHANNEL_IN_PROGRESS")
            _write_receipt(out, receipt)
            return receipt

    claim = backend.claim(day, kind, event_id, "webhook", now)
    if claim.get("status") == "STATE_UNAVAILABLE":
        claim = local_state.claim(day, kind, event_id, "webhook", now)
    claim_status = claim.get("status")
    if claim_status == "ALREADY_ACCEPTED":
        accepted_at = claim.get("acceptedAt")
        local_state.record(day, kind, event_id, "ACCEPTED", now)
        return accepted_result(accepted_at)
    if claim_status == "OUTCOME_UNKNOWN":
        receipt.update(status="CHANNEL_OUTCOME_UNKNOWN", success=False,
                       userReceiptStatus="CHANNEL_OUTCOME_UNKNOWN",
                       error="Channel outcome unknown; automatic resend blocked")
        _write_failed(out, receipt, "CHANNEL_OUTCOME_UNKNOWN",
                      "Channel outcome unknown; automatic resend blocked", now)
        raise EmergencyError("CHANNEL_OUTCOME_UNKNOWN: the channel may already have accepted the message")
    if claim_status == "IN_PROGRESS":
        receipt.update(status="CHANNEL_IN_PROGRESS", success=False,
                       userReceiptStatus="CHANNEL_IN_PROGRESS")
        _write_receipt(out, receipt)
        return receipt
    if claim_status == "DEADLINE_MISSED":
        deadline_missed("DEADLINE_MISSED: publication service rejected the channel claim after the deadline")
    if claim_status not in ("CLAIMED", None):
        receipt.update(status="CHANNEL_CLAIM_FAILED", success=False,
                       userReceiptStatus="CHANNEL_CLAIM_FAILED",
                       error=_redact(claim.get("error") or claim_status))
        _write_failed(out, receipt, "CHANNEL_CLAIM_FAILED", receipt["error"], now)
        raise EmergencyError("Unable to claim delivery channel: " + receipt["error"])

    send_now = clock()
    if _past_deadline(send_now, day) and not allow_after_deadline:
        backend.finish(day, kind, event_id, "FAILED", "deadline_before_send", send_now)
        local_state.finish(day, kind, event_id, "FAILED", "deadline_before_send", send_now)
        deadline_missed("DEADLINE_MISSED: delivery deadline (11:30 AM Eastern) passed before send")
    try:
        (sender or (lambda u, p: notify.send(u, p, retry_unknown=False)))(url.strip(), payload)
    except Exception as exc:
        outcome = getattr(exc, "outcome", "UNKNOWN")
        finish_status = "FAILED" if outcome in ("REJECTED", "UNREACHABLE") else "UNKNOWN"
        detail = _redact(str(exc))
        backend.finish(day, kind, event_id, finish_status, detail, clock())
        local_state.finish(day, kind, event_id, finish_status, detail, clock())
        status = "CHANNEL_SEND_FAILED" if finish_status == "FAILED" else "CHANNEL_OUTCOME_UNKNOWN"
        receipt.update(status=status, success=False, userReceiptStatus=status,
                       error=detail, channelStatus=finish_status)
        _write_failed(out, receipt, status, detail, clock())
        prefix = "User delivery webhook failed: " if finish_status == "FAILED" else "User delivery webhook outcome unknown: "
        raise EmergencyError(prefix + detail) from exc

    accepted_at = clock()
    backend.finish(day, kind, event_id, "ACCEPTED", None, accepted_at)
    local_state.record(day, kind, event_id, "ACCEPTED", accepted_at)
    receipt.update(channel="webhook", channelStatus="ACCEPTED",
                   channelAcceptedAt=accepted_at.isoformat(),
                   deliveryStage="CHANNEL_ACCEPTED",
                   userReceiptStatus="SENT_TO_CHANNEL_AWAITING_CONFIRMATION",
                   userConfirmed=False, deliveryComplete=False)
    receipt["stages"]["channelAccepted"] = {"done": True, "at": accepted_at.isoformat()}
    finished = clock()
    if _past_deadline(finished, day):
        if allow_after_deadline:
            receipt.update(status="LATE_REVIEW_ONLY_AFTER_DEADLINE_SENT", success=False,
                           afterDeadline=True, onTime=False, late=True,
                           userReceiptStatus="LATE_REVIEW_ONLY_AFTER_DEADLINE")
            _write_receipt(out, receipt)
            return receipt
        receipt.update(status="DELIVERED_AFTER_DEADLINE_NOT_VERIFIED", success=False,
                       afterDeadline=True, onTime=False, late=True,
                       userReceiptStatus="DELIVERED_AFTER_DEADLINE_NOT_VERIFIED")
        _write_receipt(out, receipt)
        raise EmergencyError("DELIVERED_AFTER_DEADLINE_NOT_VERIFIED: message may have been sent after the 11:30 AM Eastern deadline")
    receipt.update(status="DELIVERED_TO_CHANNEL", success=True)
    _write_receipt(out, receipt)
    return receipt


def _delivery_payload(day, kind, event_id, meta, report, text, links, emergency):
    return {
        "event": "forecastedge.daily_delivery",
        "eventId": event_id,
        "workflow": "ForecastEdge NFL weekly delivery",
        "status": ("emergency_delivery" if meta.get("late") else "emergency_pre_cutoff_delivery")
                  if emergency else "normal_delivery",
        "generatedAt": meta.get("deliveredAt") or dt.datetime.now(dt.timezone.utc).isoformat(),
        "text": text,
        "delivery": {**meta, "eventId": event_id, "emergency": emergency, "kind": kind,
                     "reportUrl": links["reportUrl"] if links else None},
    }


def deliver_archive(blob, day, now=None, out=None, publication_url=None, publication_token=None,
                    delivery_base_url=None, delivery_secret=None, webhook=None, dry_run=False,
                    sender=None, clock=None, allow_after_deadline=False, state_root=None):
    """Validate, optionally publish, send the user message and write a receipt."""
    clock = _clock_for(now, clock)
    started = clock()
    meta = validate_emergency_archive(blob, day, started)
    report, html = _load_report(blob)
    out = _prepare_out(out)
    archive_name = f"forecastedge-{day}-emergency-four-model.tar.gz"
    _atomic_write(out / archive_name, blob)
    _atomic_write(out / "report.html", html)
    _atomic_write(out / "predictions.txt", predictions_text(report, meta).encode())
    event_id = f"fe-delivery-{day}-emergency"
    receipt = _base_receipt(out, day, meta, "emergency", event_id, archive_name)
    local_root = Path(state_root or os.environ.get("FORECASTEDGE_STATE_DIR") or (out / "delivery-state"))
    local_state = LocalState(local_root)

    if dry_run:
        receipt.update(status="DRY_RUN_VALIDATED", success=False, dryRun=True,
                       publication={"status": "SKIPPED_DRY_RUN"},
                       deliveryStage="NOT_DELIVERED",
                       userReceiptStatus="DRY_RUN_ONLY")
        _write_receipt(out, receipt)
        return receipt

    if _past_deadline(started, day) and not allow_after_deadline:
        receipt.update(status="DEADLINE_MISSED", success=False, afterDeadline=True,
                       onTime=False, late=True, userReceiptStatus="DEADLINE_MISSED")
        _write_failed(out, receipt, "DEADLINE_MISSED",
                      "DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed", started)
        raise EmergencyError("DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed")

    publication, links, publication_ok = None, None, False
    if publication_url:
        if not publication_token:
            raise EmergencyError("Publication token is required with publication URL")
        base = publication_url.rstrip("/")
        if _past_deadline(clock(), day) and not allow_after_deadline:
            receipt.update(status="DEADLINE_MISSED", success=False, afterDeadline=True,
                           onTime=False, late=True, userReceiptStatus="DEADLINE_MISSED")
            _write_failed(out, receipt, "DEADLINE_MISSED",
                          "DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed before publication", clock())
            raise EmergencyError("DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed before publication")
        try:
            sealed = _http_post(base + "/emergency/seal", blob, publication_token)
            publish_path = "/emergency/publish" + ("?allow_after_deadline=1" if allow_after_deadline else "")
            published = _http_post(base + publish_path, b"", publication_token)
            if published.get("status") not in ("PUBLISHED", "ALREADY_PUBLISHED"):
                raise EmergencyError("Emergency publication failed: " + json.dumps(published, sort_keys=True))
            secret = delivery_secret or os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or publication_token
            links = pub.delivery_links(day, "emergency", (delivery_base_url or publication_url).rstrip("/"),
                                       secret, started)
            publication = {"status": "PUBLISHED", "sealed": sealed, "published": published, "links": links}
            publication_ok = True
            receipt["stages"]["archivePublished"] = {
                "done": True, "at": published.get("published_at") or sealed.get("sealed_at")}
            receipt["deliveryStage"] = "PUBLISHED"
            _atomic_write(out / "predictions.txt",
                          predictions_text(report, meta, links["reportUrl"]).encode())
        except Exception as exc:
            publication = {"status": "FAILED", "error": _redact(str(exc))}
        if _past_deadline(clock(), day) and not allow_after_deadline:
            receipt.update(status="DEADLINE_MISSED", success=False, afterDeadline=True,
                           onTime=False, late=True, userReceiptStatus="DEADLINE_MISSED")
            _write_failed(out, receipt, "DEADLINE_MISSED",
                          "DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed after publication", clock())
            raise EmergencyError("DEADLINE_MISSED: emergency delivery deadline (11:30 AM Eastern) passed after publication")
    if publication is not None:
        receipt["publication"] = publication
    meta_with_time = dict(meta, deliveredAt=clock().isoformat())
    text = predictions_text(report, meta, links["reportUrl"] if links else None)
    payload = _delivery_payload(day, "emergency", event_id, meta_with_time, report, text, links, True)
    backend = (PublicationState(publication_url, publication_token,
                                allow_after_deadline=allow_after_deadline)
               if publication_url and publication_token and publication_ok else local_state)
    return _dispatch_delivery(day, "emergency", event_id, out, receipt, payload, webhook, sender,
                              backend, local_state, clock, allow_after_deadline)


def deliver_stored_emergency(day, now=None, out=None, publication_url=None, publication_token=None,
                             delivery_base_url=None, delivery_secret=None, webhook=None,
                             sender=None, clock=None, state_root=None, allow_after_deadline=False):
    """Deliver an already stored emergency archive without regenerating predictions."""
    if not publication_url or not publication_token:
        raise EmergencyError("Stored emergency delivery requires the publication service")
    clock = _clock_for(now, clock)
    started = clock()
    base = publication_url.rstrip("/")
    stored = _emergency_receipt(day, publication_url, publication_token)
    if not isinstance(stored, dict) or stored.get("status") not in ("EMERGENCY_SEALED", "VERIFIED"):
        return {"status": stored.get("status", "NO_ARCHIVE") if isinstance(stored, dict) else "NO_ARCHIVE",
                "day": day}
    blob = _http_get_bytes(base + "/emergency/archive/" + day, publication_token)
    if hashlib.sha256(blob).hexdigest() != stored.get("sha256"):
        raise EmergencyError("Stored emergency archive digest mismatch")
    meta = validate_emergency_archive(blob, day, started)
    report, html = _load_report(blob)
    out = _prepare_out(out)
    archive_name = f"forecastedge-{day}-emergency-four-model.tar.gz"
    _atomic_write(out / archive_name, blob)
    _atomic_write(out / "report.html", html)
    _atomic_write(out / "predictions.txt", predictions_text(report, meta).encode())
    links, publication, publication_ok = None, None, False
    if stored.get("status") == "EMERGENCY_SEALED":
        publish_path = "/emergency/publish" + ("?allow_after_deadline=1" if allow_after_deadline else "")
        published = _http_post(base + publish_path, b"", publication_token)
        if published.get("status") not in ("PUBLISHED", "ALREADY_PUBLISHED"):
            raise EmergencyError("Emergency publication failed: " + json.dumps(published, sort_keys=True))
        stored = {**stored, **published, "status": "VERIFIED"}
    secret = delivery_secret or os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or publication_token
    links = pub.delivery_links(day, "emergency", (delivery_base_url or publication_url).rstrip("/"),
                               secret, started)
    publication = {"status": "VERIFIED", "receipt": stored, "links": links}
    publication_ok = True
    event_id = f"fe-delivery-{day}-emergency"
    receipt = _base_receipt(out, day, meta, "emergency", event_id, archive_name)
    receipt["publication"] = publication
    receipt["stages"]["archivePublished"] = {"done": True,
                                             "at": stored.get("published_at")}
    receipt["deliveryStage"] = "PUBLISHED"
    text = predictions_text(report, meta, links["reportUrl"])
    payload = _delivery_payload(day, "emergency", event_id, dict(meta, deliveredAt=clock().isoformat()),
                                report, text, links, True)
    local_root = Path(state_root or os.environ.get("FORECASTEDGE_STATE_DIR") or (out / "delivery-state"))
    local_state = LocalState(local_root)
    backend = PublicationState(publication_url, publication_token,
                               allow_after_deadline=allow_after_deadline)
    return _dispatch_delivery(day, "emergency", event_id, out, receipt, payload, webhook, sender,
                              backend, local_state, clock, allow_after_deadline)


def deliver_frozen_archive(day, now=None, out=None, publication_url=None, publication_token=None,
                           delivery_base_url=None, delivery_secret=None, webhook=None,
                           sender=None, clock=None, state_root=None, allow_after_deadline=False):
    """Publish and deliver the original pre-cutoff frozen archive. Never regenerates picks."""
    if not publication_url or not publication_token:
        raise EmergencyError("Frozen archive delivery requires the publication service")
    clock = _clock_for(now, clock)
    started = clock()
    local = started.astimezone(ET)
    if local.weekday() != 2 or local.date().isoformat() != day:
        raise EmergencyError("Frozen archive delivery requires the current Wednesday Eastern date")
    if local.time() < CUTOFF:
        raise EmergencyError("Original frozen archive cannot be published before 11:00 AM Eastern")
    base = publication_url.rstrip("/")
    receipt_info = _normal_receipt(day, publication_url, publication_token)
    if not isinstance(receipt_info, dict):
        raise EmergencyError("Publication receipt unavailable")
    if receipt_info.get("status") == "NO_ARCHIVE":
        return {"status": "NO_ARCHIVE", "day": day}
    if receipt_info.get("status") not in ("SEALED", "VERIFIED"):
        if receipt_info.get("status") == "DEADLINE_MISSED":
            raise EmergencyError("DEADLINE_MISSED: frozen archive publication deadline passed")
        raise EmergencyError("Unexpected publication receipt: " + str(receipt_info.get("status")))
    if _past_deadline(started, day) and not allow_after_deadline:
        raise EmergencyError("DEADLINE_MISSED: delivery deadline (11:30 AM Eastern) passed")
    if receipt_info.get("status") == "SEALED":
        published = _http_post(base + "/primary", b"", publication_token)
        if published.get("status") not in ("PUBLISHED", "ALREADY_PUBLISHED"):
            raise EmergencyError("Frozen archive publication failed: " + json.dumps(published, sort_keys=True))
        receipt_info = _normal_receipt(day, publication_url, publication_token)
        if not isinstance(receipt_info, dict) or receipt_info.get("status") != "VERIFIED":
            raise EmergencyError("Frozen archive publication could not be verified")
    blob = _http_get_bytes(base + "/archive/" + day, publication_token)
    if hashlib.sha256(blob).hexdigest() != receipt_info.get("sha256"):
        raise EmergencyError("Frozen archive download digest mismatch")
    meta = validate_frozen_archive(blob, day, started)
    meta["sha256"] = receipt_info["sha256"]
    report, html = _load_report(blob)
    out = _prepare_out(out)
    archive_name = f"forecastedge-{day}-frozen-four-model.tar.gz"
    _atomic_write(out / archive_name, blob)
    _atomic_write(out / "report.html", html)
    secret = delivery_secret or os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or publication_token
    links = pub.delivery_links(day, "normal", (delivery_base_url or publication_url).rstrip("/"),
                               secret, started)
    _atomic_write(out / "predictions.txt", predictions_text(report, meta, links["reportUrl"]).encode())
    event_id = f"fe-delivery-{day}-normal"
    receipt = _base_receipt(out, day, meta, "normal", event_id, archive_name)
    receipt["publication"] = {"status": "VERIFIED", "receipt": receipt_info, "links": links}
    receipt["stages"]["archivePublished"] = {"done": True, "at": receipt_info.get("published_at")}
    receipt["deliveryStage"] = "PUBLISHED"
    text = predictions_text(report, meta, links["reportUrl"])
    payload = _delivery_payload(day, "normal", event_id, dict(meta, deliveredAt=clock().isoformat()),
                                report, text, links, False)
    local_root = Path(state_root or os.environ.get("FORECASTEDGE_STATE_DIR") or (out / "delivery-state"))
    local_state = LocalState(local_root)
    backend = PublicationState(publication_url, publication_token,
                               allow_after_deadline=allow_after_deadline)
    return _dispatch_delivery(day, "normal", event_id, out, receipt, payload, webhook, sender,
                              backend, local_state, clock, allow_after_deadline)


def _auto_result(day, receipt, method):
    status = receipt.get("status")
    if status in ("DELIVERED_TO_CHANNEL", "ALREADY_DELIVERED_TO_CHANNEL", "CHANNEL_IN_PROGRESS"):
        return {"status": "RAN", "day": day, "returncode": 0, "method": method,
                "deliveryStatus": status, "userConfirmed": receipt.get("userConfirmed", False)}
    if status == "LATE_REVIEW_ONLY_AFTER_DEADLINE_SENT":
        return {"status": "RAN", "day": day, "returncode": 1, "method": method,
                "deliveryStatus": status, "userConfirmed": False}
    return {"status": "RAN", "day": day, "returncode": 1, "method": method,
            "deliveryStatus": status, "userConfirmed": False}


def auto_deliver(day=None, now=None, runner=None, clock=None, sender=None):
    """Independent host fallback: deliver the original frozen archive or run emergency recovery."""
    if os.environ.get("FORECASTEDGE_EMERGENCY_AUTO") != "1":
        raise EmergencyError("Set FORECASTEDGE_EMERGENCY_AUTO=1 to enable automatic fallback")
    clock = _clock_for(now, clock)
    current = clock()
    local = current.astimezone(ET)
    if local.weekday() != 2:
        return {"status": "NOT_WEDNESDAY"}
    target = day or local.date().isoformat()
    if target != local.date().isoformat():
        raise EmergencyError("Eastern date does not match the current Wednesday")
    if not AUTO_OPEN <= local.time() < AUTO_CLOSE:
        return {"status": "OUTSIDE_AUTO_WINDOW", "localTime": local.isoformat()}
    publication_url = os.environ.get("FORECASTEDGE_PUBLICATION_URL")
    token = os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN")
    state = _delivery_state(target, publication_url, token)
    state_status = state.get("status")
    if state_status == "VERIFIED":
        stages = state.get("stages") or {}
        if state.get("userConfirmed") or (stages.get("userConfirmed") or {}).get("done"):
            return {"status": "ALREADY_DELIVERED", "day": target, "userConfirmed": True,
                    "deliveryStage": "USER_CONFIRMED"}
        accepted = (state.get("channelStatus") == "ACCEPTED" or
                    (stages.get("channelAccepted") or {}).get("done"))
        if accepted:
            return {"status": "AWAITING_USER_CONFIRMATION", "day": target, "userConfirmed": False,
                    "deliveryStage": state.get("deliveryStage", "CHANNEL_ACCEPTED"),
                    "channelAcceptedAt": state.get("channelAcceptedAt")}
    state_root = Path(os.environ.get("FORECASTEDGE_STATE_DIR") or (Path(tempfile.gettempdir()) / ("forecastedge-" + str(os.getuid()))))
    lock_dir = state_root
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(lock_dir, 0o700)
    except OSError:
        pass
    with (lock_dir / "forecastedge-emergency-auto.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "BUSY"}
        now_local = clock().astimezone(ET)
        if not AUTO_OPEN <= now_local.time() < AUTO_CLOSE:
            return {"status": "OUTSIDE_AUTO_WINDOW", "localTime": now_local.isoformat()}
        if now_local.time() >= DEADLINE:
            return {"status": "DEADLINE_MISSED", "day": target, "localTime": now_local.isoformat()}
        local_block = _local_state_check(state_root, target, clock())
        if local_block:
            return local_block
        if state_status not in ("VERIFIED","NOT_DELIVERED"):
            raise EmergencyError("Cannot establish shared receipt state. Keep original archive pending.")
        out_root = Path(os.environ.get("FORECASTEDGE_EMERGENCY_OUT") or (state_root / "emergency-out"))
        delivery_base = os.environ.get("FORECASTEDGE_DELIVERY_BASE_URL")
        delivery_secret = os.environ.get("FORECASTEDGE_DELIVERY_SECRET")
        if publication_url and token:
            normal = _normal_receipt(target, publication_url, token)
            normal_status = normal.get("status") if isinstance(normal, dict) else None
            if normal_status in ("SEALED", "VERIFIED"):
                if now_local.time() < CUTOFF:
                    return {"status": "FROZEN_ARCHIVE_READY", "day": target,
                            "archive": "normal", "publicationStatus": normal_status}
                result = deliver_frozen_archive(
                    target, out=out_root, publication_url=publication_url,
                    publication_token=token, delivery_base_url=delivery_base,
                    delivery_secret=delivery_secret, webhook=None, sender=sender, clock=clock,
                    state_root=state_root)
                return _auto_result(target, result, "frozen_normal")
            if normal_status != "NO_ARCHIVE":
                raise EmergencyError("Normal archive lookup unresolved")
            emergency_receipt = _emergency_receipt(target, publication_url, token)
            emergency_status = emergency_receipt.get("status") if isinstance(emergency_receipt, dict) else None
            if emergency_status in ("EMERGENCY_SEALED", "VERIFIED"):
                result = deliver_stored_emergency(
                    target, out=out_root, publication_url=publication_url,
                    publication_token=token, delivery_base_url=delivery_base,
                    delivery_secret=delivery_secret, webhook=None, sender=sender, clock=clock,
                    state_root=state_root)
                if isinstance(result, dict) and result.get("status") in ("EMERGENCY_SEALED", "VERIFIED",
                                                                         "NO_ARCHIVE"):
                    pass
                else:
                    return _auto_result(target, result, "stored_emergency")
            if emergency_status != "NO_ARCHIVE":
                raise EmergencyError("Emergency archive lookup unresolved")
            if now_local.time() < PRE_CUTOFF_RESCUE:
                return {"status": "PREPARATION_PENDING", "day": target}
        env = dict(os.environ, FORECASTEDGE_EMERGENCY_DAY=target)
        command = ["bash", str(Path(__file__).resolve().parents[1] / "ops/nfl-backup/emergency_delivery.sh")]
        result = (runner or subprocess.run)(command, env=env)
        return {"status": "RAN", "day": target, "returncode": result.returncode,
                "method": "regenerated_emergency"}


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
    p_deliver.add_argument("--allow-after-deadline", action="store_true")
    p_auto = sub.add_parser("auto")
    p_auto.add_argument("--day")
    p_auto.add_argument("--now")
    p_sanitize = sub.add_parser("sanitize")
    p_sanitize.add_argument("--input", type=Path, required=True)
    p_sanitize.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            now = stamp(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
            meta = validate_emergency_archive(args.archive.read_bytes(), args.day, now)
            print(json.dumps(meta, sort_keys=True))
            return 0
        if args.command == "deliver":
            receipt = deliver_archive(
                args.archive.read_bytes(), args.day,
                now=stamp(args.now) if args.now else None, out=args.out,
                publication_url=args.publication_url or os.environ.get("FORECASTEDGE_PUBLICATION_URL"),
                publication_token=args.publication_token or os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN"),
                delivery_base_url=args.delivery_base_url or os.environ.get("FORECASTEDGE_DELIVERY_BASE_URL"),
                dry_run=args.dry_run, allow_after_deadline=args.allow_after_deadline)
            print(json.dumps(sanitize_receipt(receipt), sort_keys=True))
            return 0
        if args.command == "auto":
            now = stamp(args.now) if args.now else None
            result = auto_deliver(args.day, now=now)
            print(json.dumps(result, sort_keys=True))
            ok_statuses = ("NOT_WEDNESDAY", "OUTSIDE_AUTO_WINDOW", "ALREADY_DELIVERED", "BUSY",
                           "RAN", "AWAITING_USER_CONFIRMATION", "FROZEN_ARCHIVE_READY",
                           "PREPARATION_PENDING", "EMERGENCY_ARCHIVE_READY", "CHANNEL_IN_PROGRESS")
            return 0 if result.get("status") in ok_statuses and result.get("returncode", 0) == 0 else 1
        if args.command == "sanitize":
            data = json.loads(args.input.read_text())
            cleaned = sanitize_receipt(data)
            args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _atomic_write(args.output, (json.dumps(cleaned, indent=2, sort_keys=True) + "\n").encode())
            print(json.dumps(cleaned, sort_keys=True))
            return 0
    except (EmergencyError, ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        print(f"::error::Emergency delivery failed: {_redact(exc)}")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
