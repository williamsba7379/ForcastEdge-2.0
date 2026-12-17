#!/usr/bin/env python3
"""Unattended local staging rehearsal for Unified NFL Research Integration 4.2.

Runs with no operator input, no network, no Supabase credentials, and no
production writes. It uses the committed authentic 2026 Week 15 staging
snapshots, the exact calibrated engine, the exact unchanged Select 2.4 rule,
the unchanged Unified 4.0 scenario guard, and a local transactional archive
with an injectable rehearsal clock. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

PKG = Path(__file__).resolve().parent
for extra in (str(PKG),):
    if extra not in sys.path:
        sys.path.insert(0, extra)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from evidence import committed_staging_evidence  # noqa: E402
from local_archive import LocalArchive  # noqa: E402
from pins import REPO_ROOT, verify_runtime_pins  # noqa: E402
from worker import ResearchWorker, WorkerConfig, serve_worker  # noqa: E402

REHEARSAL_RECEIPT_KEY = "rehearsal-only-test-key-not-production-4.2-0000000000000000"
REHEARSAL_SLOT = "research-rehearsal-week15"


class MutableClock:
    def __init__(self, start: str):
        self.value = parse_utc(start)

    def __call__(self) -> dt.datetime:
        return self.value

    def set(self, value: str) -> None:
        self.value = parse_utc(value)


def run_rehearsal(log_dir: Optional[Path] = None) -> Dict[str, Any]:
    log_dir = Path(log_dir) if log_dir else PKG / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    checks: Dict[str, Any] = {}
    errors: list[str] = []

    pins = verify_runtime_pins()
    checks["exact_engine_and_selector_pins"] = pins["verified"]

    built = committed_staging_evidence()
    document = built["document"]
    freeze = parse_utc(built["meta"]["freeze_utc"])
    kickoffs = sorted(g["date"] for g in document["games"])
    earliest_kickoff = min(parse_utc(x) for x in kickoffs)
    deadline = min(freeze + dt.timedelta(minutes=30), earliest_kickoff)
    window_start = freeze + dt.timedelta(minutes=10)
    clock = MutableClock(iso_us(window_start))

    with tempfile.TemporaryDirectory(prefix="research42_rehearsal_") as tmp:
        db_path = Path(tmp) / "rehearsal_archive.sqlite3"
        archive = LocalArchive(db_path, REHEARSAL_RECEIPT_KEY, clock=clock)
        config = WorkerConfig(
            worker_id="rehearsal-worker",
            receipt_key=REHEARSAL_RECEIPT_KEY,
            rehearsal_mode=True,
            revision="rehearsal-local",
            tick_hmac_key="rehearsal-tick-hmac-not-production-0000000000000000",
        )
        worker = ResearchWorker(archive, config)
        slate = [
            {"game_id": g["game_id"], "home": g["home"], "away": g["away"], "kickoff": iso_us(g["date"])}
            for g in document["games"]
        ]
        spec = {
            "analysis": "Unattended staging rehearsal for Unified NFL Research 4.2",
            "research_only": True,
            "wager": "NO BET",
            "season": 2026,
            "week": 15,
            "slot": REHEARSAL_SLOT,
            "freeze_utc": iso_us(freeze),
            "deadline_utc": iso_us(deadline),
            "kickoffs": [iso_us(x) for x in kickoffs],
            "slate": slate,
            "evidence": {
                "mode": "committed_authentic_staging",
                "snapshots_sha256": built["snapshots_sha256"],
            },
            "hypothetical_qb_scenarios": [
                {"game_id": "2026_15_JAX_HOU", "side": "away", "delta": -2.39}
            ],
        }
        job = archive.enqueue_job(
            "rehearsal-week15-20261216", 2026, 15, REHEARSAL_SLOT,
            freeze, deadline, earliest_kickoff, spec,
        )
        checks["job_enqueued"] = job["status"] == "QUEUED"
        result = worker.run_once()
        checks["job_published_research_only"] = (
            result.get("status") == "RESEARCH_ONLY"
            and result.get("research_only") is True
            and result.get("wager") == "NO BET"
        )
        if result.get("status") != "RESEARCH_ONLY":
            errors.append(f"rehearsal job blocked: {result.get('reason')}")
            log = {
                "analysis": "Unattended staging rehearsal",
                "research_only": True,
                "wager": "NO BET",
                "checks": checks,
                "result": result,
                "errors": errors,
                "all_checks_passed": False,
                "live_supabase_connected": False,
                "network_used": False,
                "production_changes": False,
            }
            (log_dir / "rehearsal.json").write_text(json.dumps(log, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            (log_dir / "rehearsal.log").write_text(json.dumps(log, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            return log

        receipt = result["receipt"]
        checks["authenticated_receipt_verified"] = (
            receipt.get("verified") is True and archive.verify_receipt(receipt).get("verified") is True
        )
        checks["16_games_research_only"] = (
            result.get("count") == 16 and result.get("selected_count") == 16
            and result.get("blocked_count") == 0
        )
        sealed = parse_utc(receipt["sealed_at"])
        checks["sealed_inside_deadline"] = freeze <= sealed < deadline
        checks["hypothetical_kept_separate"] = (
            result.get("hypothetical_qb_applied") is False
            and result.get("hypothetical_qb_scenarios_separate") == 1
        )
        checks["injury_triage_kept_separate"] = result.get("injury_triage_separate") is True

        # JAX-HOU must match the previously recorded B-FO compatibility outputs.
        jax = next((g for g in result["selected_winners"] if g["game_id"] == "2026_15_JAX_HOU"), None)
        checks["jax_hou_matches_recorded_compat"] = bool(jax and jax["selected_winner"] == "JAX")

        # Compare selected winners with the prior actual Week 15 entrypoint log.
        prior_log = json.loads((REPO_ROOT / "research" / "bfo-select-2.6" / "logs" / "03_week15_entrypoint.log").read_text(encoding="utf-8"))
        prior_winners = {g["game_id"]: g["selected_winner"] for g in prior_log.get("games", [])}
        actual_winners = {g["game_id"]: g["selected_winner"] for g in result["selected_winners"]}
        checks["exact_engine_select_matches_recorded_week15"] = prior_winners == actual_winners

        # Duplicate protection: identical replay returns the original sealed receipt.
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        card_row = conn.execute("SELECT * FROM archive_cards WHERE job_id=?", (result["job_id"],)).fetchone()
        conn.close()
        replay = archive.archive_card(
            result["job_id"], "rehearsal-worker", job["idempotency_key"],
            card_row["card_text"], card_row["card_sha256"], freeze, deadline,
        )
        checks["identical_archive_replay_idempotent"] = (
            replay.get("duplicate") is True
            and replay.get("receipt_id") == receipt["receipt_id"]
            and archive.counts()["archive_cards"] == 1
            and archive.counts()["archive_receipts"] == 1
        )
        # Conflicting payload for the same job/slot must fail closed.
        tampered = json.loads(card_row["card_text"])
        tampered["conflict_probe"] = "different-card-same-slot"
        tampered_text = canonical_json(tampered)
        conflict_code = None
        try:
            archive.archive_card(
                result["job_id"], "rehearsal-worker", job["idempotency_key"],
                tampered_text, sha256_text(tampered_text), freeze, deadline,
            )
        except ArchiveError as exc:
            conflict_code = exc.code
        checks["conflicting_duplicate_rejected"] = conflict_code == "DUPLICATE_CONFLICT"

        # Atomic deadline: claim a separate job before deadline, then advance the
        # archive clock to the exact deadline before sealing. The DB must reject.
        late_slot = "research-rehearsal-late"
        late_spec = dict(spec)
        late_spec["slot"] = late_slot
        late_job = archive.enqueue_job(
            "rehearsal-late-20261216", 2026, 15, late_slot,
            freeze, deadline, earliest_kickoff, late_spec,
        )
        claimed = archive.claim_job("rehearsal-late-worker", 3600)
        checks["late_job_claimed_before_deadline"] = bool(claimed and claimed["id"] == late_job["id"])
        late_card = json.loads(card_row["card_text"])
        late_card["slot"] = late_slot
        late_text = canonical_json(late_card)
        clock.set(iso_us(deadline))  # exact deadline boundary must be rejected
        deadline_code = None
        try:
            archive.archive_card(
                late_job["id"], "rehearsal-late-worker", late_job["idempotency_key"],
                late_text, sha256_text(late_text), freeze, deadline,
            )
        except ArchiveError as exc:
            deadline_code = exc.code
        checks["deadline_boundary_rejected_atomically"] = deadline_code == "DEADLINE_EXCEEDED"

        # Health endpoint works without a secret; /tick requires the HMAC header.
        clock.set(iso_us(freeze + dt.timedelta(minutes=5)))
        server = serve_worker(worker, "127.0.0.1", 0, clock=clock)
        import threading
        import urllib.error
        import urllib.request

        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                health = json.loads(resp.read().decode("utf-8"))
            checks["http_health_ok"] = health.get("status") == "ok" and health.get("wager") == "NO BET"
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/tick", data=b"{}", method="POST",
                headers={"Content-Type": "application/json"},
            )
            try:
                urllib.request.urlopen(req, timeout=5)
                unauth_status = 200
            except urllib.error.HTTPError as exc:
                unauth_status = exc.code
            checks["http_tick_unauthenticated_rejected"] = unauth_status == 403
            body = json.dumps({"issued": int(parse_utc(clock()).timestamp()), "nonce": str(uuid.uuid4())}).encode("utf-8")
            signature = __import__("hmac").new(config.tick_hmac_key.encode(), body, __import__("hashlib").sha256).hexdigest()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/tick", data=body, method="POST",
                headers={"Content-Type": "application/json", "X-Research42-Signature": signature},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                tick = json.loads(resp.read().decode("utf-8"))
            checks["http_tick_authenticated_idle"] = tick.get("status") == "IDLE" and tick.get("bet") == "NO BET"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        counts = archive.counts()
        checks["no_production_or_duplicate_rows"] = counts["archive_cards"] == 1 and counts["archive_receipts"] == 1
        checks["supplements_separate"] = counts["supplements"] >= 2

        all_ok = all(bool(v) for v in checks.values()) and not errors
        log = {
            "analysis": "ForecastEdge Unified NFL Research Integration 4.2 unattended staging rehearsal",
            "research_only": True,
            "wager": "NO BET",
            "bet": "NO BET",
            "scope": "local staging rehearsal only; no Supabase connection; no network; no production write",
            "live_supabase_connected": False,
            "network_used": False,
            "production_changes": False,
            "source_commits": pins["source_commits"],
            "engine": {
                "calibration_pin_sha256": pins["calibration_pin_sha256"],
                "select_2_4_sha256": pins["select_2_4_sha256"],
                "engine_manifest_files_verified": pins["engine_manifest_files_verified"],
            },
            "result": result,
            "checks": checks,
            "errors": errors,
            "all_checks_passed": all_ok,
            "archive_counts": counts,
            "rehearsal_clock_start": iso_us(window_start),
            "rehearsal_freeze_utc": iso_us(freeze),
            "rehearsal_deadline_utc": iso_us(deadline),
            "note": "Week 15 authentic snapshots are used strictly for local staging rehearsal. No live weekly prediction or production record was created.",
        }
        (log_dir / "rehearsal.json").write_text(json.dumps(log, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        summary = {
            "analysis": log["analysis"],
            "all_checks_passed": all_ok,
            "checks": checks,
            "status": result["status"],
            "count": result["count"],
            "selected_count": result["selected_count"],
            "blocked_count": result["blocked_count"],
            "receipt_id": receipt["receipt_id"],
            "card_sha256": result["card_sha256"],
            "archive_counts": counts,
            "errors": errors,
            "log": str(log_dir / "rehearsal.json"),
        }
        (log_dir / "rehearsal.log").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return log


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    log = run_rehearsal(args.log_dir)
    print(json.dumps({
        "all_checks_passed": log["all_checks_passed"],
        "status": log.get("result", {}).get("status"),
        "count": log.get("result", {}).get("count"),
        "selected_count": log.get("result", {}).get("selected_count"),
        "blocked_count": log.get("result", {}).get("blocked_count"),
        "receipt_id": log.get("result", {}).get("receipt", {}).get("receipt_id"),
        "checks": log["checks"],
        "errors": log["errors"],
    }, indent=2, sort_keys=True))
    return 0 if log["all_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
