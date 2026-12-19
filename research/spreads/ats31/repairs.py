"""Data-quality repairs for ATS 3.1, kept separate from locked benchmarks.

The committed inputs.csv, monday.csv and pregame.csv are never modified here.
Functions produce corrected tables and diagnostics only:

- correct_rest: rebuild rest from actual scheduled game dates.
- repair_qb: repair listed-QB continuity using Monday/Wednesday snapshots.
- evidence_status: list which historical signals have verified timestamp proof.
- run: print the repair summary (and optionally write CSVs/JSON with --out).

No official game-day inactive list, starting-QB announcement, verified
team-week disruption/OL archive, or archived weather forecast is invented.
"""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent


def read_rows(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def read_dict(path, key):
    rows = read_rows(path)
    d = {r[key]: r for r in rows}
    if len(d) != len(rows):
        raise ValueError("duplicate")
    return d


def week_groups(inputs):
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    return weeks


def correct_rest(inputs):
    """Compute rest as calendar days since each team's previous scheduled game.

    Week 1 uses 7 days, matching the nflverse schedule convention. Every later
    week uses the input schedule's actual dates, not stale upstream snapshots.
    """
    weeks = week_groups(inputs)
    last = {}
    rows = []
    changed_sides = 0
    for week in sorted(weeks):
        w = int(week[5:7])
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            new = {}
            for side, team in (("home", h), ("away", a)):
                if w == 1:
                    new[side] = 7
                else:
                    if team not in last:
                        raise ValueError("no prior scheduled game for " + team + " in " + week)
                    new[side] = (d - last[team]).days
            old = {"home": int(r["hr"]), "away": int(r["ar"])}
            if old != new:
                rows.append(dict(game=g, season=week[:4], week=week,
                                 old_hr=old["home"], old_ar=old["away"],
                                 new_hr=new["home"], new_ar=new["away"]))
                changed_sides += sum(old[s] != new[s] for s in ("home", "away"))
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            last[h] = d
            last[a] = d
    changed_games = len({r["game"] for r in rows})
    return rows, dict(
        changed_games=changed_games, changed_team_game_pairs=changed_sides,
        changed_weeks=sorted({r["week"] for r in rows}),
        rule="calendar days since prior scheduled game; Week 1 = 7",
    )


def repair_qb(inputs, monday):
    """Repair listed-QB continuity with pre-freeze snapshots only.

    - effective ID = Wednesday late ID if present, else Monday ID if present.
    - continuity "changed" uses the last non-missing listed ID, so a whole-week
      missing snapshot does not erase the prior listed QB.
    - missingness remains explicit; no unavailable official starter is invented.
    """
    weeks = week_groups(inputs)
    last_known = {}
    last_immediate = {}
    rows = []
    summary = dict(
        team_slots=0, late_missing_slots=0, monday_missing_slots=0,
        both_snapshots_missing_slots=0, both_missing_games=set(),
        monday_late_both_present_differ_slots=0, monday_late_differ_games=set(),
        fallback_from_monday_slots=0, still_missing_slots=0,
        prior_blank_current_present_slots=0, continuity_changed_slots=0,
    )
    for week in sorted(weeks):
        for g in sorted(weeks[week]):
            r, m = inputs[g], monday[g]
            _, _, a, h = g.split("_")
            for side, team, k in (("home", h, "hq"), ("away", a, "aq")):
                summary["team_slots"] += 1
                late, mon = r[k], m[k]
                if not late:
                    summary["late_missing_slots"] += 1
                if not mon:
                    summary["monday_missing_slots"] += 1
                if not late and not mon:
                    summary["both_snapshots_missing_slots"] += 1
                    summary["both_missing_games"].add(g)
                if late and mon and late != mon:
                    summary["monday_late_both_present_differ_slots"] += 1
                    summary["monday_late_differ_games"].add(g)
                if not late and mon:
                    summary["fallback_from_monday_slots"] += 1
                effective = late or mon or ""
                if not effective:
                    summary["still_missing_slots"] += 1
                prev_imm = last_immediate.get(team, "")
                known = last_known.get(team, "")
                if team in last_immediate and not prev_imm and effective:
                    summary["prior_blank_current_present_slots"] += 1
                old_changed = int(bool(late) and bool(prev_imm) and late != prev_imm)
                new_changed = int(bool(effective) and bool(known) and effective != known)
                if old_changed != new_changed:
                    summary["continuity_changed_slots"] += 1
                    rows.append(dict(game=g, team=team, side=side,
                                     late_qb=late, monday_qb=mon, effective_qb=effective,
                                     previous_immediate_qb=prev_imm, last_known_qb=known,
                                     old_changed=old_changed, repaired_changed=new_changed))
                last_immediate[team] = effective
                if effective:
                    last_known[team] = effective
    summary["both_missing_games"] = len(summary["both_missing_games"])
    summary["monday_late_differ_games"] = len(summary["monday_late_differ_games"])
    return rows, summary


def evidence_status():
    """Verified and unavailable historical evidence domains as of this audit."""
    return {
        "verified": {
            "schedule_and_rest": "Committed pregame schedule dates in inputs.csv; rest derivable from prior scheduled games; no results used.",
            "listed_qb_snapshots": "Monday and Wednesday nflverse/nfldata commits in manifest.csv, selected before Wednesday 11:00 ET.",
            "consensus_odds_snapshots": "Commits in ats3/sources.csv and ats31/manifest.csv; archive times only, not book-executable quotes.",
            "final_scores_and_consensus_close": "Pinned 51cb580ea7888f020599b8ff0b3d197c524e7e7d, grading and closing-proxy analysis only.",
        },
        "unavailable_or_unverified": {
            "defensive_disruption": "No timestamp-verified pre-freeze team-week pressure/sack/hit archive for 2023-2026. Prior nflverse team-stat releases were regenerated after study weeks; prior research supplied assumed completion times.",
            "offensive_line_availability": "No official pre-freeze game-day inactive/starting-OL archive; prior OL research had only outside-freeze snapshots and no historical proof.",
            "offensive_line_performance": "No pre-freeze verified OL grading/blocking archive for 2023-2026.",
            "qb_official_availability": "Listed QB IDs are not official injury status or confirmed starters. No structured historical game-day inactive archive with publication proof.",
            "historical_weather": "No archived forecast with verified dissemination before the freeze. Open-Meteo leads do not prove publication before cutoff; realized observations are postgame.",
            "true_market_open_close": "No verified free timestamped multi-book opening/closing archive for 2023-2026. Monday, Wednesday and near-kick snapshots are proxies; final nflverse close has no book or timestamp.",
        },
        "fixed_team_list_pilots": "Legacy RUSH/PASS/RUN lists in locked models.py reproduce the locked benchmark only. The repaired pipeline uses evidence.verified_signal and fails closed when no verified file exists.",
    }


def evaluate_repairs(inputs, monday):
    rest_rows, rest_summary = correct_rest(inputs)
    qb_rows, qb_summary = repair_qb(inputs, monday)
    # Diagnostic comparison against final listed QB IDs, only for auditing.
    try:
        import subprocess
        import io
        final_text = subprocess.check_output(
            ["git", "-C", str(ROOT.parents[3] / "nfldata"), "show",
             "51cb580ea7888f020599b8ff0b3d197c524e7e7d:data/games.csv"], text=True)
        final = {r["game_id"]: r for r in csv.DictReader(io.StringIO(final_text))}
        late_diff = sum(
            1 for g, r in inputs.items() for k, side in (("hq", "home"), ("aq", "away"))
            if r[k] and final[g][side + "_qb_id"] and r[k] != final[g][side + "_qb_id"])
        mon_diff = sum(
            1 for g, m in monday.items() for k, side in (("hq", "home"), ("aq", "away"))
            if m[k] and final[g][side + "_qb_id"] and m[k] != final[g][side + "_qb_id"])
        qb_summary["late_present_differs_final_slots"] = late_diff
        qb_summary["monday_present_differs_final_slots"] = mon_diff
    except Exception:
        pass
    return dict(corrected_rest=rest_summary, repaired_qb=qb_summary,
                rest_rows=rest_rows, qb_rows=qb_rows,
                evidence=evidence_status())


def run(out=None):
    inputs = read_dict(ROOT.parent / "ats3/inputs.csv", "game")
    monday = read_dict(ROOT / "monday.csv", "game")
    result = evaluate_repairs(inputs, monday)
    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        fields = ["game", "season", "week", "old_hr", "old_ar", "new_hr", "new_ar"]
        with (out / "rest_repairs.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fields, lineterminator="\n")
            w.writeheader()
            w.writerows(result["rest_rows"])
        fields2 = ["game", "team", "side", "late_qb", "monday_qb", "effective_qb",
                   "previous_immediate_qb", "last_known_qb", "old_changed", "repaired_changed"]
        with (out / "qb_repairs.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fields2, lineterminator="\n")
            w.writeheader()
            w.writerows(result["qb_rows"])
        payload = {k: v for k, v in result.items() if k not in ("rest_rows", "qb_rows")}
        (out / "repair_summary.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("rest_rows", "qb_rows")}, indent=2, sort_keys=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="ATS 3.1 data-quality repairs")
    p.add_argument("--out", help="write repair rows and summary JSON here")
    a = p.parse_args()
    run(a.out)
