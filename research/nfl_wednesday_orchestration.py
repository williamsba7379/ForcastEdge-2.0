"""Research-only Wednesday orchestration contract. Never publishes or mutates inputs."""
import datetime as dt
from zoneinfo import ZoneInfo
from copy import deepcopy
MODELS = ("A", "B", "C", "C-QB")
ET = ZoneInfo("America/New_York")

def instant(value):
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("NAIVE_TIMESTAMP")
    return parsed.astimezone(dt.timezone.utc)

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def slate(games):
    require(isinstance(games, list) and len(games) > 0, "EMPTY_SLATE")
    rows = [(str(g["id"]), g["away"], g["home"], instant(g["date"])) for g in games]
    require(len({row[0] for row in rows}) == len(rows), "DUPLICATE_GAME_ID")
    return sorted(rows)

def orchestrate(schedule, independent, c, cq, ab, card, qb, market, finals, *, cutoff, graded_at):
    """Validate supply-chain stages in order; output report is synthetic/research only."""
    cutoff = instant(cutoff)
    local = cutoff.astimezone(ET)
    require(local.weekday() == 2 and (local.hour, local.minute, local.second, local.microsecond) == (11,0,0,0),
            "INVALID_WEDNESDAY_11_ET")
    require(schedule["source"] != independent["source"], "INDEPENDENT_SCHEDULE_REQUIRED")
    require(all(isinstance(src.get("sha256"), str) and len(src["sha256"]) == 64 for src in (schedule, independent)),
            "SOURCE_DIGEST_MISSING")
    for src in (schedule, independent):
        captured = instant(src["capturedAt"])
        require(cutoff - dt.timedelta(hours=24) <= captured <= cutoff, "STALE_SCHEDULE_EVIDENCE")
    key = (schedule["season"], schedule["week"])
    require((independent["season"], independent["week"]) == key, "SCHEDULE_WEEK_MISMATCH")
    expected = slate(schedule["games"])
    require(slate(independent["games"]) == expected, "SCHEDULE_DISAGREEMENT")
    require(all(local.date() + dt.timedelta(days=1) <= row[3].astimezone(ET).date()
                <= local.date() + dt.timedelta(days=5) for row in expected), "NOT_THURSDAY_MONDAY")
    for name, output in (("C", c), ("C_QB", cq), ("AB", ab), ("CARD", card)):
        require((output["season"], output["week"]) == key, "STALE_WEEK_" + name)
        require(slate(output["games"]) == expected, "GAME_COVERAGE_" + name)
    for name, output in (("C", c), ("C_QB", cq), ("AB", ab)):
        captured = instant(output["generatedAt"])
        require(cutoff - dt.timedelta(hours=11) <= captured <= cutoff, "STALE_OR_LATE_" + name)
        require(output.get("sourceVerified") is True, "SOURCE_NOT_VERIFIED_" + name)
    require(instant(card["frozenAt"]) == cutoff, "CARD_NOT_FROZEN_AT_CUTOFF")
    require(all(set(g["picks"]) == set(MODELS) and all(g["picks"].values())
                for g in card["games"]), "INCOMPLETE_FOUR_MODEL_HANDOFF")
    require(card.get("immutableEvidenceVerified") is True, "IMMUTABLE_EVIDENCE_MISSING")
    require(card.get("noBetPreserved") is True, "NO_BET_NOT_PRESERVED")
    sides = {(row[0], side) for row in expected for side in ("home", "away")}
    require(len(qb) == len(sides) and {(str(q["gameId"]), q["side"]) for q in qb} == sides,
            "QB_EVIDENCE_COVERAGE")
    flags = []
    for item in qb:
        require(cutoff - dt.timedelta(hours=24) <= instant(item["capturedAt"]) <= cutoff,
                "STALE_QB_EVIDENCE")
        require(bool(item.get("source")), "QB_SOURCE_MISSING")
        flags.append({"gameId": str(item["gameId"]), "side": item["side"],
                      "verified": item.get("verification") == "OFFICIAL_GAME_SPECIFIC"})
    require((market["season"], market["week"]) == key, "MARKET_WEEK_MISMATCH")
    quoted = market.get("games", [])
    require(len({str(q["id"]) for q in quoted}) == len(quoted), "DUPLICATE_MARKET_QUOTE")
    require({str(q["id"]) for q in quoted} <= {row[0] for row in expected}, "MARKET_GAME_MISMATCH")
    for q in quoted:
        require(cutoff - dt.timedelta(hours=24) <= instant(q["capturedAt"]) <= cutoff,
                "STALE_OR_LATE_MARKET")
        require(bool(q.get("provider")) and isinstance(q.get("total"), (int,float))
                and not isinstance(q.get("total"), bool), "INVALID_MARKET_EVIDENCE")
    graded = instant(graded_at)
    require(graded > cutoff and graded.astimezone(ET).date() > local.date(),
            "GRADING_NOT_NEXT_DAY")
    require((finals["season"], finals["week"]) == key, "GRADING_WEEK_MISMATCH")
    require({str(g["id"]) for g in finals.get("games", [])} <= {row[0] for row in expected},
            "GRADING_GAME_MISMATCH")
    require(all(g.get("status") == "FINAL" and isinstance(g.get("scoreHome"), int)
                and isinstance(g.get("scoreAway"), int) for g in finals.get("games", [])),
            "GRADING_NONFINAL")
    # No grading of partial or unverified scores; original card is never altered.
    return {"status": "RESEARCH_CONTRACT_PASS", "productionReady": False,
            "scheduleGames":len(expected),"modelRows":len(expected)*4,
            "qbFlags": flags, "verifiedQbSides":sum(flag["verified"] for flag in flags),
            "marketQuotes":len(quoted), "finalGames":len(finals["games"]),
            "pendingGames":len(expected)-len(finals["games"]),
            "steps":["schedule","model-c","model-c-qb","a-b-handoff",
                     "four-model-card","qb-flags","markets","next-day-grade"],
            "liveProductionEvidence": "NOT_VERIFIED"}
