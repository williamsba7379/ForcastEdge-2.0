#!/usr/bin/env python3
"""Replay the unchanged B-FO Select 2.4 rule over the 60 published disagreements.

Research only. NO BET. This script reads published Research 2.1/2.3 rows, invokes
research/bfo-select-2.4/select.mjs unchanged through select_bridge.mjs, and
checks the per-season and total results against validation.json and the 894
game baseline totals.
"""
from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(SCRIPT_PATH.parent))

import run_wednesday_bfo  # noqa: E402

SELECT_2_4_PATH = REPO_ROOT / "research" / "bfo-select-2.4" / "select.mjs"
VALIDATION_PATH = REPO_ROOT / "research" / "bfo-select-2.4" / "validation.json"
DISAGREEMENT_FILES = [
    REPO_ROOT / "research" / "causal-factor-attribution-2.3" / "rows" / "disagreements_factor_contributions_part01.csv",
    REPO_ROOT / "research" / "causal-factor-attribution-2.3" / "rows" / "disagreements_factor_contributions_part02.csv",
]
SELECTIVE_ROW_GLOB = str(
    REPO_ROOT / "research" / "selective-cohort-2.1" / "rows" / "wednesday_1100et" / "selective_rows_*.csv"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_csv_rows(paths: Sequence[Path]) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for path in paths:
        with path.open(newline="", encoding="utf-8") as handle:
            rows.extend(list(csv.DictReader(handle)))
    return rows


def replay() -> Dict[str, Any]:
    validation = json.loads(VALIDATION_PATH.read_text(encoding="utf-8"))
    disagreement_rows = load_csv_rows(DISAGREEMENT_FILES)
    selective_rows = load_csv_rows(sorted(Path(p) for p in glob.glob(SELECTIVE_ROW_GLOB)))
    if len(disagreement_rows) != 60:
        raise RuntimeError(f"expected 60 disagreement rows, got {len(disagreement_rows)}")
    if len(selective_rows) != 894:
        raise RuntimeError(f"expected 894 graded baseline rows, got {len(selective_rows)}")

    baseline_by_season: Dict[int, int] = {}
    graded_by_season: Dict[int, int] = {}
    for row in selective_rows:
        season = int(row["season"])
        graded_by_season[season] = graded_by_season.get(season, 0) + 1
        baseline_by_season[season] = baseline_by_season.get(season, 0) + int(row["b_winner"] == row["actual_winner"])

    results = run_wednesday_bfo.run_select_2_4_rows(disagreement_rows)
    blocked = [row["game_id"] for row, res in zip(disagreement_rows, results) if res.get("status") != "RESEARCH_ONLY"]
    overrides = 0
    beneficial_by_season: Dict[int, int] = {}
    harmful_by_season: Dict[int, int] = {}
    for row, res in zip(disagreement_rows, results):
        if res.get("status") != "RESEARCH_ONLY":
            continue
        season = int(row["season"])
        selected = bool(res.get("override"))
        if not selected:
            continue
        overrides += 1
        expected_winner = row["b_fo_pick"] if selected else row["b_pick"]
        if res.get("winner") != expected_winner:
            raise RuntimeError(f"{row['game_id']}: selector winner mismatch")
        if res.get("winner") == row["actual_winner"]:
            beneficial_by_season[season] = beneficial_by_season.get(season, 0) + 1
        else:
            harmful_by_season[season] = harmful_by_season.get(season, 0) + 1

    seasons = sorted(graded_by_season)
    stats = []
    total_baseline = total_rule = 0
    for season in seasons:
        g = beneficial_by_season.get(season, 0)
        h = harmful_by_season.get(season, 0)
        baseline_correct = baseline_by_season[season]
        rule_correct = baseline_correct + g - h
        total_baseline += baseline_correct
        total_rule += rule_correct
        stats.append({
            "y": season,
            "graded": graded_by_season[season],
            "baseline_correct": baseline_correct,
            "g_beneficial_selected": g,
            "h_harmful_selected": h,
            "correct": rule_correct,
        })

    validation_stats = [
        {
            "y": int(item["y"]),
            "g_beneficial_selected": int(item["g"]),
            "h_harmful_selected": int(item["h"]),
            "correct": int(item["correct"]),
        }
        for item in validation.get("stats", [])
    ]
    replay_stats = [
        {
            "y": item["y"],
            "g_beneficial_selected": item["g_beneficial_selected"],
            "h_harmful_selected": item["h_harmful_selected"],
            "correct": item["correct"],
        }
        for item in stats
    ]
    checks = {
        "select_rule_uncompressed_source_present": SELECT_2_4_PATH.exists(),
        "select_rule_sha256_matches_frozen_rule": sha256_file(SELECT_2_4_PATH) == "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394",
        "disagreement_rows_replayed": len(disagreement_rows) == 60,
        "blocked_rows_0": len(blocked) == 0,
        "overrides_selected_40": overrides == 40,
        "validation_stats_match": replay_stats == validation_stats,
        "validation_blocked_0": int(validation.get("blocked", -1)) == 0,
        "graded_894": len(selective_rows) == 894,
        "baseline_568": total_baseline == 568,
        "total_578": total_rule == 578,
        "validation_total_578": int(validation.get("total", -1)) == 578 and total_rule == int(validation.get("total", -1)),
        "delta_10": total_rule - total_baseline == 10,
    }
    return {
        "analysis": "Research 2.6 exact B-FO Select 2.4 rule replay",
        "research_only": True,
        "wager": "NO BET",
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "rule_ref": validation.get("ref"),
        "select_rule_path": "research/bfo-select-2.4/select.mjs",
        "select_rule_sha256": sha256_file(SELECT_2_4_PATH),
        "disagreements": len(disagreement_rows),
        "blocked": len(blocked),
        "blocked_game_ids": blocked,
        "overrides_selected": overrides,
        "graded": len(selective_rows),
        "baseline_correct": total_baseline,
        "rule_correct": total_rule,
        "delta_correct": total_rule - total_baseline,
        "by_season": stats,
        "validation_stats": validation_stats,
        "checks": checks,
        "all_checks_passed": all(checks.values()),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    result = replay()
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["all_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
