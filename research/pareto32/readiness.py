#!/usr/bin/env python3
"""Pareto 3.2 live readiness check and separate GO/NO-GO certifications.

Research only. NO BET. No ATS, paid services, production merges/deploys, or
production schedule changes. Read-only against external services.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = HERE.parents[1]
CHAT_ROOT = HERE.parents[3]
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3", HERE, HERE / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import custody_store as cs  # noqa: E402
import timestamp_custody as tc  # noqa: E402

STAGING_REF = "lsedvcyicbsjtehtnqox"
STAGING_HOST = f"{STAGING_REF}.supabase.co"
STAGING_BASE = f"https://{STAGING_HOST}"
REPO = "williamsba7379/ForcastEdge-2.0"
WINDOW_START = datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
CUTOFF = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
UTC = timezone.utc
ET = ZoneInfo("America/New_York")


def _probe_staging(timeout: int) -> Dict[str, Any]:
    url = STAGING_BASE + "/rest/v1/"
    request = urllib.request.Request(url, headers={"User-Agent": "ForecastEdge-Pareto32-Readiness"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return {"reachable": True, "http_status": response.status, "detail": "unauthenticated REST endpoint responded"}
    except urllib.error.HTTPError as exc:
        body = exc.read(500).decode("utf-8", "replace")
        return {"reachable": True, "http_status": exc.code, "detail": body[:200]}
    except Exception as exc:
        return {"reachable": False, "http_status": None, "detail": f"{type(exc).__name__}: {exc}"}


def _supabase_check(out_dir: Path, timeout: int) -> Dict[str, Any]:
    env_names = list(cs.ENV_NAMES)
    missing = [name for name in env_names if not os.environ.get(name)]
    result: Dict[str, Any] = {
        "project_ref": STAGING_REF,
        "host": STAGING_HOST,
        "required_env": env_names,
        "missing_env": missing,
        "live_endpoint": _probe_staging(timeout),
    }
    if missing:
        result.update({
            "status": "BLOCKED_CONFIG_MISSING",
            "server_time_ok": False,
            "schema_applied_and_exposed": False,
            "blocker": f"Missing environment variables: {', '.join(missing)}. The SQL migration cannot be applied or called on live staging without a Supabase owner/access token." ,
        })
        return result
    try:
        store = cs.SupabaseCustodyStore.from_env()
        server_now = store.server_time()
        row = store.get_reservation(season=2026, week=16)
        result.update({
            "status": "PASS",
            "server_time_ok": True,
            "server_now": server_now,
            "schema_applied_and_exposed": True,
            "reservation_week16": row,
        })
    except cs.CustodyStoreError as exc:
        result.update({
            "status": "BLOCKED_STORE",
            "server_time_ok": False,
            "schema_applied_and_exposed": exc.code not in {
                "STORE_RPC_MISSING", "STORE_AUTH_DENIED", "STORE_UNAVAILABLE", "STORE_REJECTED", "STORE_RESPONSE_INVALID"
            },
            "code": exc.code,
            "blocker": f"{exc.code}: staging RPC/config failed; verify migration application, Exposed schemas include pareto32_custody, runner JWT and grants.",
        })
    except Exception as exc:
        result.update({
            "status": "BLOCKED_STORE",
            "code": "STORE_ERROR",
            "blocker": f"{type(exc).__name__}: {exc}",
        })
    return result


def _archive_check(out_dir: Path, timeout: int) -> Dict[str, Any]:
    try:
        from archive_retrieval import retrieve_original_archive
        schedule_path = WORK / "data" / "nfl-schedule.json"
        independent = CHAT_ROOT / "modelb_work" / "cache_r2_6" / "games.csv.gz"
        token = os.environ.get("GH_RECEIPT_TOKEN") or os.environ.get("GH_PUSH_TOKEN")
        now = datetime.now(UTC)
        branch = "research/pareto32-final-pilot-integration"
        results = []
        for b in ("main", branch):
            for schema in ("four-model", "prospective"):
                try:
                    if not independent.is_file():
                        results.append({"branch": b, "schema": schema, "status": "UNKNOWN", "reason": f"independent schedule cache missing: {independent}"})
                        continue
                    doc = retrieve_original_archive(
                        repo=REPO, branch=b, schema=schema, now=now,
                        schedule_path=schedule_path, independent_schedule_path=independent,
                        token=token,
                    )
                    results.append({
                        "branch": b, "schema": schema, "status": doc.get("status"),
                        "reason": doc.get("reason"), "archive_path": doc.get("archive_path"),
                        "eligible_before_cutoff": doc.get("eligible_before_cutoff"),
                    })
                except Exception as exc:
                    results.append({"branch": b, "schema": schema, "status": "ERROR", "reason": f"{type(exc).__name__}: {exc}"})
        eligible = [r for r in results if r.get("status") == "ELIGIBLE_ORIGINAL_ARCHIVE"]
        return {
            "status": "PASS" if eligible else "BLOCKED_ARCHIVE_MISSING",
            "eligible_archives": eligible,
            "checks": results,
            "blocker": None if eligible else "No eligible original frozen Model B Week 16 archive (four-model 2026-week-16.json or prospective 2026-12-24.json) exists on main or the integration branch; production archive generation cannot be triggered before cutoff without production writes.",
        }
    except Exception as exc:
        return {"status": "BLOCKED_ARCHIVE_CHECK_ERROR", "blocker": f"{type(exc).__name__}: {exc}", "checks": []}


def _reviewer_check(out_dir: Path) -> Dict[str, Any]:
    try:
        import reviewer_alternatives as ra
        result = ra.run(out_dir / "reviewer_alternatives_live.json")
        return {
            "status": "PASS" if result.get("reviewer_available_now") else "BLOCKED_REVIEWER_UNAVAILABLE",
            "reviewer_available_now": result.get("reviewer_available_now"),
            "existing_independent_reviewer_identity": result.get("existing_independent_reviewer_identity"),
            "probes_summary": result.get("probes_summary"),
            "conclusion": result.get("conclusion"),
            "alternatives_count": len(result.get("alternatives", [])),
            "blocker": None if result.get("reviewer_available_now") else result.get("conclusion"),
        }
    except Exception as exc:
        return {"status": "BLOCKED_REVIEWER_CHECK_ERROR", "blocker": f"{type(exc).__name__}: {exc}"}


def check_readiness(out_dir: Path, *, now: datetime | None = None, timeout: int = 15) -> Dict[str, Any]:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    out_dir.mkdir(parents=True, exist_ok=True)
    et_now = now.astimezone(ET)
    et_cutoff = CUTOFF.astimezone(ET)
    et_start = WINDOW_START.astimezone(ET)
    if now < WINDOW_START:
        window_state = "PRE_WINDOW"
    elif now < CUTOFF:
        window_state = "WINDOW_OPEN"
    else:
        window_state = "DEADLINE_PASSED"
    deadline = {
        "now_utc": tc.iso_z(now),
        "now_eastern": et_now.isoformat(),
        "window_start_utc": tc.iso_z(WINDOW_START),
        "window_start_eastern": et_start.isoformat(),
        "cutoff_utc": tc.iso_z(CUTOFF),
        "cutoff_eastern": et_cutoff.isoformat(),
        "cutoff_eastern_clock": "2026-12-23 11:00 America/New_York (EST, UTC-5)",
        "window_state": window_state,
        "seconds_to_window_start": int((WINDOW_START - now).total_seconds()),
        "seconds_to_cutoff": int((CUTOFF - now).total_seconds()),
        "deadline_rule": "lock and all collection/receipts strictly before 2026-12-23T16:00:00Z; equality rejected; no extension",
    }
    supabase = _supabase_check(out_dir, timeout)
    reviewer = _reviewer_check(out_dir)
    archive = _archive_check(out_dir, timeout)

    blockers: List[str] = []
    if supabase["status"] != "PASS":
        blockers.append(f"Supabase staging custody: {supabase['status']} - {supabase.get('blocker')}")
    if reviewer["status"] != "PASS":
        blockers.append(f"Independent reviewer: {reviewer['status']} - {reviewer.get('blocker')}")
    if archive["status"] != "PASS":
        blockers.append(f"Original Model B archive: {archive['status']} - {archive.get('blocker')}")
    if window_state == "PRE_WINDOW":
        blockers.append(f"Capture window not open until {tc.iso_z(WINDOW_START)} (2026-12-22 11:00 ET); real lock/receipts/grade are forbidden before then.")
    elif window_state == "DEADLINE_PASSED":
        blockers.append("Deadline passed; Week 16 must be recorded missing without backfill.")

    live_ready = supabase["status"] == "PASS" and reviewer["status"] == "PASS" and archive["status"] == "PASS"
    certs = {
        "research": {
            "verdict": "GO",
            "scope": "Pareto 3.2 research code, SQL custody migration, restricted RPC store, legacy bypass closure, dual RFC 3161 + source manifest + reviewer gate, local SQL/concurrency/security tests, cryptographic tests and live free-TSA test.",
            "conditions": [
                "Research only, NO BET; Model B, KILLA B, FO, SO, Select, benchmarks and frozen predictions unchanged.",
                "Production scheduling, production deployment and production data untouched; no ATS and no paid services.",
                "Live Supabase and live pilot execution remain separately NO-GO until their blockers are cleared.",
            ],
        },
        "live_pilot": {
            "verdict": "GO" if (live_ready and window_state == "WINDOW_OPEN") else "NO-GO",
            "scope": "One manual Week 16 shadow pilot using the original frozen Model B archive, Supabase first-lock, dual RFC 3161 timestamps and independent reviewer.",
            "blockers": list(blockers),
            "conditions": [
                "Must execute inside 2026-12-22T16:00:00Z..2026-12-23T16:00:00Z (strictly before cutoff).",
                "Requires real Supabase credentials, applied/exposed pareto32_custody schema, available independent reviewer receipt, and eligible original Model B archive.",
                "Any missing item means record Week 16 missing without backfill.",
            ],
        },
        "unattended_execution": {
            "verdict": "GO" if (live_ready and window_state == "WINDOW_OPEN" and os.environ.get("PARETO32_UNATTENDED_VERIFIED") == "1") else "NO-GO",
            "scope": "Scheduled/headless execution without a human operator.",
            "blockers": [
                "No verified unattended credential provisioning (Supabase runner JWT + service owner access, reviewer token/public repo availability).",
                "No verified independent reviewer receipt automation or monitoring; manual dual-control is required.",
                "No real live happy-path rehearsal inside the actual window has been observed yet.",
            ],
            "conditions": ["Do not enable unattended scheduling in this task; production scheduling is preserved unchanged."],
        },
        "production": {
            "verdict": "NO-GO",
            "scope": "Production merge, deployment, production scheduling or production data writes.",
            "blockers": [
                "Explicitly out of scope for this research task: no production merges or deployments permitted.",
                "No production Supabase/staging credentials, no independent evidence reviewer, no eligible original Week 16 archive, and no live pilot result.",
                "Production schedules and workflows were intentionally not modified.",
            ],
            "conditions": ["Separate production release review is required after a successful live pilot and independent review."],
        },
    }
    report = {
        "purpose": "Pareto 3.2 readiness and separate GO/NO-GO certifications",
        "warning": "Research only. NO BET. No ATS development, paid services, production merges, production deploys or schedule changes.",
        "checked_utc": tc.iso_z(now),
        "deadline": deadline,
        "checks": {
            "supabase_staging_custody": supabase,
            "independent_reviewer": reviewer,
            "original_model_b_archive": archive,
        },
        "blockers": blockers,
        "certifications": certs,
        "live_ready": live_ready,
    }
    (out_dir / "readiness.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=HERE / "results")
    ap.add_argument("--now", default=None, help="ISO UTC override (tests/audit only)")
    ap.add_argument("--timeout", type=int, default=15)
    args = ap.parse_args()
    now = tc.parse_utc(args.now, "now") if args.now else datetime.now(UTC)
    report = check_readiness(args.out_dir, now=now, timeout=args.timeout)
    summary = {
        "checked_utc": report["checked_utc"],
        "deadline": report["deadline"],
        "checks": {k: {"status": v.get("status"), "blocker": v.get("blocker")} for k, v in report["checks"].items()},
        "blockers": report["blockers"],
        "certifications": {k: {"verdict": v["verdict"], "blockers": v.get("blockers")} for k, v in report["certifications"].items()},
        "live_ready": report["live_ready"],
    }
    print(json.dumps(summary, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
