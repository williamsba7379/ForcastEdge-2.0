#!/usr/bin/env python3
"""Research 4.8 publication-only worker.

Research only. NO BET. Keeps the 4.5 Render-compatible environment names,
GET /health and signed POST /tick contract. Before freeze, a separate
independent signer/intake service owns source retrieval and the signing key.
This worker has no signing key, no enqueuer key and no intake RPC access. It
claims jobs, reads the sealed pre-freeze bundle and persisted evidence, runs the
unchanged engine on the persisted canonical document, and archives the bound
card at/after freeze. No acquisition happens after freeze.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
import datetime as dt
import json
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
for _p in (str(BASE45), str(BASE47), str(PKG)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
import worker as worker45  # noqa: E402
import worker47  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402
from attestation import assert_publication_env_safe, publication_env_violations  # noqa: E402
import prefreeze48  # noqa: E402
import http_policy48  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48, SupabaseArchive48  # noqa: E402

WORKER_VERSION = "ForecastEdge Unified NFL Research 4.8 worker 1.1"
SERVICE_NAME = "forecastedge-research-48-worker"
DEFAULT_TICK_TOLERANCE_SECONDS = 150
PUBLICATION_ONLY = True
WorkerConfig = worker45.WorkerConfig
_PATCH_LOCK = threading.Lock()

REQUIRED_PUBLICATION_ENV = (
    "SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "RESEARCH45_WORKER_KEY",
    "RESEARCH42_RECEIPT_KEY",
    "RESEARCH42_WORKER_HMAC",
)


def prospective_enabled(staging_mode: bool, env: Optional[Dict[str, str]] = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get("RESEARCH48_PROSPECTIVE_MODE")
    if raw is None:
        raw = source.get("RESEARCH47_PROSPECTIVE_MODE")
    if raw is None:
        return not staging_mode
    return raw == "1"


def missing_config_names(env: Optional[Dict[str, str]] = None, *, rehearsal: bool = False) -> list:
    source = os.environ if env is None else env
    if rehearsal:
        names = ["RESEARCH42_LOCAL_DB", "RESEARCH42_RECEIPT_KEY"]
    else:
        names = list(REQUIRED_PUBLICATION_ENV)
        if source.get("RESEARCH45_PUBLISHER_KEY"):
            names = [n for n in names if n != "RESEARCH45_WORKER_KEY"]
    return sorted(name for name in names if not str(source.get(name) or "").strip())


def config48_from_env():
    assert_publication_env_safe(os.environ)
    config = worker45.config_from_env()
    return config, prospective_enabled(config.staging_mode)


def build_archive48(config: WorkerConfig, prospective: bool = True, *,
                    clock: Optional[Callable[[], dt.datetime]] = None,
                    attestation_key: Optional[str] = None,
                    env: Optional[Dict[str, str]] = None):
    source = os.environ if env is None else env
    assert_publication_env_safe(source)
    if attestation_key:
        raise ArchiveError("PUBLICATION_SECRET_FORBIDDEN", "publication worker must not receive a signing key")
    if config.rehearsal_mode:
        db = source.get("RESEARCH42_LOCAL_DB")
        if not db:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_LOCAL_DB required in rehearsal mode")
        receipt_key = config.receipt_key or source.get("RESEARCH42_RECEIPT_KEY", "")
        if len(receipt_key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "RESEARCH42_RECEIPT_KEY required in rehearsal mode")
        backend: Any = LocalArchive48(
            db, receipt_key, key_id=config.key_id, clock=clock,
            attestation_key=None, role=http_policy48.PUBLISHER_ROLE,
        )
    else:
        base_url = source.get("SUPABASE_URL", "")
        worker_key = source.get("RESEARCH45_PUBLISHER_KEY") or source.get("RESEARCH45_WORKER_KEY", "")
        publishable_key = source.get("SUPABASE_PUBLISHABLE_KEY", "").strip()
        if not base_url or not worker_key or not publishable_key:
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                "SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and RESEARCH45_WORKER_KEY "
                "(restricted publisher JWT) are required",
            )
        backend = SupabaseArchive48(
            base_url, worker_key, publishable_key=publishable_key,
            role=http_policy48.PUBLISHER_ROLE,
            schema=source.get("RESEARCH42_SCHEMA", "bfo_research26"),
            receipt_key=config.receipt_key, key_id=config.key_id,
        )
    return GuardedArchive48(
        backend, now_fn=clock, prospective=prospective, enforce_card_gate=prospective,
        attestation_key=None, publication_only=True,
    )


def _raw_backend(archive: Any) -> Any:
    return archive.backend if isinstance(archive, GuardedArchive48) else archive


class ResearchWorker48(worker47.ResearchWorker47):
    """Publication-only 4.8 worker using the unchanged 4.5 engine."""

    publication_only = True

    def __init__(self, archive: Any, config: WorkerConfig,
                 clock: Optional[Callable[[], dt.datetime]] = None,
                 authenticator: Optional[SourceAuthenticator] = None):
        if not isinstance(archive, GuardedArchive48) or not getattr(archive, "publication_only", False):
            raise ArchiveError("PUBLICATION_ARCHIVE_REQUIRED", "publication worker requires guarded publication-only archive")
        if getattr(archive, "attestation_key", None):
            raise ArchiveError("PUBLICATION_SECRET_FORBIDDEN", "publication worker must not hold a signer key")
        super().__init__(archive, config, clock=clock, authenticator=authenticator)

    def _require_persisted(self, job: Dict[str, Any], *, deadline_check: bool = True):
        job_id = str(job["id"])
        backend = _raw_backend(self.archive)
        info = prefreeze48.load_persisted_bundle(backend, job_id, attestor_key=None)
        now = self._clock()
        if now < parse_utc(job["freeze_at"]):
            raise ArchiveError("TOO_EARLY", "publication must wait for freeze")
        if deadline_check and now >= parse_utc(job["deadline_at"]):
            raise ArchiveError("DEADLINE_EXCEEDED", "publication deadline has passed")
        return info

    @contextlib.contextmanager
    def _persisted_publication_context(self, job: Dict[str, Any], info: Dict[str, Any]):
        """Make publication read only persisted inputs and bind the canonical card."""
        backend = _raw_backend(self.archive)
        persisted_built = copy.deepcopy(info["bundle"])
        persisted_built.pop("research48", None)
        binding = prefreeze48.binding_fields(info)
        orig_acquire = worker45.live_acquire_evidence
        orig_publish = worker45.publish_research

        def persisted_acquire(season, week, cache_dir, out_dir, official_sources, freeze_at, now_fn=None):
            # After freeze no acquisition is allowed; replay persisted inputs only.
            return copy.deepcopy(persisted_built)

        def publish_with_binding(**kwargs):
            card = kwargs.get("card")
            if not isinstance(card, dict):
                raise ArchiveError("CARD_INVALID", "card must be an object")
            evidence = dict(card.get("evidence") or {})
            evidence.update(binding)
            evidence["source_authenticated"] = True
            evidence["pre_freeze_verified"] = True
            evidence["pre_freeze_verified_count"] = int(info["input_count"])
            evidence["evidence_keys_sha256"] = sha256_text(
                canonical_json(sorted(info["input_by_key"]))
            )
            card["evidence"] = evidence
            text = canonical_json(card)
            kwargs["card"] = card
            kwargs["card_text"] = text
            kwargs["card_sha256"] = sha256_text(text)
            return orig_publish(**kwargs)

        with _PATCH_LOCK:
            worker45.live_acquire_evidence = persisted_acquire
            worker45.publish_research = publish_with_binding
            try:
                yield
            finally:
                worker45.live_acquire_evidence = orig_acquire
                worker45.publish_research = orig_publish

    def _block(self, job_id: str, message: str) -> Dict[str, Any]:
        self.last_error = message
        try:
            self.archive.block_job(job_id, self.config.worker_id, message)
        except Exception:
            pass
        result = {"status": "BLOCKED", "reason": message, "bet": "NO BET",
                  "wager": "NO BET", "research_only": True, "job_id": job_id}
        self.last_result = result
        return result

    def process_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        if not getattr(self.archive, "prospective", False) or prefreeze48.is_staging_job(job):
            return super().process_job(job)
        job_id = str(job["id"])
        try:
            info = self._require_persisted(job)
        except Exception as exc:
            code = getattr(exc, "code", None) or type(exc).__name__
            return self._block(job_id, f"{code}: {str(exc)[:300]}")
        with self._persisted_publication_context(job, info):
            orig_config = self.config
            # The unchanged 4.5 path gates mode=live_free_sources on this flag;
            # the patched acquisition returns only persisted inputs and never fetches.
            if dataclasses.is_dataclass(orig_config):
                self.config = dataclasses.replace(orig_config, live_acquisition=True)
            try:
                result = super().process_job(job)
            finally:
                self.config = orig_config
        if result.get("status") == "RESEARCH_ONLY":
            receipt = result.get("receipt") or {}
            if receipt.get("card_sha256"):
                result["card_sha256"] = receipt["card_sha256"]
            result.update({
                "bundle_sha256": info["bundle_sha256"],
                "document_sha256": info["document_sha256"],
                "document_hash_version": info["document_hash_version"],
                "slate_sha256": info["slate_sha256"],
                "engine_revision": info["engine_revision"],
                "source_manifest_sha256": info["source_manifest_sha256"],
                "prediction_input_sha256": info["prediction_input_sha256"],
                "published_from_persisted_inputs": True,
                "acquisition_after_freeze": False,
                "signing_key_present": False,
            })
            binding = _raw_backend(self.archive).get_publication_binding(job_id)
            prefreeze48.assert_published_binding(binding, info)
            result["publication_binding"] = {
                "bundle_sha256": binding.get("bundle_sha256"),
                "evidence_set_sha256": binding.get("evidence_set_sha256"),
                "prediction_input_sha256": binding.get("prediction_input_sha256"),
                "document_sha256": binding.get("document_sha256"),
                "slate_sha256": binding.get("slate_sha256"),
            }
        self.last_result = result
        return result

    def run_once(self, lease_seconds: Optional[int] = None) -> Dict[str, Any]:
        try:
            verify_runtime_pins()
        except Exception as exc:
            self.last_error = f"PIN_CHECK_FAILED: {str(exc)[:200]}"
            return {"status": "BLOCKED", "reason": self.last_error, "bet": "NO BET", "research_only": True}
        if not getattr(self.archive, "prospective", False):
            return super().run_once(lease_seconds)
        lease = int(lease_seconds or self.config.lease_seconds)
        job = self.archive.claim_job(self.config.worker_id, lease)
        if job is None:
            return {"status": "IDLE", "bet": "NO BET", "research_only": True, "wager": "NO BET"}
        job_id = str(job["id"])
        if prefreeze48.is_staging_job(job):
            return self.process_job(job)
        now = self._clock()
        if now < parse_utc(job["freeze_at"]):
            # Do not intake or block a future job; let the short lease expire.
            result = {"status": "IDLE", "reason": "BEFORE_FREEZE", "job_id": job_id,
                      "bet": "NO BET", "wager": "NO BET", "research_only": True}
            self.last_result = result
            return result
        if now >= parse_utc(job["deadline_at"]):
            return self._block(job_id, "DEADLINE_EXCEEDED: publication deadline has passed")
        return self.process_job(job)


def _worker_health(worker: ResearchWorker48, pins: Dict[str, Any]) -> Dict[str, Any]:
    payload = http_policy48.health_payload(
        service=SERVICE_NAME, version=WORKER_VERSION,
        revision=worker.config.revision, worker_id=worker.config.worker_id,
        rehearsal_mode=worker.config.rehearsal_mode,
        staging_mode=worker.config.staging_mode,
        live_acquisition=False,
        pins=pins,
        tick_configured=bool(worker.config.tick_hmac_key and len(worker.config.tick_hmac_key) >= 32),
    )
    payload["publication_only"] = True
    secrets = [worker.config.tick_hmac_key or "", worker.config.receipt_key or ""]
    backend = _raw_backend(worker.archive)
    for attr in ("_worker_key", "_enqueuer_key", "_publishable_key", "attestation_key"):
        value = getattr(backend, attr, None)
        if isinstance(value, str):
            secrets.append(value)
    http_policy48.assert_health_safe(payload, secrets)
    return payload


def make_handler(worker: ResearchWorker48, pins: Dict[str, Any],
                 clock: Optional[Callable[[], dt.datetime]] = None):
    clock_fn = clock or worker.clock

    class Handler(BaseHTTPRequestHandler):
        server_version = "ForecastEdgeResearch48/1.1"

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
            status, action, allow = http_policy48.route_policy(method, self.path)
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
                http_policy48.verify_tick_request(
                    lower_headers, raw, tick_key=worker.config.tick_hmac_key,
                    clock=clock_fn(), tolerance=DEFAULT_TICK_TOLERANCE_SECONDS,
                )
            except Exception as exc:
                self._reply(getattr(exc, "status", 403), {"error": str(exc).lower()})
                return
            try:
                result: Dict[str, Any] = {"status": "IDLE"}
                for _ in range(max(1, int(worker.config.max_jobs_per_tick))):
                    result = worker.run_once()
                    if result.get("status") in ("IDLE", "BLOCKED", "EVIDENCE_COMMITTED"):
                        break
                self._reply(200, {
                    "status": result.get("status", "IDLE"), "research_only": True,
                    "wager": "NO BET", "bet": "NO BET", "result": result,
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


def serve_worker(worker: ResearchWorker48, host: str, port: int,
                 clock: Optional[Callable[[], dt.datetime]] = None) -> WorkerHTTPServer:
    pins = verify_runtime_pins()
    handler = make_handler(worker, pins, clock=clock)
    server = WorkerHTTPServer((host, port), handler)
    server.worker = worker  # type: ignore[attr-defined]
    return server


def poll_loop(worker: ResearchWorker48, stop_event: threading.Event, poll_seconds: float) -> None:
    while not stop_event.is_set():
        try:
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
        config, prospective = config48_from_env()
        archive = build_archive48(config, prospective)
    except Exception as exc:
        code = getattr(exc, "code", type(exc).__name__)
        payload: Dict[str, Any] = {
            "status": "BLOCKED", "reason": f"CONFIG: {code}", "bet": "NO BET",
            "research_only": True,
        }
        missing = missing_config_names()
        if missing and code == "ARCHIVE_CONFIG":
            payload["missing_config_names"] = missing
        violations = publication_env_violations()
        if code == "PUBLICATION_SECRET_FORBIDDEN" and violations:
            payload["forbidden_config_names"] = violations
        print(json.dumps(payload, sort_keys=True))
        return 1
    worker = ResearchWorker48(archive, config)
    if args.once:
        result = worker.run_once()
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") in ("RESEARCH_ONLY", "IDLE", "EVIDENCE_COMMITTED") else 1
    server = serve_worker(worker, args.host, args.port)
    stop_event = threading.Event()
    poller = threading.Thread(
        target=poll_loop, args=(worker, stop_event, config.poll_seconds),
        name="research48-poll", daemon=True,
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
