#!/usr/bin/env python3
"""Freeze and grade A/B/C/C-QB on identical games. Never revise frozen picks.

Honest labels: A and B are two weightings of one baseline rule. C is the
Model C draft rule (identical to A when no verified adjustment applies) and
C-QB is a variant of C with sourced experimental QB adjustments.
"""
import argparse
import copy
import datetime as dt
import json
import pathlib
from model_c_engine import extract_history, team_form
from nfl_model_evidence import diff_ci, exact_mcnemar, wilson

DATA = pathlib.Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "four-model-head-to-head"

MODEL_INDEPENDENCE = {
    "A": {"role": "independent_rule", "rule": "30% recent scoring differential"},
    "B": {"role": "independent_rule", "rule": "season-only scoring differential (0% recent)"},
    "C": {"role": "variant", "variantOf": "A",
          "rule": "Model C automated draft: same 70/30 differential as A plus explicit verified adjustments; equals A when no adjustment applies"},
    "C-QB": {"role": "variant", "variantOf": "C",
             "rule": "Model C plus sourced experimental QB adjustment; equals C when no sourced adjustment applies"},
}


def stamp(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def freeze(draft, shadow, history, now):
    if (draft["season"], draft["week"]) != (shadow["season"], shadow["week"]):
        raise ValueError("Week mismatch")
    if shadow.get("status") != "EXPERIMENTAL_SHADOW_ONLY":
        raise ValueError("Shadow not experimental")
    if stamp(draft["generatedAt"]) > now or stamp(shadow["generatedAt"]) > now:
        raise ValueError("Draft timestamps in future")
    original = {str(g["id"]): g for g in draft["games"]}
    adjusted = {str(g["id"]): g for g in shadow["games"]}
    if len(original) != len(adjusted) or original.keys() != adjusted.keys():
        raise ValueError("Models must cover identical games")
    rows = []
    for key, g in original.items():
        s = adjusted[key]
        kickoff = stamp(g["date"])
        if not (now < kickoff and stamp(draft["generatedAt"]) < kickoff and stamp(shadow["generatedAt"]) < kickoff):
            raise ValueError("All four predictions must exist before kickoff: " + key)
        if s["originalPick"] != g["pick"] or s["originalHomeEdgePoints"] != g["homeEdgePoints"]:
            raise ValueError("Model C baseline differs: " + key)
        if any(a.get("status") == "EXPERIMENTAL_APPLIED" and not a.get("sources") for a in s["qbAdjustments"].values()):
            raise ValueError("Unsourced QB adjustment")
        season = draft["season"]
        older = extract_history(history, min(now, kickoff), season)

        def diffs(team):
            return [(h - a if home == team else a - h) for _, away, home, a, h in older if team in (away, home)]

        h = diffs(g["home"])
        a = diffs(g["away"])

        def pick(recent_weight):
            if min(len(h), len(a)) < 2:
                return g["home"], "fallback_home_insufficient_history"
            hs = (1 - recent_weight) * sum(h) / len(h) + recent_weight * sum(h[-3:]) / min(3, len(h))
            aw = (1 - recent_weight) * sum(a) / len(a) + recent_weight * sum(a[-3:]) / min(3, len(a))
            return (g["home"] if hs - aw + 1.5 >= 0 else g["away"]), "differential_plus_home_advantage"

        a_pick, a_method = pick(.3)
        b_pick, b_method = pick(0)
        c_pick = g["pick"]
        qb_pick = s["experimentalPick"]
        picks = {"A": a_pick, "B": b_pick, "C": c_pick, "C-QB": qb_pick}
        methods = {"A": a_method, "B": b_method,
                   "C": "model_c_draft" + ("_verified_adjustment" if g.get("verifiedAdjustments") else "_no_adjustment"),
                   "C-QB": "model_c_qb_shadow" + ("_qb_adjustment" if s.get("qbHomeEdgeAdjustment") else "_no_adjustment")}
        same_as = {}
        for model in ("A", "B", "C", "C-QB"):
            others = [other for other in ("A", "B", "C", "C-QB") if other != model and picks[other] == picks[model]]
            if others:
                same_as[model] = others
        if any(p not in (g["home"], g["away"]) for p in picks.values()):
            raise ValueError("Invalid pick")
        rows.append({"id": key, "date": g["date"], "home": g["home"], "away": g["away"],
                     "picks": picks, "pickMethod": methods,
                     "fallbackHome": {"A": a_method.startswith("fallback"), "B": b_method.startswith("fallback")},
                     "samePickAs": same_as,
                     "qbHomeEdgeAdjustment": s["qbHomeEdgeAdjustment"],
                     "qbAdjustments": s["qbAdjustments"], "winner": None, "correct": None})
    return {"season": draft["season"], "week": draft["week"], "status": "FROZEN_PREKICKOFF",
            "frozenAt": now.isoformat(), "modelCGeneratedAt": draft["generatedAt"],
            "modelCQBGeneratedAt": shadow["generatedAt"],
            "models": {m: MODEL_INDEPENDENCE[m]["rule"] for m in ("A", "B", "C", "C-QB")},
            "modelIndependence": copy.deepcopy(MODEL_INDEPENDENCE),
            "independentRuleCount": 2,
            "modelsAreIndependent": False,
            "warning": ("Winner-only experimental head-to-head; C and C-QB are variants of the same baseline rule. "
                        "Two independent rules (A/B), not four independent models. C/C-QB review-only, no calibrated bets."),
            "games": rows}


def _paired_stats(frozen):
    graded = [r for r in frozen["games"] if r.get("correct")]
    n = len(graded)
    out = {"graded": n}
    if not n:
        return out
    wins = {m: sum(1 for r in graded if r["correct"].get(m)) for m in ("A", "B", "C", "C-QB")}
    for m in ("A", "B", "C", "C-QB"):
        out[m] = {"wins": wins[m], "accuracy": round(wins[m] / n, 4),
                  "accuracyPct": round(100 * wins[m] / n, 2),
                  "ci95": wilson(wins[m], n - wins[m])}
    both_correct = sum(1 for r in graded if r["correct"].get("A") and r["correct"].get("B"))
    both_wrong = sum(1 for r in graded if not r["correct"].get("A") and not r["correct"].get("B"))
    only_a = wins["A"] - both_correct
    only_b = wins["B"] - both_correct
    out["A_vs_B"] = {
        "agreementGames": both_correct + both_wrong,
        "agreementPct": round(100 * (both_correct + both_wrong) / n, 2),
        "A_only_correct": only_a, "B_only_correct": only_b,
        "differencePct": round(100 * (wins["A"] - wins["B"]) / n, 2),
        "differenceCi95Pct": diff_ci(wins["A"], wins["B"], both_correct, both_wrong, n),
        "mcnemarExactTwoSidedP": round(exact_mcnemar(only_a, only_b), 4),
        "statisticallySignificantAt05": exact_mcnemar(only_a, only_b) < 0.05,
    }
    fallback_rows = [r for r in graded if r.get("fallbackHome", {}).get("A")]
    out["earlySeasonFallback"] = {
        "games": len(fallback_rows),
        "note": "Weeks with fewer than two prior games use home team and are marked fallbackHome.",
        "A_accuracyExcludingFallback": round(
            sum(1 for r in graded if r.get("fallbackHome", {}).get("A") is False and r["correct"].get("A"))
            / max(1, n - len(fallback_rows)), 4) if n > len(fallback_rows) else None,
    }
    out["verifiedDistinctPicks"] = sum(1 for r in frozen["games"] if len(set(r["picks"].values())) > 1)
    return out


def grade(frozen, history):
    lookup = {str(g.get("id")): g for g in (history.get("games", []) if isinstance(history, dict) else history)}
    for row in frozen["games"]:
        if row.get("winner") is not None:
            continue
        game = lookup.get(row["id"])
        if not game:
            continue
        # Historical results may omit status but include a verified final winner.
        status = str(game.get("status", "")).strip().upper()
        final_flag = game.get("isFinal") is True or status in ("FINAL", "STATUS_FINAL", "COMPLETED")
        verified_winner = game.get("winner") in (row["home"], row["away"])
        if not (final_flag or (not status and verified_winner)):
            continue
        try:
            home = float(game.get("scoreHome", game.get("homeScore")))
            away = float(game.get("scoreAway", game.get("awayScore")))
        except (TypeError, ValueError):
            continue
        if home == away:
            continue
        winner = row["home"] if home > away else row["away"]
        if verified_winner and game["winner"] != winner:
            continue
        if game.get("home") != row["home"] or game.get("away") != row["away"]:
            continue
        row["winner"] = winner
        row["correct"] = {m: (p == winner) for m, p in row["picks"].items()}
    summary = {}
    for m in ("A", "B", "C", "C-QB"):
        results = [r["correct"][m] for r in frozen["games"] if r.get("correct") is not None]
        wins = sum(results)
        summary[m] = {"wins": wins, "losses": len(results) - wins,
                      "pending": len(frozen["games"]) - len(results),
                      "accuracyPct": round(100 * wins / len(results), 2) if results else None}
    frozen["summary"] = summary
    frozen["statistics"] = _paired_stats(frozen)
    frozen["status"] = "GRADED" if all(r["winner"] for r in frozen["games"]) else "PARTIALLY_GRADED" if any(r["winner"] for r in frozen["games"]) else "FROZEN_PREKICKOFF"
    return frozen


def load_history(refresh_enabled):
    history = json.loads((DATA / "nfl-historical-results.json").read_text())
    note = {"refreshed": False}
    if refresh_enabled:
        try:
            from nfl_archive_grades import refresh
            from nfl_review_current_schedule import fetch_board
            history = refresh(history, fetch_board)
            note = {"refreshed": True, "games": len(history["games"])}
        except Exception as exc:  # keep grading with committed history when ESPN is unreachable
            note = {"refreshed": False, "error": f"{type(exc).__name__}: {exc}"}
            print(f"::warning::HISTORY_REFRESH_UNAVAILABLE: {note['error']}")
    return history, note


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grade-only", action="store_true", help="Grade existing frozen cards without freezing from current draft")
    parser.add_argument("--no-refresh-history", action="store_true", help="Do not refresh history from ESPN in this run")
    parser.add_argument("--history-out", type=pathlib.Path, help="Create a new run-local finals snapshot for totals grading")
    args = parser.parse_args()
    history, history_note = load_history(not args.no_refresh_history)
    OUT.mkdir(parents=True,exist_ok=True)
    from nfl_archive_grades import snapshot
    grade_dir = DATA / "four-model-grades"
    if args.grade_only:
        if not args.no_refresh_history and not history_note["refreshed"]:
            raise ValueError("Grading blocked because the finals refresh failed")
        if args.history_out:
            with args.history_out.open("x") as out:
                json.dump(history, out)
        paths = sorted(OUT.glob("*-week-*.json"))
        if not paths:
            raise ValueError("No frozen four-model cards to grade")
        for path in paths:
            if path.name.endswith("-refresh.json"):
                continue
            frozen = json.loads(path.read_text())
            if frozen.get("status") not in ("FROZEN_PREKICKOFF", "PARTIALLY_GRADED", "GRADED"):
                continue
            card = dict(frozen, status="FROZEN_PREKICKOFF")
            snapshot(card, history, grade_dir / "frozen")
        for path in sorted((DATA / "four-model-archive").glob("*.json")):
            record = json.loads(path.read_text())
            if record.get("receipt", {}).get("status") != "VERIFIED":
                continue
            rows = [dict(g, winner=None, correct=None) for g in record["games"]]
            card = dict(season=record["season"], week=record["week"], games=rows,
                        status="FROZEN_PREKICKOFF", frozenAt=record["evaluatedAt"],
                        archiveSHA256=record["archiveSHA256"])
            snapshot(card, history, grade_dir / "sealed-review", record.get("projections"))
        return
    draft = json.loads((DATA / "model-c-automated-draft.json").read_text())
    shadow = json.loads((DATA / "model-c-qb-shadow.json").read_text())
    path = OUT / (str(draft["season"]) + "-week-" + str(draft["week"]) + ".json")
    now = dt.datetime.now(dt.timezone.utc)
    if path.exists():
        frozen = json.loads(path.read_text())
    else:
        frozen = freeze(draft, shadow, history, now)
        from nfl_recovery_store import save
        save(path, frozen)
    snapshot(frozen, history, grade_dir / "frozen")


if __name__ == "__main__":
    main()
