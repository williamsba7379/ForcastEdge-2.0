#!/usr/bin/env python3
"""Research 4.8 isolated signer HTTP wake service.

Research only. NO BET. This process owns only the separate signer credentials:
signing key custody, restricted intake JWT, publishable key and the dedicated
wake HMAC. It never holds publication, enqueuer, receipt or publication-tick
credentials.

Endpoints:
  GET /health  - sanitized config presence and service status only.
  POST /wake   - verifies the dedicated wake HMAC over the raw body, freshness,
                 fixed action-only body, persistent nonce replay store, approved
                 UTC window, hard deadline, and single-flight execution.

No caller-supplied document, digest, job ID or source URL is accepted.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import hmac
import json
import os
import re
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
for _p in (str(BASE45), str(BASE47), str(PKG)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import ArchiveError, iso_us, parse_utc  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
import signer48  # noqa: E402

SERVICE_NAME = "forecastedge-research-48-staging-signer"
SIGNER_HTTP_VERSION = "ForecastEdge Unified NFL Research 4.8 signer wake 1.0"
WAKE_ACTION = "signer_wake"
WAKE_SIGNATURE_HEADER = "X-Research48-Signature"
WAKE_TOLERANCE_SECONDS = 150
DEFAULT_MAX_RUN_SECONDS = 900
DEFAULT_APPROVED_WINDOW_START = "2026-12-23T13:00:00Z"
DEFAULT_APPROVED_WINDOW_END = "2026-12-23T16:00:00Z"
DEFAULT_HARD_DEADLINE = "2026-12-23T16:30:00Z"
DEFAULT_NONCE_RETENTION_SECONDS = 3600
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_MAX_BODY = 4096
SAFE_RESULT_KEYS = (
    "status", "reason", "committed", "duplicates", "already_persisted",
    "phase", "research_only", "wager", "bet", "job_id", "signer_id",
    "bundle_sha256", "document_sha256", "slate_sha256", "prediction_input_sha256",
    "error_type",
)


def render_usage_bound(*, wakes: int = 3, cold_start_minutes: float = 1.0,
                       max_run_minutes: float = 15.0,
                       idle_spin_down_minutes: float = 15.0) -> Dict[str, Any]:
    """Conservative free Render awake-time bound including idle spin-down.

    A free web service spins down after 15 minutes without inbound traffic.
    Each isolated wake can therefore keep an instance allocated for the cold
    start, up to the run cap, and the idle spin-down grace period. Wakes are
    60 minutes apart, so each wake is treated as a separate awake period.
    """
    per_wake = cold_start_minutes + max_run_minutes + idle_spin_down_minutes
    total_minutes = wakes * per_wake
    return {
        "wakes": wakes,
        "cold_start_minutes": cold_start_minutes,
        "max_run_minutes": max_run_minutes,
        "idle_spin_down_minutes": idle_spin_down_minutes,
        "per_wake_minutes": per_wake,
        "total_minutes": total_minutes,
        "total_hours": total_minutes / 60.0,
    }


class PersistentNonceStore:
    """Atomic, fsync-backed nonce replay store that survives process restarts."""

    def __init__(self, directory: Path | str,
                 retention_seconds: int = DEFAULT_NONCE_RETENTION_SECONDS):
        self.directory = Path(directory)
        self.retention_seconds = max(300, int(retention_seconds))
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass
        self._lock = threading.Lock()

    def _prune(self, now_ts: int) -> None:
        try:
            entries = list(self.directory.iterdir())
        except OSError:
            return
        for entry in entries:
            try:
                if not entry.is_file() or entry.is_symlink():
                    continue
                try:
                    seen = int(json.loads(entry.read_text(encoding="utf-8")).get("seen_at", 0))
                except Exception:
                    seen = int(entry.stat().st_mtime)
                if now_ts - seen > self.retention_seconds:
                    entry.unlink()
            except OSError:
                continue

    def consume(self, nonce: str, issued: int, now_ts: int) -> bool:
        if not NONCE_RE.fullmatch(str(nonce or "")):
            return False
        path = self.directory / nonce
        with self._lock:
            self._prune(now_ts)
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            try:
                fd = os.open(path, flags, 0o600)
            except FileExistsError:
                return False
            except OSError:
                raise
            try:
                payload = json.dumps(
                    {"nonce": nonce, "issued": int(issued), "seen_at": int(now_ts)},
                    sort_keys=True, separators=(",", ":"),
                ).encode("utf-8")
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
            try:
                dir_fd = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
            return True


def _sanitize_result(result: Any) -> Dict[str, Any]:
    if not isinstance(result, Mapping):
        return {"status": "BLOCKED", "reason": "INVALID_RUNNER_RESULT",
                "research_only": True, "wager": "NO BET", "bet": "NO BET"}
    out = {key: result[key] for key in SAFE_RESULT_KEYS if key in result}
    out.setdefault("status", "BLOCKED")
    out.setdefault("reason", "UNKNOWN")
    out["research_only"] = True
    out["wager"] = "NO BET"
    out["bet"] = "NO BET"
    return out


class SignerWakeApp:
    """Authenticated signer wake controller with persistent replay and single-flight."""

    def __init__(self, *,
                 hmac_key: str = "",
                 runner: Optional[Callable[[], Mapping[str, Any]]] = None,
                 clock: Optional[Callable[[], dt.datetime]] = None,
                 state_dir: Optional[Path | str] = None,
                 nonce_dir: Optional[Path | str] = None,
                 approved_window_start: str = DEFAULT_APPROVED_WINDOW_START,
                 approved_window_end: str = DEFAULT_APPROVED_WINDOW_END,
                 hard_deadline: str = DEFAULT_HARD_DEADLINE,
                 wake_tolerance_seconds: int = WAKE_TOLERANCE_SECONDS,
                 max_run_seconds: int = DEFAULT_MAX_RUN_SECONDS,
                 lease_seconds: int = DEFAULT_MAX_RUN_SECONDS,
                 signer_id: str = "research48-http-signer",
                 async_run: bool = True,
                 nonce_retention_seconds: int = DEFAULT_NONCE_RETENTION_SECONDS):
        self.hmac_key = str(hmac_key or "")
        self.runner = runner
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self.approved_window_start = parse_utc(approved_window_start)
        self.approved_window_end = parse_utc(approved_window_end)
        self.hard_deadline = parse_utc(hard_deadline)
        if not (self.approved_window_start < self.approved_window_end <= self.hard_deadline):
            raise ArchiveError("SIGNER_WINDOW_INVALID", "approved window/deadline order invalid")
        self.wake_tolerance_seconds = max(1, int(wake_tolerance_seconds))
        self.max_run_seconds = max(1, int(max_run_seconds))
        self.lease_seconds = max(1, int(lease_seconds))
        self.signer_id = str(signer_id or "research48-http-signer")
        self.async_run = bool(async_run)
        root = Path(state_dir or "/tmp/research48-signer/wake_state")
        root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass
        self.state_dir = root
        self.lock_path = root / "wake_run.lock"
        self.nonce_store = PersistentNonceStore(
            Path(nonce_dir) if nonce_dir is not None else root / "nonces",
            retention_seconds=nonce_retention_seconds,
        )
        self._active_lock = threading.Lock()
        self._run_active = False
        self._run_lock_fd: Optional[int] = None
        self.last_result: Optional[Dict[str, Any]] = None
        self.completed_runs = 0
        self.cold_start_health_ready = True

    @property
    def runtime_ready(self) -> bool:
        return len(self.hmac_key) >= 32 and callable(self.runner)

    def is_active(self) -> bool:
        with self._active_lock:
            return self._run_active

    def health(self) -> Dict[str, Any]:
        return {
            "service": SERVICE_NAME,
            "version": SIGNER_HTTP_VERSION,
            "status": "READY" if self.runtime_ready else "BLOCKED",
            "research_only": True,
            "wager": "NO BET",
            "bet": "NO BET",
            "phase": "intake",
            "signer_only": True,
            "publication_only": False,
            "wake_hmac_configured": len(self.hmac_key) >= 32,
            "signer_runtime_ready": callable(self.runner),
            "approved_window_start": iso_us(self.approved_window_start),
            "approved_window_end": iso_us(self.approved_window_end),
            "hard_deadline": iso_us(self.hard_deadline),
            "wake_freshness_seconds": self.wake_tolerance_seconds,
            "max_run_seconds": self.max_run_seconds,
            "nonce_store": "persistent_atomic_fsync",
            "active_run": self.is_active(),
            "cold_start_ready": self.cold_start_health_ready,
            "render_usage_bound": render_usage_bound(
                max_run_minutes=self.max_run_seconds / 60.0,
            ),
        }

    def _reserve_run(self) -> bool:
        with self._active_lock:
            if self._run_active:
                return False
            self._run_active = True
            fd: Optional[int] = None
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except (BlockingIOError, OSError):
                    os.close(fd)
                    self._run_active = False
                    return False
                os.ftruncate(fd, 0)
                os.write(fd, f"{os.getpid()}\n".encode("ascii"))
                os.fsync(fd)
            except OSError:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                self._run_active = False
                return False
            self._run_lock_fd = fd
            return True

    def _release_run(self) -> None:
        with self._active_lock:
            fd = self._run_lock_fd
            self._run_lock_fd = None
            self._run_active = False
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass

    def _execute(self) -> Dict[str, Any]:
        try:
            now = self.clock()
            if (now < self.approved_window_start or now >= self.approved_window_end
                    or now >= self.hard_deadline):
                result = {"status": "IDLE", "reason": "OUTSIDE_APPROVED_WINDOW",
                          "research_only": True, "wager": "NO BET", "bet": "NO BET"}
            elif not callable(self.runner):
                result = {"status": "BLOCKED", "reason": "RUNTIME_UNAVAILABLE",
                          "research_only": True, "wager": "NO BET", "bet": "NO BET"}
            else:
                raw_result = self.runner()
                result = _sanitize_result(raw_result)
                if self.clock() >= self.hard_deadline:
                    result = dict(result)
                    result["hard_deadline_reached"] = True
        except Exception as exc:
            result = {"status": "BLOCKED", "reason": "RUNNER_FAILURE",
                      "error_type": type(exc).__name__, "research_only": True,
                      "wager": "NO BET", "bet": "NO BET"}
        self.last_result = result
        self.completed_runs += 1
        return result

    def _run_single_flight(self) -> Dict[str, Any]:
        try:
            return self._execute()
        finally:
            self._release_run()

    def accept(self, raw: bytes, headers: Mapping[str, str]) -> Tuple[int, Dict[str, Any]]:
        """Authenticate one raw POST /wake request and start at most one run."""
        if len(self.hmac_key) < 32:
            return 503, {"status": "BLOCKED", "error": "wake authentication not configured",
                         "research_only": True, "wager": "NO BET"}
        lower = {str(k).lower(): str(v) for k, v in headers.items()}
        signature = lower.get(WAKE_SIGNATURE_HEADER.lower(), "").strip()
        expected = hmac.new(self.hmac_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return 403, {"error": "forbidden", "research_only": True, "wager": "NO BET"}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return 400, {"error": "invalid request"}
        if (not isinstance(payload, dict)
                or set(payload.keys()) != {"action", "issued", "nonce"}
                or payload.get("action") != WAKE_ACTION):
            return 400, {"error": "invalid request"}
        issued = payload.get("issued")
        nonce = payload.get("nonce")
        if isinstance(issued, bool) or not isinstance(issued, int):
            return 400, {"error": "invalid request"}
        if not isinstance(nonce, str) or not NONCE_RE.fullmatch(nonce):
            return 400, {"error": "invalid request"}
        now_dt = self.clock()
        now_ts = int(now_dt.timestamp())
        if abs(now_ts - issued) > self.wake_tolerance_seconds:
            return 400, {"error": "stale request"}
        try:
            consumed = self.nonce_store.consume(nonce, issued, now_ts)
        except OSError:
            return 503, {"error": "replay store unavailable", "status": "BLOCKED",
                         "research_only": True, "wager": "NO BET"}
        if not consumed:
            return 409, {"error": "replay", "status": "NOOP",
                         "reason": "WAKE_REPLAY", "research_only": True,
                         "wager": "NO BET", "bet": "NO BET"}
        if (now_dt < self.approved_window_start or now_dt >= self.approved_window_end
                or now_dt >= self.hard_deadline):
            reason = ("AFTER_FREEZE_OR_HARD_DEADLINE"
                      if now_dt >= self.approved_window_end or now_dt >= self.hard_deadline
                      else "BEFORE_APPROVED_WINDOW")
            return 200, {"status": "IDLE", "reason": reason, "research_only": True,
                         "wager": "NO BET", "bet": "NO BET"}
        if not self._reserve_run():
            return 409, {"error": "run in progress", "status": "NOOP",
                         "reason": "RUN_IN_PROGRESS", "research_only": True,
                         "wager": "NO BET", "bet": "NO BET"}
        if self.async_run:
            thread = threading.Thread(target=self._run_single_flight,
                                      name="research48-signer-run", daemon=True)
            thread.start()
            return 202, {"status": "ACCEPTED", "reason": "WAKE_ACCEPTED",
                         "research_only": True, "wager": "NO BET", "bet": "NO BET",
                         "active_run": True}
        result = self._run_single_flight()
        return 200, {"status": result.get("status", "BLOCKED"),
                     "reason": result.get("reason"), "result": result,
                     "research_only": True, "wager": "NO BET", "bet": "NO BET"}


def signer_http_env_violations(env: Optional[Mapping[str, str]] = None) -> list:
    return signer48.signer_env_violations(env)


def missing_signer_http_config_names(env: Optional[Mapping[str, str]] = None,
                                     rehearsal: bool = False) -> list:
    source = os.environ if env is None else env
    names = set(signer48.missing_signer_config_names(source, rehearsal=rehearsal))
    if len(str(source.get("RESEARCH48_SIGNER_WAKE_HMAC") or "").strip()) < 32:
        names.add("RESEARCH48_SIGNER_WAKE_HMAC")
    return sorted(names)


def build_signer_http_from_env(env: Optional[Mapping[str, str]] = None, *,
                               clock: Optional[Callable[[], dt.datetime]] = None,
                               runner: Optional[Callable[[], Mapping[str, Any]]] = None,
                               async_run: bool = True) -> SignerWakeApp:
    source = os.environ if env is None else env
    violations = signer_http_env_violations(source)
    if violations:
        raise ArchiveError("SIGNER_SECRET_FORBIDDEN",
                           "signer wake service must not hold publication credentials")
    hmac_key = str(source.get("RESEARCH48_SIGNER_WAKE_HMAC") or "").strip()
    if len(hmac_key) < 32:
        raise ArchiveError("SIGNER_WAKE_HMAC_REQUIRED",
                           "dedicated wake HMAC must be at least 32 characters")
    work_raw = source.get("RESEARCH48_SIGNER_WORK_DIR") or source.get("RESEARCH42_WORK_DIR") or "/tmp/research48-signer"
    state_dir = Path(source.get("RESEARCH48_WAKE_STATE_DIR") or str(Path(work_raw) / "wake_state"))
    if runner is None:
        config = signer48.signer_config_from_env(source)
        archive, signer = signer48.build_signer_runtime48(config, clock=clock, env=source)
        def runner():
            return signer.run_once(
                archive, lease_seconds=config.lease_seconds, signer_id=config.signer_id,
            )
    return SignerWakeApp(
        hmac_key=hmac_key,
        runner=runner,
        clock=clock,
        state_dir=state_dir,
        approved_window_start=str(source.get("RESEARCH48_APPROVED_WINDOW_START") or DEFAULT_APPROVED_WINDOW_START),
        approved_window_end=str(source.get("RESEARCH48_APPROVED_WINDOW_END") or DEFAULT_APPROVED_WINDOW_END),
        hard_deadline=str(source.get("RESEARCH48_HARD_DEADLINE") or DEFAULT_HARD_DEADLINE),
        wake_tolerance_seconds=int(source.get("RESEARCH48_WAKE_TOLERANCE_SECONDS") or WAKE_TOLERANCE_SECONDS),
        max_run_seconds=int(source.get("RESEARCH48_WAKE_MAX_RUN_SECONDS") or DEFAULT_MAX_RUN_SECONDS),
        lease_seconds=int(source.get("RESEARCH48_SIGNER_LEASE_SECONDS") or DEFAULT_MAX_RUN_SECONDS),
        signer_id=str(source.get("RESEARCH48_SIGNER_ID") or "research48-http-signer"),
        async_run=async_run,
    )


def make_handler(app: SignerWakeApp):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ForecastEdgeResearch48Signer/1.0"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, fmt, *args):
            return

        def _reply(self, status: int, obj: Dict[str, Any],
                   extra: Optional[Dict[str, str]] = None):
            body = json.dumps(obj, allow_nan=False, separators=(",", ":"),
                              sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _dispatch(self, method: str):
            path = self.path.split("?", 1)[0]
            if path == "/health":
                if method != "GET":
                    self._reply(405, {"error": "method not allowed"}, {"Allow": "GET"})
                    return
                health = app.health()
                self._reply(200 if health["status"] == "READY" else 503, health)
                return
            if path == "/wake":
                if method != "POST":
                    self._reply(405, {"error": "method not allowed"}, {"Allow": "POST"})
                    return
                self._wake()
                return
            self._reply(404, {"error": "not found"})

        def _wake(self):
            lower_headers = {k.lower(): v for k, v in self.headers.items()}
            if "transfer-encoding" in lower_headers:
                self._reply(400, {"error": "invalid request"})
                return
            try:
                length = int(lower_headers.get("content-length", "0"))
            except Exception:
                length = 0
            if length <= 0 or length > _MAX_BODY:
                self._reply(413, {"error": "invalid request"})
                return
            raw = self.rfile.read(length)
            status, payload = app.accept(raw, lower_headers)
            self._reply(status, payload)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_OPTIONS(self):
            self._dispatch("OPTIONS")

    return Handler


class SignerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve_signer_http(app: SignerWakeApp, host: str, port: int) -> SignerHTTPServer:
    server = SignerHTTPServer((host, port), make_handler(app))
    server.app = app  # type: ignore[attr-defined]
    return server


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "10000")))
    args = parser.parse_args(argv)
    try:
        verify_runtime_pins()
        app = build_signer_http_from_env()
    except Exception as exc:
        code = getattr(exc, "code", type(exc).__name__)
        payload: Dict[str, Any] = {
            "status": "BLOCKED", "reason": f"CONFIG: {code}", "bet": "NO BET",
            "wager": "NO BET", "research_only": True, "phase": "intake",
            "service": SERVICE_NAME,
        }
        rehearsal = os.environ.get("RESEARCH42_REHEARSAL_MODE", "0") == "1"
        missing = missing_signer_http_config_names(os.environ, rehearsal)
        if missing and code in ("ARCHIVE_CONFIG", "SIGNER_KEY_REQUIRED", "SIGNER_WAKE_HMAC_REQUIRED"):
            payload["missing_config_names"] = missing
        violations = signer_http_env_violations(os.environ)
        if code == "SIGNER_SECRET_FORBIDDEN" and violations:
            payload["forbidden_config_names"] = violations
        print(json.dumps(payload, sort_keys=True))
        return 1
    server = serve_signer_http(app, args.host, args.port)

    def _stop(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
