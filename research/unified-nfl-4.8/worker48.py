#!/usr/bin/env python3
"""Research 4.8 worker: immutable pre-freeze inputs and post-freeze publication.

Research only. NO BET. Keeps the 4.5 Render-compatible environment names,
GET /health and signed POST /tick contract. Before freeze, intake authenticates
sources, signs attestations and persists immutable inputs plus a sealed bundle.
At and after freeze, publication uses only those persisted inputs, even after
a worker restart or an expired-lease recovery. No live acquisition happens
after freeze.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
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
from attestation import SourceAttestor  # noqa: E402
import prefreeze48  # noqa: E402
import http_policy48  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48, SupabaseArchive48  # noqa: E402

WORKER_VERSION = "ForecastEdge Unified NFL Research 4.8 worker 1.0"
SERVICE_NAME = "forecastedge-research-48-worker"
DEFAULT_TICK_TOLERANCE_SECONDS = 150
WorkerConfig = worker45.WorkerConfig
_PATCH_LOCK = threading.Lock()


def prospective_enabled(staging_mode: bool, env: Optional[Dict[str, str]] = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get("RESEARCH48_PROSPECTIVE_MODE")
    if raw is None:
        raw = source.get("RESEARCH47_PROSPECTIVE_MODE")
    if raw is None:
        return not staging_mode
    return raw == "1"


def config48_from_env():
    config = worker45.config_from_env()
    return config, prospective_enabled(config.staging_mode)


def _attestation_key_from_env() -> Optional[str]:
    key = os.environ.get("RESEARCH48_ATTESTATION_KEY", "")
    return key if key else None


def build_archive48(config: WorkerConfig, prospective: bool = True, *,
                    clock: Optional[Callable[[], dt.datetime]] = None,
                    attestation_key: Optional[str] = None):
    key = attestation_key or _attestation_key_from_env()
    if config.rehearsal_mode:
        db = os.environ.get("RESEARCH42_LOCAL_DB")
        if not db:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_LOCAL_DB required in rehearsal mode")
        receipt_key = config.receipt_key or os.environ.get("RESEARCH42_RECEIPT_KEY", "")
        if len(receipt_key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "RESEARCH42_RECEIPT_KEY required in rehearsal mode")
        backend: Any = LocalArchive48(
            db, receipt_key, key_id=config.key_id, clock=clock,
            attestation_key=key,
        )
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
        backend = SupabaseArchive48(
            base_url, worker_key, publishable_key=publishable_key,
            enqueuer_key=enqueuer_key,
            schema=os.environ.get("RESEARCH42_SCHEMA", "bfo_research26"),
            receipt_key=config.receipt_key, key_id=config.key_id,
        )
    return GuardedArchive48(
        backend, now_fn=clock, prospective=prospective, enforce_card_gate=prospective,
        attestation_key=key,
    )


def _raw_backend(archive: Any) -> Any:
    return archive.backend if isinstance(archive, GuardedArchive48) else archive


class ResearchWorker48(worker47.ResearchWorker47):
    """4.7-compatible worker with persisted pre-freeze inputs and binding."""

    def __init__(self, archive: Any, config: WorkerConfig,
                 clock: Optional[Callable[[], dt.datetime]] = None,
                 authenticator: Optional[SourceAuthenticator] = None,
                 attestor: Optional[SourceAttestor] = None,
                 acquisition_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None):
        super().__init__(archive, config, clock=clock, authenticator=authenticator)
        key = getattr(attestor, "_key", None)
        if attestor is None:
            env_key = _attestation_key_from_env() or getattr(_raw_backend(archive), "attestation_key", None)
            approve = getattr(_raw_backend(archive), "attestation_key", None)
            chosen = env_key or approve
            attestor = SourceAttestor(chosen) if chosen and len(str(chosen)) >= 32 else None
        self.attestor = attestor
        self.acquisition_fn = acquisition_fn
        if not getattr(self.archive, "attestation_key", None) and attestor is not None:
            try:
                self.archive.attestation_key = getattr(attestor, "_key", None)
            except Exception:
                pass

    def intake_built(self, job: Dict[str, Any], built: Dict[str, Any]) -> Dict[str, Any]:
        if self.attestor is None:
            raise ArchiveError("ATTESTATION_KEY_REQUIRED", "independent source attestor required for intake")
        backend = _raw_backend(self.archive)
        return prefreeze48.commit_prospective_bundle(
            backend, job, built, self.authenticator, self.attestor, self._clock,
            cache_dir=self.config.cache_dir,
        )

    def _acquisition_built(self, job: Dict[str, Any]) -> Dict[str, Any]:
        spec = worker45.validate_job_spec(job, self.config.rehearsal_mode, self.config.staging_mode)
        evidence_spec = spec.get("evidence") if isinstance(spec.get("evidence"), dict) else {}
        mode = evidence_spec.get("mode", "committed_authentic_staging")
        if mode != "live_free_sources":
            raise ArchiveError(
                "EVIDENCE_INTAKE_REQUIRED",
                "prospective intake requires live_free_sources evidence or an injected acquisition function",
            )
        if self.acquisition_fn is not None:
            built = self.acquisition_fn(job)
        else:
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
        if int((built.get("meta") or {}).get("week", -1)) != int(job["week"]):
            raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "acquired evidence week differs from job")
        if iso_us((built.get("meta") or {}).get("freeze_utc")) != iso_us(job["freeze_at"]):
            raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "acquired freeze differs from job freeze")
        return built

    def _intake_before_freeze(self, job: Dict[str, Any]) -> Dict[str, Any]:
        backend = _raw_backend(self.archive)
        existing = backend.get_prefreeze_bundle(str(job["id"]))
        if existing is not None:
            info = prefreeze48.load_persisted_bundle(backend, str(job["id"]))
            return {
                "status": "EVIDENCE_COMMITTED",
                "committed": int(info["input_count"]),
                "duplicates": int(info["input_count"]),
                "bundle_sha256": info["bundle_sha256"],
                "prediction_input_sha256": info["prediction_input_sha256"],
                "already_persisted": True,
                "research_only": True,
                "wager": "NO BET",
            }
        built = self._acquisition_built(job)
        return self.intake_built(job, built)

    @contextlib.contextmanager
    def _persisted_publication_context(self, job: Dict[str, Any], info: Dict[str, Any]):
        """Make publication read only persisted inputs and bind the card."""
        job_id = str(job["id"])
        backend = _raw_backend(self.archive)
        persisted_built = copy.deepcopy(info["bundle"])
        persisted_built.pop("research48", None)
        binding = prefreeze48.binding_fields(info)
        orig_acquire = worker45.live_acquire_evidence
        orig_publish = worker45.publish_research
        archive = self.archive

        def persisted_acquire(season, week, cache_dir, out_dir, official_sources, freeze_at, now_fn=None):
            # After freeze, no acquisition is allowed. Return only persisted pre-freeze inputs.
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
            evidence["evidence_keys_sha256"] = prefreeze48.prefreeze47.sha256_text(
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

    def process_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        if not getattr(self.archive, "prospective", False) or prefreeze48.is_staging_job(job):
            return super().process_job(job)
        job_id = str(job["id"])
        try:
            info = prefreeze48.load_persisted_bundle(
                _raw_backend(self.archive), job_id, attestor_key=self.attestor._key if self.attestor else None,
            )
            now = self._clock()
            if now < parse_utc(job["freeze_at"]):
                raise ArchiveError("TOO_EARLY", "publication must wait for freeze")
        except Exception as exc:
            code = getattr(exc, "code", None) or type(exc).__name__
            message = f"{code}: {str(exc)[:300]}"
            self.last_error = message
            try:
                self.archive.block_job(job_id, self.config.worker_id, message)
            except Exception:
                pass
            result = {"status": "BLOCKED", "reason": message, "bet": "NO BET",
                      "wager": "NO BET", "research_only": True, "job_id": job_id}
            self.last_result = result
            return result
        with self._persisted_publication_context(job, info):
            result = super().process_job(job)
        if result.get("status") == "RESEARCH_ONLY":
            receipt = result.get("receipt") or {}
            if receipt.get("card_sha256"):
                result["card_sha256"] = receipt["card_sha256"]
            result["bundle_sha256"] = info["bundle_sha256"]
            result["prediction_input_sha256"] = info["prediction_input_sha256"]
            result["published_from_persisted_inputs"] = True
            result["acquisition_after_freeze"] = False
            binding = _raw_backend(self.archive).get_publication_binding(job_id)
            prefreeze48.assert_published_binding(binding, info)
            result["publication_binding"] = {
                "bundle_sha256": binding.get("bundle_sha256"),
                "evidence_set_sha256": binding.get("evidence_set_sha256"),
                "prediction_input_sha256": binding.get("prediction_input_sha256"),
            }
        return result


def _worker_health(worker: ResearchWorker48, pins: Dict[str, Any]) -> Dict[str, Any]:
    payload = http_policy48.health_payload(
        service=SERVICE_NAME, version=WORKER_VERSION,
        revision=worker.config.revision, worker_id=worker.config.worker_id,
        rehearsal_mode=worker.config.rehearsal_mode,
        staging_mode=worker.config.staging_mode,
        live_acquisition=worker.config.live_acquisition,
        pins=pins,
        tick_configured=bool(worker.config.tick_hmac_key and len(worker.config.tick_hmac_key) >= 32),
    )
    secrets = [worker.config.tick_hmac_key or "", worker.config.receipt_key or ""]
    backend = _raw_backend(worker.archive)
    for attr in ("_worker_key", "_enqueuer_key", "_publishable_key", "attestation_key"):
        value = getattr(backend, attr, None)
        if isinstance(value, str):
            secrets.append(value)
    if worker.attestor is not None:
        secret = getattr(worker.attestor, "_key", None)
        if isinstance(secret, str):
            secrets.append(secret)
    http_policy48.assert_health_safe(payload, secrets)
    return payload


def make_handler(worker: ResearchWorker48, pins: Dict[str, Any],
                 clock: Optional[Callable[[], dt.datetime]] = None):
    clock_fn = clock or worker.clock

    class Handler(BaseHTTPRequestHandler):
        server_version = "ForecastEdgeResearch48/1.0"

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
        print(json.dumps({"status": "BLOCKED", "reason": f"CONFIG: {getattr(exc, 'code', type(exc).__name__)}", "bet": "NO BET"}))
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
