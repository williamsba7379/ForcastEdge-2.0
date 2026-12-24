"""Offline pregame decisions. Run from research/spreads with python -m ats2.quotes."""
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import spread


def number(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("invalid number")
    return float(value)


def price(value):
    a = number(value)
    if not a.is_integer() or abs(a) < 100:
        raise ValueError("invalid American odds")
    return a


def breakeven(value):
    a = price(value)
    return -a / (100 - a) if a < 0 else 100 / (100 + a)


def candidate(p, home, away):
    home, away = price(home), price(away)
    if p > .55 and p > breakeven(home):
        return "HOME"
    if p < .45 and p < 1 - breakeven(away):
        return "AWAY"
    return "PASS"


def utc(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("invalid timestamp")
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("missing UTC offset")
    return t.astimezone(timezone.utc)


def decide(event, history):
    result = dict(game=event.get("game"), status="NO BET", side="PASS")
    try:
        game = event["game"]
        if not re.fullmatch(r"\d{4}_\d{2}_[A-Z]{2,3}_[A-Z]{2,3}", game):
            raise ValueError("invalid game")
        year = int(game[:4])
        if game.split("_")[2] == game.split("_")[3] or not 1 <= int(game[5:7]) <= 18:
            raise ValueError("invalid regular season game")
        freeze = utc(event["freeze"])
        if utc(event["kickoff"]).year not in (year, year+1):
            raise ValueError("season mismatch")
        if not (utc(event["features_at"]) <= freeze < utc(event["kickoff"])):
            raise ValueError("late features or freeze")
        if not isinstance(event["quotes"], list):
            raise ValueError("invalid quotes")
        eligible = []
        for q in event["quotes"]:
            if q["game"] != game or not isinstance(q["source"], str) or not q["source"].strip():
                raise ValueError("invalid quote identity")
            t = utc(q["captured_at"])
            if t <= freeze:
                eligible.append((t, q))
        if not eligible:
            raise ValueError("no eligible quote")
        latest = max(t for t, _ in eligible)
        matches = [q for t, q in eligible if t == latest]
        if len(matches) != 1:
            raise ValueError("ambiguous quote")
        q = matches[0]
        line = number(q["home_handicap"])
        if not (line*2).is_integer():
            raise ValueError("invalid handicap")
        home, away = price(q["home_price"]), price(q["away_price"])
        features = dict(home_handicap=line, A_margin=number(event["A_margin"]),
                        B_margin=number(event["B_margin"]))
        p, picks = spread.predict(features, spread.fit(history, year))
        side = candidate(p, home, away)
        reason = ("threshold" if picks["ATS selective"] == "PASS" else
                  "price" if side == "PASS" else "qualified")
        return dict(result, side=side, score=p, selective=picks["ATS selective"],
                    quote=q, reason=reason)
    except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
        return dict(result, reason=str(exc))


def record(event, path):
    history = spread.load()
    payload = dict(input=event, decision=decide(event, history))
    body = json.dumps(payload, allow_nan=False, indent=2)
    with Path(path).open("x") as f:
        f.write(body + "\n")


if __name__ == "__main__":
    record(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2])
