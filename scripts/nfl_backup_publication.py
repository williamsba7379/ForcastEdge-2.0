"""Canonical Wednesday review publication shared by Actions and an external host."""
import argparse
import base64
from nfl_recovery_store import journal, restore, check_live, save
from contextlib import closing
import datetime as dt
import hashlib
import io
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import tarfile
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from nfl_wednesday_delivery import ET, confirm_empty_slate, slot_times, stamp, validate_archive

MAX_ARCHIVE = 16 * 1024 * 1024


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def primary_opening(cutoff, deadline):
    return cutoff if cutoff < deadline else deadline - dt.timedelta(seconds=30)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


class Publication:
    def __init__(self, database, clock=utcnow, mirror=None):
        self.mirror = mirror
        self.database = database
        self.clock = clock
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS archives (
                    day TEXT PRIMARY KEY, blob BLOB NOT NULL, sha256 TEXT NOT NULL,
                    sealed_at TEXT NOT NULL, kickoff TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS receipts (
                    day TEXT PRIMARY KEY REFERENCES archives(day),
                    source TEXT NOT NULL, published_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS emergency_archives (
                    day TEXT PRIMARY KEY, blob BLOB NOT NULL, sha256 TEXT NOT NULL,
                    sealed_at TEXT NOT NULL, kickoff TEXT NOT NULL, timing TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS emergency_receipts (
                    day TEXT PRIMARY KEY REFERENCES emergency_archives(day),
                    source TEXT NOT NULL, published_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS delivery_views (
                    day TEXT NOT NULL, kind TEXT NOT NULL,
                    first_viewed_at TEXT NOT NULL, confirmed_at TEXT,
                    PRIMARY KEY (day, kind)
                );
                CREATE TABLE IF NOT EXISTS delivery_channels (
                    day TEXT NOT NULL, kind TEXT NOT NULL,
                    event_id TEXT NOT NULL, channel TEXT NOT NULL, status TEXT NOT NULL,
                    attempted_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    accepted_at TEXT, detail TEXT,
                    PRIMARY KEY (day, kind)
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=3)
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA synchronous = FULL")
        return db

    def seal(self, blob):
        times = slot_times(self.clock())
        kickoff = validate_archive(blob, times, self.clock())
        if self.mirror:
            check_live(blob, times)
        checksum = digest(blob)
        day = times[0].date().isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            restore(db, self.mirror, day)
            existing = db.execute("SELECT sha256 FROM archives WHERE day = ?", (day,)).fetchone()
            if existing:
                return {"status": "ALREADY_SEALED", "day": day, "sha256": existing[0]}
            now = self.clock()
            if not times[10] <= now < min(times[0], kickoff):
                raise ValueError("Archive was not sealed before the cutoff and kickoff")
            journal(self.mirror, day, "seal", dict(day=day, blob=base64.b64encode(blob).decode(),
                    sha256=checksum, sealed_at=now.isoformat(), kickoff=kickoff.isoformat()))
            db.execute("INSERT INTO archives VALUES (?, ?, ?, ?, ?)",
                       (day, blob, checksum, now.isoformat(), kickoff.isoformat()))
        return {"status": "SEALED", "day": day, "sha256": checksum}

    def publish(self, source):
        if source not in ("primary", "backup"):
            raise ValueError("Unknown publication path")
        times = slot_times(self.clock())
        day = times[0].date().isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            restore(db, self.mirror, day)
            row = db.execute("SELECT blob, sha256, sealed_at, kickoff FROM archives WHERE day = ?",
                             (day,)).fetchone()
            if not row:
                return {"status": "NO_ARCHIVE", "day": day}
            blob, checksum, sealed_at, kickoff = row
            if digest(blob) != checksum:
                raise ValueError("Sealed archive digest mismatch")
            existing = db.execute("SELECT source FROM receipts WHERE day = ?", (day,)).fetchone()
            if existing:
                return {"status": "ALREADY_PUBLISHED", "day": day, "source": existing[0]}
            deadline = min(times[30], stamp(kickoff))
            opening = primary_opening(times[0], deadline)
            if source == "backup":
                opening = min(times[7], opening + (deadline - opening) / 2)
            now = self.clock()
            if now >= deadline:
                return {"status": "DEADLINE_MISSED", "day": day, "deadline": deadline.isoformat()}
            if now < opening or now <= stamp(sealed_at):
                return {"status": "WAITING", "day": day}
            journal(self.mirror, day, "receipt", dict(day=day, sha256=checksum, source=source,
                    published_at=now.isoformat()))
            db.execute("INSERT INTO receipts VALUES (?, ?, ?)", (day, source, now.isoformat()))
        return {"status": "PUBLISHED", "day": day, "source": source, "sha256": checksum,
                "published_at": now.isoformat(), "download": f"/archive/{day}"}

    def store_emergency(self, blob):
        now = self.clock()
        local = now.astimezone(ET)
        day = local.date().isoformat()
        if local.weekday() != 2 or local.time() < dt.time(10):
            raise ValueError("Emergency delivery is only available on Wednesday from 10:00 AM Eastern")
        info = _emergency_archive_info(blob, day, now)
        checksum = digest(blob)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT sha256 FROM emergency_archives WHERE day = ?", (day,)).fetchone()
            if existing:
                if existing[0] != checksum:
                    raise ValueError("Conflicting emergency archive for " + day)
                return {"status": "ALREADY_STORED", "day": day, "sha256": checksum, "timing": info["deliveryTiming"]}
            if self.mirror:
                save(Path(self.mirror) / f"{day}.emergency.json", {
                    "day": day, "sha256": checksum, "sealed_at": now.isoformat(),
                    "kickoff": info["kickoff"], "timing": info["deliveryTiming"],
                    "blob": base64.b64encode(blob).decode()})
            db.execute("INSERT INTO emergency_archives VALUES (?, ?, ?, ?, ?, ?)",
                       (day, blob, checksum, now.isoformat(), info["kickoff"], info["deliveryTiming"]))
        return {"status": "EMERGENCY_SEALED", "day": day, "sha256": checksum, "timing": info["deliveryTiming"]}

    def publish_emergency(self, source="emergency", allow_after_deadline=False):
        now = self.clock()
        local = now.astimezone(ET)
        day = local.date().isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT sha256, kickoff, timing FROM emergency_archives WHERE day = ?", (day,)).fetchone()
            if not row:
                return {"status": "NO_ARCHIVE", "day": day}
            checksum, kickoff, timing = row
            if digest(db.execute("SELECT blob FROM emergency_archives WHERE day = ?", (day,)).fetchone()[0]) != checksum:
                raise ValueError("Sealed emergency archive digest mismatch")
            existing = db.execute("SELECT source FROM emergency_receipts WHERE day = ?", (day,)).fetchone()
            if existing:
                return {"status": "ALREADY_PUBLISHED", "day": day, "sha256": checksum, "timing": timing,
                        "source": existing[0]}
            deadline = min(local.replace(hour=11, minute=30, second=0, microsecond=0), stamp(kickoff))
            if now >= deadline and not allow_after_deadline:
                return {"status": "DEADLINE_MISSED", "day": day, "kickoff": kickoff,
                        "deadline": deadline.isoformat()}
            db.execute("INSERT INTO emergency_receipts VALUES (?, ?, ?)", (day, source, now.isoformat()))
        return {"status": "PUBLISHED", "day": day, "source": source, "sha256": checksum,
                "published_at": now.isoformat(), "timing": timing, "download": f"/emergency/archive/{day}",
                "report": f"/emergency/report/{day}"}

    def read_emergency(self, day, download=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT a.blob, a.sha256, a.sealed_at, a.kickoff, a.timing,
                r.source, r.published_at FROM emergency_archives a
                LEFT JOIN emergency_receipts r USING (day) WHERE a.day = ?""", (day,)).fetchone()
        if not row:
            return {"status": "NO_ARCHIVE", "day": day}
        blob, checksum, sealed_at, kickoff, timing, source, published_at = row
        if digest(blob) != checksum:
            raise ValueError("Emergency archive digest mismatch")
        if published_at is None:
            return blob if download else {"status": "EMERGENCY_SEALED", "day": day, "kickoff": kickoff,
                                          "sha256": checksum, "timing": timing}
        return blob if download else {"status": "VERIFIED", "day": day, "source": source, "sha256": checksum,
                                      "sealed_at": sealed_at, "published_at": published_at, "timing": timing,
                                      "kickoff": kickoff, "download": f"/emergency/archive/{day}"}

    def get_delivery(self, day, kind):
        if kind == "normal":
            info = self.read(day, False)
            if not isinstance(info, dict) or info.get("status") != "VERIFIED":
                raise ValueError("Normal delivery is not verified")
            return self.read(day, True), info
        if kind == "emergency":
            info = self.read_emergency(day, False)
            if not isinstance(info, dict) or info.get("status") != "VERIFIED":
                raise ValueError("Emergency delivery is not verified")
            return self.read_emergency(day, True), info
        raise ValueError("Unknown delivery kind")

    def record_delivery_view(self, day, kind, now, confirmed=False):
        self.get_delivery(day, kind)
        at = now.isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT INTO delivery_views(day, kind, first_viewed_at)
                VALUES (?, ?, ?) ON CONFLICT(day, kind) DO NOTHING""", (day, kind, at))
            if confirmed:
                db.execute("""UPDATE delivery_views SET confirmed_at = COALESCE(confirmed_at, ?)
                    WHERE day = ? AND kind = ?""", (at, day, kind))
            row = db.execute("SELECT first_viewed_at, confirmed_at FROM delivery_views WHERE day=? AND kind=?",
                             (day, kind)).fetchone()
        return {"day": day, "kind": kind, "firstViewedAt": row[0], "confirmedAt": row[1],
                "userConfirmed": row[1] is not None}

    CHANNEL_LEASE = dt.timedelta(seconds=180)

    def begin_channel(self, day, kind, event_id, channel, now, allow_after_deadline=False):
        _blob, info = self.get_delivery(day, kind)
        if kind not in ("normal", "emergency") or not event_id or not channel:
            raise ValueError("Invalid channel claim")
        at = now.isoformat()
        local = now.astimezone(ET)
        day_local = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(11, 30), ET)
        deadline = min(day_local, stamp(info["kickoff"])) if info.get("kickoff") else day_local
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT event_id, channel, status, attempted_at, accepted_at
                FROM delivery_channels WHERE day=? AND kind=?""", (day, kind)).fetchone()
            if row:
                old_event, _old_channel, status, attempted, accepted = row
                if status == "ACCEPTED":
                    return {"status": "ALREADY_ACCEPTED", "day": day, "kind": kind,
                            "eventId": old_event, "acceptedAt": accepted}
                if status == "UNKNOWN":
                    return {"status": "OUTCOME_UNKNOWN", "day": day, "kind": kind,
                            "eventId": old_event, "attemptedAt": attempted}
                if status == "SENDING":
                    if stamp(attempted) + self.CHANNEL_LEASE > now:
                        return {"status": "IN_PROGRESS", "day": day, "kind": kind,
                                "eventId": old_event, "attemptedAt": attempted}
                    db.execute("""UPDATE delivery_channels SET status='UNKNOWN', updated_at=?, detail='lease_expired'
                        WHERE day=? AND kind=?""", (at, day, kind))
                    return {"status": "OUTCOME_UNKNOWN", "day": day, "kind": kind,
                            "eventId": old_event, "attemptedAt": attempted}
            if now >= deadline and not allow_after_deadline:
                return {"status": "DEADLINE_MISSED", "day": day, "kind": kind,
                        "deadline": deadline.isoformat(), "localTime": local.isoformat()}
            if row:
                db.execute("""UPDATE delivery_channels SET event_id=?, channel=?, status='SENDING',
                    attempted_at=?, updated_at=?, accepted_at=NULL, detail=NULL WHERE day=? AND kind=?""",
                    (event_id, channel, at, at, day, kind))
                return {"status": "CLAIMED", "day": day, "kind": kind, "eventId": event_id,
                        "attemptedAt": at}
            db.execute("""INSERT INTO delivery_channels(day, kind, event_id, channel, status, attempted_at, updated_at)
                VALUES (?, ?, ?, ?, 'SENDING', ?, ?)""", (day, kind, event_id, channel, at, at))
        return {"status": "CLAIMED", "day": day, "kind": kind, "eventId": event_id, "attemptedAt": at}

    def finish_channel(self, day, kind, event_id, status, detail, now):
        if kind not in ("normal", "emergency") or status not in ("ACCEPTED", "FAILED", "UNKNOWN"):
            raise ValueError("Invalid channel completion")
        at = now.isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT event_id, status, attempted_at, accepted_at
                FROM delivery_channels WHERE day=? AND kind=?""", (day, kind)).fetchone()
            if not row:
                raise ValueError("No channel attempt to complete")
            old_event, old_status, attempted, accepted = row
            if old_event != event_id:
                return {"status": "STALE_EVENT", "day": day, "kind": kind, "eventId": old_event,
                        "acceptedAt": accepted}
            if old_status == "ACCEPTED":
                return {"status": "ALREADY_ACCEPTED", "day": day, "kind": kind,
                        "eventId": old_event, "acceptedAt": accepted}
            accepted_at = at if status == "ACCEPTED" else accepted
            db.execute("""UPDATE delivery_channels SET status=?, updated_at=?, accepted_at=?, detail=?
                WHERE day=? AND kind=?""", (status, at, accepted_at, (detail or "")[:500] or None, day, kind))
        return {"status": status, "day": day, "kind": kind, "eventId": event_id,
                "acceptedAt": accepted_at, "attemptedAt": attempted}

    def delivery_receipt(self, day):
        for kind in ("normal", "emergency"):
            try:
                _, info = self.get_delivery(day, kind)
            except (ValueError, KeyError, TypeError):
                continue
            with closing(self.connect()) as db:
                view = db.execute("SELECT first_viewed_at, confirmed_at FROM delivery_views WHERE day=? AND kind=?",
                                  (day, kind)).fetchone()
                channel = db.execute("""SELECT event_id, channel, status, accepted_at
                    FROM delivery_channels WHERE day=? AND kind=?""", (day, kind)).fetchone()
            first_viewed = view[0] if view else None
            confirmed = view[1] if view else None
            channel_status = channel[2] if channel else "NOT_SENT"
            accepted_at = channel[3] if channel else None
            if confirmed:
                stage = "USER_CONFIRMED"
            elif first_viewed:
                stage = "REPORT_OPENED"
            elif channel_status == "ACCEPTED":
                stage = "CHANNEL_ACCEPTED"
            else:
                stage = "PUBLISHED"
            if channel_status == "ACCEPTED":
                receipt_status = "CONFIRMED" if confirmed else "AWAITING_USER_CONFIRMATION"
            elif channel_status in ("UNKNOWN", "SENDING"):
                receipt_status = "CHANNEL_OUTCOME_UNKNOWN" if channel_status == "UNKNOWN" else "CHANNEL_SENDING"
            elif channel_status == "FAILED":
                receipt_status = "CHANNEL_SEND_FAILED"
            else:
                receipt_status = "NOT_SENT_TO_CHANNEL"
            return {**info, "kind": kind, "firstViewedAt": first_viewed,
                    "confirmedAt": confirmed, "userConfirmed": bool(confirmed),
                    "deliveryStage": stage, "deliveryComplete": bool(confirmed),
                    "channelStatus": channel_status, "channelAcceptedAt": accepted_at,
                    "deliveryChannelEventId": channel[0] if channel else None,
                    "userReceiptStatus": receipt_status,
                    "stages": {
                        "archivePublished": {"done": True, "at": info.get("published_at")},
                        "channelAccepted": {"done": channel_status == "ACCEPTED", "at": accepted_at},
                        "reportOpened": {"done": first_viewed is not None, "at": first_viewed},
                        "userConfirmed": {"done": bool(confirmed), "at": confirmed},
                    }}
        return {"status": "NOT_DELIVERED", "day": day, "userConfirmed": False,
                "deliveryStage": "NOT_DELIVERED", "deliveryComplete": False,
                "channelStatus": "NOT_SENT", "userReceiptStatus": "NOT_SENT_TO_CHANNEL",
                "stages": {"archivePublished": {"done": False, "at": None},
                           "channelAccepted": {"done": False, "at": None},
                           "reportOpened": {"done": False, "at": None},
                           "userConfirmed": {"done": False, "at": None}}}

    def read(self, day, download=False):
        cutoff = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(11), ET)
        times = slot_times(cutoff)
        if day != cutoff.date().isoformat():
            raise ValueError("Invalid day")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            restore(db, self.mirror, day)
            row = db.execute("""
                SELECT blob, sha256, sealed_at, kickoff, source, published_at
                FROM archives LEFT JOIN receipts USING (day) WHERE day = ?
            """, (day,)).fetchone()
        if not row:
            return {"status": "NO_ARCHIVE", "day": day}
        blob, checksum, sealed_at, kickoff, source, published_at = row
        if digest(blob) != checksum:
            raise ValueError("Sealed archive digest mismatch")
        if published_at is None:
            return {"status": "SEALED", "day": day, "kickoff": kickoff, "sha256": checksum}
        deadline = min(times[30], stamp(kickoff))
        if not times[10] <= stamp(sealed_at) < min(cutoff, deadline):
            raise ValueError("Invalid seal timestamp")
        if not max(stamp(sealed_at), primary_opening(cutoff, deadline)) <= stamp(published_at) < deadline:
            raise ValueError("Invalid publication timestamp")
        return blob if download else {
            "status": "VERIFIED", "day": day, "source": source, "sha256": checksum,
            "sealed_at": sealed_at, "published_at": published_at, "kickoff": kickoff,
            "download": f"/archive/{day}",
        }


def delivery_signature(secret, day, kind, exp):
    return hmac.new(secret.encode(), f"{day}|{kind}|{exp}".encode(), hashlib.sha256).hexdigest()


def delivery_links(day, kind, base, secret, now, ttl_hours=168):
    if kind not in ("normal", "emergency") or not secret:
        raise ValueError("Delivery link needs a kind and secret")
    exp = int(now.timestamp()) + int(ttl_hours * 3600)
    sig = delivery_signature(secret, day, kind, exp)
    root = base.rstrip("/") + f"/deliver/{day}"
    query = f"?kind={kind}&exp={exp}&sig={sig}"
    return {"reportUrl": root + query, "archiveUrl": root + "/archive" + query,
            "confirmUrl": root + "/confirm" + query,
            "expiresAt": dt.datetime.fromtimestamp(exp, dt.timezone.utc).isoformat()}


def verify_delivery_signature(secret, day, kind, exp, sig, now):
    try:
        expiry = int(exp)
    except (TypeError, ValueError):
        return False
    if not secret or expiry <= int(now.timestamp()):
        return False
    return hmac.compare_digest(delivery_signature(secret, day, kind, expiry), str(sig))


def _emergency_archive_info(blob, day, now):
    from nfl_emergency_delivery import validate_emergency_archive
    return validate_emergency_archive(blob, day, now)


def handler(store, token, read_token=None):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, result, printable=False):
            raw = isinstance(result, bytes)
            payload = result if raw else json.dumps(result).encode()
            self.send_response(code)
            if printable:
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            elif not raw:
                self.send_header("Content-Type", "application/json")
            else:
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Disposition", 'attachment; filename="four-model-review.tar.gz"')
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self, read=False):
            value = self.headers.get("Authorization", "").encode()
            if hmac.compare_digest(value, ("Bearer " + token).encode()):
                return True
            if read and read_token and hmac.compare_digest(value, ("Bearer " + read_token).encode()):
                return True
            self.reply(401, {"status": "UNAUTHORIZED"})
            return False

        def signed(self, day, kind, query):
            secret = os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or token
            return verify_delivery_signature(secret, day, kind, query.get("exp", [""])[0],
                                             query.get("sig", [""])[0], store.clock())

        def report_from(self, blob, day, kind, query, expired=False):
            with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
                html = archive.extractfile("report.html").read()
            secret = os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or token
            q = "kind={}&exp={}&sig={}".format(kind, query.get("exp", [""])[0], query.get("sig", [""])[0])
            banner = (b"" if not expired else
                      b'<p class="warning">This signed delivery link has expired; use the authenticated report endpoint.</p>')
            form = (b'<hr><form method="post" action="/deliver/' + day.encode() + b'/confirm?' + q.encode()
                    + b'"><button type="submit">Confirm receipt of these 64 predictions</button></form>')
            return html.replace(b"</body>", banner + form + b"</body>") if b"</body>" in html else html + banner + form

        def do_GET(self):
            parsed = urlsplit(self.path)
            parts = [part for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query)
            if parts and parts[0] == "deliver":
                if len(parts) not in (2, 3):
                    self.reply(404, {"status": "NOT_FOUND"})
                    return
                day = parts[1]
                kind = query.get("kind", ["normal"])[0]
                if kind not in ("normal", "emergency") or not self.signed(day, kind, query):
                    self.reply(403, {"status": "FORBIDDEN"})
                    return
                try:
                    blob, meta = store.get_delivery(day, kind)
                    if len(parts) == 3 and parts[2] == "archive":
                        self.reply(200, blob)
                        return
                    if len(parts) == 3:
                        self.reply(404, {"status": "NOT_FOUND"})
                        return
                    store.record_delivery_view(day, kind, store.clock())
                    self.reply(200, self.report_from(blob, day, kind, query), printable=True)
                except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, sqlite3.Error):
                    self.reply(409, {"status": "UNVERIFIED"})
                return
            if not self.authorized(read=True):
                return
            if parsed.path.startswith("/emergency/"):
                resource, _, day = parsed.path[len("/emergency/"):].partition("/")
                if resource not in ("archive", "report", "receipt"):
                    self.reply(404, {"status": "NOT_FOUND"})
                    return
                try:
                    if resource == "receipt":
                        self.reply(200, store.read_emergency(day, download=False))
                        return
                    result = store.read_emergency(day, download=True)
                    if resource == "report" and isinstance(result, bytes):
                        with tarfile.open(fileobj=io.BytesIO(result), mode="r:gz") as archive:
                            self.reply(200, archive.extractfile("report.html").read(), printable=True)
                        return
                except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, sqlite3.Error):
                    self.reply(409, {"status": "UNVERIFIED"})
                    return
                self.reply(404 if isinstance(result, dict) else 200, result)
                return
            resource, _, day = parsed.path.lstrip("/").partition("/")
            if resource == "delivery-receipt":
                try:
                    self.reply(200, store.delivery_receipt(day))
                except (ValueError, KeyError, TypeError, sqlite3.Error):
                    self.reply(409, {"status": "UNVERIFIED"})
                return
            if resource not in ("receipt", "archive", "report"):
                self.reply(404, {"status": "NOT_FOUND"})
                return
            try:
                result = store.read(day, download=resource != "receipt")
                if resource == "report" and isinstance(result, bytes):
                    with tarfile.open(fileobj=io.BytesIO(result), mode="r:gz") as archive:
                        self.reply(200, archive.extractfile("report.html").read(), printable=True)
                    return
            except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, sqlite3.Error):
                self.reply(409, {"status": "UNVERIFIED"})
                return
            self.reply(404 if resource != "receipt" and isinstance(result, dict) else 200, result)

        def do_POST(self):
            parsed = urlsplit(self.path)
            parts = [part for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query)
            if len(parts) == 3 and parts[0] == "deliver" and parts[2] == "confirm":
                day = parts[1]
                kind = query.get("kind", ["normal"])[0]
                if kind not in ("normal", "emergency") or not self.signed(day, kind, query):
                    self.reply(403, {"status": "FORBIDDEN"})
                    return
                try:
                    result = store.record_delivery_view(day, kind, store.clock(), confirmed=True)
                except (ValueError, KeyError, TypeError, sqlite3.Error):
                    self.reply(409, {"status": "UNVERIFIED"})
                    return
                self.reply(200, result)
                return
            if not self.authorized():
                return
            try:
                if parsed.path == "/seal":
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= MAX_ARCHIVE:
                        raise ValueError("Invalid archive length")
                    self.connection.settimeout(10)
                    result = store.seal(self.rfile.read(length))
                elif parsed.path == "/emergency/seal":
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= MAX_ARCHIVE:
                        raise ValueError("Invalid archive length")
                    self.connection.settimeout(10)
                    result = store.store_emergency(self.rfile.read(length))
                elif parsed.path == "/emergency/publish":
                    allow_after = parse_qs(parsed.query).get("allow_after_deadline", ["0"])[0] in ("1", "true")
                    result = store.publish_emergency("emergency", allow_after_deadline=allow_after)
                elif parsed.path.startswith("/delivery-channel/"):
                    channel_parts = [part for part in parsed.path.split("/") if part]
                    if len(channel_parts) != 2:
                        raise ValueError("Invalid channel path")
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        raise ValueError("Invalid channel request length")
                    self.connection.settimeout(10)
                    body = json.loads(self.rfile.read(length))
                    kind = body.get("kind")
                    event_id = body.get("eventId")
                    action = body.get("action")
                    if kind not in ("normal", "emergency") or not event_id or action not in ("claim", "complete"):
                        raise ValueError("Invalid channel request")
                    if action == "claim":
                        result = store.begin_channel(channel_parts[1], kind, event_id,
                                                     body.get("channel") or "webhook", store.clock(),
                                                     allow_after_deadline=bool(body.get("allowAfterDeadline")))
                    else:
                        result = store.finish_channel(channel_parts[1], kind, event_id,
                                                      body.get("status"), body.get("detail"), store.clock())
                elif parsed.path in ("/primary", "/backup"):
                    result = store.publish(parsed.path[1:])
                else:
                    self.reply(404, {"status": "NOT_FOUND"})
                    return
            except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, tarfile.TarError) as error:
                self.reply(422, {"status": "REJECTED", "error": str(error)})
                return
            except sqlite3.Error:
                self.reply(503, {"status": "STORE_UNAVAILABLE"})
                return
            self.reply(200, result)

    return Handler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(route, data=None):
    base = os.environ["FORECASTEDGE_PUBLICATION_URL"].rstrip("/")
    endpoint = urlsplit(base)
    if (endpoint.scheme != "https" and
            (endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "::1", "localhost"))):
        raise ValueError("Publication requires HTTPS or a loopback endpoint")
    query = Request(base + route, data=data, headers={
        "Authorization": "Bearer " + os.environ["FORECASTEDGE_PUBLICATION_TOKEN"],
        "Content-Type": "application/octet-stream",
    })
    try:
        with build_opener(NoRedirect()).open(query, timeout=15) as response:
            if route.startswith("/archive/") or route.startswith("/emergency/archive/"):
                return response.read(MAX_ARCHIVE + 1)
            return json.load(response)
    except HTTPError as error:
        result = json.load(error)
        raise ValueError(f"Publication service returned HTTP {error.code}: {result}") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("serve", "seal", "primary", "tick", "verify", "needs-preparation"))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.operation == "serve":
        if not args.database or not os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN"):
            parser.error("serve requires --database and a publication token")
        os.environ["FORECASTEDGE_PREPARE"] = "1"
        store = Publication(args.database, mirror=Path(os.environ["FORECASTEDGE_ARCHIVE_DIR"]))
        server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                     handler(store, os.environ["FORECASTEDGE_PUBLICATION_TOKEN"],
                                             os.environ.get("FORECASTEDGE_PUBLICATION_READ_TOKEN")))
        server.serve_forever()
        return
    if args.operation == "seal":
        if not args.archive:
            parser.error("seal requires --archive")
        result = request("/seal", args.archive.read_bytes())
    elif args.operation == "primary":
        result = request("/primary", b"")
    else:
        now = utcnow().astimezone(ET)
        if now.weekday() != 2:
            raise ValueError("Wednesday only")
        if args.operation == "tick":
            if now.weekday() != 2 or not dt.time(10) <= now.time() < dt.time(11, 30):
                return
            result = request("/backup", b"")
        else:
            result = request(f"/receipt/{now.date().isoformat()}")
    if args.operation == "needs-preparation":
        raise SystemExit(0 if result["status"] == "NO_ARCHIVE" else 3)
    if args.operation == "verify" and result["status"] == "VERIFIED":
        if result["day"] != now.date().isoformat() or digest(request("/archive/" + result["day"])) != result["sha256"]:
            raise ValueError("Download does not match receipt")
    if args.operation == "verify" and result["status"] == "NO_ARCHIVE":
        if confirm_empty_slate(slot_times(now)[10]):
            return
    if args.operation == "verify" and result["status"] != "VERIFIED":
        status = "DEADLINE_MISSED" if now.time() >= dt.time(11, 30) else "PUBLICATION_UNVERIFIED"
        print(json.dumps({**result, "receipt_status": result["status"], "status": status}), flush=True)
        raise SystemExit(1)
    print(json.dumps(result), flush=True)
    if args.operation == "primary" and result["status"] not in ("PUBLISHED", "ALREADY_PUBLISHED"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
