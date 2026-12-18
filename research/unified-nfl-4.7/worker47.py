#!/usr/bin/env python3
"""Research 4.7 worker: HTTP permission isolation + pre-freeze evidence intake.

Research only. NO BET. Render-compatible with the existing staging service:
GET /health and one HMAC-signed POST /tick. The same environment variable names
as 4.5 are kept (RESEARCH45_WORKER_KEY, SUPABASE_PUBLISHABLE_KEY,
RESEARCH42_RECEIPT_KEY, RESEARCH42_WORKER_HMAC, RESEARCH44_STAGING_MODE, ...).
The unchanged 4.5 engine, Select 2.4, Model B, Injury Intelligence 1.1 and
scenario guard are called through the 4.5 worker module.

Differences in 4.7:
  * Strict route and RPC permission policy from http_policy.py.
  * Strict apikey header: public sb_publishable_* key only; restricted JWT only
    in Authorization.
  * Pre-freeze evidence intake before publication. Evidence is committed
    before freeze_at with pre_freeze=true and authenticated source metadata.
    Publication may only replay already committed pre-freeze evidence, and the
    card gate rejects cards built without it.
  * The historical Week 15 staging envelope stays explicitly segregated and
    keeps its 4.5/4.6 compatibility path.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import os
import signal
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
if str(BASE45) not in sys.path:
    sys.path.insert(0, str(BASE45))
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

from archive_base import ArchiveError, iso_us, parse_utc, sha256_text  # noqa: E402
import worker as worker45  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
from http_policy import (  # noqa: E402
    HTTPBoundaryError,
    assert_health_safe,
    health_payload,
    route_policy,
    verify_tick_request,
)
import prefreeze  # noqa: E402
from archive47 import (  # noqa: E402
    GuardedArchive47,
    LocalArchive47,
    SupabaseArchive47,
)
from source_auth import SourceAuthenticator  # noqa: E402

WORKER_VERSION = "ForecastEdge Unified NFL Research 4.7 worker 1.0"
SERVICE_NAME = "forecastedge-research-47-worker"
DEFAULT_TICK_TOLERANCE_SECONDS = 150
WorkerConfig = worker45.WorkerConfig


def prospective_enabled(staging_mode: bool, env: Optional[Dict[str, str]] = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get("RESEARCH47_PROSPECTIVE_MODE")
    if raw is None:
        return not staging_mode
    return raw == "1"


def config47_from_env():
    config = worker45.config_from_env()
    return config, prospective_enabled(config.staging_mode)


def build_archive47(config: WorkerConfig, prospective: bool = True):
    if config.rehearsal_mode:
        db = os.environ.get("RESEARCH42_LOCAL_DB")
        if not db:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_LOCAL_DB required in rehearsal mode")
        key = config.receipt_key or os.environ.get("RESEARCH42_RECEIPT_KEY", "")
        if len(key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "RESEARCH42_RECEIPT_KEY required in rehearsal mode")
        backend: Any = LocalArchive47(db, key, key_id=config.key_id)
    else:
        base_url = os.environ.get("SUPABASE_URL", "")
        worker_key = os.environ.get("RESEARCH45_WORKER_KEY", "")
        publishable_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "").strip()
        enqueuer_key = os.environ.get("RESEARCH45_ENQUEUER_KEY", "") or None
        if not base_url or not worker_key or not publishable_key:
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                "SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY (public sb_publishable_* key) and "
                "RESEARCH45_WORKER_KEY (restricted worker JWT) are required",
            )
        backend = SupabaseArchive47(
            base_url, worker_key,
            publishable_key=publishable_key,
            enqueuer_key=enqueuer_key,
            schema=os.environ.get("RESEARCH42_SCHEMA", "bfo_research26"),
            receipt_key=config.receipt_key,
            key_id=config.key_id,
        )
    return GuardedArchive47(backend, prospective=prospective, enforce_card_gate=prospective)


def _raw_backend(archive: Any) -> Any:
    return archive.backend if isinstance(archive, GuardedArchive47) else archive


def items_from_live_built(built: Dict[str, Any], cache_dir: Path) -> list:
    """Build authenticated intake items from the unchanged 4.5 live evidence."""
    items = []
    cache = Path(cache_dir)
    weather_path = (built.get("meta") or {}).get("weather_path")
    for entry in built.get("evidence_entries", []):
        key = str(entry.get("evidence_key", ""))
        kind = entry.get("kind", "MANIFEST")
        item: Dict[str, Any] = {
            "evidence_key": key,
            "source": entry.get("source", ""),
            "url": entry.get("url"),
            "kind": kind,
            "retrieved_at": entry.get("retrieved_at"),
            "published_at": entry.get("published_at"),
            "sha256": entry.get("sha256"),
            "bytes": int(entry.get("bytes", 0)),
            "raw_text": entry.get("raw_text"),
            "metadata": entry.get("metadata") or {},
        }
        if key.startswith("nflverse:"):
            filename = key.split(":", 1)[1]
            item["publisher"] = "nflverse-data"
            item["content_bytes"] = (cache / filename).read_bytes()
        elif key.startswith("weather:") or key.startswith("nflverse_weather:"):
            item["publisher"] = "Open-Meteo"
            if not weather_path:
                raise ArchiveError("EVIDENCE_MISSING", "weather cache path missing")
            item["content_bytes"] = Path(weather_path).read_bytes()
        else:
            item["publisher"] = entry.get("publisher", "")
        items.append(item)
    for record in (built.get("official") or {}).get("records", []):
        key = "official:" + str(record.get("key") or sha256_text(str(record.get("source", "")))[:16])
        items.append({
            "evidence_key": key,
            "source": "official NFL team page",
            "url": record["source"],
            "kind": "OFFICIAL_TEAM_PAGE",
            "publisher": "official NFL team site",
            "retrieved_at": record["retrieved_at"],
            "published_at": record.get("published"),
            "sha256": record["sha256"],
            "bytes": int(record["bytes"]),
            "raw_text": record.get("raw_text"),
            "metadata": {
                "game": record.get("game"), "team": record.get("team"),
                "player": record.get("player"), "player_status": record.get("status"),
                "reason": record.get("reason"), "final_url": record.get("final_url"),
                "http_status": record.get("http_status"),
            },
        })
    return items


class ResearchWorker47(worker45.ResearchWorker):
    """4.5-compatible worker with separate pre-freeze evidence intake."""

    def __init__(self, archive: Any, config: WorkerConfig,
                 clock: Optional[Callable[[], dt.datetime]] = None,
                 authenticator: Optional[SourceAuthenticator] = None):
        super().__init__(archive, config, clock=clock)
        self.authenticator = authenticator or SourceAuthenticator()

    def _clock(self) -> dt.datetime:
        return self.clock()

    def intake_items(self, job: Dict[str, Any], items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        backend = _raw_backend(self.archive)
        return prefreeze.commit_prospective_evidence(
            backend, job, items, self.authenticator, self._clock,
        )

    def _intake_before_freeze(self, job: Dict[str, Any]) -> Dict[str, Any]:
        spec = worker45.validate_job_spec(job, self.config.rehearsal_mode, self.config.staging_mode)
        evidence_spec = spec.get("evidence") if isinstance(spec.get("evidence"), dict) else {}
        mode = evidence_spec.get("mode", "committed_authentic_staging")
        if mode != "live_free_sources":
            raise ArchiveError(
                "EVIDENCE_INTAKE_REQUIRED",
                "prospective intake requires live_free_sources evidence or explicit intake_items()",
            )
        if not self.config.live_acquisition:
            raise ArchiveError("LIVE_ACQUISITION_DISABLED", "enable with RESEARCH42_LIVE_ACQUISITION=1")
        if self.config.work_dir is None:
            raise ArchiveError("LIVE_ACQUISITION_DISABLED", "work_dir required for live acquisition")
        cache_dir = Path(self.config.cache_dir or (self.config.work_dir / "cache"))
        out_dir = self.config.work_dir / f"job_{job['id']}"
        built = worker45.live_acquire_evidence(
            int(job["season"]), int(job["week"]), cache_dir, out_dir,
            evidence_spec.get("official_sources") or [],
            parse_utc(job["freeze_at"]), now_fn=self._clock,
        )
        items = items_from_live_built(built, cache_dir)
        return self.intake_items(job, items)

    def run_once(self, lease_seconds: Optional[int] = None) -> Dict[str, Any]:
        cheap_ok = True
        try:
            verify_runtime_pins()
        except Exception as exc:
            self.last_error = f"PIN_CHECK_FAILED: {str(exc)[:200]}"
            return {"status": "BLOCKED", "reason": self.last_error, "bet": "NO BET", "research_only": True}
        prospective = getattr(self.archive, "prospective", False)
        if not prospective:
            return super().run_once(lease_seconds)
        job = self.archive.claim_job(self.config.worker_id, lease_seconds or self.config.lease_seconds)
        if job is None:
            from pins import verify_runtime_pins as _verify
            pins = _verify()
            return {
                "status": "IDLE", "bet": "NO BET", "research_only": True,
                "calibration_pin_sha256": pins["calibration_pin_sha256"],
                "select_2_4_sha256": pins["select_2_4_sha256"],
            }
        now = self._clock()
        freeze = parse_utc(job["freeze_at"])
        if not prefreeze.is_staging_job(job) and now < freeze:
            job_id = str(job["id"])
            try:
                result = self._intake_before_freeze(job)
                self.last_result = result
                return result
            except Exception as exc:
                code = getattr(exc, "code", None) or type(exc).__name__
                message = f"{code}: {str(exc)[:300]}"
                self.last_error = message
                try:
                    self.archive.block_job(job_id, self.config.worker_id, message)
                except Exception:
                    pass
                result = {
                    "status": "BLOCKED", "reason": message, "bet": "NO BET",
                    "wager": "NO BET", "research_only": True, "job_id": job_id,
                }
                self.last_result = result
                return result
        return self.process_job(job)


def _worker_health(worker: ResearchWorker47, pins: Dict[str, Any]) -> Dict[str, Any]:
    payload = health_payload(
        service=SERVICE_NAME,
        version=WORKER_VERSION,
        revision=worker.config.revision,
        worker_id=worker.config.worker_id,
        rehearsal_mode=worker.config.rehearsal_mode,
        staging_mode=worker.config.staging_mode,
        live_acquisition=worker.config.live_acquisition,
        pins=pins,
        tick_configured=bool(worker.config.tick_hmac_key and len(worker.config.tick_hmac_key) >= 32),
    )
    secrets = [worker.config.tick_hmac_key or "", worker.config.receipt_key or ""]
    backend = _raw_backend(worker.archive)
    for attr in ("_worker_key", "_enqueuer_key", "_publishable_key"):
        value = getattr(backend, attr, None)
        if isinstance(value, str):
            secrets.append(value)
    assert_health_safe(payload, secrets)
    return payload


def make_handler(worker: ResearchWorker47, pins: Dict[str, Any],
                 clock: Optional[Callable[[], dt.datetime]] = None):
    clock_fn = clock or worker.clock

    class Handler(BaseHTTPRequestHandler):
        server_version = "ForecastEdgeResearch47/1.0"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, fmt, *args):
            return

        def _reply(self, status: int, obj: Dict[str, Any], extra: Optional[Dict[str, str]] = None):
            body = json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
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
            status, action, allow = route_policy(method, self.path)
            if status == 405:
                self._reply(405, {"error": "method not allowed"}, {"Allow": allow})
                return
            if status:
                self._reply(404, {"error": "not found"})
                return
            if action == "health":
                self._reply(200, _worker_health(worker, pins))
                return
            self._tick()

        def _tick(self):
            lower_headers = {k.lower(): v for k, v in self.headers.items()}
            try:
                length = int(lower_headers.get("content-length", "0"))
            except Exception:
                length = 0
            if length <= 0 or length > 4096:
                self._reply(413, {"error": "invalid request"})
                return
            if "transfer-encoding" in lower_headers:
                self._reply(400, {"error": "invalid request"})
                return
            raw = self.rfile.read(length)
            try:
                verify_tick_request(
                    lower_headers, raw,
                    tick_key=worker.config.tick_hmac_key,
                    clock=clock_fn(),
                    tolerance=DEFAULT_TICK_TOLERANCE_SECONDS,
                )
            except HTTPBoundaryError as exc:
                self._reply(exc.status, {"error": str(exc).lower()})
                return
            try:
                result: Dict[str, Any] = {"status": "IDLE"}
                for _ in range(max(1, int(worker.config.max_jobs_per_tick))):
                    result = worker.run_once()
                    if result.get("status") in ("IDLE", "BLOCKED", "EVIDENCE_COMMITTED"):
                        break
                self._reply(200, {
                    "status": result.get("status", "IDLE"),
                    "research_only": True,
                    "wager": "NO BET",
                    "bet": "NO BET",
                    "result": result,
                })
            except Exception:
                self._reply(500, {"error": "worker failure"})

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


class WorkerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve_worker(worker: ResearchWorker47, host: str, port: int,
                 clock: Optional[Callable[[], dt.datetime]] = None) -> WorkerHTTPServer:
    pins = verify_runtime_pins()
    handler = make_handler(worker, pins, clock=clock)
    server = WorkerHTTPServer((host, port), handler)
    server.worker = worker  # type: ignore[attr-defined]
    return server


def poll_loop(worker: ResearchWorker47, stop_event: threading.Event, poll_seconds: float) -> None:
    while not stop_event.is_set():
        try:
            if worker.archive.claim_job is not None:
                worker.run_once()
        except Exception as exc:
            worker.last_error = type(exc).__name__
        stop_event.wait(max(1.0, float(poll_seconds)))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run one polling pass and exit (no HTTP server)")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "10000")))
    args = parser.parse_args(argv)
    try:
        verify_runtime_pins()
        config, prospective = config47_from_env()
        archive = build_archive47(config, prospective)
    except Exception as exc:
        print(json.dumps({"status": "BLOCKED", "reason": f"CONFIG: {getattr(exc, 'code', type(exc).__name__)}", "bet": "NO BET"}))
        return 1
    worker = ResearchWorker47(archive, config)
    if args.once:
        result = worker.run_once()
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") in ("RESEARCH_ONLY", "IDLE", "EVIDENCE_COMMITTED") else 1
    server = serve_worker(worker, args.host, args.port)
    stop_event = threading.Event()
    poller = threading.Thread(
        target=poll_loop, args=(worker, stop_event, config.poll_seconds),
        name="research47-poll", daemon=True,
    )
    poller.start()

    def _stop(signum, frame):
        stop_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        stop_event.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
