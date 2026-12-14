"""Grade immutable NFL inputs into separate, content-addressed snapshots."""
import copy
import hashlib
import json
import os
from pathlib import Path
from nfl_review_current_schedule import fetch_board, WEEKS
from nfl_backup_publication import Publication
from nfl_four_model_head_to_head import grade
from nfl_four_model_totals_grade import grade as totals
from nfl_recovery_store import save, canonical, unpack
from nfl_wednesday_delivery import MODELS, stamp


def fingerprint(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def checked(card, history):
    if card["status"] != "FROZEN_PREKICKOFF" or not card["games"]:
        raise ValueError("Ineligible card")
    lookup = {str(g["id"]):g for g in history["games"]}
    if len(lookup) != len(history["games"]):
        raise ValueError("Duplicate final ID")
    seen = set()
    finals = []
    for row in card["games"]:
        gid = str(row["id"])
        if (gid in seen or set(row["picks"]) != MODELS or stamp(card["frozenAt"]) >= stamp(row["date"])
                or any(p not in (row["home"],row["away"]) for p in row["picks"].values())):
            raise ValueError("Invalid frozen prediction")
        seen.add(gid)
        g = lookup.get(gid)
        if not g:
            continue
        if (any(g[k]!=row[k] for k in ("home","away")) or
                any(g[k]!=card[k] for k in ("season","week"))):
            raise ValueError("Mismatched final")
        status = str(g.get("status","")).upper()
        if g.get("completed") is False or g.get("isFinal") is False:
            continue
        if status and status not in ("FINAL","STATUS_FINAL","COMPLETED"):
            continue
        h,a = g.get("homeScore"),g.get("awayScore")
        if not all(type(v) is int and v>=0 for v in (h,a)):
            continue
        winner = g["home"] if h>a else g["away"] if a>h else None
        if g.get("winner") is not None and g["winner"] != winner:
            raise ValueError("Conflicting final winner")
        if not status and not g.get("isFinal") and not g.get("completed") and not g.get("winner"):
            continue
        finals.append(dict(g,status="FINAL"))
    return {"games": finals}


def snapshot(card, history, root, projections=None):
    verified = checked(card, history)
    graded = grade(copy.deepcopy(card), verified)
    result = dict(season=card["season"], week=card["week"], inputSHA256=fingerprint(card),
                  finalsSHA256=fingerprint(verified), summary=graded["summary"], statistics=graded["statistics"], games=graded["games"])
    if projections:
        result["totals"] = totals(copy.deepcopy(projections), verified)["gradingSummary"]
    save(root / f'{card["season"]}-w{card["week"]}-{fingerprint(result)}.json', result)
    print(card["season"], card["week"], result["summary"])
    return result


def run(history, root, frozen, store):
    save(root / "history" / (fingerprint(history)+".json"), history)
    for path in sorted(frozen.glob("*.json")):
        card = json.loads(path.read_bytes())
        if card.get("status") == "FROZEN_PREKICKOFF":
            snapshot(card, history, root / "frozen")
    for receipt in sorted(store.mirror.glob("*.receipt.json")):
        day = receipt.name.split(".")[0]
        evidence = store.read(day)
        if evidence["status"] != "VERIFIED":
            raise ValueError("Unverified receipt")
        docs = unpack(store.read(day, download=True))
        report = docs["report.json"]
        rows = [dict(id=str(g["id"]), date=g["date"], home=g["home"], away=g["away"],
                     picks={m:v["winner"] for m,v in g["models"].items()}, winner=None, correct=None)
                for g in report["games"]]
        card = dict(season=report["season"], week=report["week"], games=rows,
                    frozenAt=evidence["sealed_at"], status="FROZEN_PREKICKOFF", receipt=evidence)
        snapshot(card, history, root / "sealed-review",
                 docs.get("market-comparison.json", docs["inputs/projections.json"]))


def refresh(history, fetch=fetch_board):
    # Retain originals, adding only explicit ESPN regular-season final scores.
    season = history["season"]
    by_id = {str(g["id"]):g for g in history["games"]}
    if len(by_id) != len(history["games"]):
        raise ValueError("Duplicate historical ID")
    seen = set()
    for week in WEEKS:
        board = fetch(season, week)
        if (board["season"]["year"],board["season"]["type"],board["week"]["number"]) != (season,2,week):
            raise ValueError("Incorrect result board")
        if len(board["events"])*2 + len(board["week"].get("teamsOnBye", [])) != 32:
            raise ValueError("Partial board")
        for e in board["events"]:
            gid = str(e["id"])
            if gid in seen or not gid.isdigit():
                raise ValueError("Duplicate or invalid scoreboard ID")
            seen.add(gid)
            if e["status"]["type"]["completed"] is not True:
                continue
            competition, = e["competitions"]
            sides = {c["homeAway"]:c for c in competition["competitors"]}
            home, away = sides["home"], sides["away"]
            h,a = int(home["score"]), int(away["score"])
            if min(h,a)<0 or len(competition["competitors"]) != 2:
                raise ValueError("Invalid final")
            row = dict(id=gid, season=season, week=week, date=e["date"], status="FINAL",
                       home=home["team"]["displayName"], away=away["team"]["displayName"],
                       homeScore=h, awayScore=a)
            row["winner"] = row["home"] if h>a else row["away"] if h<a else None
            if gid in by_id:
                if any(by_id[gid][k]!=row[k] for k in ("season","week","home","away","homeScore","awayScore")):
                    raise ValueError("Conflicting historical final " + gid)
            else:
                by_id[gid] = row
    return dict(history, games=list(by_id.values()))


if __name__ == "__main__":
    root = Path(os.environ["FORECASTEDGE_ARCHIVE_DIR"])
    store = Publication(os.environ["FORECASTEDGE_DATABASE"], mirror=root)
    try:
        history = refresh(json.loads(Path("data/nfl-historical-results.json").read_bytes()))
        run(history, root / "grades", Path("data/four-model-head-to-head"), store)
    except Exception:
        from nfl_delivery_watch import event, flush, utcnow, ET
        outbox = Path(os.environ["FORECASTEDGE_OUTBOX"])
        event(outbox, utcnow().astimezone(ET).date().isoformat(), "GRADING_FAILED")
        flush(outbox)
        raise
