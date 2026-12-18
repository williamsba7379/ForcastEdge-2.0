#!/usr/bin/env python3
"""Persistent private Python execution worker for Unified NFL Research 4.2/4.5.

Research only. NO BET. No production state, official Model B, KILLA B,
A/B/C/C-QB, frozen predictions, or official picks are read or written.

The worker is compatible with the existing free Render web-service pattern:
it binds 0.0.0.0:$PORT, exposes GET /health and one HMAC-authenticated
POST /tick endpoint, and runs an in-process polling loop while awake. The
restricted Supabase bfo_research26 archive is used through RPC only.

4.5 security hardening: the worker authenticates with a restricted
bfo_research_worker JWT in RESEARCH45_WORKER_KEY and sends the project public
key (SUPABASE_PUBLISHABLE_KEY) in the gateway apikey header. It no longer
accepts a Supabase service_role key. A local SQLite rehearsal archive
exercises the same contract offline.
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
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from archive_base import (
    ArchiveError,
    RECEIPT_KEY_ID_DEFAULT,
    SUPPLEMENT_KINDS,
    canonical_json,
    iso_us,
    parse_utc,
    sha256_file,
    sha256_text,
    validate_card,
)
from evidence import (
    committed_staging_evidence,
    live_acquire_evidence,
    validate_snapshot_document,
)
from gate import publish_research, PRODUCTION_FREEZES, REHEARSAL_FREEZES
from pins import REPO_ROOT, PKG_ROOT, SOURCE_COMMITS, verify_runtime_pins

PKG = Path(__file__).resolve().parent
for extra in (str(PKG),):
    if extra not in sys.path:
        sys.path.insert(0, extra)
import run_wednesday_bfo  # noqa: E402
from live_predict import validate_snapshot  # noqa: E402

WORKER_VERSION = "ForecastEdge Unified NFL Research Integration 4.2 worker 1.0"
SCENARIO_BRIDGE = PKG / "scenario_bridge.mjs"
DEFAULT_TICK_TOLERANCE_SECONDS = 150


@dataclass
class WorkerConfig:
    worker_id: str
    receipt_key: str
    key_id: str = RECEIPT_KEY_ID_DEFAULT
    rehearsal_mode: bool = False
    staging_mode: bool = False
    revision: str = "local"
    tick_hmac_key: Optional[str] = None
    max_jobs_per_tick: int = 1
    poll_seconds: float = 30.0
    lease_seconds: int = 300
    work_dir: Optional[Path] = None
    cache_dir: Optional[Path] = None
    live_acquisition: bool = False


def validate_job_spec(job: Dict[str, Any], rehearsal_mode: bool,
                      staging_mode: bool = False) -> Dict[str, Any]:
    spec = job.get("spec")
    if isinstance(spec, str):
        spec = json.loads(spec)
    if not isinstance(spec, dict):
        raise ArchiveError("JOB_SPEC_INVALID", "spec must be an object")
    if spec.get("research_only") is not True or spec.get("wager") != "NO BET":
        raise ArchiveError("JOB_SPEC_INVALID", "job must be research_only and NO BET")
    if int(spec.get("season", 0)) != int(job["season"]) or int(spec.get("week", 0)) != int(job["week"]):
        raise ArchiveError("JOB_SPEC_INVALID", "season/week differs from job row")
    if str(spec.get("slot", "")) != str(job["slot"]):
        raise ArchiveError("JOB_SPEC_INVALID", "slot differs from job row")
    freeze_s = iso_us(job["freeze_at"])
    if staging_mode:
        if rehearsal_mode:
            raise ArchiveError("JOB_SPEC_INVALID", "staging and rehearsal modes are exclusive")
        if int(job["season"]) != 2026 or int(job["week"]) != 15:
            raise ArchiveError("JOB_SPEC_INVALID", "staging mode is restricted to the 2026 week 15 fixture")
        if spec.get("staging_only") is not True:
            raise ArchiveError("JOB_SPEC_INVALID", "staging job must set staging_only true")
        if (spec.get("evidence") or {}).get("mode") != "committed_authentic_staging":
            raise ArchiveError("JOB_SPEC_INVALID", "staging job must use committed_authentic_staging evidence")
    else:
        freeze_expected = REHEARSAL_FREEZES if rehearsal_mode else PRODUCTION_FREEZES
        if int(job["week"]) not in freeze_expected or freeze_s != iso_us(freeze_expected[int(job["week"])]):
            raise ArchiveError("WRONG_FREEZE", "job week/freeze is not an allowed publication window")
    if spec.get("freeze_utc") and iso_us(spec["freeze_utc"]) != freeze_s:
        raise ArchiveError("JOB_SPEC_INVALID", "spec freeze differs from job freeze")
    if not isinstance(spec.get("kickoffs"), list) or not spec["kickoffs"]:
        raise ArchiveError("JOB_SPEC_INVALID", "kickoffs list required")
    kicks = [parse_utc(x) for x in spec["kickoffs"]]
    end = min(parse_utc(job["freeze_at"]) + dt.timedelta(minutes=30), min(kicks))
    if iso_us(end) != iso_us(job["deadline_at"]):
        raise ArchiveError("JOB_SPEC_INVALID", "job deadline does not equal min(freeze+30m, earliest kickoff)")
    if iso_us(job["earliest_kickoff_at"]) != iso_us(min(kicks)):
        raise ArchiveError("JOB_SPEC_INVALID", "earliest kickoff differs from job row")
    if rehearsal_mode and int(job["season"]) != 2026:
        raise ArchiveError("JOB_SPEC_INVALID", "rehearsal mode is restricted to the 2026 staging fixture")
    if not rehearsal_mode and not staging_mode and (int(job["season"]) != 2026 or int(job["week"]) not in PRODUCTION_FREEZES):
        raise ArchiveError("JOB_SPEC_INVALID", "production research publication is restricted to 2026 weeks 16-18")
    return spec


def run_scenario_guard(game: Dict[str, Any], side: str, delta: Any) -> Dict[str, Any]:
    """Call the unchanged Unified 4.0 scenario guard through Node."""
    node = None
    for candidate in ("node",):
        from shutil import which
        node = which(candidate)
        if node:
            break
    if not node:
        raise ArchiveError("NODE_REQUIRED", "Node.js >= 18 is required for the scenario guard")
    try:
        payload = canonical_json({"game": game, "side": side, "delta": delta}).encode("utf-8")
    except Exception:
        raise ArchiveError("HYPOTHETICAL_SCENARIO_REJECTED", "scenario must be finite JSON") from None
    proc = subprocess.run(
        [node, str(SCENARIO_BRIDGE)], input=payload, capture_output=True, timeout=30, check=False,
        cwd=str(REPO_ROOT),
    )
    try:
        response = json.loads(proc.stdout.decode("utf-8"))
    except Exception:
        raise ArchiveError("SCENARIO_BRIDGE_FAILED", proc.stderr.decode("utf-8", "replace")[:200]) from None
    if proc.returncode != 0 or response.get("ok") is not True:
        raise ArchiveError("HYPOTHETICAL_SCENARIO_REJECTED", str(response.get("error", "invalid scenario"))[:200])
    result = response.get("scenario")
    if (not isinstance(result, dict) or result.get("kind") != "HYPOTHETICAL_ONLY"
            or result.get("confirmed") is not False or result.get("apply_to_engine") is not False
            or result.get("wager") != "NO BET"):
        raise ArchiveError("HYPOTHETICAL_SCENARIO_REJECTED", "guard did not return separated hypothetical output")
    return result


class ResearchWorker:
    """Claim-and-execute worker logic, independent of HTTP transport."""

    def __init__(self, archive: Any, config: WorkerConfig,
                 clock: Optional[Callable[[], dt.datetime]] = None):
        self.archive = archive
        self.config = config
        self._fixed_clock = clock
        self.last_result: Optional[Dict[str, Any]] = None
        self.last_error: Optional[str] = None

    def clock(self) -> dt.datetime:
        if self._fixed_clock is not None:
            return self._fixed_clock()
        if hasattr(self.archive, "now"):
            return parse_utc(self.archive.now())
        return dt.datetime.now(dt.timezone.utc)

    def _record_evidence(self, job: Dict[str, Any], built: Dict[str, Any]) -> Dict[str, Any]:
        verified = 0
        rejected = 0
        duplicate = 0
        for entry in built.get("evidence_entries", []):
            status = entry.get("status") or "VERIFIED"
            pre_freeze = bool(entry.get("pre_freeze", status == "VERIFIED"))
            metadata = entry.get("metadata") or {}
            result = self.archive.record_evidence(
                job_id=job["id"],
                evidence_key=entry["evidence_key"],
                source=entry.get("source", "unknown"),
                url=entry["url"],
                kind=entry.get("kind", "MANIFEST"),
                retrieved_at=entry.get("retrieved_at") or iso_us(self.clock()),
                published_at=entry.get("published_at"),
                sha256=entry["sha256"],
                size_bytes=int(entry.get("bytes", 0)),
                status=status,
                pre_freeze=pre_freeze,
                raw_text=entry.get("raw_text"),
                metadata=metadata,
            )
            if result.get("duplicate"):
                duplicate += 1
            elif status == "VERIFIED":
                verified += 1
            else:
                rejected += 1
        # Official page fetches in live mode become individual evidence rows too.
        official = built.get("official") or {}
        for record in official.get("records", []):
            key = "official:" + str(record.get("key") or sha256_text(str(record.get("source", "")))[:16])
            status = record.get("verification", "REJECTED_UNVERIFIED")
            result = self.archive.record_evidence(
                job_id=job["id"],
                evidence_key=key,
                source="official NFL team page",
                url=record["source"],
                kind="OFFICIAL_TEAM_PAGE",
                retrieved_at=record["retrieved_at"],
                published_at=record.get("published"),
                sha256=record["sha256"],
                size_bytes=int(record["bytes"]),
                status=status,
                pre_freeze=bool(record.get("pre_freeze", False)),
                raw_text=record.get("raw_text"),
                metadata={
                    "game": record.get("game"), "team": record.get("team"),
                    "player": record.get("player"), "player_status": record.get("status"),
                    "reason": record.get("reason"), "final_url": record.get("final_url"),
                    "http_status": record.get("http_status"),
                },
            )
            if result.get("duplicate"):
                duplicate += 1
            elif status == "VERIFIED":
                verified += 1
            else:
                rejected += 1
        return {"verified": verified, "rejected": rejected, "duplicate": duplicate}

    def process_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        """Execute one claimed job end to end. Returns a research-only summary."""
        job_id = str(job["id"])
        worker_id = self.config.worker_id
        try:
            pins = verify_runtime_pins()
            spec = validate_job_spec(job, self.config.rehearsal_mode, self.config.staging_mode)
            freeze = parse_utc(job["freeze_at"])
            deadline = parse_utc(job["deadline_at"])
            season = int(job["season"])
            week = int(job["week"])
            slot = str(job["slot"])
            kicks = [iso_us(k) for k in spec["kickoffs"]]
            slate = spec.get("slate") if isinstance(spec.get("slate"), list) else None
            if slate is not None:
                slate_ids = [str(g.get("game_id")) for g in slate]
                slate_kicks = [iso_us(g["kickoff"]) for g in slate]
                if sorted(slate_kicks) != sorted(kicks):
                    raise ArchiveError("JOB_SPEC_INVALID", "slate kickoffs differ from kickoffs list")
            else:
                slate_ids = None

            evidence_spec = spec.get("evidence") if isinstance(spec.get("evidence"), dict) else {}
            mode = evidence_spec.get("mode", "committed_authentic_staging")
            if mode == "committed_authentic_staging":
                built = committed_staging_evidence()
                evidence_freeze = parse_utc(built["meta"]["freeze_utc"])
                if self.config.staging_mode:
                    if built["meta"]["week"] != week or evidence_freeze > freeze:
                        raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "staging evidence must be pre-freeze Week 15 fixture")
                elif built["meta"]["week"] != week or iso_us(evidence_freeze) != iso_us(freeze):
                    raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "committed staging evidence does not match job")
                expected_hash = evidence_spec.get("snapshots_sha256")
                if expected_hash and built["snapshots_sha256"] != expected_hash:
                    raise ArchiveError("EVIDENCE_HASH_MISMATCH", "committed snapshots hash differs from job pin")
                if self.config.rehearsal_mode and (season, week) != (2026, 15):
                    raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "rehearsal job must use 2026 week 15")
            elif mode == "live_free_sources":
                if not self.config.live_acquisition:
                    raise ArchiveError("LIVE_ACQUISITION_DISABLED", "enable with RESEARCH42_LIVE_ACQUISITION=1")
                if self.config.work_dir is None:
                    raise ArchiveError("LIVE_ACQUISITION_DISABLED", "work_dir required for live acquisition")
                cache_dir = Path(self.config.cache_dir or (self.config.work_dir / "cache"))
                out_dir = self.config.work_dir / f"job_{job_id}"
                built = live_acquire_evidence(
                    season, week, cache_dir, out_dir,
                    evidence_spec.get("official_sources") or [],
                    freeze, now_fn=self.clock,
                )
                if built["meta"]["week"] != week or iso_us(built["meta"]["freeze_utc"]) != iso_us(freeze):
                    raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "live evidence does not match job")
                expected_hash = evidence_spec.get("snapshots_sha256")
                if expected_hash and built["snapshots_sha256"] != expected_hash:
                    raise ArchiveError("EVIDENCE_HASH_MISMATCH", "live snapshots hash differs from job pin")
            else:
                raise ArchiveError("EVIDENCE_MODE_UNKNOWN", mode)

            validation_freeze = parse_utc(built["meta"]["freeze_utc"]) if self.config.staging_mode else freeze
            validation = validate_snapshot_document(built["document"], validation_freeze, expected_week=week)
            if slate_ids is not None and sorted(slate_ids) != sorted(g["game_id"] for g in validation["games"]):
                raise ArchiveError("SLATE_COVERAGE_MISMATCH", "snapshot games differ from slate")
            if len(validation["games"]) != len(kicks):
                raise ArchiveError("SLATE_COVERAGE_MISMATCH", "snapshot count differs from kickoffs")
            if len({g["game_id"] for g in validation["games"]}) != len(validation["games"]):
                raise ArchiveError("SLATE_COVERAGE_MISMATCH", "duplicate game IDs")

            official = built.get("official") or {}
            official_errors = official.get("errors") or []
            official_verified = not official_errors
            if mode == "committed_authentic_staging":
                official_verified = official_verified and bool(built.get("official", {}).get("committed_official_evidence_sha256"))
            input_verified = True
            for entry in built.get("evidence_entries", []):
                if entry.get("kind") == "WEATHER_ARCHIVE" and entry.get("metadata", {}).get("weather_games", 0) < len(kicks):
                    raise ArchiveError("WEATHER_INCOMPLETE", "weather coverage is incomplete")
            # Record evidence first; every row is job-scoped and idempotent.
            evidence_counts = self._record_evidence(job, built)

            # Independent Injury Intelligence 1.1 triage metadata; no engine points.
            triage = built.get("injury_triage")
            if triage is None and official.get("verified_events"):
                scopes = []
                seen_scopes = set()
                for record in official.get("records", []):
                    key = (record.get("game"), record.get("team"), record.get("player"))
                    if key not in seen_scopes:
                        seen_scopes.add(key)
                        scopes.append({"game": key[0], "team": key[1], "player": key[2]})
                from evidence import injury_triage_from_events
                triage = injury_triage_from_events(official.get("verified_events", []), freeze, scopes)
            if triage is not None:
                self.archive.record_supplement(job_id, "INJURY_TRIAGE", triage)
            if official_errors:
                self.archive.record_supplement(job_id, "ACQUISITION_NOTE", {
                    "mode": mode, "official_errors": official_errors,
                    "research_only": True, "wager": "NO BET",
                })

            # Run the exact calibrated engine and exact Select 2.4 rule unchanged.
            engine_result = run_wednesday_bfo.run_document(built["document"], "wednesday_1100_et")
            # Re-check the exact runtime pins after execution.
            verify_runtime_pins()
            if engine_result.get("research_only") is not True or engine_result.get("wager") != "NO BET":
                raise ArchiveError("ENGINE_OUTPUT_INVALID", "engine output lost research-only status")
            if engine_result.get("count") != len(kicks):
                raise ArchiveError("ENGINE_OUTPUT_INVALID", "engine count differs from kickoffs")
            games_out = engine_result.get("games") or []
            if any(g.get("selected_status") not in ("RESEARCH_ONLY", "BLOCKED") for g in games_out):
                raise ArchiveError("ENGINE_OUTPUT_INVALID", "unexpected selector status")
            if any(g.get("selected_winner") is not None and g.get("wager") != "NO BET" for g in games_out):
                raise ArchiveError("ENGINE_OUTPUT_INVALID", "engine wager is not NO BET")
            # Hypothetical QB scenarios are validated separately and never touch the card.
            scenarios = spec.get("hypothetical_qb_scenarios") or []
            if not isinstance(scenarios, list):
                raise ArchiveError("JOB_SPEC_INVALID", "hypothetical_qb_scenarios must be a list")
            game_by_id = {str(g.get("game_id")): g for g in games_out}
            validated_scenarios: List[Dict[str, Any]] = []
            for raw in scenarios:
                if not isinstance(raw, dict):
                    raise ArchiveError("HYPOTHETICAL_SCENARIO_REJECTED", "scenario must be an object")
                gid = str(raw.get("game_id"))
                if gid not in game_by_id:
                    raise ArchiveError("HYPOTHETICAL_SCENARIO_REJECTED", f"unknown game {gid}")
                guarded = run_scenario_guard(game_by_id[gid], raw.get("side"), raw.get("delta"))
                validated_scenarios.append({
                    **guarded,
                    "game_id": gid,
                    "delta": raw.get("delta"),
                    "apply_to_engine": False,
                    "confirmed": False,
                    "kind": "HYPOTHETICAL_ONLY",
                    "wager": "NO BET",
                    "research_only": True,
                })
            if validated_scenarios:
                self.archive.record_supplement(job_id, "HYPOTHETICAL_QB_SCENARIO", {
                    "research_only": True,
                    "wager": "NO BET",
                    "apply_to_engine": False,
                    "confirmed": False,
                    "scenarios": validated_scenarios,
                })

            # Build a deterministic research card. No wall-clock execution time is
            # embedded, so an identical retry hashes to the same bytes and the
            # archive can return the original sealed receipt idempotently.
            card = {
                "analysis": "ForecastEdge Unified NFL Research Integration 4.2",
                "entry_point": "research/unified-nfl-4.2/worker.py",
                "worker_version": WORKER_VERSION,
                "worker_revision": self.config.revision,
                "research_only": True,
                "wager": "NO BET",
                "bet": "NO BET",
                "status": "RESEARCH_ONLY",
                "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
                "season": season,
                "week": week,
                "slot": slot,
                "freeze_utc": iso_us(freeze),
                "deadline_utc": iso_us(deadline),
                "rehearsal_only": bool(self.config.rehearsal_mode),
                "engine": {
                    "interface": engine_result.get("engine_interface"),
                    "status": engine_result.get("engine_status"),
                    "calibration": engine_result.get("calibration"),
                    "select_2_4": engine_result.get("select_2_4"),
                    "calibration_pin_sha256": pins["calibration_pin_sha256"],
                    "select_2_4_sha256": pins["select_2_4_sha256"],
                    "engine_manifest_files_verified": pins["engine_manifest_files_verified"],
                },
                "evidence": {
                    "mode": mode,
                    "snapshots_sha256": built["snapshots_sha256"],
                    "snapshot_validation": {
                        "count": validation["count"],
                        "all_evidence_before_freeze": True,
                        "forbidden_keys": 0,
                    },
                    "evidence_counts": evidence_counts,
                    "official_verified": bool(official_verified),
                    "input_verified": bool(input_verified),
                    "injury_triage_sha256": sha256_text(canonical_json(triage)) if triage is not None else None,
                    "injury_points_applied": 0.0,
                },
                "hypothetical_qb_applied": False,
                "hypothetical_scenario_count": 0,
                "production_changes": False,
                "count": engine_result["count"],
                "selected_count": engine_result["selected_count"],
                "blocked_count": engine_result["blocked_count"],
                "games": games_out,
            }
            if self.config.staging_mode:
                card["staging_only"] = True
                card["staging_note"] = (
                    "Staging-only archive envelope around the exact committed Week 15 "
                    "authentic fixture. No production freeze window was changed."
                )
                card["evidence_freeze_utc"] = iso_us(built["meta"]["freeze_utc"])
            validate_card(card, slot)
            card_text = canonical_json(card)
            card_sha = sha256_text(card_text)
            job_for_gate = {
                "id": job_id, "slot": slot, "deadline_at": job["deadline_at"],
            }
            gate_result = publish_research(
                freeze=freeze, kickoffs=kicks, week=week,
                official_verified=official_verified, input_verified=input_verified,
                card=card, card_text=card_text, card_sha256=card_sha,
                clock=self.clock, archive=self.archive, job=job_for_gate,
                worker_id=worker_id, idempotency_key=str(job["idempotency_key"]),
                deadline=deadline, rehearsal_mode=self.config.rehearsal_mode,
                staging_mode=self.config.staging_mode,
                expected_game_ids=slate_ids,
            )
            if gate_result.get("status") != "RESEARCH_ONLY":
                reason = gate_result.get("reason", "blocked")
                try:
                    self.archive.block_job(job_id, worker_id, reason)
                except Exception:
                    pass
                raise ArchiveError("PUBLICATION_BLOCKED", reason)
            receipt = gate_result["receipt"]
            verified = self.archive.verify_receipt(receipt)
            if verified.get("verified") is not True:
                raise ArchiveError("RECEIPT_INVALID", "receipt verification failed")
            result = {
                "status": "RESEARCH_ONLY",
                "research_only": True,
                "wager": "NO BET",
                "bet": "NO BET",
                "job_id": job_id,
                "slot": slot,
                "season": season,
                "week": week,
                "count": card["count"],
                "selected_count": card["selected_count"],
                "blocked_count": card["blocked_count"],
                "card_sha256": card_sha,
                "receipt": verified,
                "selected_winners": [
                    {"game_id": g["game_id"], "selected_status": g["selected_status"],
                     "selected_winner": g["selected_winner"]}
                    for g in games_out
                ],
                "hypothetical_qb_scenarios_separate": len(validated_scenarios),
                "hypothetical_qb_applied": False,
                "injury_triage_separate": triage is not None,
                "rehearsal_only": bool(self.config.rehearsal_mode),
                "staging_only": bool(self.config.staging_mode),
                "production_changes": False,
            }
            self.last_result = result
            return result
        except Exception as exc:
            code = getattr(exc, "code", None) or type(exc).__name__
            message = f"{code}: {str(exc)[:300]}"
            self.last_error = message
            try:
                self.archive.block_job(job_id, worker_id, message)
            except Exception:
                pass
            result = {
                "status": "BLOCKED",
                "reason": message,
                "bet": "NO BET",
                "wager": "NO BET",
                "research_only": True,
                "job_id": job_id,
            }
            self.last_result = result
            return result

    def run_once(self, lease_seconds: Optional[int] = None) -> Dict[str, Any]:
        try:
            pins = verify_runtime_pins()
        except Exception as exc:
            self.last_error = f"PIN_CHECK_FAILED: {str(exc)[:200]}"
            return {"status": "BLOCKED", "reason": self.last_error, "bet": "NO BET", "research_only": True}
        job = self.archive.claim_job(
            self.config.worker_id,
            lease_seconds or self.config.lease_seconds,
        )
        if job is None:
            return {
                "status": "IDLE", "bet": "NO BET", "research_only": True,
                "calibration_pin_sha256": pins["calibration_pin_sha256"],
                "select_2_4_sha256": pins["select_2_4_sha256"],
            }
        return self.process_job(job)


def _worker_health(worker: ResearchWorker, pins: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "service": "forecastedge-research-42-worker",
        "version": WORKER_VERSION,
        "status": "ok",
        "research_only": True,
        "wager": "NO BET",
        "bet": "NO BET",
        "revision": worker.config.revision,
        "worker_id": worker.config.worker_id,
        "rehearsal_mode": bool(worker.config.rehearsal_mode),
        "staging_mode": bool(worker.config.staging_mode),
        "live_acquisition": bool(worker.config.live_acquisition),
        "calibration_pin_sha256": pins.get("calibration_pin_sha256"),
        "select_2_4_sha256": pins.get("select_2_4_sha256"),
        "tick_configured": bool(worker.config.tick_hmac_key and len(worker.config.tick_hmac_key) >= 32),
        "production_deployed": False,
    }


def make_handler(worker: ResearchWorker, pins: Dict[str, Any], clock: Optional[Callable[[], dt.datetime]] = None):
    clock_fn = clock or worker.clock
    tolerance = DEFAULT_TICK_TOLERANCE_SECONDS

    class Handler(BaseHTTPRequestHandler):
        server_version = "ForecastEdgeResearch42/1.0"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, fmt, *args):
            # No request headers, signatures, or keys are logged.
            return

        def _reply(self, status: int, obj: Dict[str, Any]):
            body = json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/health"):
                self._reply(200, _worker_health(worker, pins))
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/tick":
                self._reply(404, {"error": "not found"})
                return
            if self.headers.get("Transfer-Encoding"):
                self._reply(400, {"error": "invalid request"})
                return
            key = worker.config.tick_hmac_key
            if not key or len(key) < 32:
                self._reply(503, {"error": "tick authentication not configured"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except Exception:
                length = 0
            if not 0 < length <= 4096:
                self._reply(413, {"error": "invalid request"})
                return
            raw = self.rfile.read(length)
            signature = self.headers.get("X-Research42-Signature", "")
            expected = hmac.new(key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                self._reply(403, {"error": "forbidden"})
                return
            try:
                payload = json.loads(raw.decode("utf-8"))
                issued = int(payload.get("issued", 0))
                if abs(parse_utc(clock_fn()).timestamp() - issued) > tolerance:
                    self._reply(400, {"error": "stale request"})
                    return
            except Exception:
                self._reply(400, {"error": "invalid request"})
                return
            try:
                for _ in range(max(1, int(worker.config.max_jobs_per_tick))):
                    result = worker.run_once()
                    if result.get("status") == "IDLE":
                        break
                    if result.get("status") == "BLOCKED":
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

    return Handler


class WorkerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve_worker(worker: ResearchWorker, host: str, port: int,
                 clock: Optional[Callable[[], dt.datetime]] = None) -> WorkerHTTPServer:
    pins = verify_runtime_pins()
    handler = make_handler(worker, pins, clock=clock)
    server = WorkerHTTPServer((host, port), handler)
    server.worker = worker  # type: ignore[attr-defined]
    return server


def poll_loop(worker: ResearchWorker, stop_event: threading.Event, poll_seconds: float) -> None:
    while not stop_event.is_set():
        try:
            if worker.archive.claim_job is not None:
                result = worker.run_once()
                if result.get("status") not in ("IDLE",):
                    # One job per wake; loop immediately for another only after sleep
                    # to avoid tight retries on repeated failures.
                    pass
        except Exception as exc:
            worker.last_error = type(exc).__name__
        stop_event.wait(max(1.0, float(poll_seconds)))


def config_from_env() -> WorkerConfig:
    rehearsal = os.environ.get("RESEARCH42_REHEARSAL_MODE", "0") == "1"
    staging = os.environ.get("RESEARCH44_STAGING_MODE", "0") == "1"
    if rehearsal and staging:
        raise ArchiveError("ARCHIVE_CONFIG", "rehearsal and staging modes are exclusive")
    worker_id = os.environ.get("RESEARCH42_WORKER_ID") or os.environ.get("RENDER_INSTANCE_ID") or f"render42-{socket.gethostname()}-{os.getpid()}"
    revision = os.environ.get("RENDER_GIT_COMMIT") or "local-rehearsal"
    receipt_key = os.environ.get("RESEARCH42_RECEIPT_KEY", "")
    tick_key = os.environ.get("RESEARCH42_WORKER_HMAC", "")
    if len(receipt_key) < 32 and not rehearsal:
        raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_RECEIPT_KEY must be at least 32 characters")
    return WorkerConfig(
        worker_id=worker_id,
        receipt_key=receipt_key,
        key_id=os.environ.get("RESEARCH42_RECEIPT_KEY_ID", RECEIPT_KEY_ID_DEFAULT),
        rehearsal_mode=rehearsal,
        staging_mode=staging,
        revision=revision,
        tick_hmac_key=tick_key or None,
        max_jobs_per_tick=int(os.environ.get("RESEARCH42_MAX_JOBS_PER_TICK", "1")),
        poll_seconds=float(os.environ.get("RESEARCH42_POLL_SECONDS", "30")),
        lease_seconds=int(os.environ.get("RESEARCH42_LEASE_SECONDS", "300")),
        work_dir=Path(os.environ["RESEARCH42_WORK_DIR"]) if os.environ.get("RESEARCH42_WORK_DIR") else None,
        cache_dir=Path(os.environ["RESEARCH42_CACHE_DIR"]) if os.environ.get("RESEARCH42_CACHE_DIR") else None,
        live_acquisition=os.environ.get("RESEARCH42_LIVE_ACQUISITION", "0") == "1",
    )


def build_archive(config: WorkerConfig):
    if config.rehearsal_mode:
        from local_archive import LocalArchive
        db = os.environ.get("RESEARCH42_LOCAL_DB")
        if not db:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_LOCAL_DB required in rehearsal mode")
        key = config.receipt_key or os.environ.get("RESEARCH42_RECEIPT_KEY", "")
        if len(key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "RESEARCH42_RECEIPT_KEY required in rehearsal mode")
        return LocalArchive(db, key, key_id=config.key_id)
    from supabase_archive import SupabaseArchive
    base_url = os.environ.get("SUPABASE_URL", "")
    worker_key = os.environ.get("RESEARCH45_WORKER_KEY", "")
    publishable_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not base_url or not worker_key or not publishable_key:
        raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY (public API key), and RESEARCH45_WORKER_KEY (restricted worker JWT) are required")
    return SupabaseArchive(
        base_url, worker_key,
        publishable_key=publishable_key,
        schema=os.environ.get("RESEARCH42_SCHEMA", "bfo_research26"),
        receipt_key=config.receipt_key,
        key_id=config.key_id,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run one polling pass and exit (no HTTP server)")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "10000")))
    args = parser.parse_args(argv)
    try:
        verify_runtime_pins()
        config = config_from_env()
        archive = build_archive(config)
    except Exception as exc:
        print(json.dumps({"status": "BLOCKED", "reason": f"CONFIG: {getattr(exc, 'code', type(exc).__name__)}", "bet": "NO BET"}))
        return 1
    worker = ResearchWorker(archive, config)
    if args.once:
        result = worker.run_once()
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") in ("RESEARCH_ONLY", "IDLE") else 1
    server = serve_worker(worker, args.host, args.port)
    stop_event = threading.Event()
    poller = threading.Thread(
        target=poll_loop, args=(worker, stop_event, config.poll_seconds),
        name="research42-poll", daemon=True,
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
