#!/usr/bin/env python3
"""Experimental projected scores for A/B/C/C-QB; no invented sportsbook lines.
Uses only completed same-season games before the snapshot, never post-kickoff.
This is a research-only companion to the immutable winner cards.

Projection invariant: the projected winner always equals the frozen winner
pick for each model. Scores display on a 0.1 grid. A rounding tie or a
sub-tenth margin is resolved toward the frozen pick. The pick itself is never
changed by this module.
"""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
from nfl_four_model_head_to_head import stamp
from model_c_engine import extract_history

HOME_ADVANTAGE_POINTS = 1.5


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


def display_scores(home_points, away_points, pick_home):
    """Round to tenths and make the displayed winner equal the frozen pick.

    The raw score difference follows the same margin rule as the winner pick.
    Rounding can still collapse a close game to a tie, or to the wrong side
    when the raw margin is smaller than 0.05. Move tenths from the losing side
    to the picked side when possible. This keeps the displayed total unchanged
    in normal cases and prevents a projected tie or contradiction.
    """
    home10 = int(round(max(0.0, home_points) * 10))
    away10 = int(round(max(0.0, away_points) * 10))
    if pick_home and home10 <= away10:
        needed = away10 - home10 + 1
        move = min(needed, away10)
        home10 += move
        away10 -= move
        if home10 <= away10:
            home10 = away10 + 1
    elif not pick_home and away10 <= home10:
        needed = home10 - away10 + 1
        move = min(needed, home10)
        away10 += move
        home10 -= move
        if away10 <= home10:
            away10 = home10 + 1
    return (round(home10 / 10, 1), round(away10 / 10, 1),
            round((home10 + away10) / 10, 1), round((home10 - away10) / 10, 1))


def build(card,history):
    now=stamp(card["frozenAt"])
    completed = [game for game in history if game.get("isFinal") is not False and
                 str(game.get("status", "")).upper() in ("", "FINAL", "STATUS_FINAL", "COMPLETED")]
    scores = [row for row in extract_history(completed, now, card["season"])
              if all(math.isfinite(score) and score >= 0 for score in row[3:])]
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
            # Combined offense/defense scoring estimate. The margin uses the
            # full scoring differential plus home advantage. The old A/B split
            # used half of the differential, which could contradict the pick.
            total = ((home[0] + away[1]) + (away[0] + home[1])) / 2
            margin = (home[0] - home[1]) - (away[0] - away[1]) + HOME_ADVANTAGE_POINTS
            if model in ("C","C-QB"):
                # C changes the combined total using recent scoring environment.
                total += tempo_adjustment(home_scores, away_scores)
                # C-QB changes the combined total only with reviewed QB-specific
                # scoring impact; a home-edge change alone affects margin, not total.
                if model=="C-QB":
                    qb_total=game.get("verifiedQbTotalAdjustment")
                    if type(qb_total) in (int,float):
                        qb_total=max(-6.0,min(6.0,float(qb_total)))
                        total += qb_total

                # Preserve the corresponding model's independently computed home-edge
                # while using a historical offense/defense total estimate.
                draft_edge=game.get("modelCHomeEdgePoints")
                if draft_edge is not None:
                    if type(draft_edge) not in (int,float):
                        raise ValueError("Invalid modelCHomeEdgePoints: "+str(game.get("id")))
                    margin=float(draft_edge)
                    if model=="C-QB":
                        qb_edge=game.get("qbHomeEdgeAdjustment",0) or 0
                        if type(qb_edge) not in (int,float):
                            raise ValueError("Invalid qbHomeEdgeAdjustment: "+str(game.get("id")))
                        margin+=float(qb_edge)
            homepts=(total+margin)/2
            awaypts=(total-margin)/2
            pick=game["picks"][model]
            if pick not in (game["home"],game["away"]):
                raise ValueError("Pick not in matchup: "+str(game.get("id")))
            projected_home,projected_away,projected_total,projected_margin=display_scores(
                homepts,awaypts,pick==game["home"])
            models[model]={"status":"EXPERIMENTAL_UNCALIBRATED","projectedHome":projected_home,
                "projectedAway":projected_away,"projectedTotal":projected_total,
                "projectedMargin":projected_margin,
                "overUnderPick":None,"spreadPick":None,
                "totalMethod":{"A":"RECENCY_WEIGHTED_OFFENSE_DEFENSE","B":"SEASON_OFFENSE_DEFENSE",
                               "C":"RECENCY_PLUS_SCORING_ENVIRONMENT",
                               "C-QB":"SCORING_ENVIRONMENT_PLUS_VERIFIED_QB_TOTAL_ONLY"}[model],
                "note":"Experimental, uncalibrated. Projected winner matches the frozen winner pick. C-QB total equals C without verified QB total impact; no sportsbook pick without sourced market line."}
        for model in models:
            models[model]["winnerPick"]=game["picks"][model]
        out.append({"id":game["id"],"date":game["date"],"home":game["home"],"away":game["away"],"models":models})
    return {"season":card["season"],"week":card["week"],"generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
        "sourceComparisonFrozenAt":card["frozenAt"],"status":"RESEARCH_ONLY_NO_MARKET_LINES",
        "projectionPolicy":"Projected winner matches the frozen winner pick. Scores use a 0.1 point grid. Rounding ties resolve toward the frozen pick. Picks never change.",
        "warning":"Experimental uncalibrated totals: C uses recent scoring environment; C-QB differs only with verified QB-specific total impact. No sportsbook lines, no O/U or ATS picks.",
        "games":out}

def build_from_draft(card, history, draft):
    edges={str(g["id"]):g.get("homeEdgePoints") for g in draft["games"]}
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
