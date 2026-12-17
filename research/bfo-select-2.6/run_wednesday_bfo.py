#!/usr/bin/env python3
"""Research 2.6 runnable entry point for the calibrated Wednesday B-FO engine.

Research only. NO BET. No production, official Model B, KILLA B, frozen-pick,
or NO BET state is read or written.

This entry point:
1. verifies the pinned calibrated B-FO engine and calibration artifact;
2. runs the exact calibrated Wednesday 11:00 America/New_York prediction
   interface on one pregame snapshot or a document with a games list;
3. converts each engine result to the exact input row expected by the
   unchanged Research 2.4 selector; and
4. invokes research/bfo-select-2.4/select.mjs directly through
   select_bridge.mjs, preserving the exact B-FO Select 2.4 rule.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
SCRIPT_DIR = SCRIPT_PATH.parent
REPO_ROOT = SCRIPT_PATH.parents[2]
for rel in (
    "scripts",
    "research/independent-audit",
    "research/selective-cohort-2.1",
    "research/causal-factor-attribution-2.3",
    "research/bfo-engine-1.0",
):
    sys.path.insert(0, str(REPO_ROOT / rel))

import audit_spec  # noqa: E402
import live_predict  # noqa: E402

ENTRYPOINT_VERSION = "ForecastEdge Research 2.6 calibrated Wednesday B-FO entry point 1.0"
CALIBRATION_PATH = REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json"
SELECT_2_4_PATH = REPO_ROOT / "research" / "bfo-select-2.4" / "select.mjs"
SELECT_BRIDGE_PATH = SCRIPT_DIR / "select_bridge.mjs"
FACTOR_STATE_CODES = {
    "nonzero": "NZ",
    "verified_zero": "VZ",
    "missing_fail_closed": "MZ",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_calibration() -> Dict[str, Any]:
    """Load and verify the pinned calibration artifact without changing it."""
    artifact = audit_spec.load_calibration(CALIBRATION_PATH)
    canonical = audit_spec.canonical_calibration_hash(artifact)
    pinned = audit_spec.CALIBRATION_PIN_SHA256
    if canonical != pinned:
        raise RuntimeError(f"calibration canonical hash mismatch: {canonical} != {pinned}")
    if artifact.get("calibration_sha256") != pinned:
        raise RuntimeError("calibration artifact calibration_sha256 does not match pin")
    if artifact.get("outcome_data_used_for_calibration") is not False:
        raise RuntimeError("calibration artifact must not use outcome data")
    if int(artifact.get("fit_rows") or 0) != 0:
        raise RuntimeError("calibration artifact fit_rows must be 0")
    return {
        "calibration_id": artifact.get("calibration_id"),
        "pin_sha256": pinned,
        "canonical_hash": canonical,
        "verified": True,
        "fit_rows": artifact.get("fit_rows"),
        "outcome_data_used_for_calibration": artifact.get("outcome_data_used_for_calibration"),
        "calibration_file": "research/independent-audit/provenance/calibration.json",
        "calibration_file_sha256": sha256_file(CALIBRATION_PATH),
    }


def select_2_4_metadata() -> Dict[str, Any]:
    if not SELECT_2_4_PATH.exists():
        raise RuntimeError(f"missing exact Select 2.4 rule: {SELECT_2_4_PATH}")
    if not SELECT_BRIDGE_PATH.exists():
        raise RuntimeError(f"missing Select 2.4 bridge: {SELECT_BRIDGE_PATH}")
    return {
        "path": "research/bfo-select-2.4/select.mjs",
        "sha256": sha256_file(SELECT_2_4_PATH),
        "preserved_unchanged": True,
        "invoked_through": "research/bfo-select-2.6/select_bridge.mjs",
        "bridge_sha256": sha256_file(SELECT_BRIDGE_PATH),
    }


def to_select_2_4_row(record: Dict[str, Any]) -> Dict[str, Any]:
    """Map a live interface record to the exact Research 2.4 selector input row."""
    if record.get("status") != "RESEARCH_ONLY":
        raise ValueError(f"cannot map non-predicted engine record: {record.get('game_id')}")
    ev = record.get("evidence_timestamps") or {}
    adj = record.get("adjustments") or {}
    first_order = adj.get("first_order") or {}
    states = record.get("factor_evidence_states") or {}
    factor_order = [name for name, *_ in live_predict.r23.FACTOR_CATALOG]
    try:
        factor_states = "|".join(FACTOR_STATE_CODES[states[name]["state"]] for name in factor_order)
    except KeyError as exc:
        raise ValueError(f"missing factor evidence state for {record.get('game_id')}: {exc}") from exc
    return {
        "game_id": record.get("game_id"),
        "home": record["home"],
        "away": record["away"],
        "kickoff": record["kickoff_utc"],
        "wednesday_freeze": record["freeze_utc"],
        "b_pick": record["picks"]["model_b"],
        "b_fo_pick": record["picks"]["b_fo"],
        "b_margin": record["signed_margins"]["model_b"],
        "b_fo_margin": record["signed_margins"]["b_fo"],
        "matchup": first_order["matchup"],
        "rest": first_order["rest"],
        "factor_states": factor_states,
        "history_evidence_ts": ev.get("latest_prior_available_at_utc") or "",
        "weather_evidence_ts": ev.get("weather_available_at_utc") or "",
        "injury_evidence_ts": ev.get("max_injury_available_at_utc") or "",
        "all_evidence_before_freeze": "true" if ev.get("all_evidence_before_cutoff") is True else "false",
    }


def run_select_2_4_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Invoke the exact Select 2.4 rule file through Node without changing it."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js >= 18 is required to execute the exact Select 2.4 rule")
    proc = subprocess.run(
        [node, str(SELECT_BRIDGE_PATH)],
        input=json.dumps(list(rows)),
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT),
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Select 2.4 bridge failed with exit {proc.returncode}: {proc.stderr.strip()}"
        )
    try:
        results = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Select 2.4 bridge returned invalid JSON: {exc}") from exc
    if not isinstance(results, list) or len(results) != len(rows):
        raise RuntimeError("Select 2.4 bridge result length mismatch")
    return results


def run_document(document: Any, cutoff_mode: str = "wednesday_1100_et") -> Dict[str, Any]:
    """Run the calibrated engine and the exact Select 2.4 rule on a snapshot document."""
    calibration = verify_calibration()
    selector_meta = select_2_4_metadata()
    engine_result = live_predict.predict_document(document, cutoff_mode)

    games: List[Dict[str, Any]] = []
    select_rows: List[Dict[str, Any]] = []
    pending: List[int] = []
    for index, record in enumerate(engine_result["games"]):
        if record.get("status") == "RESEARCH_ONLY":
            select_rows.append(to_select_2_4_row(record))
            pending.append(index)
    selector_results = run_select_2_4_rows(select_rows) if select_rows else []
    selector_by_index = {index: result for index, result in zip(pending, selector_results)}

    for index, record in enumerate(engine_result["games"]):
        if index in selector_by_index:
            selection = selector_by_index[index]
            preview = record.get("research_selector") or {}
            preview_pick = preview.get("pick")
            preview_uses_b_fo = bool(preview.get("uses_b_fo"))
            if selection.get("status") == "RESEARCH_ONLY":
                if selection.get("winner") != preview_pick:
                    raise RuntimeError(
                        f"{record.get('game_id')}: Select 2.4 winner {selection.get('winner')} "
                        f"does not match pinned Matchup & Rest Guard preview {preview_pick}"
                    )
                if bool(selection.get("override")) != preview_uses_b_fo:
                    raise RuntimeError(
                        f"{record.get('game_id')}: Select 2.4 override flag does not match preview"
                    )
            agreement = bool(
                selection.get("status") == "RESEARCH_ONLY"
                and selection.get("winner") == preview_pick
                and bool(selection.get("override")) == preview_uses_b_fo
            )
        else:
            selection = {
                "status": "BLOCKED",
                "winner": None,
                "reason": f"engine status {record.get('status')}",
                "bet": "NO BET",
            }
            agreement = True  # both fail closed; no winner invented
        entry = dict(record)
        entry["select_2_4"] = selection
        entry["selected_status"] = selection.get("status")
        entry["selected_winner"] = selection.get("winner")
        entry["select_2_4_agrees_with_engine_preview"] = agreement
        games.append(entry)

    return {
        "entry_point": "research/bfo-select-2.6/run_wednesday_bfo.py",
        "version": ENTRYPOINT_VERSION,
        "analysis": "ForecastEdge Research 2.6 calibrated Wednesday B-FO executable",
        "research_only": True,
        "wager": "NO BET",
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cutoff_mode": cutoff_mode,
        "engine_interface": engine_result.get("interface"),
        "engine_status": engine_result.get("status"),
        "calibration": calibration,
        "select_2_4": selector_meta,
        "count": len(games),
        "selected_count": sum(1 for g in games if g["selected_status"] == "RESEARCH_ONLY"),
        "blocked_count": sum(1 for g in games if g["selected_status"] == "BLOCKED"),
        "games": games,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", type=Path, required=True,
                        help="JSON file with one snapshot, a list, or an object with a games list")
    parser.add_argument("--cutoff-mode", choices=live_predict.CUTOFF_MODES,
                        default="wednesday_1100_et")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON path")
    args = parser.parse_args(argv)

    document = json.loads(args.snapshots.read_text(encoding="utf-8"))
    result = run_document(document, args.cutoff_mode)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(json.dumps({
            "out": str(args.out),
            "count": result["count"],
            "selected_count": result["selected_count"],
            "blocked_count": result["blocked_count"],
            "status": "RESEARCH_ONLY",
            "wager": "NO BET",
            "calibration_pin_sha256": result["calibration"]["pin_sha256"],
            "select_2_4_sha256": result["select_2_4"]["sha256"],
            "games": [
                {
                    "game_id": g["game_id"],
                    "selected_status": g["selected_status"],
                    "selected_winner": g["selected_winner"],
                    "select_2_4_reason": g["select_2_4"].get("reason"),
                }
                for g in result["games"]
            ],
        }, indent=2, sort_keys=True))
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
