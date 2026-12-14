"""Canonical Wednesday review publication shared by Actions and an external host."""
import argparse
import base64
from nfl_recovery_store import journal, restore, check_live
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
from urllib.parse import urlsplit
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
            "sealed_at": sealed_at, "published_at": published_at, "download": f"/archive/{day}",
        }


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

        def do_GET(self):
            if not self.authorized(read=True):
                return
            resource, _, day = self.path.lstrip("/").partition("/")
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
            if not self.authorized():
                return
            try:
                if self.path == "/seal":
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= MAX_ARCHIVE:
                        raise ValueError("Invalid archive length")
                    self.connection.settimeout(10)
                    result = store.seal(self.rfile.read(length))
                elif self.path in ("/primary", "/backup"):
                    result = store.publish(self.path[1:])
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
            if route.startswith("/archive/"):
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
