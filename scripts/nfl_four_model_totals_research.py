#!/usr/bin/env python3
"""Experimental projected scores for A/B/C/C-QB; no invented sportsbook lines.
Uses only completed same-season games before the snapshot, never post-kickoff.
This is a research-only companion to the immutable winner cards.
"""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
from nfl_four_model_head_to_head import ab_edge, completed_scores, margin_winner, stamp

def mean(xs):
    return sum(xs)/len(xs) if xs else None

def team_scores(history, team):
    return [(home_score, away_score) if home == team else (away_score, home_score)
            for _, away, home, away_score, home_score in history if team in (home, away)]


def projection(scores, recent_weight):
    return tuple((1 - recent_weight) * mean(values) + recent_weight * mean(values[-3:])
                 for values in zip(*scores))


def tempo_adjustment(home_scores, away_scores):
    """Estimate recent combined scoring relative to the season baseline."""
    adjustments = []
    for scores in (home_scores, away_scores):
        totals = [scored + allowed for scored, allowed in scores]
        adjustments.append(mean(totals[-3:]) - mean(totals))
    return max(-4.0, min(4.0, 0.25 * mean(adjustments)))


def display_scores(total, edge, home_wins):
    """Round to tenths while preserving the rounded total and predicted winner."""
    total_tenths = round(total * 10)
    if total_tenths < 1:
        raise ValueError("Projected total cannot represent a winning score")
    home_tenths = round((total_tenths + edge * 10) / 2)
    if home_wins:
        home_tenths = max(total_tenths // 2 + 1, min(total_tenths, home_tenths))
    else:
        home_tenths = max(0, min((total_tenths - 1) // 2, home_tenths))
    return home_tenths / 10, (total_tenths - home_tenths) / 10


def build(card,history):
    now=stamp(card["frozenAt"])
    scores = completed_scores(history, now, card["season"])
    out=[]
    for game in card["games"]:
        away_scores = team_scores(scores, game["away"])
        home_scores = team_scores(scores, game["home"])
        if now>=stamp(game["date"]):raise ValueError("Not pregame: "+game["id"])
        models={}
        for model,weight in (("A",.3),("B",0),("C",.3),("C-QB",.3)):
            if min(len(away_scores), len(home_scores)) < 3:
                models[model]={"status":"INSUFFICIENT_HISTORY","projectedTotal":None,
                               "overUnderPick":None,"spreadPick":None}
                continue
            away = projection(away_scores, weight)
            home = projection(home_scores, weight)
            total = (home[0] + away[1]) / 2 + (away[0] + home[1]) / 2
            edges = game.get("homeEdgePointsByModel", {})
            edge = edges.get(model)
            if model in ("A", "B"):
                if edge is None:
                    edge = ab_edge([scored - allowed for scored, allowed in home_scores],
                                   [scored - allowed for scored, allowed in away_scores], weight)
                # Offense/defense averaging halves the differential, including home field.
                edge /= 2
            if model in ("C","C-QB"):
                tempo = tempo_adjustment(home_scores, away_scores)
                # C changes the combined total using recent game scoring environment.
                total += tempo
                if model == "C-QB":
                    qb_total = game.get("verifiedQbTotalAdjustment")
                    if type(qb_total) in (int, float) and math.isfinite(qb_total):
                        total += max(-6.0, min(6.0, qb_total))
                if edge is None:
                    edge = game.get("modelCHomeEdgePoints")
                    if edge is None:
                        raise ValueError("Missing model margin: " + game["id"])
                    if model == "C-QB":
                        edge = round(edge + game.get("qbHomeEdgeAdjustment", 0), 2)

            pick = game["picks"][model]
            if margin_winner(edge, game["home"], game["away"]) != pick:
                raise ValueError("Projection margin contradicts " + model + " pick: " + game["id"])
            total = round(max(0.0, total), 1)
            score = {}
            if total > 0:
                homepts, awaypts = display_scores(total, edge, pick == game["home"])
                score = {"projectedHome": homepts, "projectedAway": awaypts,
                         "projectedHomeMargin": round(homepts - awaypts, 1)}
            models[model]={"status":"EXPERIMENTAL_UNCALIBRATED" if score else "SCORE_UNAVAILABLE",
                **score, "projectedTotal":total,
                "overUnderPick":None,"spreadPick":None,
                "totalMethod":{"A":"RECENCY_WEIGHTED_OFFENSE_DEFENSE","B":"SEASON_OFFENSE_DEFENSE",
                               "C":"RECENCY_PLUS_SCORING_ENVIRONMENT",
                               "C-QB":"SCORING_ENVIRONMENT_PLUS_VERIFIED_QB_TOTAL_ONLY"}[model],
                "note":"Experimental, uncalibrated. C-QB total equals C without verified QB total impact; no sportsbook pick without sourced market line."}
        for model in models:
            models[model]["winnerPick"]=game["picks"][model]
        out.append({"id":game["id"],"date":game["date"],"home":game["home"],"away":game["away"],"models":models})
    return {"season":card["season"],"week":card["week"],"generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
        "sourceComparisonFrozenAt":card["frozenAt"],"status":"RESEARCH_ONLY_NO_MARKET_LINES",
        "warning":"Experimental uncalibrated totals: C uses recent scoring environment; C-QB differs only with verified QB-specific total impact. No sportsbook lines, no O/U or ATS picks.",
        "games":out}

def build_from_draft(card, history, draft):
    edges={str(g["id"]):g["homeEdgePoints"] for g in draft["games"]}
    games = [{**game, "modelCHomeEdgePoints": edges.get(str(game["id"]))}
             for game in card["games"]]
    return build({**card, "games": games}, history["games"])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("comparison", "history", "draft", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    card, history, draft = (json.loads(path.read_text())
                            for path in (args.comparison, args.history, args.draft))
    result = build_from_draft(card, history, draft)
    with args.output.open("x") as out:
        json.dump(result, out, indent=2)
    print(args.output, len(result["games"]), "games")
if __name__=="__main__":main()
