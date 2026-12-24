"""Historical late-season defensive-pressure reversal: research observation only.

This observation is descriptive only. It is NOT used for model training,
feature selection, calibration, thresholds, capture rules or betting. ATS 3.9.1
keeps NO BET and does not change any frozen Week 16 or 2027 protocol.
"""
import argparse
import csv
import json
import statistics
from collections import Counter
from pathlib import Path

from .protocol import OBSERVATION_VERSION, STATUS_NO_BET


def build_pressure_reversal_observation(matched_csv_path, command=None):
    with Path(matched_csv_path).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["_week"] = int(r["week"])
        r["_abs"] = float(r["abs_pressure"])
        r["_unique"] = r.get("unique_trenches_win") == "1"

    def mean_for(group, field):
        vals = [float(r[field]) for r in group]
        return statistics.fmean(vals) if vals else None

    def diff(group):
        uniq = [r for r in group if r["_unique"]]
        other = [r for r in group if not r["_unique"]]
        mu, mo = mean_for(uniq, "abs_pressure"), mean_for(other, "abs_pressure")
        return {
            "unique_trenches_win_games": len(uniq),
            "other_games": len(other),
            "unique_trenches_win_mean_abs_pressure": mu,
            "other_mean_abs_pressure": mo,
            "mean_abs_pressure_difference_unique_minus_other": (mu - mo) if mu is not None and mo is not None else None,
        }

    overall = diff(rows)
    weeks_1_16 = diff([r for r in rows if r["_week"] not in (17, 18)])
    weeks_17_18 = diff([r for r in rows if r["_week"] in (17, 18)])
    by_week = {}
    for w in sorted({r["_week"] for r in rows}):
        group = [r for r in rows if r["_week"] == w]
        d = diff(group)
        d["games"] = len(group)
        by_week[str(w)] = d
    doc = {
        "version": OBSERVATION_VERSION,
        "status": STATUS_NO_BET,
        "research_observation_only": True,
        "used_for_model_training": False,
        "used_for_threshold_change": False,
        "used_for_feature_selection": False,
        "used_for_betting": False,
        "source_matched_csv": str(matched_csv_path),
        "source_rows": len(rows),
        "seasons": sorted({int(r["season"]) for r in rows}),
        "weeks_present": sorted({r["_week"] for r in rows}),
        "windows": {
            "all_matched_games": {"games": len(rows), **overall},
            "weeks_1_16": {"games": sum(1 for r in rows if r["_week"] not in (17, 18)), **weeks_1_16},
            "weeks_17_18_late_season": {"games": sum(1 for r in rows if r["_week"] in (17, 18)), **weeks_17_18},
        },
        "by_week": by_week,
        "interpretation": (
            "Historical descriptive reversal only: among matched games, the mean "
            "absolute defensive-pressure feature for games where Trenches was the "
            "unique winning model is lower in Weeks 17-18 than for other matched "
            "games, while across all 732 matched games it is higher. This small "
            "matched-sample pattern is preserved as an observation only and must "
            "not be used to train, retune, select features, change thresholds or "
            "place bets."
        ),
        "warning": "Research observation only. Not evidence of a tradeable edge. NO BET.",
    }
    if command is not None:
        doc["command"] = list(command)
    return doc


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 pressure reversal observation (NO BET)")
    p.add_argument("--matched", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    try:
        doc = build_pressure_reversal_observation(
            a.matched, command=["python", "-m", "ats39.observations"] + list(argv or []))
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "WRITTEN", "research_observation_only": True,
        "weeks_17_18_difference": doc["windows"]["weeks_17_18_late_season"]["mean_abs_pressure_difference_unique_minus_other"],
        "all_games_difference": doc["windows"]["all_matched_games"]["mean_abs_pressure_difference_unique_minus_other"],
        "out": a.out, "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
