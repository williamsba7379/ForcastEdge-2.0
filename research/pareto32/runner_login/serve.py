#!/usr/bin/env python3
"""Serve the temporary Pareto 3.2 runner sign-in page with strict headers.

Research only. NO BET. The server holds no credentials and writes no logs with
query strings, headers or request bodies. The page talks directly to the pinned
Supabase staging origin from the browser.
"""
from __future__ import annotations

import argparse
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent

CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "connect-src https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token "
    "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/rpc/ "
    "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/reservations; "
    "img-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; "
    "frame-src 'none'; object-src 'none'; manifest-src 'none'; media-src 'none'; "
    "worker-src 'none'"
)

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Pareto32RunnerLogin/1"
    sys_version = ""

    def log_request(self, code="-", size="-"):
        # Never log query strings, headers, bodies or credentials.
        path = urlsplit(self.path).path
        sys.stderr.write(f"{self.command} {path} {code}\n")
        sys.stderr.flush()

    def log_message(self, fmt, *args):
        return

    def _send_security_headers(self, content_type, content_length):
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(content_length))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
        )
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Permitted-Cross-Domain-Policies", "none")

    def _serve(self, send_body):
        parsed = urlsplit(self.path)
        route = parsed.path
        if parsed.query or parsed.fragment:
            self._not_found()
            return
        entry = FILES.get(route)
        if entry is None:
            self._not_found()
            return
        filename, content_type = entry
        target = (HERE / filename).resolve()
        if target.parent != HERE or not target.is_file():
            self._not_found()
            return
        data = target.read_bytes()
        self.send_response(200)
        self._send_security_headers(content_type, len(data))
        self.end_headers()
        if send_body:
            self.wfile.write(data)

    def _not_found(self):
        body = b"NOT_FOUND\n"
        self.send_response(404)
        self._send_security_headers("text/plain; charset=utf-8", len(body))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        self._serve(True)

    def do_HEAD(self):
        self._serve(False)

    def do_POST(self):
        body = b"METHOD_NOT_ALLOWED\n"
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self._send_security_headers("text/plain; charset=utf-8", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        self.do_POST()

    def do_PATCH(self):
        self.do_POST()

    def do_DELETE(self):
        self.do_POST()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    port = server.server_address[1]
    print(f"RUNNER_LOGIN_PORT={port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
