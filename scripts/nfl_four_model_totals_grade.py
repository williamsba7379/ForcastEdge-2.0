#!/usr/bin/env python3
"""Grade frozen NFL four-model winner and totals research predictions separately.

Explicit mode:
  --comparison FILE --history FILE --output FILE
Discovery mode (used by the scheduled workflow when final scores are available):
  No comparison/output arguments. Grades every frozen
  data/four-model-head-to-head/*-totals-market-comparison.json file with
  data/nfl-historical-results.json. Writes separate derived results under
  data/four-model-grades/totals/. It never changes frozen predictions.
"""
import argparse
import json
import os
from pathlib import Path
MODELS=("A","B","C","C-QB")

def grade(report,history):
    results={str(g["id"]):g for g in history.get("games",[])}
    summary={m:{"winnerWins":0,"winnerLosses":0,"totalsWins":0,"totalsLosses":0,
                "totalsPushes":0,"totalAbsoluteErrorSum":0.0,"totalErrorGames":0}
             for m in MODELS}
    for row in report["games"]:
        source=results.get(str(row["id"]))
        if not source or source.get("home")!=row["home"] or source.get("away")!=row["away"]:continue
        status=str(source.get("status","")).lower()
        final_flag=source.get("completed") is True or status in ("final","completed","post")
        verified_winner=source.get("winner") in (row["home"],row["away"])
        if not (final_flag or (not status and verified_winner)):continue
        try:
            home=float(source.get("scoreHome",source.get("homeScore")))
            away=float(source.get("scoreAway",source.get("awayScore")))
        except (TypeError,ValueError):continue
        if home<0 or away<0:continue
        total=home+away
        actual_winner=row["home"] if home>away else row["away"] if away>home else None
        if verified_winner and source["winner"]!=actual_winner:continue
        row["actualTotal"]=total
        row["actualWinner"]=actual_winner
        for model in MODELS:
            winner_pick=row["models"][model].get("winnerPick")
            if row["actualWinner"] is not None and winner_pick in (row["home"],row["away"]):
                summary[model]["winnerWins" if winner_pick==row["actualWinner"] else "winnerLosses"]+=1
            pred=row["models"][model]
            projected=pred.get("projectedTotal")
            if projected is not None:
                error=round(abs(float(projected)-total),2)
                pred["totalAbsoluteError"]=error
                summary[model]["totalAbsoluteErrorSum"]+=error
                summary[model]["totalErrorGames"]+=1
            pick=pred.get("overUnderPick")
            line=pred.get("marketTotal")
            if pick not in ("OVER","UNDER") or type(line) not in (int,float):continue
            outcome="PUSH" if total==line else "OVER" if total>line else "UNDER"
            pred["actualOverUnder"]=outcome
            pred["totalCorrect"]=None if outcome=="PUSH" else pick==outcome
            key="totalsPushes" if outcome=="PUSH" else "totalsWins" if pick==outcome else "totalsLosses"
            summary[model][key]+=1
    for model,stats in summary.items():
        count=stats["totalsWins"]+stats["totalsLosses"]
        winner_count=stats["winnerWins"]+stats["winnerLosses"]
        stats["winnerAccuracyPct"]=round(100*stats["winnerWins"]/winner_count,2) if winner_count else None
        stats["totalsAccuracyPct"]=round(100*stats["totalsWins"]/count,2) if count else None
        stats["meanAbsoluteTotalError"]=round(stats["totalAbsoluteErrorSum"]/stats["totalErrorGames"],2) if stats["totalErrorGames"] else None
        del stats["totalAbsoluteErrorSum"]
    report["gradingSummary"]=summary
    completed=sum("actualTotal" in row for row in report["games"])
    report["completedGames"]=completed
    report["pendingGames"]=len(report["games"])-completed
    report["gradingStatus"]="COMPLETE" if completed==len(report["games"]) and completed else "PARTIALLY_GRADED" if completed else "PENDING_RESULTS"
    return report


def grade_directory(data_dir, output_dir=None, history_path=None):
    """Grade all frozen totals comparison files into a separate result folder."""
    data_dir = Path(data_dir)
    output_dir = Path(output_dir) if output_dir else data_dir / "four-model-grades" / "totals"
    history_path = Path(history_path) if history_path else data_dir / "nfl-historical-results.json"
    sources = sorted((data_dir / "four-model-head-to-head").glob("*-totals-market-comparison.json"))
    if not sources:
        print("No frozen four-model totals comparisons found; nothing to grade")
        return []
    if not history_path.exists():
        raise FileNotFoundError("Missing historical results: " + str(history_path))
    history = json.loads(history_path.read_text())
    outputs = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for source in sources:
        report = json.loads(source.read_text())
        graded = grade(report, history)
        name = source.name.replace("-totals-market-comparison.json", "-totals-graded.json")
        target = output_dir / name
        data = json.dumps(graded, indent=2) + "\n"
        if target.exists() and target.read_text() == data:
            print(target, "UNCHANGED")
            outputs.append({"path": str(target), "status": graded["gradingStatus"], "changed": False})
            continue
        temp = target.with_name("." + target.name + ".tmp")
        temp.write_text(data)
        os.replace(temp, target)
        print(target, graded["gradingStatus"])
        outputs.append({"path": str(target), "status": graded["gradingStatus"], "changed": True})
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path)
    parser.add_argument("--history", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.comparison or args.output:
        if not (args.comparison and args.history and args.output):
            parser.error("--comparison, --history and --output are required together")
        report = json.loads(args.comparison.read_text())
        history = json.loads(args.history.read_text())
        graded = grade(report, history)
        with args.output.open("x") as out:
            json.dump(graded, out, indent=2)
        print(args.output, graded["gradingStatus"])
        return
    grade_directory(args.data_dir, args.output_dir, args.history)
if __name__=="__main__":main()
