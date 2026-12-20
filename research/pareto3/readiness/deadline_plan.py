#!/usr/bin/env python3
"""Research-only deadline plan for the Pareto 3.0 Week 16 pilot.

This plan does not change production schedules. It classifies the existing
production slots against the fixed Pareto cutoff and defines the non-production
operational buffer used by the manual collector and independent reviewer.

Research only. NO BET.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from live_adapter import iso_z, parse_utc, pilot_window


def build_plan(week: int = 16) -> Dict[str, Any]:
    window_start, cutoff = pilot_window(week)
    latest_recommended_lock = cutoff - timedelta(minutes=30)
    receipt_target = cutoff - timedelta(minutes=10)
    slots: List[Dict[str, Any]] = [
        {
            "name": "four_model_tuesday_early",
            "workflow": ".github/workflows/nfl-four-model-head-to-head.yml",
            "schedule_cron": "30 9 * * 2",
            "scheduled_utc": "2026-12-22T09:30:00Z",
            "note": "Before the window opens. Ideal source if the original archive exists and passes all adapter checks.",
        },
        {
            "name": "prospective_wednesday_first_cron",
            "workflow": ".github/workflows/forecastedge-prospective.yml",
            "schedule_cron": "0 15,16 * * 2,3",
            "scheduled_utc": "2026-12-23T15:00:00Z",
            "note": "Guard skips because local hour is 10, not 11. Never freezes.",
        },
        {
            "name": "four_model_wednesday_first",
            "workflow": ".github/workflows/nfl-four-model-head-to-head.yml",
            "schedule_cron": "15 15 * * 3",
            "scheduled_utc": "2026-12-23T15:15:00Z",
            "note": "45 minutes before cutoff. Previous scheduled run failed before commit. Use only if the original archive is committed and frozenAt < cutoff.",
        },
        {
            "name": "prospective_wednesday_guard",
            "workflow": ".github/workflows/forecastedge-prospective.yml",
            "schedule_cron": "0 15,16 * * 2,3",
            "scheduled_utc": "2026-12-23T16:00:00Z",
            "note": "Guard freezes at 11:00 ET exactly, equal to the Pareto cutoff. Strictly too late.",
        },
        {
            "name": "four_model_wednesday_second",
            "workflow": ".github/workflows/nfl-four-model-head-to-head.yml",
            "schedule_cron": "15 16 * * 3",
            "scheduled_utc": "2026-12-23T16:15:00Z",
            "note": "After cutoff. Too late.",
        },
        {
            "name": "model_c_prepare_first",
            "workflow": ".github/workflows/model-c-draft.yml",
            "schedule_cron": "17 10 * * 3",
            "scheduled_utc": "2026-12-23T15:17:00Z",
            "note": "Collector-controlled review draft; not an original frozen Model B archive and not independent custody.",
        },
    ]
    for slot in slots:
        stamp = parse_utc(slot["scheduled_utc"])
        slot["minutes_relative_to_cutoff"] = int((stamp - cutoff).total_seconds() // 60)
        slot["before_cutoff"] = stamp < cutoff
        slot["within_capture_window"] = window_start <= stamp < cutoff
        slot["can_supply_frozen_b"] = (
            slot["workflow"].endswith("nfl-four-model-head-to-head.yml")
            and stamp < cutoff
        )
    return {
        "status": "RESOLVED_IN_RESEARCH_PROCEDURE_PRODUCTION_UNCHANGED",
        "warning": "Research only. NO BET. No production workflow or schedule is modified.",
        "week": week,
        "window_start": iso_z(window_start),
        "cutoff": iso_z(cutoff),
        "operational_checkpoints": {
            "capture_open": iso_z(window_start),
            "latest_recommended_lock": iso_z(latest_recommended_lock),
            "reviewer_receipt_target": iso_z(receipt_target),
            "hard_cutoff": iso_z(cutoff),
            "hard_cutoff_rule": "strictly before cutoff; equality is rejected",
        },
        "production_slots": slots,
        "resolution": [
            "Do not change production schedules.",
            "Use only an original frozen Model B archive with frozenAt < cutoff; pre-window Tuesday archive is preferred.",
            "Capture fresh nflverse cache, pre-cutoff archived weather, and source snapshots inside the window.",
            "The prospective 11:00 ET freeze equals the cutoff and is rejected; it cannot resolve the pilot deadline.",
            "If no original Model B archive exists by the latest recommended lock time, record Week 16 missing without backfill.",
            "Lock by the latest recommended checkpoint and obtain the independent reviewer commit plus server-timestamped commit comment before cutoff.",
        ],
        "forbidden": [
            "Production schedule edits",
            "Deadline extension",
            "Backfilling a missed week",
            "Substituting a newly computed Model B card",
        ],
    }


def assess_archive(frozen_at: Optional[str], now: datetime,
                   cutoff: Optional[datetime] = None) -> Dict[str, Any]:
    """Classify a candidate Model B archive timestamp against cutoff."""
    if cutoff is None:
        _, cutoff = pilot_window(16)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if frozen_at is None:
        return {"eligible": False, "reason": "original frozen Model B archive is missing"}
    frozen = parse_utc(frozen_at)
    if frozen >= cutoff:
        return {"eligible": False, "reason": "frozenAt is at or after cutoff"}
    if frozen > now:
        return {"eligible": False, "reason": "frozenAt is in the future"}
    return {"eligible": True, "reason": "original archive is strictly before cutoff; adapter checks still apply"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week", type=int, default=16)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    plan = build_plan(args.week)
    text = json.dumps(plan, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
